from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping

from .models import ProgramNode, TaskProgramIR, thaw_json
from .semantics import (
    SemanticValidationError,
    parameter_values,
    validate_executable_program,
)


RENDER_CONTRACT = "semantic_explicit_v1"

_FILTER_PREDICATE_PHRASES = {
    "eq": "equals",
    "ne": "does not equal",
    "lt": "is less than",
    "lte": "is at most",
    "gt": "is greater than",
    "gte": "is at least",
}


class CompactRenderError(ValueError):
    """Stable, evaluator-side failure for an unsupported compact rendering."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        message = code if not detail else f"{code}: {detail}"
        super().__init__(message)


@dataclass(frozen=True)
class ColumnLineage:
    value_type: str
    description: str


@dataclass(frozen=True)
class RelationState:
    columns: Mapping[str, ColumnLineage]
    unique_keys: frozenset[frozenset[str]]
    roles: frozenset[str]
    label: str


@dataclass(frozen=True)
class SemanticOutput:
    name: str
    value_type: str
    description: str


@dataclass(frozen=True)
class PublicSemanticPlan:
    render_contract: str
    context: Mapping[str, Any]
    source_lines: tuple[str, ...]
    window_line: str
    ordered_clauses: tuple[str, ...]
    preparation_clauses: tuple[str, ...]
    cascade_clauses: tuple[str, ...]
    scoring_clauses: tuple[str, ...]
    outputs: tuple[SemanticOutput, ...]
    covered_nodes: frozenset[str]
    covered_edges: frozenset[tuple[str, int, str, str, str]]
    covered_parameters: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class _SourceContract:
    label: str
    columns: Mapping[str, ColumnLineage]
    unique_keys: frozenset[frozenset[str]]


def _column(value_type: str, description: str) -> ColumnLineage:
    return ColumnLineage(value_type=value_type, description=description)


_SOURCE_CONTRACTS: dict[str, _SourceContract] = {
    "visits": _SourceContract(
        "daily visit rows",
        {
            "air_store_id": _column("identifier", "Air store identifier"),
            "event_date": _column("date", "visit date"),
            "visitors": _column("integer", "realized visitor count"),
        },
        frozenset({frozenset({"air_store_id", "event_date"})}),
    ),
    "stores": _SourceContract(
        "store metadata rows",
        {
            "air_store_id": _column("identifier", "Air store identifier"),
            "genre": _column("string", "store genre"),
            "area_name": _column("string", "store area"),
            "latitude": _column("number", "store latitude"),
            "longitude": _column("number", "store longitude"),
        },
        frozenset({frozenset({"air_store_id"})}),
    ),
    "calendar": _SourceContract(
        "calendar rows",
        {
            "event_date": _column("date", "calendar date"),
            "day_of_week": _column("string", "day of week"),
            "holiday_flg": _column("integer", "holiday flag"),
        },
        frozenset({frozenset({"event_date"})}),
    ),
    "air_reservations": _SourceContract(
        "daily Air reservation rows",
        {
            "air_store_id": _column("identifier", "Air store identifier"),
            "event_date": _column("date", "Air reservation visit date"),
            "air_reserved_visitors": _column("number", "Air reserved-visitor total"),
            "air_reservation_count": _column("integer", "Air reservation-record count"),
            "air_mean_lead_days": _column(
                "number", "Air mean reservation lead time in days"
            ),
        },
        frozenset({frozenset({"air_store_id", "event_date"})}),
    ),
    "hpg_reservations": _SourceContract(
        "daily HPG reservation rows",
        {
            "hpg_store_id": _column("identifier", "HPG store identifier"),
            "event_date": _column("date", "HPG reservation visit date"),
            "hpg_reserved_visitors": _column("number", "HPG reserved-visitor total"),
            "hpg_reservation_count": _column("integer", "HPG reservation-record count"),
            "hpg_mean_lead_days": _column(
                "number", "HPG mean reservation lead time in days"
            ),
        },
        frozenset({frozenset({"hpg_store_id", "event_date"})}),
    ),
    "id_map": _SourceContract(
        "Air-to-HPG identifier-map rows",
        {
            "air_store_id": _column("identifier", "Air store identifier"),
            "hpg_store_id": _column("identifier", "HPG store identifier"),
        },
        frozenset(
            {
                frozenset({"air_store_id"}),
                frozenset({"hpg_store_id"}),
                frozenset({"air_store_id", "hpg_store_id"}),
            }
        ),
    ),
}

_SUPPORTED_OPS = frozenset(
    {
        "WINDOW_SELECT",
        "KEY_JOIN",
        "FILTER",
        "CALENDAR_SHIFT",
        "SEGMENT_CONTIGUOUS",
        "FIRST_AFTER",
        "DIFFERENCE",
        "RATIO",
        "SUPPORT_GATE",
        "SELECT_TOP",
    }
)

_MISSING = object()


class _ParameterReader:
    def __init__(self, node: ProgramNode, context: Mapping[str, Any]):
        self.node = node
        self.values = parameter_values(node, dict(context))
        self.used: set[str] = set()

    def take(self, name: str, default: Any = _MISSING) -> Any:
        if name in self.values:
            self.used.add(name)
            return self.values[name]
        if default is not _MISSING:
            return default
        raise CompactRenderError(
            "compact_invalid_program", f"missing parameter {self.node.node_id}.{name}"
        )

    def finish(self) -> frozenset[tuple[str, str]]:
        unread = set(self.values) - self.used
        if unread:
            raise CompactRenderError(
                "compact_uncovered_parameter",
                f"{self.node.node_id}:{','.join(sorted(unread))}",
            )
        return frozenset((self.node.node_id, name) for name in self.used)


def compile_public_semantic_plan(
    program: TaskProgramIR, context: Mapping[str, Any]
) -> PublicSemanticPlan:
    """Compile the supported row/segment two-hop grammar without reading data or gold."""

    try:
        validate_executable_program(program, require_frozen_context=True)
    except (SemanticValidationError, ValueError, TypeError) as exc:
        raise CompactRenderError("compact_invalid_program", str(exc)) from exc
    normalized_context = _validate_context(program, context)
    compiler = _Compiler(program, normalized_context)
    return compiler.compile()


def render_semantic_explicit(program: TaskProgramIR, context: Mapping[str, Any]) -> str:
    plan = compile_public_semantic_plan(program, context)
    answer_names = [output.name for output in plan.outputs]
    lines = [
        "Analyze the supplied Recruit Restaurant logical tables.",
        (
            f"Use window `{plan.context['window_start']}` (inclusive) through "
            f"`{plan.context['window_end']}` (exclusive), and genre "
            f"{_literal(plan.context['genre'])}. Missing observations are not zeros."
        ),
        "Logical table grains and keys:",
        *plan.source_lines,
        plan.window_line,
        (
            "For every inner join below, NULL keys never match and all matched-row "
            "multiplicities are preserved."
        ),
        "",
        "Apply this exact business definition in dependency order:",
        *[f"- {clause}" for clause in plan.ordered_clauses],
        "",
        "Return fields from the selected row:",
        *[
            f"- `{output.name}` ({output.value_type}): {output.description}."
            for output in plan.outputs
        ],
        "",
        (
            "Return exactly one raw JSON object and no Markdown or prose. It must contain "
            f"only these fields: {', '.join(answer_names)}. Do not round intermediate "
            "calculations; finite number fields must be accurate within 1e-6, integer "
            "fields must be JSON integers, and dates must use YYYY-MM-DD."
        ),
    ]
    text = "\n".join(lines)
    _assert_no_internal_leakage(program, text)
    return text


class _Compiler:
    def __init__(self, program: TaskProgramIR, context: Mapping[str, Any]):
        self.program = program
        self.context = context
        self.nodes = {node.node_id: node for node in program.nodes}
        self.states: dict[str, RelationState] = {}
        self.covered_nodes: set[str] = set()
        self.covered_edges: set[tuple[str, int, str, str, str]] = set()
        self.covered_parameters: set[tuple[str, str]] = set()
        self.windowed_roles: set[str] = set()
        self.preparation: list[str] = []
        self.cascade: list[str] = []
        self.scoring: list[str] = []
        self.ordered_clauses: list[str] = []
        self.first_after_order: list[str] = []

    def compile(self) -> PublicSemanticPlan:
        final_id = self.program.ranking.node_id
        if final_id not in self.nodes:
            raise CompactRenderError("compact_invalid_program", "missing final node")
        live_nodes = _node_ancestors(self.nodes, final_id) | {final_id}
        if live_nodes != set(self.nodes):
            dead = sorted(set(self.nodes) - live_nodes)
            raise CompactRenderError("compact_uncovered_node", ",".join(dead))

        self._validate_graph_grammar(final_id)
        source_states = self._source_states()
        order = _canonical_topological_order(self.nodes)
        first_after_index = {
            node_id: i + 1 for i, node_id in enumerate(self.first_after_order)
        }

        for node in order:
            inputs: list[RelationState] = []
            for index, item in enumerate(node.inputs):
                self.covered_edges.add(
                    (node.node_id, index, item.kind, item.ref, item.dependency)
                )
                if item.kind == "source":
                    inputs.append(source_states[item.ref])
                else:
                    try:
                        inputs.append(self.states[item.ref])
                    except KeyError as exc:
                        raise CompactRenderError(
                            "compact_unmatched_graph_shape",
                            f"dependency not compiled: {node.node_id}:{item.ref}",
                        ) from exc
            reader = _ParameterReader(node, self.context)
            state, clause, section = self._compile_node(
                node, inputs, reader, first_after_index.get(node.node_id)
            )
            self.covered_parameters.update(reader.finish())
            self.covered_nodes.add(node.node_id)
            self.states[node.node_id] = state
            if clause:
                self.ordered_clauses.append(clause)
                getattr(self, section).append(clause)

        self._assert_coverage()
        outputs = self._compile_outputs(final_id)
        source_lines = tuple(
            _source_contract_line(role, source_states[role])
            for role in sorted(source_states)
        )
        window_roles = ", ".join(
            _SOURCE_CONTRACTS[role].label for role in sorted(self.windowed_roles)
        )
        window_line = (
            f"Apply the half-open context window to event_date in {window_roles}."
        )
        return PublicSemanticPlan(
            render_contract=RENDER_CONTRACT,
            context=dict(self.context),
            source_lines=source_lines,
            window_line=window_line,
            ordered_clauses=tuple(self.ordered_clauses),
            preparation_clauses=tuple(self.preparation),
            cascade_clauses=tuple(self.cascade),
            scoring_clauses=tuple(self.scoring),
            outputs=outputs,
            covered_nodes=frozenset(self.covered_nodes),
            covered_edges=frozenset(self.covered_edges),
            covered_parameters=frozenset(self.covered_parameters),
        )

    def _source_states(self) -> dict[str, RelationState]:
        result: dict[str, RelationState] = {}
        for source in self.program.source_roles:
            contract = _SOURCE_CONTRACTS.get(source.role)
            if contract is None:
                raise CompactRenderError("compact_unsupported_source", source.role)
            missing = set(source.required_columns) - set(contract.columns)
            if missing:
                raise CompactRenderError(
                    "compact_unknown_source_column",
                    f"{source.role}:{','.join(sorted(missing))}",
                )
            columns = {name: contract.columns[name] for name in source.required_columns}
            unique_keys = frozenset(
                key for key in contract.unique_keys if key <= set(columns)
            )
            result[source.role] = RelationState(
                columns=columns,
                unique_keys=unique_keys,
                roles=frozenset({source.role}),
                label=contract.label,
            )
        referenced = {
            item.ref
            for node in self.program.nodes
            for item in node.inputs
            if item.kind == "source"
        }
        if referenced != set(result):
            detail = ",".join(sorted(set(result) ^ referenced))
            raise CompactRenderError("compact_unmatched_source_set", detail)
        return result

    def _validate_graph_grammar(self, final_id: str) -> None:
        unsupported = sorted({node.op for node in self.program.nodes} - _SUPPORTED_OPS)
        if unsupported:
            raise CompactRenderError(
                "compact_unsupported_operator", ",".join(unsupported)
            )
        first_after = [node for node in self.program.nodes if node.op == "FIRST_AFTER"]
        if len(first_after) != 2:
            raise CompactRenderError(
                "compact_unmatched_graph_shape",
                "requires exactly two FIRST_AFTER nodes",
            )
        a, b = first_after
        if _depends_on(self.nodes, b.node_id, a.node_id):
            self.first_after_order = [a.node_id, b.node_id]
        elif _depends_on(self.nodes, a.node_id, b.node_id):
            self.first_after_order = [b.node_id, a.node_id]
        else:
            raise CompactRenderError(
                "compact_unmatched_graph_shape",
                "FIRST_AFTER nodes do not form a cascade",
            )
        second = self.nodes[self.first_after_order[1]]
        scope_ref = second.inputs[1].ref
        if scope_ref != self.first_after_order[0] and not _depends_on(
            self.nodes, scope_ref, self.first_after_order[0]
        ):
            raise CompactRenderError(
                "compact_unmatched_graph_shape",
                "second scope does not derive from first hop",
            )
        if second.inputs[0].kind == "node" and _depends_on(
            self.nodes, second.inputs[0].ref, self.first_after_order[0]
        ):
            raise CompactRenderError(
                "compact_unmatched_graph_shape",
                "second data input depends on first hop",
            )

        segments = [
            node for node in self.program.nodes if node.op == "SEGMENT_CONTIGUOUS"
        ]
        shifts = [node for node in self.program.nodes if node.op == "CALENDAR_SHIFT"]
        selects = [node for node in self.program.nodes if node.op == "SELECT_TOP"]
        if len(segments) > 1 or len(shifts) > 1 or len(selects) > 2:
            raise CompactRenderError(
                "compact_unmatched_graph_shape",
                "too many segment, shift, or ranking stages",
            )
        first_scope = self.nodes[self.first_after_order[0]].inputs[1].ref
        second_scope = self.nodes[self.first_after_order[1]].inputs[1].ref
        if segments:
            segment_id = segments[0].node_id
            feeds_first = first_scope == segment_id or _depends_on(
                self.nodes, first_scope, segment_id
            )
            feeds_second = second_scope == segment_id or _depends_on(
                self.nodes, second_scope, segment_id
            )
            if not (feeds_first or feeds_second):
                raise CompactRenderError(
                    "compact_unmatched_graph_shape",
                    "segment does not feed a cascade scope",
                )
        if shifts:
            shift_id = shifts[0].node_id
            feeds_first = first_scope == shift_id or _depends_on(
                self.nodes, first_scope, shift_id
            )
            feeds_second = second_scope == shift_id or _depends_on(
                self.nodes, second_scope, shift_id
            )
            if not (feeds_first or feeds_second):
                raise CompactRenderError(
                    "compact_unmatched_graph_shape",
                    "calendar shift does not define a cascade anchor",
                )
        intermediate = [node for node in selects if node.node_id != final_id]
        if intermediate:
            if not segments or not _depends_on(
                self.nodes, intermediate[0].node_id, segments[0].node_id
            ):
                raise CompactRenderError(
                    "compact_unmatched_graph_shape",
                    "intermediate ranking is not a segment selector",
                )
            if first_scope != intermediate[0].node_id and not _depends_on(
                self.nodes, first_scope, intermediate[0].node_id
            ):
                raise CompactRenderError(
                    "compact_unmatched_graph_shape",
                    "intermediate segment selector does not feed the first scope",
                )

        downstream_joins = [
            node
            for node in self.program.nodes
            if node.op == "KEY_JOIN"
            and _depends_on(self.nodes, node.node_id, self.first_after_order[0])
        ]
        if len(downstream_joins) > 1:
            raise CompactRenderError(
                "compact_unmatched_graph_shape", "more than one post-scope join"
            )
        for node in downstream_joins:
            source_inputs = [item for item in node.inputs if item.kind == "source"]
            if len(source_inputs) != 1 or source_inputs[0].ref != "calendar":
                raise CompactRenderError(
                    "compact_unmatched_graph_shape",
                    "post-scope join must be a calendar lookup",
                )

        for node in self.program.nodes:
            raw = {item.name: thaw_json(item.value) for item in node.parameters}
            if node.op == "FILTER":
                if _depends_on(self.nodes, node.node_id, self.first_after_order[0]):
                    raise CompactRenderError(
                        "compact_unmatched_graph_shape", "post-scope filter"
                    )
                if raw.get("mode") != "predicate":
                    raise CompactRenderError(
                        "compact_unsupported_filter_mode", str(raw.get("mode"))
                    )
                if raw.get("predicate") not in _FILTER_PREDICATE_PHRASES:
                    raise CompactRenderError(
                        "compact_unsupported_filter_predicate",
                        str(raw.get("predicate")),
                    )
            elif node.op == "KEY_JOIN" and raw.get("how") != "inner":
                raise CompactRenderError(
                    "compact_unsupported_join_type", str(raw.get("how"))
                )
            elif node.op == "SEGMENT_CONTIGUOUS" and (
                "condition_column" in raw or "condition_value" in raw
            ):
                raise CompactRenderError(
                    "compact_unsupported_segment_condition", node.node_id
                )
            elif node.op == "RATIO" and raw.get("zero_policy", "reject") != "reject":
                raise CompactRenderError(
                    "compact_unsupported_zero_policy", str(raw.get("zero_policy"))
                )
            elif node.op == "SUPPORT_GATE" and "maximum" in raw:
                raise CompactRenderError(
                    "compact_unsupported_support_maximum", node.node_id
                )
            elif node.op == "SELECT_TOP" and int(raw.get("limit", 1)) != 1:
                raise CompactRenderError(
                    "compact_unsupported_rank_limit", str(raw.get("limit"))
                )

    def _compile_node(
        self,
        node: ProgramNode,
        inputs: list[RelationState],
        reader: _ParameterReader,
        first_after_index: int | None,
    ) -> tuple[RelationState, str, str]:
        if node.op == "WINDOW_SELECT":
            return self._window(node, inputs, reader)
        if node.op == "KEY_JOIN":
            return self._join(node, inputs, reader)
        if node.op == "FILTER":
            return self._filter(inputs, reader)
        if node.op == "SEGMENT_CONTIGUOUS":
            return self._segment(inputs, reader)
        if node.op == "CALENDAR_SHIFT":
            return self._shift(node, inputs, reader)
        if node.op == "FIRST_AFTER":
            assert first_after_index is not None
            return self._first_after(inputs, reader, first_after_index)
        if node.op == "DIFFERENCE":
            return self._difference(node, inputs, reader)
        if node.op == "RATIO":
            return self._ratio(node, inputs, reader)
        if node.op == "SUPPORT_GATE":
            return self._support(node, inputs, reader)
        if node.op == "SELECT_TOP":
            return self._select_top(node, inputs, reader)
        raise CompactRenderError("compact_unsupported_operator", node.op)

    def _window(
        self, node: ProgramNode, inputs: list[RelationState], reader: _ParameterReader
    ) -> tuple[RelationState, str, str]:
        if len(node.inputs) != 1 or node.inputs[0].kind != "source":
            raise CompactRenderError(
                "compact_unmatched_graph_shape", "window must directly consume a source"
            )
        date_column = reader.take("date_column")
        start = reader.take("start")
        end = reader.take("end")
        boundary = reader.take("boundary")
        if (
            date_column != "event_date"
            or start != self.context["window_start"]
            or end != self.context["window_end"]
            or boundary != "half_open"
        ):
            raise CompactRenderError("compact_context_out_of_contract", node.node_id)
        _require_columns(inputs[0], [date_column])
        self.windowed_roles.add(node.inputs[0].ref)
        return inputs[0], "", "preparation"

    def _join(
        self, node: ProgramNode, inputs: list[RelationState], reader: _ParameterReader
    ) -> tuple[RelationState, str, str]:
        left_on = list(reader.take("left_on"))
        right_on = list(reader.take("right_on"))
        how = reader.take("how")
        suffixes = list(reader.take("suffixes", ["_left", "_right"]))
        if how != "inner":
            raise CompactRenderError("compact_unsupported_join_type", str(how))
        if len(suffixes) != 2 or not all(isinstance(item, str) for item in suffixes):
            raise CompactRenderError("compact_join_column_collision", node.node_id)
        left, right = inputs
        _require_columns(left, left_on)
        _require_columns(right, right_on)
        same_keys = {
            left_name
            for left_name, right_name in zip(left_on, right_on, strict=True)
            if left_name == right_name
        }
        collisions = (set(left.columns) & set(right.columns)) - same_keys
        columns: dict[str, ColumnLineage] = {}
        left_map: dict[str, str] = {}
        right_map: dict[str, str] = {}
        for name, lineage in left.columns.items():
            output_name = f"{name}{suffixes[0]}" if name in collisions else name
            if output_name in columns:
                raise CompactRenderError("compact_join_column_collision", output_name)
            columns[output_name] = lineage
            left_map[name] = output_name
        for name, lineage in right.columns.items():
            if name in same_keys:
                right_map[name] = left_map[name]
                continue
            output_name = f"{name}{suffixes[1]}" if name in collisions else name
            if output_name in columns:
                raise CompactRenderError("compact_join_column_collision", output_name)
            columns[output_name] = lineage
            right_map[name] = output_name
        left_unique_on = _keys_prove_unique(left.unique_keys, left_on)
        right_unique_on = _keys_prove_unique(right.unique_keys, right_on)
        keys: set[frozenset[str]] = set()
        if right_unique_on:
            keys.update(_map_keys(left.unique_keys, left_map))
        if left_unique_on:
            keys.update(_map_keys(right.unique_keys, right_map))
        pairs = ", ".join(
            f"{left.columns[left_name].description} = "
            f"{right.columns[right_name].description}"
            for left_name, right_name in zip(left_on, right_on, strict=True)
        )
        roles = left.roles | right.roles
        state = RelationState(
            columns=columns,
            unique_keys=frozenset(keys),
            roles=roles,
            label=_joined_label(roles),
        )
        clause = f"Inner-join {left.label} with {right.label} on {pairs}."
        section = (
            "scoring"
            if node.node_id
            in _descendants_of_any(self.nodes, set(self.first_after_order))
            else "preparation"
        )
        return state, clause, section

    def _filter(
        self, inputs: list[RelationState], reader: _ParameterReader
    ) -> tuple[RelationState, str, str]:
        mode = reader.take("mode")
        column = reader.take("column")
        predicate = reader.take("predicate")
        value = reader.take("value")
        if mode != "predicate":
            raise CompactRenderError("compact_unsupported_filter_mode", str(mode))
        if predicate not in _FILTER_PREDICATE_PHRASES:
            raise CompactRenderError(
                "compact_unsupported_filter_predicate", str(predicate)
            )
        state = inputs[0]
        _require_columns(state, [column])
        output = RelationState(
            columns=state.columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=f"eligible {_roles_label(state.roles)} rows",
        )
        return (
            output,
            f"From {state.label}, retain rows where "
            f"{state.columns[column].description} {_FILTER_PREDICATE_PHRASES[predicate]} "
            f"{_literal(value)}; NULL does not pass.",
            "preparation",
        )

    def _segment(
        self, inputs: list[RelationState], reader: _ParameterReader
    ) -> tuple[RelationState, str, str]:
        group_by = list(reader.take("group_by"))
        date_column = reader.take("date_column")
        prefix = str(reader.take("output_prefix", "segment"))
        state = inputs[0]
        _require_columns(state, [*group_by, date_column])
        generated_columns = {
            f"{prefix}_id",
            f"{prefix}_start",
            f"{prefix}_end",
            f"{prefix}_length",
        }
        collisions = sorted(generated_columns & set(state.columns))
        if collisions:
            raise CompactRenderError(
                "compact_output_column_collision", ",".join(collisions)
            )
        columns = {name: state.columns[name] for name in group_by}
        columns.update(
            {
                f"{prefix}_id": _column("integer", "contiguous-segment ordinal"),
                f"{prefix}_start": _column("date", "contiguous segment start date"),
                f"{prefix}_end": _column("date", "contiguous segment end date"),
                f"{prefix}_length": _column(
                    "integer", "number of distinct dates in the contiguous segment"
                ),
            }
        )
        keys = frozenset(
            {
                frozenset({*group_by, f"{prefix}_id"}),
                frozenset({*group_by, f"{prefix}_start"}),
                frozenset({*group_by, f"{prefix}_end"}),
            }
        )
        output = RelationState(
            columns=columns,
            unique_keys=keys,
            roles=state.roles,
            label="contiguous eligible-date segments",
        )
        group_text = ", ".join(state.columns[name].description for name in group_by)
        clause = (
            f"Within each ({group_text}) group in {state.label}, normalize "
            f"{state.columns[date_column].description} to dates, remove duplicate dates, and "
            "start a new segment whenever the day gap is not exactly one. Segment start and "
            "end are inclusive; length is the number of distinct dates; ordinal starts at 1 "
            "in ascending date order."
        )
        return output, clause, "preparation"

    def _shift(
        self,
        node: ProgramNode,
        inputs: list[RelationState],
        reader: _ParameterReader,
    ) -> tuple[RelationState, str, str]:
        date_column = reader.take("date_column")
        output_column = reader.take("output_column")
        days = int(reader.take("days"))
        state = inputs[0]
        _require_columns(state, [date_column])
        columns = dict(state.columns)
        if output_column in columns:
            raise CompactRenderError("compact_output_column_collision", output_column)
        columns[output_column] = _column(
            "date",
            f"{state.columns[date_column].description} shifted by {days} calendar days",
        )
        output = RelationState(
            columns=columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=f"date-shifted {state.label}",
        )
        clause = (
            f"For every row in {state.label}, use its {state.columns[date_column].description} "
            f"shifted by {days} calendar days as the next anchor; NULL dates remain NULL."
        )
        section = (
            "cascade"
            if _depends_on(self.nodes, node.node_id, self.first_after_order[0])
            else "preparation"
        )
        return output, clause, section

    def _first_after(
        self,
        inputs: list[RelationState],
        reader: _ParameterReader,
        stage: int,
    ) -> tuple[RelationState, str, str]:
        group_by = list(reader.take("group_by"))
        date_column = reader.take("date_column")
        anchor_column = reader.take("anchor_column")
        inclusive = _strict_bool(reader.take("inclusive", False))
        ties = list(reader.take("tie_break_fields", []))
        data, scope = inputs
        _require_columns(data, [*group_by, date_column, *ties])
        _require_columns(scope, [*group_by, anchor_column])
        sort_columns = [*group_by, date_column, *ties]
        if not _keys_prove_unique(data.unique_keys, sort_columns):
            raise CompactRenderError(
                "compact_ambiguous_first_after_tie",
                f"stage={stage};columns={','.join(sort_columns)}",
            )

        columns = {
            name: (
                lineage
                if name in group_by
                else _column(
                    lineage.value_type,
                    (
                        f"date of temporal successor {stage}"
                        if name == date_column
                        else f"{lineage.description} at temporal successor {stage}"
                    ),
                )
            )
            for name, lineage in data.columns.items()
        }
        scope_map: dict[str, str] = {name: name for name in group_by}
        for name, lineage in scope.columns.items():
            if name in group_by:
                continue
            output_name = f"scope_{name}" if name in columns else name
            while output_name in columns:
                output_name = f"scope_{output_name}"
            columns[output_name] = lineage
            scope_map[name] = output_name
        keys = _map_keys(scope.unique_keys, scope_map)
        output = RelationState(
            columns=columns,
            unique_keys=frozenset(keys),
            roles=data.roles | scope.roles,
            label=f"temporal successor-{stage} rows",
        )
        relation = "on or after" if inclusive else "strictly after"
        tie_text = (
            ", then by "
            + ", ".join(
                f"{data.columns[name].description} ascending (NULL last)"
                for name in ties
            )
            if ties
            else "; the declared data grain makes the group/date key unique"
        )
        group_text = ", ".join(
            f"{data.columns[name].description} = {scope.columns[name].description}"
            for name in group_by
        )
        clause = (
            f"For every independent row in {scope.label}, match {data.label} on "
            f"({group_text}) and choose the earliest "
            f"{data.columns[date_column].description} {relation} its "
            f"{scope.columns[anchor_column].description}"
            f"{tie_text}. NULL keys never match, and omit an anchor with no successor."
        )
        return output, clause, "cascade"

    def _difference(
        self,
        node: ProgramNode,
        inputs: list[RelationState],
        reader: _ParameterReader,
    ) -> tuple[RelationState, str, str]:
        left = reader.take("left_column")
        right = reader.take("right_column")
        output_column = reader.take("output_column")
        state = inputs[0]
        _require_columns(state, [left, right])
        value_type = (
            "integer"
            if state.columns[left].value_type
            == state.columns[right].value_type
            == "integer"
            else "number"
        )
        description = f"{state.columns[left].description} minus {state.columns[right].description}"
        columns = dict(state.columns)
        if output_column in columns:
            raise CompactRenderError("compact_output_column_collision", output_column)
        columns[output_column] = _column(value_type, description)
        output = RelationState(
            columns=columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=state.label,
        )
        clause = f"Compute {description} for each row; NULL propagates."
        return output, clause, self._metric_section(node)

    def _ratio(
        self,
        node: ProgramNode,
        inputs: list[RelationState],
        reader: _ParameterReader,
    ) -> tuple[RelationState, str, str]:
        numerator = reader.take("numerator_column")
        denominator = reader.take("denominator_column")
        output_column = reader.take("output_column")
        zero_policy = reader.take("zero_policy", "reject")
        if zero_policy != "reject":
            raise CompactRenderError(
                "compact_unsupported_zero_policy", str(zero_policy)
            )
        state = inputs[0]
        _require_columns(state, [numerator, denominator])
        description = (
            f"{state.columns[numerator].description} divided by "
            f"{state.columns[denominator].description}"
        )
        columns = dict(state.columns)
        if output_column in columns:
            raise CompactRenderError("compact_output_column_collision", output_column)
        columns[output_column] = _column("number", description)
        output = RelationState(
            columns=columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=state.label,
        )
        clause = (
            f"This context is valid only if every {state.columns[denominator].description} "
            f"is non-NULL and non-zero; compute {description} for each row."
        )
        return output, clause, self._metric_section(node)

    def _support(
        self,
        node: ProgramNode,
        inputs: list[RelationState],
        reader: _ParameterReader,
    ) -> tuple[RelationState, str, str]:
        column = reader.take("support_column")
        minimum = reader.take("minimum")
        state = inputs[0]
        _require_columns(state, [column])
        output = RelationState(
            columns=state.columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=f"supported {state.label}",
        )
        clause = (
            f"Retain rows whose {state.columns[column].description} is at least {minimum}; "
            "the bound is inclusive and NULL does not pass."
        )
        return output, clause, self._metric_section(node)

    def _select_top(
        self, node: ProgramNode, inputs: list[RelationState], reader: _ParameterReader
    ) -> tuple[RelationState, str, str]:
        score_fields = list(reader.take("score_fields"))
        directions = list(reader.take("directions"))
        ties = list(reader.take("tie_break_fields"))
        limit = int(reader.take("limit", 1))
        state = inputs[0]
        _require_columns(state, [*score_fields, *ties])
        if limit != 1:
            raise CompactRenderError("compact_unsupported_rank_limit", str(limit))
        rank_fields = set(score_fields) | set(ties)
        if not any(key <= rank_fields for key in state.unique_keys):
            raise CompactRenderError("compact_ambiguous_select_top_tie", node.node_id)
        ordering = [
            f"{state.columns[field].description} {direction}"
            for field, direction in zip(score_fields, directions, strict=True)
        ]
        tie_order = [f"{state.columns[field].description} ascending" for field in ties]
        is_final = node.node_id == self.program.ranking.node_id
        prefix = "Choose the final winner" if is_final else "Select the anchor segment"
        clause = (
            f"{prefix} by {', '.join(ordering)}, then {', '.join(tie_order)}; place NULL "
            "last for every key and retain one row."
        )
        output = RelationState(
            columns=state.columns,
            unique_keys=state.unique_keys,
            roles=state.roles,
            label=("selected winner row" if is_final else "selected anchor segment"),
        )
        return output, clause, "scoring" if is_final else "preparation"

    def _metric_section(self, node: ProgramNode) -> str:
        return (
            "scoring"
            if _depends_on(self.nodes, node.node_id, self.first_after_order[0])
            else "preparation"
        )

    def _compile_outputs(self, final_id: str) -> tuple[SemanticOutput, ...]:
        state = self.states[final_id]
        outputs: list[SemanticOutput] = []
        for binding in self.program.answer_fields:
            if binding.node_id != final_id:
                raise CompactRenderError("compact_unknown_answer_lineage", binding.name)
            lineage = state.columns.get(binding.column)
            if lineage is None:
                raise CompactRenderError("compact_unknown_answer_lineage", binding.name)
            if not _type_compatible(binding.value_type, lineage.value_type):
                raise CompactRenderError(
                    "compact_answer_type_mismatch",
                    f"{binding.name}:{binding.value_type}!={lineage.value_type}",
                )
            outputs.append(
                SemanticOutput(
                    name=binding.name,
                    value_type=binding.value_type,
                    description=lineage.description,
                )
            )
        return tuple(outputs)

    def _assert_coverage(self) -> None:
        expected_nodes = set(self.nodes)
        expected_edges = {
            (node.node_id, index, item.kind, item.ref, item.dependency)
            for node in self.program.nodes
            for index, item in enumerate(node.inputs)
        }
        expected_parameters = {
            (node.node_id, parameter.name)
            for node in self.program.nodes
            for parameter in node.parameters
        }
        if self.covered_nodes != expected_nodes:
            missing = sorted(expected_nodes - self.covered_nodes)
            raise CompactRenderError("compact_uncovered_node", ",".join(missing))
        if self.covered_edges != expected_edges:
            raise CompactRenderError("compact_uncovered_edge")
        if self.covered_parameters != expected_parameters:
            missing = sorted(expected_parameters - self.covered_parameters)
            detail = ",".join(f"{node}.{name}" for node, name in missing)
            raise CompactRenderError("compact_uncovered_parameter", detail)


def _validate_context(
    program: TaskProgramIR, context: Mapping[str, Any]
) -> dict[str, Any]:
    expected = {item.name for item in program.context_search.parameters}
    if set(context) != expected or expected != {"window_start", "window_end", "genre"}:
        raise CompactRenderError("compact_context_out_of_contract", "context keys")
    normalized = {name: context[name] for name in sorted(context)}
    domains = {
        item.name: {thaw_json(value) for value in item.values}
        for item in program.context_search.parameters
    }
    for name, value in normalized.items():
        if value not in domains[name]:
            raise CompactRenderError("compact_context_out_of_contract", name)
    try:
        start = date.fromisoformat(str(normalized["window_start"]))
        end = date.fromisoformat(str(normalized["window_end"]))
    except ValueError as exc:
        raise CompactRenderError(
            "compact_context_out_of_contract", "invalid date"
        ) from exc
    if start >= end:
        raise CompactRenderError("compact_context_out_of_contract", "start >= end")
    return normalized


def _source_contract_line(role: str, state: RelationState) -> str:
    contract = _SOURCE_CONTRACTS[role]
    keys = sorted("(" + ", ".join(sorted(key)) + ")" for key in state.unique_keys)
    key_text = ", ".join(keys) if keys else "none declared"
    return f"- {contract.label}: unique key(s) {key_text}."


def _canonical_topological_order(
    nodes: Mapping[str, ProgramNode],
) -> tuple[ProgramNode, ...]:
    key_memo: dict[str, str] = {}
    depth_memo: dict[str, int] = {}

    def structural_key(node_id: str) -> str:
        if node_id in key_memo:
            return key_memo[node_id]
        node = nodes[node_id]
        inputs = []
        for item in node.inputs:
            ref = item.ref if item.kind == "source" else structural_key(item.ref)
            inputs.append((item.kind, item.dependency, ref))
        parameters = sorted(
            (
                parameter.name,
                parameter.kind,
                parameter.value_type,
                thaw_json(parameter.value),
            )
            for parameter in node.parameters
        )
        key = json.dumps(
            {"op": node.op, "inputs": inputs, "parameters": parameters},
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        key_memo[node_id] = key
        return key

    def depth(node_id: str) -> int:
        if node_id in depth_memo:
            return depth_memo[node_id]
        dependencies = [
            item.ref for item in nodes[node_id].inputs if item.kind == "node"
        ]
        value = 0 if not dependencies else max(depth(item) for item in dependencies) + 1
        depth_memo[node_id] = value
        return value

    return tuple(
        sorted(
            nodes.values(),
            key=lambda node: (depth(node.node_id), structural_key(node.node_id)),
        )
    )


def _node_ancestors(nodes: Mapping[str, ProgramNode], node_id: str) -> set[str]:
    result: set[str] = set()
    pending = [node_id]
    while pending:
        current = pending.pop()
        for item in nodes[current].inputs:
            if item.kind == "node" and item.ref not in result:
                result.add(item.ref)
                pending.append(item.ref)
    return result


def _depends_on(
    nodes: Mapping[str, ProgramNode], descendant: str, ancestor: str
) -> bool:
    return ancestor in _node_ancestors(nodes, descendant)


def _descendants_of_any(
    nodes: Mapping[str, ProgramNode], ancestors: set[str]
) -> set[str]:
    return {
        node_id
        for node_id in nodes
        if node_id in ancestors
        or any(_depends_on(nodes, node_id, ancestor) for ancestor in ancestors)
    }


def _require_columns(state: RelationState, names: list[str]) -> None:
    missing = set(names) - set(state.columns)
    if missing:
        raise CompactRenderError(
            "compact_unknown_column_lineage", ",".join(sorted(missing))
        )


def _keys_prove_unique(keys: frozenset[frozenset[str]], columns: list[str]) -> bool:
    available = set(columns)
    return any(key <= available for key in keys)


def _map_keys(
    keys: frozenset[frozenset[str]], mapping: Mapping[str, str]
) -> set[frozenset[str]]:
    return {
        frozenset(mapping[name] for name in key) for key in keys if key <= set(mapping)
    }


def _joined_label(roles: frozenset[str]) -> str:
    return f"joined {_roles_label(roles)} rows"


def _roles_label(roles: frozenset[str]) -> str:
    return "/".join(
        _SOURCE_CONTRACTS[role].label.removesuffix(" rows") for role in sorted(roles)
    )


def _literal(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _strict_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in {0, 1}:
        return bool(value)
    raise CompactRenderError("compact_invalid_boolean_parameter", repr(value))


def _type_compatible(declared: str, inferred: str) -> bool:
    if declared == inferred:
        return True
    if declared == "number" and inferred == "integer":
        return True
    return declared == "identifier" and inferred == "string"


def _assert_no_internal_leakage(program: TaskProgramIR, text: str) -> None:
    visible_answer_names = {binding.name for binding in program.answer_fields}
    forbidden = {
        program.program_id,
        *(
            node.node_id
            for node in program.nodes
            if node.node_id not in visible_answer_names
            and any(character in node.node_id for character in "_-0123456789")
        ),
        *(node.op for node in program.nodes),
        *(binding.name for binding in program.checkpoint_fields),
    }
    if program.rationale:
        forbidden.add(program.rationale)
    leaked = sorted(
        token
        for token in forbidden
        if token
        and re.search(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])", text)
    )
    if leaked:
        raise CompactRenderError("compact_surface_leakage", leaked[0])


__all__ = [
    "CompactRenderError",
    "PublicSemanticPlan",
    "RENDER_CONTRACT",
    "compile_public_semantic_plan",
    "render_semantic_explicit",
]
