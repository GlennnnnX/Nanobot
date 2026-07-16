from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from ..models import ProgramNode, TaskProgramIR
from ..semantics import parameter_values, validate_executable_program
from .common import (
    ExecutionResult,
    canonical_relation_hash,
    extract_bound_fields,
    normalize_scalar,
)


class DuckDBExecutionError(ValueError):
    pass


def execute_program_duckdb(
    program: TaskProgramIR,
    context: dict[str, Any],
    source_paths: dict[str, Path],
) -> ExecutionResult:
    """Execute an accepted ``TaskProgramIR`` through an independent SQL path."""

    validate_executable_program(program)
    _validate_context(program, context)

    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover - environment guard
        raise RuntimeError("duckdb is required for the Generator v3 SQL backend") from exc

    connection = duckdb.connect(database=":memory:")
    relations: dict[str, pd.DataFrame] = {}
    relation_hashes: dict[str, str] = {}
    sql_relations: dict[tuple[str, str], str] = {}
    try:
        for index, source in enumerate(program.source_roles):
            if source.role not in source_paths:
                raise DuckDBExecutionError(f"missing source path: {source.role}")
            path = Path(source_paths[source.role])
            if not path.is_file():
                raise DuckDBExecutionError(f"source path is not a file: {path}")
            raw_relation_name = f"_source_raw_{index}"
            relation_name = f"_source_{index}"
            escaped_path = str(path.resolve()).replace("'", "''")
            connection.execute(
                f"CREATE TEMP VIEW {_identifier(raw_relation_name)} AS "
                f"SELECT * FROM read_csv_auto('{escaped_path}', header=true, sample_size=-1)"
            )
            columns = set(_relation_columns(connection, raw_relation_name))
            missing = set(source.required_columns) - columns
            if missing:
                raise DuckDBExecutionError(
                    f"source {source.role} is missing columns: {', '.join(sorted(missing))}"
                )
            projection = ", ".join(
                _identifier(column) for column in source.required_columns
            )
            connection.execute(
                f"CREATE TEMP VIEW {_identifier(relation_name)} AS "
                f"SELECT {projection} FROM {_identifier(raw_relation_name)}"
            )
            sql_relations[("source", source.role)] = relation_name

        pending = list(program.nodes)
        node_number = 0
        while pending:
            ready = [
                node
                for node in pending
                if all(
                    item.kind == "source" or ("node", item.ref) in sql_relations
                    for item in node.inputs
                )
            ]
            if not ready:
                raise DuckDBExecutionError("program has no executable topological order")
            for node in ready:
                output_name = f"_node_{node_number}"
                node_number += 1
                inputs = [sql_relations[(item.kind, item.ref)] for item in node.inputs]
                parameters = parameter_values(node, context)
                query, bindings = _compile_node(connection, node, inputs, parameters)
                try:
                    connection.execute(
                        f"CREATE TEMP TABLE {_identifier(output_name)} AS {query}",
                        bindings,
                    )
                except Exception as exc:
                    raise DuckDBExecutionError(
                        f"DuckDB failed at {node.node_id} ({node.op}): {exc}"
                    ) from exc
                frame = connection.execute(
                    f"SELECT * FROM {_identifier(output_name)}"
                ).fetchdf()
                _reject_nonfinite_frame(frame, label=node.node_id)
                relations[node.node_id] = frame
                relation_hashes[node.node_id] = canonical_relation_hash(frame)
                sql_relations[("node", node.node_id)] = output_name
                pending.remove(node)

        candidate = relations[program.candidate_contract.node_id]
        candidate_count = len(candidate.index)
        if candidate_count < program.candidate_contract.minimum_count:
            raise DuckDBExecutionError(
                "candidate contract failed: "
                f"expected at least {program.candidate_contract.minimum_count}, "
                f"got {candidate_count}"
            )
        _validate_candidate_fields(
            candidate,
            program.candidate_contract.finite_fields,
            program.candidate_contract.node_id,
        )

        answer = extract_bound_fields(relations, program.answer_fields)
        checkpoints = extract_bound_fields(
            relations,
            program.checkpoint_fields,
            allow_candidate_count=True,
        )
        return ExecutionResult(
            backend="duckdb",
            relations=relations,
            relation_hashes=relation_hashes,
            answer=answer,
            checkpoints=checkpoints,
            candidate_count=candidate_count,
        )
    finally:
        connection.close()


def _validate_context(program: TaskProgramIR, context: Mapping[str, Any]) -> None:
    expected = {item.name for item in program.context_search.parameters}
    if set(context) != expected:
        missing = sorted(expected - set(context))
        unknown = sorted(set(context) - expected)
        details = []
        if missing:
            details.append(f"missing={','.join(missing)}")
        if unknown:
            details.append(f"unknown={','.join(unknown)}")
        raise DuckDBExecutionError("invalid execution context: " + " ".join(details))
    for parameter in program.context_search.parameters:
        allowed = [normalize_scalar(item) for item in parameter.values]
        if normalize_scalar(context[parameter.name]) not in allowed:
            raise DuckDBExecutionError(
                f"context value outside declared domain: {parameter.name}"
            )


def _compile_node(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    if node.op == "FILTER":
        return _compile_filter(node, inputs, values)
    if node.op == "KEY_JOIN":
        return _compile_key_join(connection, node, inputs, values)
    if node.op == "GROUP_AGG":
        return _compile_group_agg(node, inputs, values)
    if node.op == "CALENDAR_SHIFT":
        return _compile_calendar_shift(connection, node, inputs, values)
    if node.op == "WINDOW_SELECT":
        return _compile_window_select(node, inputs, values)
    if node.op == "SEGMENT_CONTIGUOUS":
        return _compile_segment(node, inputs, values)
    if node.op == "FIRST_AFTER":
        return _compile_first_after(connection, node, inputs, values)
    if node.op == "MEAN":
        return _compile_mean(node, inputs, values)
    if node.op == "DIFFERENCE":
        return _compile_difference(connection, node, inputs, values)
    if node.op == "RATIO":
        return _compile_ratio(connection, node, inputs, values)
    if node.op == "SUPPORT_GATE":
        return _compile_support_gate(node, inputs, values)
    if node.op == "SELECT_TOP":
        return _compile_select_top(node, inputs, values)
    raise DuckDBExecutionError(f"unsupported operation: {node.op}")


def _compile_filter(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    data = _identifier(inputs[0])
    if values["mode"] == "predicate":
        column = _qualified("d", _string(values, "column"))
        predicate = values["predicate"]
        if predicate == "not_null":
            expression, bindings = f"{column} IS NOT NULL", []
        elif predicate == "is_null":
            expression, bindings = f"{column} IS NULL", []
        else:
            operators = {
                "eq": "=",
                "ne": "<>",
                "lt": "<",
                "lte": "<=",
                "gt": ">",
                "gte": ">=",
            }
            expression = f"{column} {operators[predicate]} ?"
            bindings = [values["value"]]
        return f"SELECT d.* FROM {data} AS d WHERE {expression}", bindings

    scope = _identifier(inputs[1])
    pairs = values["scope_pairs"]
    predicates = [
        f"{_qualified('d', pair['data_column'])} = "
        f"{_qualified('s', pair['scope_column'])}"
        for pair in pairs
    ]
    query = (
        f"SELECT d.* FROM {data} AS d WHERE EXISTS ("
        f"SELECT 1 FROM {scope} AS s WHERE {' AND '.join(predicates)})"
    )
    return query, []


def _compile_key_join(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    left, right = inputs
    left_on = _string_list(values, "left_on")
    right_on = _string_list(values, "right_on")
    suffixes = values.get("suffixes", ["_left", "_right"])
    if (
        not isinstance(suffixes, list)
        or len(suffixes) != 2
        or not all(isinstance(item, str) for item in suffixes)
    ):
        raise DuckDBExecutionError(f"invalid join suffixes: {node.node_id}")
    left_columns = _relation_columns(connection, left)
    right_columns = _relation_columns(connection, right)
    selections = _join_selections(
        left_columns, right_columns, left_on, right_on, suffixes
    )
    predicates = [
        f"{_qualified('l', lkey)} = {_qualified('r', rkey)}"
        for lkey, rkey in zip(left_on, right_on, strict=True)
    ]
    join_type = "INNER JOIN" if values["how"] == "inner" else "LEFT JOIN"
    return (
        f"SELECT {', '.join(selections)} FROM {_identifier(left)} AS l "
        f"{join_type} {_identifier(right)} AS r ON {' AND '.join(predicates)}",
        [],
    )


def _compile_group_agg(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    group_by = _string_list(values, "group_by")
    selections = [_qualified("d", item) for item in group_by]
    functions = {
        "count_rows": lambda item: "COUNT(*)",
        "count": lambda item: f"COUNT({_qualified('d', item['column'])})",
        "count_distinct": lambda item: (
            f"COUNT(DISTINCT {_qualified('d', item['column'])})"
        ),
        "sum": lambda item: f"SUM({_qualified('d', item['column'])})",
        "mean": lambda item: f"AVG({_qualified('d', item['column'])})",
        "min": lambda item: f"MIN({_qualified('d', item['column'])})",
        "max": lambda item: f"MAX({_qualified('d', item['column'])})",
    }
    for output, aggregation in values["aggregations"].items():
        selections.append(
            f"{functions[aggregation['function']](aggregation)} AS {_identifier(output)}"
        )
    groups = ", ".join(_qualified("d", item) for item in group_by)
    return (
        f"SELECT {', '.join(selections)} FROM {_identifier(inputs[0])} AS d "
        f"GROUP BY {groups}",
        [],
    )


def _compile_calendar_shift(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    output = _string(values, "output_column")
    _reject_existing_column(connection, inputs[0], output, node.node_id)
    date_column = _qualified("d", _string(values, "date_column"))
    days = int(values["days"])
    return (
        f"SELECT d.*, CAST({date_column} AS TIMESTAMP) + "
        f"(? * INTERVAL '1 day') AS {_identifier(output)} "
        f"FROM {_identifier(inputs[0])} AS d",
        [days],
    )


def _compile_window_select(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    date_column = _qualified("d", _string(values, "date_column"))
    return (
        f"SELECT d.* FROM {_identifier(inputs[0])} AS d "
        f"WHERE CAST({date_column} AS TIMESTAMP) >= CAST(? AS TIMESTAMP) "
        f"AND CAST({date_column} AS TIMESTAMP) < CAST(? AS TIMESTAMP)",
        [values["start"], values["end"]],
    )


def _compile_segment(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    group_by = _string_list(values, "group_by")
    date_column = _string(values, "date_column")
    prefix = str(values.get("output_prefix", "segment"))
    condition = ""
    bindings: list[Any] = []
    if "condition_column" in values:
        condition = f"WHERE {_identifier(values['condition_column'])} = ?"
        bindings.append(values.get("condition_value", True))
    group_columns = ", ".join(_identifier(item) for item in group_by)
    partition = ", ".join(_identifier(item) for item in group_by)
    projected = f"{group_columns}, CAST({_identifier(date_column)} AS DATE) AS __event_date"
    query = f"""
        WITH eligible AS (
            SELECT DISTINCT {projected}
            FROM {_identifier(inputs[0])}
            {condition}
        ), ordered AS (
            SELECT *, LAG(__event_date) OVER (
                PARTITION BY {partition} ORDER BY __event_date
            ) AS __previous_date
            FROM eligible
        ), marked AS (
            SELECT *, CASE
                WHEN __previous_date IS NULL
                  OR DATE_DIFF('day', __previous_date, __event_date) <> 1
                THEN 1 ELSE 0 END AS __new_segment
            FROM ordered
        ), numbered AS (
            SELECT *, SUM(__new_segment) OVER (
                PARTITION BY {partition} ORDER BY __event_date
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS __segment_id
            FROM marked
        )
        SELECT {group_columns},
               CAST(__segment_id AS BIGINT) AS {_identifier(prefix + '_id')},
               MIN(__event_date) AS {_identifier(prefix + '_start')},
               MAX(__event_date) AS {_identifier(prefix + '_end')},
               COUNT(*) AS {_identifier(prefix + '_length')}
        FROM numbered
        GROUP BY {group_columns}, __segment_id
    """
    return query, bindings


def _compile_first_after(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    data, scope = inputs
    group_by = _string_list(values, "group_by")
    date_column = _string(values, "date_column")
    anchor_column = _string(values, "anchor_column")
    tie_fields = values.get("tie_break_fields", [])
    if not isinstance(tie_fields, list) or not all(
        isinstance(item, str) for item in tie_fields
    ):
        raise DuckDBExecutionError(f"invalid FIRST_AFTER ties: {node.node_id}")
    data_columns = _relation_columns(connection, data)
    scope_columns = _relation_columns(connection, scope)
    data_select = [f"{_qualified('d', item)} AS {_identifier(item)}" for item in data_columns]
    used = set(data_columns)
    scope_select: list[str] = []
    for column in scope_columns:
        if column in group_by:
            continue
        output = column if column not in used else f"scope_{column}"
        while output in used:
            output = f"scope_{output}"
        used.add(output)
        scope_select.append(f"{_qualified('s', column)} AS {_identifier(output)}")

    scope_order = ", ".join(
        f"{_identifier(item)} NULLS LAST" for item in scope_columns
    )
    join_predicates = [
        f"{_qualified('d', item)} = {_qualified('s', item)}"
        for item in group_by
    ]
    comparison = ">=" if bool(values.get("inclusive", False)) else ">"
    order_fields = [
        f"CAST({_qualified('d', date_column)} AS TIMESTAMP) ASC NULLS LAST",
        *[
            f"{_qualified('d', item)} ASC NULLS LAST"
            for item in tie_fields
            if item != date_column
        ],
    ]
    output_columns = [*data_columns, *[item.split(' AS ')[-1].strip('"') for item in scope_select]]
    final_select = ", ".join(_identifier(item) for item in output_columns)
    projected = ", ".join([*data_select, *scope_select])
    query = f"""
        WITH scope_rows AS (
            SELECT s0.*, ROW_NUMBER() OVER (ORDER BY {scope_order}) AS __scope_ordinal
            FROM {_identifier(scope)} AS s0
        ), eligible AS (
            SELECT {projected}, s.__scope_ordinal,
                   ROW_NUMBER() OVER (
                       PARTITION BY s.__scope_ordinal
                       ORDER BY {', '.join(order_fields)}
                   ) AS __eligible_rank
            FROM {_identifier(data)} AS d
            INNER JOIN scope_rows AS s ON {' AND '.join(join_predicates)}
            WHERE CAST({_qualified('d', date_column)} AS TIMESTAMP) {comparison}
                  CAST({_qualified('s', anchor_column)} AS TIMESTAMP)
        )
        SELECT {final_select}
        FROM eligible
        WHERE __eligible_rank = 1
    """
    return query, []


def _compile_mean(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    group_by = _string_list(values, "group_by")
    groups = ", ".join(_qualified("d", item) for item in group_by)
    output = _identifier(_string(values, "output_column"))
    value_column = _qualified("d", _string(values, "value_column"))
    return (
        f"SELECT {groups}, AVG({value_column}) AS {output} "
        f"FROM {_identifier(inputs[0])} AS d GROUP BY {groups}",
        [],
    )


def _compile_difference(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    output = _string(values, "output_column")
    _reject_existing_column(connection, inputs[0], output, node.node_id)
    return (
        f"SELECT d.*, "
        f"({_qualified('d', _string(values, 'left_column'))} - "
        f"{_qualified('d', _string(values, 'right_column'))}) AS {_identifier(output)} "
        f"FROM {_identifier(inputs[0])} AS d",
        [],
    )


def _compile_ratio(
    connection: Any,
    node: ProgramNode,
    inputs: Sequence[str],
    values: Mapping[str, Any],
) -> tuple[str, list[Any]]:
    output = _string(values, "output_column")
    _reject_existing_column(connection, inputs[0], output, node.node_id)
    denominator = _string(values, "denominator_column")
    rejected = connection.execute(
        f"SELECT COUNT(*) FROM {_identifier(inputs[0])} AS d "
        f"WHERE {_qualified('d', denominator)} IS NULL "
        f"OR {_qualified('d', denominator)} = 0"
    ).fetchone()[0]
    if rejected:
        raise DuckDBExecutionError(
            f"RATIO zero_policy=reject failed at {node.node_id}: {rejected} rows"
        )
    numerator = _string(values, "numerator_column")
    return (
        f"SELECT d.*, "
        f"(CAST({_qualified('d', numerator)} AS DOUBLE) / "
        f"CAST({_qualified('d', denominator)} AS DOUBLE)) AS {_identifier(output)} "
        f"FROM {_identifier(inputs[0])} AS d",
        [],
    )


def _compile_support_gate(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    support = _qualified("d", _string(values, "support_column"))
    predicates = [f"{support} >= ?"]
    bindings = [values["minimum"]]
    if "maximum" in values:
        predicates.append(f"{support} <= ?")
        bindings.append(values["maximum"])
    return (
        f"SELECT d.* FROM {_identifier(inputs[0])} AS d "
        f"WHERE {' AND '.join(predicates)}",
        bindings,
    )


def _compile_select_top(
    node: ProgramNode, inputs: Sequence[str], values: Mapping[str, Any]
) -> tuple[str, list[Any]]:
    score_fields = _string_list(values, "score_fields")
    directions = _string_list(values, "directions")
    ties = _string_list(values, "tie_break_fields")
    ordering = [
        f"{_qualified('d', field)} {direction.upper()} NULLS LAST"
        for field, direction in zip(score_fields, directions, strict=True)
    ]
    seen = set(score_fields)
    for field in ties:
        if field in seen:
            continue
        ordering.append(f"{_qualified('d', field)} ASC NULLS LAST")
        seen.add(field)
    return (
        f"SELECT d.* FROM {_identifier(inputs[0])} AS d "
        f"ORDER BY {', '.join(ordering)} LIMIT ?",
        [int(values.get("limit", 1))],
    )


def _join_selections(
    left_columns: Sequence[str],
    right_columns: Sequence[str],
    left_on: Sequence[str],
    right_on: Sequence[str],
    suffixes: Sequence[str],
) -> list[str]:
    overlapping = set(left_columns) & set(right_columns)
    shared_keys = {
        left for left, right in zip(left_on, right_on, strict=True) if left == right
    }
    used: set[str] = set()
    selections: list[str] = []
    for column in left_columns:
        output = column + suffixes[0] if column in overlapping - shared_keys else column
        if output in used:
            raise DuckDBExecutionError(f"join output column collision: {output}")
        used.add(output)
        selections.append(f"{_qualified('l', column)} AS {_identifier(output)}")
    for column in right_columns:
        if column in shared_keys:
            continue
        output = column + suffixes[1] if column in overlapping else column
        if output in used:
            raise DuckDBExecutionError(f"join output column collision: {output}")
        used.add(output)
        selections.append(f"{_qualified('r', column)} AS {_identifier(output)}")
    return selections


def _relation_columns(connection: Any, relation: str) -> list[str]:
    rows = connection.execute(f"DESCRIBE {_identifier(relation)}").fetchall()
    return [str(row[0]) for row in rows]


def _reject_existing_column(
    connection: Any, relation: str, output: str, node_id: str
) -> None:
    if output in _relation_columns(connection, relation):
        raise DuckDBExecutionError(
            f"output column already exists at {node_id}: {output}"
        )


def _identifier(value: str) -> str:
    if not isinstance(value, str) or not value:
        raise DuckDBExecutionError("SQL identifier must be a non-empty string")
    return '"' + value.replace('"', '""') + '"'


def _qualified(alias: str, column: str) -> str:
    return f"{_identifier(alias)}.{_identifier(column)}"


def _string(values: Mapping[str, Any], name: str) -> str:
    value = values[name]
    if not isinstance(value, str) or not value:
        raise DuckDBExecutionError(f"{name} must be a non-empty string")
    return value


def _string_list(values: Mapping[str, Any], name: str) -> list[str]:
    value = values[name]
    if not isinstance(value, list) or not value or not all(
        isinstance(item, str) and item for item in value
    ):
        raise DuckDBExecutionError(f"{name} must be a non-empty string list")
    return value


def _reject_nonfinite_frame(frame: pd.DataFrame, *, label: str) -> None:
    for column in frame.columns:
        for value in frame[column].array:
            normalized = normalize_scalar(value)
            if isinstance(normalized, float) and not math.isfinite(normalized):
                raise DuckDBExecutionError(
                    f"relation contains non-finite value: {label}.{column}"
                )


def _validate_candidate_fields(
    frame: pd.DataFrame, fields: Sequence[str], node_id: str
) -> None:
    for field in fields:
        if field not in frame.columns:
            raise DuckDBExecutionError(
                f"candidate finite field is missing: {node_id}.{field}"
            )
        for value in frame[field].array:
            normalized = normalize_scalar(value)
            if isinstance(normalized, bool) or not isinstance(normalized, (int, float)):
                raise DuckDBExecutionError(
                    f"candidate finite field is not numeric: {node_id}.{field}"
                )
            if not math.isfinite(float(normalized)):
                raise DuckDBExecutionError(
                    f"candidate finite field is not finite: {node_id}.{field}"
                )


__all__ = [
    "DuckDBExecutionError",
    "ExecutionResult",
    "execute_program_duckdb",
]
