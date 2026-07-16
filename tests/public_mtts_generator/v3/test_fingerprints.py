from __future__ import annotations

from copy import deepcopy

import pytest

from public_mtts_generator.v3.fingerprints import (
    FingerprintError,
    canonical_composition,
    composition_fingerprint,
    instantiated_program_fingerprint,
)
from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.models import TaskProgramIR

from test_models import valid_payload


def _rename_token(value, old: str, new: str):
    if isinstance(value, dict):
        return {
            (new if key == old else key): _rename_token(item, old, new)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_rename_token(item, old, new) for item in value]
    return new if value == old else value


def _rename_schema_and_ids(payload: dict) -> dict:
    result = deepcopy(payload)
    result["program_id"] = "different-program-id"
    result["rationale"] = "Different surface text is deliberately ignored."

    role_names = {"visits": "facts", "stores": "entities", "calendar": "events"}
    node_names = {
        "filter_visits": "a",
        "join_stores": "b",
        "join_calendar": "c",
        "aggregate": "d",
        "winner": "e",
    }
    column_names = {
        "store_id": "entity_key",
        "visit_date": "event_time",
        "visitors": "measure_x",
        "genre": "cohort_x",
        "calendar_date": "calendar_time",
        "holiday_flag": "event_flag",
        "mean_visitors": "metric_x",
        "candidate_count": "support_x",
    }

    for source in result["source_roles"]:
        source["role"] = role_names[source["role"]]
        source["required_columns"] = [column_names[item] for item in source["required_columns"]]
        source["entity_keys"] = [column_names[item] for item in source["entity_keys"]]
        if "temporal_axis" in source:
            source["temporal_axis"]["column"] = column_names[source["temporal_axis"]["column"]]
    for node in result["nodes"]:
        old_id = node["id"]
        node["id"] = node_names[old_id]
        for item in node["inputs"]:
            if item["kind"] == "source":
                item["ref"] = role_names[item["ref"]]
            else:
                item["ref"] = node_names[item["ref"]]
        for parameter in node["parameters"]:
            if parameter["kind"] == "column":
                parameter["value"] = column_names[parameter["value"]]
            elif parameter["kind"] == "columns":
                parameter["value"] = [column_names[item] for item in parameter["value"]]
            elif parameter["kind"] == "context":
                parameter["value"] = "period_anchor"

    result["context_search"]["parameters"][0] = {
        "name": "period_anchor",
        "value_type": "date",
        "values": ["2025-01-01", "2025-03-01"],
    }
    for contract in (result["candidate_contract"], result["ranking"]):
        contract["node_id"] = node_names[contract["node_id"]]
    result["candidate_contract"]["finite_fields"] = [
        column_names[item] for item in result["candidate_contract"]["finite_fields"]
    ]
    result["ranking"]["score_fields"] = [
        column_names[item] for item in result["ranking"]["score_fields"]
    ]
    result["ranking"]["tie_break_fields"] = [
        column_names[item] for item in result["ranking"]["tie_break_fields"]
    ]
    for key in ("answer_fields", "checkpoint_fields"):
        for field in result[key]:
            field["name"] = "renamed_" + field["name"]
            field["node_id"] = node_names[field["node_id"]]
            field["column"] = column_names[field["column"]]
    result["necessity_claims"][0]["target_ref"] = role_names["calendar"]
    result["shortcut_hypotheses"][0]["target_ref"] = node_names["aggregate"]
    return result


def test_composition_abstracts_ids_schema_names_contexts_and_literals() -> None:
    first = TaskProgramIR.from_dict(valid_payload())
    second = TaskProgramIR.from_dict(_rename_schema_and_ids(valid_payload()))

    assert composition_fingerprint(first) == composition_fingerprint(second)
    assert instantiated_program_fingerprint(first) != instantiated_program_fingerprint(second)


def test_composition_preserves_semantic_operator_choices() -> None:
    base_payload = valid_payload()
    changed_payload = deepcopy(base_payload)
    aggregation = next(
        item
        for item in changed_payload["nodes"][3]["parameters"]
        if item["name"] == "aggregation"
    )
    aggregation["value"] = "sum"

    base = TaskProgramIR.from_dict(base_payload)
    changed = TaskProgramIR.from_dict(changed_payload)
    assert composition_fingerprint(base) != composition_fingerprint(changed)


def test_composition_alpha_renames_aggregation_outputs_and_scope_columns() -> None:
    base = manual_recruit_holiday_cascade_program()
    renamed_payload = _rename_token(base.to_dict(), "holiday_mean", "festival_average")
    renamed_payload = _rename_token(renamed_payload, "air_store_id", "venue_key")
    renamed_payload = _rename_token(
        renamed_payload, "holiday_difference", "festival_delta"
    )
    renamed_payload = _rename_token(
        renamed_payload, "holiday_uplift_ratio", "festival_ratio"
    )
    renamed = TaskProgramIR.from_dict(renamed_payload)

    assert composition_fingerprint(base) == composition_fingerprint(renamed)
    assert instantiated_program_fingerprint(base) != instantiated_program_fingerprint(renamed)


def test_composition_excludes_claims_but_exact_fingerprint_keeps_them() -> None:
    base = manual_recruit_holiday_cascade_program()
    changed_payload = base.to_dict()
    changed_payload["metamorphic_claims"][0]["claim_type"] = "different_audit_label"
    changed_payload["necessity_claims"][0]["claim_type"] = "different_necessity_label"
    changed_payload["shortcut_hypotheses"][0]["claim_type"] = "different_shortcut_label"
    changed = TaskProgramIR.from_dict(changed_payload)

    assert composition_fingerprint(base) == composition_fingerprint(changed)
    assert instantiated_program_fingerprint(base) != instantiated_program_fingerprint(changed)
    canonical = canonical_composition(base)
    assert not {
        "metamorphic_claims",
        "necessity_claims",
        "shortcut_hypotheses",
    } & set(canonical)


def test_composition_keeps_aggregation_and_scope_pair_semantics() -> None:
    base = manual_recruit_holiday_cascade_program()

    changed_aggregation_payload = base.to_dict()
    aggregation_node = next(
        node
        for node in changed_aggregation_payload["nodes"]
        if node["id"] == "holiday_by_store"
    )
    aggregations = next(
        item for item in aggregation_node["parameters"] if item["name"] == "aggregations"
    )
    aggregations["value"]["holiday_mean"]["function"] = "sum"
    changed_aggregation = TaskProgramIR.from_dict(changed_aggregation_payload)

    changed_scope_payload = base.to_dict()
    scope_node = next(
        node
        for node in changed_scope_payload["nodes"]
        if node["id"] == "selected_store_days"
    )
    scope_pairs = next(
        item for item in scope_node["parameters"] if item["name"] == "scope_pairs"
    )
    scope_pairs["value"][0]["scope_column"] = "holiday_uplift_ratio"
    changed_scope = TaskProgramIR.from_dict(changed_scope_payload)

    assert composition_fingerprint(base) != composition_fingerprint(changed_aggregation)
    assert composition_fingerprint(base) != composition_fingerprint(changed_scope)


def test_fingerprint_prunes_dead_nodes_and_bypasses_obvious_identity() -> None:
    base = TaskProgramIR.from_dict(valid_payload())
    noisy_payload = valid_payload()
    noisy_payload["nodes"].append(
        {
            "id": "unused_branch",
            "op": "FILTER",
            "inputs": [{"kind": "source", "ref": "visits"}],
            "parameters": [],
        }
    )
    noisy_payload["nodes"].insert(
        -1,
        {
            "id": "zero_shift",
            "op": "CALENDAR_SHIFT",
            "inputs": [{"kind": "node", "ref": "aggregate"}],
            "parameters": [
                {
                    "name": "days",
                    "kind": "literal",
                    "value_type": "duration",
                    "value": 0,
                }
            ],
        },
    )
    next(item for item in noisy_payload["nodes"] if item["id"] == "winner")["inputs"][0][
        "ref"
    ] = "zero_shift"
    noisy = TaskProgramIR.from_dict(noisy_payload, validate=False)

    assert composition_fingerprint(noisy) == composition_fingerprint(base)
    with pytest.raises(Exception, match="dead_node|operator_soup_or_noop"):
        noisy.validate()


def test_fingerprint_rejects_program_that_normalizes_to_nothing() -> None:
    payload = valid_payload()
    payload["nodes"] = [
        {
            "id": "zero_shift",
            "op": "CALENDAR_SHIFT",
            "inputs": [{"kind": "source", "ref": "visits"}],
            "parameters": [
                {
                    "name": "days",
                    "kind": "literal",
                    "value_type": "duration",
                    "value": 0,
                }
            ],
        }
    ]
    payload["candidate_contract"]["node_id"] = "zero_shift"
    payload["ranking"]["node_id"] = "zero_shift"
    for field in payload["answer_fields"] + payload["checkpoint_fields"]:
        field["node_id"] = "zero_shift"
    payload["shortcut_hypotheses"] = []
    payload["necessity_claims"] = []
    program = TaskProgramIR.from_dict(payload, validate=False)

    with pytest.raises(FingerprintError, match="no material nodes remain"):
        composition_fingerprint(program)
