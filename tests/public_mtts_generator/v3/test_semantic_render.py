from __future__ import annotations

from copy import deepcopy
import re

import pytest

from public_mtts_generator.v3.models import TaskProgramIR
from public_mtts_generator.v3.semantic_compact import render_semantic_compact
from public_mtts_generator.v3.semantic_render import (
    CompactRenderError,
    compile_public_semantic_plan,
    render_semantic_explicit,
)
from public_mtts_generator.v3.semantics import FROZEN_CONTEXT_DOMAINS


def _parameter(
    name: str,
    value: object,
    *,
    kind: str = "semantic",
    value_type: str = "string",
) -> dict:
    return {
        "name": name,
        "kind": kind,
        "value_type": value_type,
        "value": value,
    }


def _input(kind: str, ref: str, *, scope: bool = False) -> dict:
    return {
        "kind": kind,
        "ref": ref,
        "dependency": "scope" if scope else "data",
    }


def _node(node_id: str, op: str, inputs: list[dict], *parameters: dict) -> dict:
    return {
        "id": node_id,
        "op": op,
        "inputs": inputs,
        "parameters": list(parameters),
    }


def _source(
    role: str,
    columns: list[str],
    *,
    entity_keys: list[str],
    temporal: bool = False,
) -> dict:
    result = {
        "role": role,
        "required_columns": columns,
        "entity_keys": entity_keys,
    }
    if temporal:
        result["temporal_axis"] = {
            "column": "event_date",
            "grain": "day",
            "timezone": "naive",
        }
    return result


def _window(node_id: str, source: str) -> dict:
    return _node(
        node_id,
        "WINDOW_SELECT",
        [_input("source", source)],
        _parameter("date_column", "event_date", kind="column"),
        _parameter("start", "window_start", kind="context", value_type="date"),
        _parameter("end", "window_end", kind="context", value_type="date"),
        _parameter("boundary", "half_open", value_type="boundary"),
    )


def _join(
    node_id: str, left: str, right_kind: str, right: str, keys: list[str]
) -> dict:
    return _node(
        node_id,
        "KEY_JOIN",
        [_input("node", left), _input(right_kind, right)],
        _parameter("left_on", keys, kind="columns", value_type="json"),
        _parameter("right_on", keys, kind="columns", value_type="json"),
        _parameter("how", "inner"),
    )


def _filter(node_id: str, source: str, column: str, value: object) -> dict:
    value_parameter = (
        _parameter("value", "genre", kind="context")
        if column == "genre"
        else _parameter("value", value, kind="literal", value_type="integer")
    )
    return _node(
        node_id,
        "FILTER",
        [_input("node", source)],
        _parameter("mode", "predicate"),
        _parameter("column", column, kind="column"),
        _parameter("predicate", "eq", value_type="predicate"),
        value_parameter,
    )


def _first_after(
    node_id: str,
    data: str,
    scope: str,
    *,
    anchor: str,
    inclusive: bool = False,
    ties: list[str] | None = None,
) -> dict:
    parameters = [
        _parameter("group_by", ["air_store_id"], kind="columns", value_type="json"),
        _parameter("date_column", "event_date", kind="column"),
        _parameter("anchor_column", anchor, kind="column"),
        _parameter("inclusive", inclusive, kind="literal", value_type="boolean"),
    ]
    if ties is not None:
        parameters.append(
            _parameter("tie_break_fields", ties, kind="columns", value_type="json")
        )
    return _node(
        node_id,
        "FIRST_AFTER",
        [_input("node", data), _input("node", scope, scope=True)],
        *parameters,
    )


def _base_payload(nodes: list[dict], *, segment: bool) -> dict:
    total_order_field = "holiday_run_start" if segment else "scope_scope_event_date"
    answer_fields = [
        {
            "name": "store_id",
            "node_id": "winner",
            "column": "air_store_id",
            "value_type": "identifier",
        },
        {
            "name": "first_visit_date",
            "node_id": "winner",
            "column": "scope_event_date",
            "value_type": "date",
        },
        {
            "name": "second_visit_date",
            "node_id": "winner",
            "column": "event_date",
            "value_type": "date",
        },
        {
            "name": "visitor_change",
            "node_id": "winner",
            "column": "visitor_change",
            "value_type": "integer",
        },
    ]
    if segment:
        answer_fields.insert(
            1,
            {
                "name": "segment_start",
                "node_id": "winner",
                "column": "holiday_run_start",
                "value_type": "date",
            },
        )
    else:
        answer_fields.insert(
            1,
            {
                "name": "booking_date",
                "node_id": "winner",
                "column": "scope_scope_event_date",
                "value_type": "date",
            },
        )
    return {
        "program_id": "internal_program_canary",
        "source_roles": [
            _source(
                "air_reservations",
                [
                    "air_store_id",
                    "event_date",
                    "air_reserved_visitors",
                    "air_reservation_count",
                    "air_mean_lead_days",
                ],
                entity_keys=["air_store_id"],
                temporal=True,
            ),
            _source(
                "visits",
                ["air_store_id", "event_date", "visitors"],
                entity_keys=["air_store_id"],
                temporal=True,
            ),
            _source(
                "stores",
                ["air_store_id", "genre"],
                entity_keys=["air_store_id"],
            ),
            _source(
                "calendar",
                ["event_date", "holiday_flg"],
                entity_keys=["event_date"],
                temporal=True,
            ),
        ],
        "nodes": nodes,
        "context_search": {
            "max_contexts": 24,
            "selection_policy": "canonical_hash",
            "parameters": [
                {
                    "name": name,
                    "value_type": "date" if name.startswith("window_") else "string",
                    "values": list(values),
                }
                for name, values in FROZEN_CONTEXT_DOMAINS.items()
            ],
        },
        "candidate_contract": {
            "node_id": "change",
            "minimum_count": 1,
            "finite_fields": ["visitor_change"],
        },
        "ranking": {
            "node_id": "winner",
            "score_fields": ["visitor_change"],
            "directions": ["desc"],
            "tie_break_fields": [
                "event_date",
                "air_store_id",
                total_order_field,
            ],
        },
        "answer_fields": answer_fields,
        "checkpoint_fields": [
            {
                "name": "private_checkpoint_canary",
                "node_id": "change",
                "column": "candidate_count",
                "value_type": "integer",
            }
        ],
        "metamorphic_claims": [],
        "necessity_claims": [],
        "shortcut_hypotheses": [],
        "rationale": "PRIVATE_RATIONALE_CANARY",
    }


def _row_payload() -> dict:
    nodes = [
        _window("air_window", "air_reservations"),
        _window("visits_window", "visits"),
        _join("air_store", "air_window", "source", "stores", ["air_store_id"]),
        _filter("genre_air", "air_store", "genre", "unused"),
        _node(
            "booking_shift",
            "CALENDAR_SHIFT",
            [_input("node", "genre_air")],
            _parameter("date_column", "event_date", kind="column"),
            _parameter("output_column", "booking_anchor", kind="column"),
            _parameter("days", 2, kind="literal", value_type="integer"),
        ),
        _first_after(
            "first_visit",
            "visits_window",
            "booking_shift",
            anchor="booking_anchor",
        ),
        _first_after(
            "second_visit",
            "visits_window",
            "first_visit",
            anchor="event_date",
        ),
        _join("visit_calendar", "second_visit", "source", "calendar", ["event_date"]),
        _node(
            "change",
            "DIFFERENCE",
            [_input("node", "visit_calendar")],
            _parameter("left_column", "visitors", kind="column"),
            _parameter("right_column", "scope_visitors", kind="column"),
            _parameter("output_column", "visitor_change", kind="column"),
        ),
        _node(
            "winner",
            "SELECT_TOP",
            [_input("node", "change")],
            _parameter(
                "score_fields", ["visitor_change"], kind="columns", value_type="json"
            ),
            _parameter("directions", ["desc"], value_type="json"),
            _parameter(
                "tie_break_fields",
                ["event_date", "air_store_id", "scope_scope_event_date"],
                kind="columns",
                value_type="json",
            ),
            _parameter("limit", 1, kind="literal", value_type="integer"),
        ),
    ]
    return _base_payload(nodes, segment=False)


def _segment_payload() -> dict:
    nodes = [
        _window("air_window", "air_reservations"),
        _window("visits_window", "visits"),
        _window("calendar_window", "calendar"),
        _join("air_calendar", "air_window", "node", "calendar_window", ["event_date"]),
        _join("air_store", "air_calendar", "source", "stores", ["air_store_id"]),
        _filter("genre_air", "air_store", "genre", "unused"),
        _filter("holiday_air", "genre_air", "holiday_flg", 1),
        _node(
            "segments",
            "SEGMENT_CONTIGUOUS",
            [_input("node", "holiday_air")],
            _parameter("group_by", ["air_store_id"], kind="columns", value_type="json"),
            _parameter("date_column", "event_date", kind="column"),
            _parameter("output_prefix", "holiday_run", kind="literal"),
        ),
        _first_after(
            "first_visit",
            "visits_window",
            "segments",
            anchor="holiday_run_end",
            ties=["visitors"],
        ),
        _first_after(
            "second_visit",
            "visits_window",
            "first_visit",
            anchor="event_date",
            ties=["visitors"],
        ),
        _node(
            "change",
            "DIFFERENCE",
            [_input("node", "second_visit")],
            _parameter("left_column", "visitors", kind="column"),
            _parameter("right_column", "scope_visitors", kind="column"),
            _parameter("output_column", "visitor_change", kind="column"),
        ),
        _node(
            "winner",
            "SELECT_TOP",
            [_input("node", "change")],
            _parameter(
                "score_fields", ["visitor_change"], kind="columns", value_type="json"
            ),
            _parameter("directions", ["desc"], value_type="json"),
            _parameter(
                "tie_break_fields",
                ["event_date", "air_store_id", "holiday_run_start"],
                kind="columns",
                value_type="json",
            ),
            _parameter("limit", 1, kind="literal", value_type="integer"),
        ),
    ]
    return _base_payload(nodes, segment=True)


def _context() -> dict:
    return {
        "window_start": FROZEN_CONTEXT_DOMAINS["window_start"][0],
        "window_end": FROZEN_CONTEXT_DOMAINS["window_end"][0],
        "genre": FROZEN_CONTEXT_DOMAINS["genre"][0],
    }


def _program(payload: dict) -> TaskProgramIR:
    return TaskProgramIR.from_dict(payload)


def _rename_nodes(payload: dict) -> dict:
    result = deepcopy(payload)
    mapping = {
        node["id"]: f"private_internal_{index:02d}"
        for index, node in enumerate(result["nodes"])
    }
    for node in result["nodes"]:
        node["id"] = mapping[node["id"]]
        for item in node["inputs"]:
            if item["kind"] == "node":
                item["ref"] = mapping[item["ref"]]
    result["candidate_contract"]["node_id"] = mapping[
        result["candidate_contract"]["node_id"]
    ]
    result["ranking"]["node_id"] = mapping[result["ranking"]["node_id"]]
    for binding in [*result["answer_fields"], *result["checkpoint_fields"]]:
        binding["node_id"] = mapping[binding["node_id"]]
    return result


@pytest.mark.parametrize("payload_factory", [_row_payload, _segment_payload])
def test_compact_supports_row_and_segment_two_hop_grammar(payload_factory) -> None:
    program = _program(payload_factory())
    question = render_semantic_explicit(program, _context())

    assert "dependency order" in question
    assert "strictly after" in question
    assert "omit an anchor with no successor" in question
    assert "visitor_change" in question
    assert len(question) < 4500
    for node in program.nodes:
        if node.node_id != "visitor_change" and any(
            character in node.node_id for character in "_-0123456789"
        ):
            assert not re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(node.node_id)}(?![A-Za-z0-9_])",
                question,
            )
        assert node.op not in question
    assert "private_checkpoint_canary" not in question
    assert "PRIVATE_RATIONALE_CANARY" not in question
    assert program.program_id not in question


def test_plan_coverage_is_exact() -> None:
    program = _program(_segment_payload())
    plan = compile_public_semantic_plan(program, _context())

    expected_edges = {
        (node.node_id, index, item.kind, item.ref, item.dependency)
        for node in program.nodes
        for index, item in enumerate(node.inputs)
    }
    expected_parameters = {
        (node.node_id, parameter.name)
        for node in program.nodes
        for parameter in node.parameters
    }
    assert plan.covered_nodes == {node.node_id for node in program.nodes}
    assert plan.covered_edges == expected_edges
    assert plan.covered_parameters == expected_parameters


def test_render_is_node_alpha_rename_and_storage_order_invariant() -> None:
    payload = _row_payload()
    baseline = render_semantic_explicit(_program(payload), _context())
    renamed = _rename_nodes(payload)
    renamed["nodes"].reverse()
    renamed["program_id"] = "different_private_program_id"

    assert render_semantic_explicit(_program(renamed), _context()) == baseline


@pytest.mark.parametrize("payload_factory", [_row_payload, _segment_payload])
def test_semantic_compact_preserves_semantics_without_execution_recipe(
    payload_factory,
) -> None:
    program = _program(payload_factory())
    explicit = render_semantic_explicit(program, _context())
    compact = render_semantic_compact(program, _context())

    assert "simultaneous declarative constraints" in compact
    assert "dependency order" not in compact
    assert "strictly after" in compact
    assert "omit an anchor with no successor" in compact
    assert "visitor_change" in compact
    assert compact.count("\n-") < explicit.count("\n-")
    for node in program.nodes:
        if node.node_id != "visitor_change" and any(
            character in node.node_id for character in "_-0123456789"
        ):
            assert not re.search(
                rf"(?<![A-Za-z0-9_]){re.escape(node.node_id)}(?![A-Za-z0-9_])",
                compact,
            )
        assert node.op not in compact
    assert "private_checkpoint_canary" not in compact
    assert "PRIVATE_RATIONALE_CANARY" not in compact
    assert program.program_id not in compact


def test_semantic_compact_is_node_alpha_rename_and_storage_order_invariant() -> None:
    payload = _row_payload()
    baseline = render_semantic_compact(_program(payload), _context())
    renamed = _rename_nodes(payload)
    renamed["nodes"].reverse()
    renamed["program_id"] = "different_private_program_id"

    assert render_semantic_compact(_program(renamed), _context()) == baseline


def test_render_is_derived_column_alpha_rename_invariant() -> None:
    payload = _row_payload()
    baseline = render_semantic_explicit(_program(payload), _context())

    shift = next(node for node in payload["nodes"] if node["id"] == "booking_shift")
    next(item for item in shift["parameters"] if item["name"] == "output_column")[
        "value"
    ] = "renamed_anchor"
    first = next(node for node in payload["nodes"] if node["id"] == "first_visit")
    next(item for item in first["parameters"] if item["name"] == "anchor_column")[
        "value"
    ] = "renamed_anchor"

    change = next(node for node in payload["nodes"] if node["id"] == "change")
    next(item for item in change["parameters"] if item["name"] == "output_column")[
        "value"
    ] = "renamed_metric"
    final = next(node for node in payload["nodes"] if node["id"] == "winner")
    next(item for item in final["parameters"] if item["name"] == "score_fields")[
        "value"
    ] = ["renamed_metric"]
    payload["candidate_contract"]["finite_fields"] = ["renamed_metric"]
    payload["ranking"]["score_fields"] = ["renamed_metric"]
    next(
        field for field in payload["answer_fields"] if field["name"] == "visitor_change"
    )["column"] = "renamed_metric"

    assert render_semantic_explicit(_program(payload), _context()) == baseline


def test_behavioral_parameter_mutations_change_surface() -> None:
    payload = _row_payload()
    baseline = render_semantic_explicit(_program(payload), _context())

    inclusive = deepcopy(payload)
    first = next(node for node in inclusive["nodes"] if node["id"] == "first_visit")
    next(item for item in first["parameters"] if item["name"] == "inclusive")[
        "value"
    ] = True
    inclusive_text = render_semantic_explicit(_program(inclusive), _context())
    assert inclusive_text != baseline
    assert "on or after" in inclusive_text

    reversed_difference = deepcopy(payload)
    change = next(
        node for node in reversed_difference["nodes"] if node["id"] == "change"
    )
    left = next(item for item in change["parameters"] if item["name"] == "left_column")
    right = next(
        item for item in change["parameters"] if item["name"] == "right_column"
    )
    left["value"], right["value"] = right["value"], left["value"]
    assert (
        render_semantic_explicit(_program(reversed_difference), _context()) != baseline
    )


def test_compact_rejects_aggregate_program_with_stable_code() -> None:
    payload = _row_payload()
    change = next(node for node in payload["nodes"] if node["id"] == "change")
    change["op"] = "GROUP_AGG"
    change["parameters"] = [
        _parameter("group_by", ["air_store_id"], kind="columns", value_type="json"),
        _parameter(
            "aggregations",
            {
                "visitor_change": {
                    "function": "sum",
                    "column": "visitors",
                }
            },
            value_type="json",
        ),
    ]

    with pytest.raises(CompactRenderError) as exc_info:
        render_semantic_explicit(_program(payload), _context())
    assert exc_info.value.code == "compact_unsupported_operator"


def test_compact_rejects_scope_match_with_stable_code() -> None:
    payload = _segment_payload()
    scope_filter = next(
        node for node in payload["nodes"] if node["id"] == "holiday_air"
    )
    scope_filter["inputs"] = [
        _input("node", "genre_air"),
        _input("node", "calendar_window", scope=True),
    ]
    scope_filter["parameters"] = [
        _parameter("mode", "scope_match"),
        _parameter(
            "scope_pairs",
            [{"data_column": "event_date", "scope_column": "event_date"}],
            value_type="json",
        ),
    ]

    with pytest.raises(CompactRenderError) as exc_info:
        render_semantic_explicit(_program(payload), _context())
    assert exc_info.value.code == "compact_unsupported_filter_mode"


def test_compact_rejects_unknown_answer_lineage() -> None:
    payload = _row_payload()
    payload["answer_fields"][0]["column"] = "not_a_real_column"

    with pytest.raises(CompactRenderError) as exc_info:
        render_semantic_explicit(_program(payload), _context())
    assert exc_info.value.code == "compact_unknown_answer_lineage"


def test_compact_rejects_context_outside_frozen_contract() -> None:
    context = _context()
    context["genre"] = "unapproved genre"

    with pytest.raises(CompactRenderError) as exc_info:
        render_semantic_explicit(_program(_row_payload()), context)
    assert exc_info.value.code == "compact_context_out_of_contract"


def test_compact_rejects_select_top_without_total_order() -> None:
    payload = _row_payload()
    incomplete_ties = ["event_date", "air_store_id"]
    winner = next(node for node in payload["nodes"] if node["id"] == "winner")
    next(item for item in winner["parameters"] if item["name"] == "tie_break_fields")[
        "value"
    ] = incomplete_ties
    payload["ranking"]["tie_break_fields"] = incomplete_ties

    with pytest.raises(CompactRenderError) as exc_info:
        render_semantic_explicit(_program(payload), _context())
    assert exc_info.value.code == "compact_ambiguous_select_top_tie"


def test_semantic_explicit_clauses_follow_dependency_order() -> None:
    payload = _row_payload()
    first = next(node for node in payload["nodes"] if node["id"] == "first_visit")
    first["inputs"][1]["ref"] = "genre_air"
    next(item for item in first["parameters"] if item["name"] == "anchor_column")[
        "value"
    ] = "event_date"
    calendar_join = next(
        node for node in payload["nodes"] if node["id"] == "visit_calendar"
    )
    calendar_join["inputs"][0]["ref"] = "first_visit"
    next(item for item in calendar_join["parameters"] if item["name"] == "left_on")[
        "value"
    ] = ["scope_event_date"]
    calendar_join["parameters"].append(
        _parameter("suffixes", ["_successor", "_calendar"], value_type="json")
    )
    shift = next(node for node in payload["nodes"] if node["id"] == "booking_shift")
    shift["inputs"][0]["ref"] = "visit_calendar"
    next(item for item in shift["parameters"] if item["name"] == "date_column")[
        "value"
    ] = "event_date_calendar"
    second = next(node for node in payload["nodes"] if node["id"] == "second_visit")
    second["inputs"][1]["ref"] = "booking_shift"
    next(item for item in second["parameters"] if item["name"] == "anchor_column")[
        "value"
    ] = "booking_anchor"
    change = next(node for node in payload["nodes"] if node["id"] == "change")
    change["inputs"][0]["ref"] = "second_visit"
    winner = next(node for node in payload["nodes"] if node["id"] == "winner")
    next(item for item in winner["parameters"] if item["name"] == "tie_break_fields")[
        "value"
    ] = ["event_date", "air_store_id", "scope_event_date"]
    payload["ranking"]["tie_break_fields"] = [
        "event_date",
        "air_store_id",
        "scope_event_date",
    ]
    next(
        field for field in payload["answer_fields"] if field["name"] == "booking_date"
    )["column"] = "event_date_calendar"

    question = render_semantic_explicit(_program(payload), _context())

    join_position = question.index(
        "Inner-join temporal successor-1 rows with calendar rows"
    )
    shift_position = question.index("shifted by 2 calendar days as the next anchor")
    second_position = question.index("For every independent row in date-shifted joined")
    assert join_position < shift_position < second_position


def test_semantic_explicit_rejects_invalid_suffixes_and_output_collisions() -> None:
    invalid_suffixes = _row_payload()
    join = next(node for node in invalid_suffixes["nodes"] if node["id"] == "air_store")
    join["parameters"].append(_parameter("suffixes", [1, 2], value_type="json"))
    with pytest.raises(CompactRenderError) as suffix_error:
        render_semantic_explicit(_program(invalid_suffixes), _context())
    assert suffix_error.value.code == "compact_join_column_collision"

    shift_collision = _row_payload()
    shift = next(
        node for node in shift_collision["nodes"] if node["id"] == "booking_shift"
    )
    next(item for item in shift["parameters"] if item["name"] == "output_column")[
        "value"
    ] = "genre"
    with pytest.raises(CompactRenderError) as shift_error:
        render_semantic_explicit(_program(shift_collision), _context())
    assert shift_error.value.code == "compact_output_column_collision"

    metric_collision = _row_payload()
    difference = next(
        node for node in metric_collision["nodes"] if node["id"] == "change"
    )
    next(item for item in difference["parameters"] if item["name"] == "output_column")[
        "value"
    ] = "visitors"
    metric_collision["candidate_contract"]["finite_fields"] = ["visitors"]
    metric_collision["ranking"]["score_fields"] = ["visitors"]
    winner = next(node for node in metric_collision["nodes"] if node["id"] == "winner")
    next(item for item in winner["parameters"] if item["name"] == "score_fields")[
        "value"
    ] = ["visitors"]
    next(
        field
        for field in metric_collision["answer_fields"]
        if field["name"] == "visitor_change"
    )["column"] = "visitors"
    with pytest.raises(CompactRenderError) as metric_error:
        render_semantic_explicit(_program(metric_collision), _context())
    assert metric_error.value.code == "compact_output_column_collision"

    segment_collision = _segment_payload()
    segment = next(
        node for node in segment_collision["nodes"] if node["id"] == "segments"
    )
    next(item for item in segment["parameters"] if item["name"] == "output_prefix")[
        "value"
    ] = "air_store"
    with pytest.raises(CompactRenderError) as segment_error:
        render_semantic_explicit(_program(segment_collision), _context())
    assert segment_error.value.code == "compact_output_column_collision"


def test_semantic_explicit_ignores_evaluator_only_metadata() -> None:
    payload = _row_payload()
    baseline = render_semantic_explicit(_program(payload), _context())
    payload["rationale"] = "A completely different private rationale"
    payload["checkpoint_fields"][0]["name"] = "different_private_checkpoint"

    assert render_semantic_explicit(_program(payload), _context()) == baseline


def test_segment_contract_states_ordinal_and_rank_mutations_are_visible() -> None:
    segment_text = render_semantic_explicit(_program(_segment_payload()), _context())
    assert "ordinal starts at 1 in ascending date order" in segment_text

    payload = _row_payload()
    baseline = render_semantic_explicit(_program(payload), _context())
    shift = next(node for node in payload["nodes"] if node["id"] == "booking_shift")
    next(item for item in shift["parameters"] if item["name"] == "days")["value"] = 3
    assert render_semantic_explicit(_program(payload), _context()) != baseline


def test_semantic_explicit_renders_ordered_filter_predicates() -> None:
    payload = _segment_payload()
    holiday_filter = next(
        node for node in payload["nodes"] if node["id"] == "holiday_air"
    )
    next(item for item in holiday_filter["parameters"] if item["name"] == "predicate")[
        "value"
    ] = "gte"

    question = render_semantic_explicit(_program(payload), _context())

    assert "holiday flag is at least 1" in question


def test_semantic_explicit_allows_segment_between_successor_hops() -> None:
    payload = _segment_payload()
    first = next(node for node in payload["nodes"] if node["id"] == "first_visit")
    first["inputs"][1]["ref"] = "holiday_air"
    next(item for item in first["parameters"] if item["name"] == "anchor_column")[
        "value"
    ] = "event_date"
    segment = next(node for node in payload["nodes"] if node["id"] == "segments")
    segment["inputs"][0]["ref"] = "first_visit"
    second = next(node for node in payload["nodes"] if node["id"] == "second_visit")
    second["inputs"][1]["ref"] = "segments"
    next(item for item in second["parameters"] if item["name"] == "anchor_column")[
        "value"
    ] = "holiday_run_end"
    payload["nodes"] = [node for node in payload["nodes"] if node["id"] != "change"]
    winner = next(node for node in payload["nodes"] if node["id"] == "winner")
    winner["inputs"][0]["ref"] = "second_visit"
    next(item for item in winner["parameters"] if item["name"] == "score_fields")[
        "value"
    ] = ["visitors"]
    payload["candidate_contract"] = {
        "node_id": "second_visit",
        "minimum_count": 1,
        "finite_fields": ["visitors"],
    }
    payload["ranking"]["score_fields"] = ["visitors"]
    payload["checkpoint_fields"][0]["node_id"] = "second_visit"
    answer_by_name = {field["name"]: field for field in payload["answer_fields"]}
    answer_by_name["first_visit_date"]["column"] = "holiday_run_end"
    answer_by_name["visitor_change"]["name"] = "visitor_count"
    answer_by_name["visitor_change"]["column"] = "visitors"

    plan = compile_public_semantic_plan(_program(payload), _context())

    successor_indices = [
        index
        for index, clause in enumerate(plan.ordered_clauses)
        if "choose the earliest" in clause
    ]
    segment_index = next(
        index
        for index, clause in enumerate(plan.ordered_clauses)
        if "start a new segment" in clause
    )
    assert successor_indices[0] < segment_index < successor_indices[1]
