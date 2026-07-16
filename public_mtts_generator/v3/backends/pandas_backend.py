from __future__ import annotations

import math
from numbers import Real
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from ..models import InputRef, ProgramNode, TaskProgramIR
from ..semantics import (
    ALLOWED_SOURCE_COLUMNS,
    parameter_values,
    validate_executable_program,
)
from .common import ExecutionResult, canonical_relation_hash, extract_bound_fields


_ROLE_FILENAMES = {
    "visits": "air_visit_data.csv",
    "stores": "air_store_info.csv",
    "calendar": "date_info.csv",
    "air_reservations": "air_reserve.csv",
    "hpg_reservations": "hpg_reserve.csv",
    "id_map": "store_id_relation.csv",
}


def execute_program_pandas(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    source_paths: Mapping[str, str | Path | pd.DataFrame] | str | Path,
) -> ExecutionResult:
    """Execute the frozen v3 smoke semantics with an independent Pandas engine."""

    validate_executable_program(program)
    resolved_context = dict(context)
    if "genre" not in resolved_context and "air_genre_name" in resolved_context:
        resolved_context["genre"] = resolved_context["air_genre_name"]

    sources = {
        source.role: _load_source(source.role, source_paths)
        for source in program.source_roles
    }
    for source in program.source_roles:
        missing = set(source.required_columns) - set(sources[source.role].columns)
        if missing:
            raise ValueError(
                f"source {source.role} is missing required columns: "
                + ", ".join(sorted(missing))
            )
        # The declared source contract is the executable schema boundary.
        # Hidden columns in a physical CSV must not be usable by the program.
        sources[source.role] = sources[source.role].loc[
            :, list(source.required_columns)
        ].copy()

    pending = {node.node_id: node for node in program.nodes}
    relations: dict[str, pd.DataFrame] = {}
    while pending:
        ready = [
            node
            for node in pending.values()
            if all(item.kind == "source" or item.ref in relations for item in node.inputs)
        ]
        if not ready:
            raise ValueError("program contains an unresolved dependency cycle")
        for node in sorted(ready, key=lambda item: item.node_id):
            inputs = [_resolve_input(item, sources, relations) for item in node.inputs]
            parameters = parameter_values(node, resolved_context)
            relation = _execute_node(node, inputs, parameters)
            _reject_infinite_values(relation, node.node_id)
            relations[node.node_id] = relation.reset_index(drop=True)
            del pending[node.node_id]

    candidate = relations[program.candidate_contract.node_id]
    candidate_count = len(candidate)
    if candidate_count < program.candidate_contract.minimum_count:
        raise ValueError(
            "candidate contract failed: "
            f"expected at least {program.candidate_contract.minimum_count}, "
            f"observed {candidate_count}"
        )
    _validate_finite_fields(candidate, program.candidate_contract.finite_fields)

    answer = extract_bound_fields(relations, program.answer_fields)
    checkpoints = extract_bound_fields(
        relations,
        program.checkpoint_fields,
        allow_candidate_count=True,
    )
    relation_hashes = {
        node_id: canonical_relation_hash(relation)
        for node_id, relation in relations.items()
    }
    return ExecutionResult(
        backend="pandas",
        relations=relations,
        relation_hashes=relation_hashes,
        answer=answer,
        checkpoints=checkpoints,
        candidate_count=candidate_count,
    )


def _resolve_input(
    item: InputRef,
    sources: Mapping[str, pd.DataFrame],
    relations: Mapping[str, pd.DataFrame],
) -> pd.DataFrame:
    relation = sources[item.ref] if item.kind == "source" else relations[item.ref]
    return relation.copy(deep=True)


def _load_source(
    role: str,
    source_paths: Mapping[str, str | Path | pd.DataFrame] | str | Path,
) -> pd.DataFrame:
    if isinstance(source_paths, (str, Path)):
        value: str | Path | pd.DataFrame = Path(source_paths) / _ROLE_FILENAMES[role]
    else:
        if role in source_paths:
            value = source_paths[role]
        elif _ROLE_FILENAMES[role] in source_paths:
            value = source_paths[_ROLE_FILENAMES[role]]
        else:
            raise KeyError(f"source path is missing for role: {role}")
    frame = value.copy(deep=True) if isinstance(value, pd.DataFrame) else pd.read_csv(value)
    return _canonicalize_source(role, frame)


def _canonicalize_source(role: str, frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    if role == "visits":
        frame = frame.rename(columns={"visit_date": "event_date"})
    elif role == "stores":
        frame = frame.rename(
            columns={"air_genre_name": "genre", "air_area_name": "area_name"}
        )
    elif role == "calendar":
        frame = frame.rename(columns={"calendar_date": "event_date"})
    elif role in {"air_reservations", "hpg_reservations"}:
        frame = _canonicalize_reservations(role, frame)

    allowed = list(ALLOWED_SOURCE_COLUMNS[role])
    present = [column for column in allowed if column in frame.columns]
    frame = frame.loc[:, present].copy()
    if "event_date" in frame.columns:
        frame["event_date"] = pd.to_datetime(
            frame["event_date"], errors="raise"
        ).dt.normalize()
    return frame


def _canonicalize_reservations(role: str, frame: pd.DataFrame) -> pd.DataFrame:
    prefix = "air" if role == "air_reservations" else "hpg"
    key = f"{prefix}_store_id"
    if "event_date" in frame.columns:
        return frame
    required = {key, "visit_datetime", "reserve_datetime", "reserve_visitors"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(
            f"raw {role} source is missing columns: {', '.join(sorted(missing))}"
        )
    frame = frame.copy()
    visit = pd.to_datetime(frame["visit_datetime"], errors="raise")
    reserve = pd.to_datetime(frame["reserve_datetime"], errors="raise")
    frame["event_date"] = visit.dt.normalize()
    frame["__lead_days"] = (visit - reserve).dt.total_seconds() / 86400.0
    result = (
        frame.groupby([key, "event_date"], dropna=False, sort=True)
        .agg(
            **{
                f"{prefix}_reserved_visitors": ("reserve_visitors", "sum"),
                f"{prefix}_reservation_count": ("reserve_visitors", "size"),
                f"{prefix}_mean_lead_days": ("__lead_days", "mean"),
            }
        )
        .reset_index()
    )
    return result


def _execute_node(
    node: ProgramNode,
    inputs: list[pd.DataFrame],
    values: Mapping[str, Any],
) -> pd.DataFrame:
    if node.op == "FILTER":
        return _filter(inputs, values)
    if node.op == "KEY_JOIN":
        return _key_join(inputs, values)
    if node.op == "GROUP_AGG":
        return _group_agg(inputs[0], values)
    if node.op == "CALENDAR_SHIFT":
        return _calendar_shift(inputs[0], values)
    if node.op == "WINDOW_SELECT":
        return _window_select(inputs[0], values)
    if node.op == "SEGMENT_CONTIGUOUS":
        return _segment_contiguous(inputs[0], values)
    if node.op == "FIRST_AFTER":
        return _first_after(inputs, values)
    if node.op == "MEAN":
        return _mean(inputs[0], values)
    if node.op == "DIFFERENCE":
        return _difference(inputs[0], values)
    if node.op == "RATIO":
        return _ratio(inputs[0], values)
    if node.op == "SUPPORT_GATE":
        return _support_gate(inputs[0], values)
    if node.op == "SELECT_TOP":
        return _select_top(inputs[0], values)
    raise ValueError(f"unsupported operation: {node.op}")


def _filter(inputs: list[pd.DataFrame], values: Mapping[str, Any]) -> pd.DataFrame:
    data = inputs[0]
    if values["mode"] == "scope_match":
        scope = inputs[1]
        pairs = values["scope_pairs"]
        data_columns = [item["data_column"] for item in pairs]
        scope_columns = [item["scope_column"] for item in pairs]
        _require_columns(data, data_columns)
        _require_columns(scope, scope_columns)
        scope_keys = {
            tuple(row)
            for row in scope.loc[:, scope_columns].itertuples(index=False, name=None)
            if not any(pd.isna(value) for value in row)
        }
        mask = [
            not any(pd.isna(value) for value in row) and tuple(row) in scope_keys
            for row in data.loc[:, data_columns].itertuples(index=False, name=None)
        ]
        return data.loc[mask].copy()

    column = values["column"]
    predicate = values["predicate"]
    _require_columns(data, [column])
    series = data[column]
    if predicate == "not_null":
        mask = series.notna()
    elif predicate == "is_null":
        mask = series.isna()
    else:
        value = _coerce_comparison_value(series, values["value"])
        comparisons = {
            "eq": lambda: series == value,
            "ne": lambda: series != value,
            "lt": lambda: series < value,
            "lte": lambda: series <= value,
            "gt": lambda: series > value,
            "gte": lambda: series >= value,
        }
        # Match SQL: comparison predicates never match NULL, including NULL <> x.
        mask = series.notna() & comparisons[predicate]()
    return data.loc[mask.fillna(False)].copy()


def _key_join(inputs: list[pd.DataFrame], values: Mapping[str, Any]) -> pd.DataFrame:
    left, right = inputs
    left_on = list(values["left_on"])
    right_on = list(values["right_on"])
    _require_columns(left, left_on)
    _require_columns(right, right_on)
    suffixes = values.get("suffixes", ["_left", "_right"])
    if not isinstance(suffixes, list) or len(suffixes) != 2:
        raise ValueError("KEY_JOIN suffixes must contain exactly two strings")
    # Match SQL equality semantics: a null key never equals another null key.
    right = right.loc[right[right_on].notna().all(axis=1)].copy()
    if values["how"] == "inner":
        left = left.loc[left[left_on].notna().all(axis=1)].copy()
    return left.merge(
        right,
        how=values["how"],
        left_on=left_on,
        right_on=right_on,
        suffixes=tuple(suffixes),
        sort=False,
    )


def _group_agg(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    group_by = list(values["group_by"])
    _require_columns(frame, group_by)
    grouped = frame.groupby(group_by, dropna=False, sort=True)
    result = grouped.size().rename("__group_size").reset_index().loc[:, group_by]
    for output, specification in values["aggregations"].items():
        function = specification["function"]
        if function == "count_rows":
            aggregate = grouped.size()
        else:
            column = specification["column"]
            _require_columns(frame, [column])
            series = grouped[column]
            if function == "count":
                aggregate = series.count()
            elif function == "count_distinct":
                aggregate = series.nunique(dropna=True)
            elif function == "sum":
                aggregate = series.sum(min_count=1)
            elif function == "mean":
                aggregate = series.mean()
            elif function == "min":
                aggregate = series.min()
            elif function == "max":
                aggregate = series.max()
            else:
                raise ValueError(f"unsupported aggregation: {function}")
        aggregate_frame = aggregate.rename(output).reset_index()
        result = result.merge(aggregate_frame, how="left", on=group_by, sort=False)
    return result


def _calendar_shift(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    result = frame.copy()
    column = values["date_column"]
    _require_columns(result, [column])
    dates = pd.to_datetime(result[column], errors="raise")
    result[values["output_column"]] = dates + pd.to_timedelta(
        int(values["days"]), unit="D"
    )
    return result


def _window_select(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    column = values["date_column"]
    _require_columns(frame, [column])
    dates = pd.to_datetime(frame[column], errors="raise")
    start = pd.Timestamp(values["start"])
    end = pd.Timestamp(values["end"])
    if start >= end:
        raise ValueError("WINDOW_SELECT requires start < end")
    return frame.loc[(dates >= start) & (dates < end)].copy()


def _segment_contiguous(
    frame: pd.DataFrame, values: Mapping[str, Any]
) -> pd.DataFrame:
    group_by = list(values["group_by"])
    date_column = values["date_column"]
    _require_columns(frame, [*group_by, date_column])
    selected = frame.copy()
    condition_column = values.get("condition_column")
    if condition_column is not None:
        _require_columns(selected, [condition_column])
        selected = selected.loc[
            selected[condition_column] == values.get("condition_value")
        ].copy()
    selected[date_column] = pd.to_datetime(selected[date_column], errors="raise").dt.normalize()
    if selected[date_column].isna().any():
        raise ValueError("SEGMENT_CONTIGUOUS does not accept null dates")
    selected = selected.drop_duplicates([*group_by, date_column]).sort_values(
        [*group_by, date_column], kind="mergesort"
    )
    prefix = str(values.get("output_prefix", "segment"))
    output_columns = [
        *group_by,
        f"{prefix}_id",
        f"{prefix}_start",
        f"{prefix}_end",
        f"{prefix}_length",
    ]
    rows: list[dict[str, Any]] = []
    grouper: str | list[str] = group_by[0] if len(group_by) == 1 else group_by
    for group_value, group in selected.groupby(grouper, dropna=False, sort=True):
        group_values = (group_value,) if len(group_by) == 1 else tuple(group_value)
        dates = list(group[date_column])
        segment_id = 0
        segment_start = dates[0] if dates else None
        previous = None
        for index, date in enumerate(dates):
            if previous is None or (date - previous).days != 1:
                if previous is not None:
                    rows.append(
                        _segment_row(
                            group_by,
                            group_values,
                            prefix,
                            segment_id,
                            segment_start,
                            previous,
                        )
                    )
                segment_id += 1
                segment_start = date
            previous = date
            if index == len(dates) - 1:
                rows.append(
                    _segment_row(
                        group_by,
                        group_values,
                        prefix,
                        segment_id,
                        segment_start,
                        date,
                    )
                )
    return pd.DataFrame(rows, columns=output_columns)


def _segment_row(
    group_by: list[str],
    group_values: tuple[Any, ...],
    prefix: str,
    segment_id: int,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, Any]:
    return {
        **dict(zip(group_by, group_values, strict=True)),
        f"{prefix}_id": segment_id,
        f"{prefix}_start": start,
        f"{prefix}_end": end,
        f"{prefix}_length": int((end - start).days + 1),
    }


def _first_after(inputs: list[pd.DataFrame], values: Mapping[str, Any]) -> pd.DataFrame:
    data, scope = inputs
    group_by = list(values["group_by"])
    date_column = values["date_column"]
    anchor_column = values["anchor_column"]
    tie_break_fields = list(values.get("tie_break_fields", []))
    _require_columns(data, [*group_by, date_column, *tie_break_fields])
    _require_columns(scope, [*group_by, anchor_column])
    data = data.copy()
    scope = scope.copy()
    data[date_column] = pd.to_datetime(data[date_column], errors="raise")
    scope[anchor_column] = pd.to_datetime(scope[anchor_column], errors="raise")
    output_columns = list(data.columns)
    scope_outputs: list[tuple[str, str]] = []
    for column in scope.columns:
        if column in group_by:
            continue
        output = f"scope_{column}" if column in data.columns else column
        while output in output_columns:
            output = f"scope_{output}"
        scope_outputs.append((column, output))
        output_columns.append(output)

    ordered = data.sort_values(
        [date_column, *tie_break_fields], kind="mergesort", na_position="last"
    ).reset_index(drop=True)
    if group_by:
        grouped = {
            key if isinstance(key, tuple) else (key,): group.reset_index(drop=True)
            for key, group in ordered.groupby(group_by, dropna=False, sort=False)
        }
    else:
        grouped = {(): ordered}

    rows: list[dict[str, Any]] = []
    inclusive = _as_bool(values.get("inclusive", False))
    for scope_row in scope.to_dict(orient="records"):
        anchor = scope_row[anchor_column]
        group_values = tuple(scope_row[column] for column in group_by)
        if pd.isna(anchor) or any(pd.isna(value) for value in group_values):
            continue
        eligible = grouped.get(group_values)
        if eligible is None or eligible.empty:
            continue
        position = eligible[date_column].searchsorted(
            anchor, side="left" if inclusive else "right"
        )
        if position >= len(eligible) or pd.isna(eligible.iloc[position][date_column]):
            continue
        chosen = eligible.iloc[position]
        row = chosen.to_dict()
        for source_column, output_column in scope_outputs:
            row[output_column] = scope_row[source_column]
        rows.append(row)
    return pd.DataFrame(rows, columns=output_columns)


def _mean(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    group_by = list(values["group_by"])
    value_column = values["value_column"]
    _require_columns(frame, [*group_by, value_column])
    return (
        frame.groupby(group_by, dropna=False, sort=True)[value_column]
        .mean()
        .rename(values["output_column"])
        .reset_index()
    )


def _difference(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    result = frame.copy()
    left = values["left_column"]
    right = values["right_column"]
    _require_columns(result, [left, right])
    result[values["output_column"]] = result[left] - result[right]
    return result


def _ratio(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    result = frame.copy()
    numerator = values["numerator_column"]
    denominator = values["denominator_column"]
    _require_columns(result, [numerator, denominator])
    invalid = result[denominator].isna() | (result[denominator] == 0)
    if invalid.any():
        raise ValueError("RATIO zero_policy=reject encountered a null or zero denominator")
    result[values["output_column"]] = result[numerator] / result[denominator]
    return result


def _support_gate(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    column = values["support_column"]
    _require_columns(frame, [column])
    mask = frame[column] >= values["minimum"]
    if "maximum" in values:
        mask &= frame[column] <= values["maximum"]
    return frame.loc[mask.fillna(False)].copy()


def _select_top(frame: pd.DataFrame, values: Mapping[str, Any]) -> pd.DataFrame:
    score_fields = list(values["score_fields"])
    tie_break_fields = list(values["tie_break_fields"])
    sort_fields: list[str] = []
    ascending: list[bool] = []
    for field, direction in zip(score_fields, values["directions"], strict=True):
        if field not in sort_fields:
            sort_fields.append(field)
            ascending.append(direction == "asc")
    for field in tie_break_fields:
        if field not in sort_fields:
            sort_fields.append(field)
            ascending.append(True)
    _require_columns(frame, sort_fields)
    return frame.sort_values(
        sort_fields,
        ascending=ascending,
        kind="mergesort",
        na_position="last",
    ).head(int(values.get("limit", 1))).copy()


def _coerce_comparison_value(series: pd.Series, value: Any) -> Any:
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        return pd.Timestamp(value)
    return value


def _require_columns(frame: pd.DataFrame, columns: list[str]) -> None:
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError("relation is missing columns: " + ", ".join(sorted(missing)))


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in {0, 1}:
        return bool(value)
    raise ValueError("boolean parameter must be true or false")


def _reject_infinite_values(frame: pd.DataFrame, node_id: str) -> None:
    for column in frame.columns:
        for value in frame[column].dropna():
            if isinstance(value, Real) and not isinstance(value, bool):
                if not math.isfinite(float(value)):
                    raise ValueError(f"node {node_id} produced non-finite value in {column}")


def _validate_finite_fields(frame: pd.DataFrame, fields: tuple[str, ...]) -> None:
    _require_columns(frame, list(fields))
    for field in fields:
        for value in frame[field]:
            if (
                pd.isna(value)
                or isinstance(value, bool)
                or not isinstance(value, Real)
                or not math.isfinite(float(value))
            ):
                raise ValueError(f"candidate finite field is invalid: {field}")


__all__ = ["execute_program_pandas"]
