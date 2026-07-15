from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import ProgramNode, TaskProgramIR, thaw_json


class SemanticValidationError(ValueError):
    def __init__(self, errors: list[str] | tuple[str, ...]):
        self.errors = tuple(errors)
        super().__init__("invalid executable semantics: " + "; ".join(self.errors))


@dataclass(frozen=True)
class OpContract:
    input_counts: tuple[int, ...]
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()


OP_CONTRACTS: dict[str, OpContract] = {
    "FILTER": OpContract(
        (1, 2),
        ("mode",),
        ("column", "predicate", "value", "scope_pairs"),
    ),
    "KEY_JOIN": OpContract(
        (2,),
        ("left_on", "right_on", "how"),
        ("suffixes",),
    ),
    "GROUP_AGG": OpContract((1,), ("group_by", "aggregations")),
    "CALENDAR_SHIFT": OpContract(
        (1,), ("date_column", "output_column", "days")
    ),
    "WINDOW_SELECT": OpContract(
        (1,), ("date_column", "start", "end", "boundary")
    ),
    "SEGMENT_CONTIGUOUS": OpContract(
        (1,),
        ("group_by", "date_column"),
        ("condition_column", "condition_value", "output_prefix"),
    ),
    "FIRST_AFTER": OpContract(
        (2,),
        ("group_by", "date_column", "anchor_column"),
        ("inclusive", "tie_break_fields"),
    ),
    "MEAN": OpContract(
        (1,), ("group_by", "value_column", "output_column")
    ),
    "DIFFERENCE": OpContract(
        (1,), ("left_column", "right_column", "output_column")
    ),
    "RATIO": OpContract(
        (1,),
        ("numerator_column", "denominator_column", "output_column"),
        ("zero_policy",),
    ),
    "SUPPORT_GATE": OpContract(
        (1,), ("support_column", "minimum"), ("maximum",)
    ),
    "SELECT_TOP": OpContract(
        (1,),
        ("score_fields", "directions", "tie_break_fields"),
        ("limit",),
    ),
}


ALLOWED_SOURCE_COLUMNS: dict[str, tuple[str, ...]] = {
    "visits": ("air_store_id", "event_date", "visitors"),
    "stores": ("air_store_id", "genre", "area_name", "latitude", "longitude"),
    "calendar": ("event_date", "day_of_week", "holiday_flg"),
    "air_reservations": (
        "air_store_id",
        "event_date",
        "air_reserved_visitors",
        "air_reservation_count",
        "air_mean_lead_days",
    ),
    "hpg_reservations": (
        "hpg_store_id",
        "event_date",
        "hpg_reserved_visitors",
        "hpg_reservation_count",
        "hpg_mean_lead_days",
    ),
    "id_map": ("air_store_id", "hpg_store_id"),
}

TEMPORAL_FACT_ROLES = frozenset({"visits", "air_reservations", "hpg_reservations"})
FROZEN_CONTEXT_DOMAINS: dict[str, tuple[Any, ...]] = {
    "window_start": (
        "2016-04-01",
        "2016-06-01",
        "2016-08-01",
        "2016-10-01",
        "2016-12-01",
        "2017-02-01",
    ),
    "window_end": (
        "2016-06-01",
        "2016-08-01",
        "2016-10-01",
        "2016-12-01",
        "2017-02-01",
        "2017-04-01",
    ),
    "genre": ("Dining bar", "Italian/French", "Izakaya", "Western food"),
}


def parameter_values(node: ProgramNode, context: dict[str, Any]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for parameter in node.parameters:
        value = thaw_json(parameter.value)
        if parameter.kind == "context":
            value = context[value]
        values[parameter.name] = value
    return values


def validate_executable_program(
    program: TaskProgramIR, *, require_frozen_context: bool = False
) -> None:
    program.validate()
    errors: list[str] = []
    source_names = {source.role for source in program.source_roles}
    if len(source_names) < 3:
        errors.append("fewer_than_three_source_roles")
    joins = sum(node.op == "KEY_JOIN" for node in program.nodes)
    if joins < 2:
        errors.append("fewer_than_two_key_joins")
    node_by_id = {node.node_id: node for node in program.nodes}
    genuine_scope_nodes: list[str] = []
    for node in program.nodes:
        raw_values = {
            parameter.name: thaw_json(parameter.value) for parameter in node.parameters
        }
        allowed_scope_index = None
        if node.op == "FILTER" and raw_values.get("mode") == "scope_match":
            allowed_scope_index = 1
        elif node.op == "FIRST_AFTER":
            allowed_scope_index = 1
        for index, item in enumerate(node.inputs):
            if item.dependency == "scope":
                if index != allowed_scope_index:
                    errors.append(f"unsupported_scope_edge:{node.node_id}:{index}")
                else:
                    genuine_scope_nodes.append(node.node_id)
    if len(set(genuine_scope_nodes)) < 2:
        errors.append("fewer_than_two_genuine_scope_consumers")
    elif not any(
        _depends_on(node_by_id, later, earlier)
        for earlier in set(genuine_scope_nodes)
        for later in set(genuine_scope_nodes)
        if earlier != later
    ):
        errors.append("scope_edges_do_not_form_stage_cascade")

    declared_contexts = {item.name for item in program.context_search.parameters}
    if declared_contexts != {"window_start", "window_end", "genre"}:
        errors.append("context_domain_must_be_window_start_window_end_genre")
    if require_frozen_context:
        context_by_name = {item.name: item for item in program.context_search.parameters}
        for name, expected_values in FROZEN_CONTEXT_DOMAINS.items():
            if name in context_by_name:
                actual_values = [
                    thaw_json(value) for value in context_by_name[name].values
                ]
                try:
                    same_members = set(actual_values) == set(expected_values)
                except TypeError:
                    same_members = False
                if len(actual_values) != len(expected_values) or not same_members:
                    errors.append(f"drifted_frozen_context_domain:{name}")
        if program.context_search.max_contexts != 24:
            errors.append("context_budget_must_equal_24")
    referenced_contexts = {
        thaw_json(parameter.value)
        for node in program.nodes
        for parameter in node.parameters
        if parameter.kind == "context"
    }
    missing_context_uses = declared_contexts - referenced_contexts
    if missing_context_uses:
        errors.append(
            "unused_context_parameters:" + ",".join(sorted(missing_context_uses))
        )

    for source in program.source_roles:
        allowed = set(ALLOWED_SOURCE_COLUMNS.get(source.role, ()))
        if not allowed:
            errors.append(f"unsupported_source_role:{source.role}")
        unknown = set(source.required_columns) - allowed
        if unknown:
            errors.append(
                f"unsupported_source_columns:{source.role}:{','.join(sorted(unknown))}"
            )

    consumers: dict[str, list[ProgramNode]] = {role: [] for role in source_names}
    for node in program.nodes:
        for item in node.inputs:
            if item.kind == "source" and item.ref in consumers:
                consumers[item.ref].append(node)
    source_by_role = {source.role: source for source in program.source_roles}
    for role in sorted(source_names & TEMPORAL_FACT_ROLES):
        source = source_by_role[role]
        if source.temporal_axis is None:
            errors.append(f"temporal_fact_missing_axis:{role}")
            continue
        if not consumers[role]:
            continue
        for consumer in consumers[role]:
            if not _is_frozen_window_consumer(consumer, source.temporal_axis.column):
                errors.append(f"temporal_source_not_directly_windowed:{role}:{consumer.node_id}")

    if not any(_is_genre_context_filter(node) for node in program.nodes):
        errors.append("genre_context_not_used_as_genre_filter")

    for node in program.nodes:
        errors.extend(_validate_node(node))

    final_nodes = {field.node_id for field in program.answer_fields}
    if len(final_nodes) != 1:
        errors.append("answer_fields_must_share_one_node")
    if final_nodes:
        final_id = next(iter(final_nodes))
        final = next((node for node in program.nodes if node.node_id == final_id), None)
        if final is None or final.op != "SELECT_TOP":
            errors.append("answer_node_must_be_select_top")
        elif len(final.inputs) != 1 or final.inputs[0].kind != "node":
            errors.append("final_select_top_requires_one_node_input")
        else:
            if final.inputs[0].ref != program.candidate_contract.node_id:
                errors.append("candidate_node_must_feed_final_select_top")
            final_values = {
                parameter.name: thaw_json(parameter.value)
                for parameter in final.parameters
            }
            if list(program.ranking.score_fields) != final_values.get("score_fields"):
                errors.append("ranking_score_fields_disagree_with_select_top")
            if list(program.ranking.directions) != final_values.get("directions"):
                errors.append("ranking_directions_disagree_with_select_top")
            if list(program.ranking.tie_break_fields) != final_values.get("tie_break_fields"):
                errors.append("ranking_ties_disagree_with_select_top")
    if program.ranking.node_id not in final_nodes:
        errors.append("ranking_node_must_equal_answer_node")

    main_roots = {
        program.candidate_contract.node_id,
        program.ranking.node_id,
        *final_nodes,
    }
    checkpoint_only_nodes = {
        field.node_id
        for field in program.checkpoint_fields
        if not any(
            field.node_id == root
            or (
                root in node_by_id
                and field.node_id in node_by_id
                and _depends_on(node_by_id, root, field.node_id)
            )
            for root in main_roots
        )
    }
    for node_id in sorted(checkpoint_only_nodes):
        errors.append(f"checkpoint_only_branch:{node_id}")

    if errors:
        raise SemanticValidationError(errors)


def _validate_node(node: ProgramNode) -> list[str]:
    errors: list[str] = []
    contract = OP_CONTRACTS[node.op]
    if len(node.inputs) not in contract.input_counts:
        errors.append(f"invalid_input_count:{node.node_id}:{node.op}")
    values = {parameter.name: thaw_json(parameter.value) for parameter in node.parameters}
    names = set(values)
    missing = set(contract.required) - names
    unknown = names - set(contract.required) - set(contract.optional)
    if missing:
        errors.append(
            f"missing_parameters:{node.node_id}:{','.join(sorted(missing))}"
        )
    if unknown:
        errors.append(
            f"unknown_parameters:{node.node_id}:{','.join(sorted(unknown))}"
        )
    if missing or unknown:
        return errors

    if node.op == "FILTER":
        mode = values["mode"]
        if mode == "predicate":
            if not {"column", "predicate"} <= names:
                errors.append(f"invalid_predicate_filter:{node.node_id}")
            if len(node.inputs) != 1:
                errors.append(f"predicate_filter_requires_one_input:{node.node_id}")
            if values.get("predicate") not in {
                "eq",
                "ne",
                "lt",
                "lte",
                "gt",
                "gte",
                "not_null",
                "is_null",
            }:
                errors.append(f"unsupported_filter_predicate:{node.node_id}")
            if values.get("predicate") not in {"not_null", "is_null"} and "value" not in names:
                errors.append(f"filter_value_missing:{node.node_id}")
        elif mode == "scope_match":
            if len(node.inputs) != 2 or node.inputs[1].dependency != "scope":
                errors.append(f"scope_filter_requires_scope_input:{node.node_id}")
            if not _valid_pairs(values.get("scope_pairs")):
                errors.append(f"invalid_scope_pairs:{node.node_id}")
        else:
            errors.append(f"unsupported_filter_mode:{node.node_id}")
    elif node.op == "KEY_JOIN":
        if not _string_list(values["left_on"]) or not _string_list(values["right_on"]):
            errors.append(f"invalid_join_keys:{node.node_id}")
        elif len(values["left_on"]) != len(values["right_on"]):
            errors.append(f"join_key_count_mismatch:{node.node_id}")
        if values["how"] not in {"inner", "left"}:
            errors.append(f"unsupported_join_type:{node.node_id}")
    elif node.op == "GROUP_AGG":
        if not _string_list(values["group_by"]):
            errors.append(f"invalid_group_by:{node.node_id}")
        aggregations = values["aggregations"]
        if not isinstance(aggregations, dict) or not aggregations:
            errors.append(f"invalid_aggregations:{node.node_id}")
        else:
            for name, item in aggregations.items():
                if not isinstance(name, str) or not isinstance(item, dict):
                    errors.append(f"invalid_aggregation:{node.node_id}:{name}")
                    continue
                if item.get("function") not in {
                    "count_rows",
                    "count",
                    "count_distinct",
                    "sum",
                    "mean",
                    "min",
                    "max",
                }:
                    errors.append(f"unsupported_aggregation:{node.node_id}:{name}")
                if item.get("function") != "count_rows" and not isinstance(item.get("column"), str):
                    errors.append(f"aggregation_column_missing:{node.node_id}:{name}")
    elif node.op == "WINDOW_SELECT":
        if values["boundary"] != "half_open":
            errors.append(f"unsupported_window_boundary:{node.node_id}")
    elif node.op == "FIRST_AFTER":
        if node.inputs[1].dependency != "scope":
            errors.append(f"first_after_requires_scope_input:{node.node_id}")
        if not _string_list(values["group_by"]):
            errors.append(f"invalid_first_after_group:{node.node_id}")
    elif node.op in {"MEAN", "SEGMENT_CONTIGUOUS"}:
        if not _string_list(values["group_by"]):
            errors.append(f"invalid_group_by:{node.node_id}")
    elif node.op == "RATIO" and values.get("zero_policy", "reject") != "reject":
        errors.append(f"unsupported_zero_policy:{node.node_id}")
    elif node.op == "SELECT_TOP":
        fields = values["score_fields"]
        directions = values["directions"]
        if not _string_list(fields) or not _string_list(directions):
            errors.append(f"invalid_select_top_sort:{node.node_id}")
        elif len(fields) != len(directions) or any(
            item not in {"asc", "desc"} for item in directions
        ):
            errors.append(f"invalid_select_top_directions:{node.node_id}")
        if not _string_list(values["tie_break_fields"]):
            errors.append(f"invalid_select_top_ties:{node.node_id}")
        if int(values.get("limit", 1)) != 1:
            errors.append(f"smoke_select_top_limit_must_be_one:{node.node_id}")
    return errors


def _string_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(item, str) and item for item in value
    )


def _valid_pairs(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(
            isinstance(item, dict)
            and set(item) == {"data_column", "scope_column"}
            and all(isinstance(item[key], str) for key in item)
            for item in value
        )
    )


def _depends_on(nodes: dict[str, ProgramNode], descendant: str, ancestor: str) -> bool:
    pending = [descendant]
    seen: set[str] = set()
    while pending:
        node_id = pending.pop()
        if node_id in seen:
            continue
        seen.add(node_id)
        for item in nodes[node_id].inputs:
            if item.kind != "node":
                continue
            if item.ref == ancestor:
                return True
            pending.append(item.ref)
    return False


def _is_frozen_window_consumer(node: ProgramNode, temporal_column: str) -> bool:
    if node.op != "WINDOW_SELECT":
        return False
    parameters = {item.name: item for item in node.parameters}
    date_column = parameters.get("date_column")
    start = parameters.get("start")
    end = parameters.get("end")
    boundary = parameters.get("boundary")
    return bool(
        date_column
        and thaw_json(date_column.value) == temporal_column
        and start
        and start.kind == "context"
        and thaw_json(start.value) == "window_start"
        and end
        and end.kind == "context"
        and thaw_json(end.value) == "window_end"
        and boundary
        and thaw_json(boundary.value) == "half_open"
    )


def _is_genre_context_filter(node: ProgramNode) -> bool:
    if node.op != "FILTER":
        return False
    parameters = {item.name: item for item in node.parameters}
    return bool(
        parameters.get("mode")
        and thaw_json(parameters["mode"].value) == "predicate"
        and parameters.get("column")
        and thaw_json(parameters["column"].value) == "genre"
        and parameters.get("predicate")
        and thaw_json(parameters["predicate"].value) == "eq"
        and parameters.get("value")
        and parameters["value"].kind == "context"
        and thaw_json(parameters["value"].value) == "genre"
    )


def operator_prompt_contract() -> dict[str, Any]:
    """Return the exact executable contract shown to proposers and critics."""

    return {
        op: {
            "input_counts": list(contract.input_counts),
            "required_parameters": list(contract.required),
            "optional_parameters": list(contract.optional),
        }
        for op, contract in OP_CONTRACTS.items()
    }


__all__ = [
    "ALLOWED_SOURCE_COLUMNS",
    "OP_CONTRACTS",
    "SemanticValidationError",
    "operator_prompt_contract",
    "parameter_values",
    "validate_executable_program",
]
