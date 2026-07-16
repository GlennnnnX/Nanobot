from __future__ import annotations

import pytest

from public_mtts_generator.v3.llm.schema import task_program_tool_schema
from public_mtts_generator.v3.models import (
    OUTPUT_VALUE_TYPES,
    ProgramValidationError,
    TaskProgramIR,
)


def valid_payload() -> dict:
    return {
        "protocol_version": "generator_v3_experimental_v1",
        "program_id": "recruit-program-001",
        "source_roles": [
            {
                "role": "visits",
                "required_columns": ["store_id", "visit_date", "visitors"],
                "entity_keys": ["store_id"],
                "temporal_axis": {"column": "visit_date", "grain": "day"},
            },
            {
                "role": "stores",
                "required_columns": ["store_id", "genre"],
                "entity_keys": ["store_id"],
            },
            {
                "role": "calendar",
                "required_columns": ["calendar_date", "holiday_flag"],
                "entity_keys": [],
                "temporal_axis": {"column": "calendar_date", "grain": "day"},
            },
        ],
        "nodes": [
            {
                "id": "filter_visits",
                "op": "FILTER",
                "inputs": [{"kind": "source", "ref": "visits"}],
                "parameters": [
                    {
                        "name": "window_start",
                        "kind": "context",
                        "value_type": "date",
                        "value": "window_start",
                    }
                ],
            },
            {
                "id": "join_stores",
                "op": "KEY_JOIN",
                "inputs": [
                    {"kind": "node", "ref": "filter_visits"},
                    {"kind": "source", "ref": "stores"},
                ],
                "parameters": [
                    {
                        "name": "left_keys",
                        "kind": "columns",
                        "value_type": "identifier",
                        "value": ["store_id"],
                    },
                    {
                        "name": "right_keys",
                        "kind": "columns",
                        "value_type": "identifier",
                        "value": ["store_id"],
                    },
                ],
            },
            {
                "id": "join_calendar",
                "op": "KEY_JOIN",
                "inputs": [
                    {"kind": "node", "ref": "join_stores"},
                    {"kind": "source", "ref": "calendar", "dependency": "scope"},
                ],
                "parameters": [
                    {
                        "name": "left_keys",
                        "kind": "columns",
                        "value_type": "identifier",
                        "value": ["visit_date"],
                    },
                    {
                        "name": "right_keys",
                        "kind": "columns",
                        "value_type": "identifier",
                        "value": ["calendar_date"],
                    },
                ],
            },
            {
                "id": "aggregate",
                "op": "GROUP_AGG",
                "inputs": [{"kind": "node", "ref": "join_calendar"}],
                "parameters": [
                    {
                        "name": "group_by",
                        "kind": "columns",
                        "value_type": "identifier",
                        "value": ["genre", "holiday_flag"],
                    },
                    {
                        "name": "measure",
                        "kind": "column",
                        "value_type": "identifier",
                        "value": "visitors",
                    },
                    {
                        "name": "aggregation",
                        "kind": "semantic",
                        "value_type": "aggregation",
                        "value": "mean",
                    },
                ],
            },
            {
                "id": "winner",
                "op": "SELECT_TOP",
                "inputs": [{"kind": "node", "ref": "aggregate"}],
                "parameters": [
                    {
                        "name": "count",
                        "kind": "literal",
                        "value_type": "integer",
                        "value": 1,
                    }
                ],
            },
        ],
        "context_search": {
            "max_contexts": 24,
            "selection_policy": "canonical_hash",
            "parameters": [
                {
                    "name": "window_start",
                    "value_type": "date",
                    "values": ["2016-04-01", "2016-06-01"],
                }
            ],
        },
        "candidate_contract": {
            "node_id": "aggregate",
            "minimum_count": 2,
            "finite_fields": ["mean_visitors"],
        },
        "ranking": {
            "node_id": "aggregate",
            "score_fields": ["mean_visitors"],
            "directions": ["desc"],
            "tie_break_fields": ["genre"],
        },
        "answer_fields": [
            {
                "name": "winning_genre",
                "node_id": "winner",
                "column": "genre",
                "value_type": "string",
            },
            {
                "name": "mean_visitors",
                "node_id": "winner",
                "column": "mean_visitors",
                "value_type": "number",
            },
        ],
        "checkpoint_fields": [
            {
                "name": "candidate_count",
                "node_id": "aggregate",
                "column": "candidate_count",
                "value_type": "integer",
            }
        ],
        "metamorphic_claims": [
            {
                "claim_type": "row_order_invariant",
                "target_kind": "program",
                "parameters": [],
            }
        ],
        "necessity_claims": [
            {
                "claim_type": "answer_influence",
                "target_kind": "source",
                "target_ref": "calendar",
                "parameters": [],
            }
        ],
        "shortcut_hypotheses": [
            {
                "claim_type": "single_table_groupby",
                "target_kind": "node",
                "target_ref": "aggregate",
                "parameters": [],
            }
        ],
        "rationale": "A compact three-table temporal composition.",
    }


def test_closed_schema_round_trip_and_deep_immutability() -> None:
    payload = valid_payload()
    program = TaskProgramIR.from_dict(payload)

    payload["nodes"][0]["parameters"][0]["value"] = "mutated"
    assert program.nodes[0].parameters[0].to_dict()["value"] == "window_start"
    assert TaskProgramIR.from_dict(program.to_dict()) == program

    bad = program.to_dict()
    bad["unexpected"] = True
    with pytest.raises(ValueError, match="unknown fields: unexpected"):
        TaskProgramIR.from_dict(bad)


def test_validation_rejects_dead_nodes_noops_and_bad_refs() -> None:
    dead = valid_payload()
    dead["nodes"].append(
        {
            "id": "dead",
            "op": "FILTER",
            "inputs": [{"kind": "source", "ref": "visits"}],
            "parameters": [],
        }
    )
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(dead)
    assert "dead_node:dead" in exc_info.value.errors

    noop = valid_payload()
    noop["nodes"][0]["parameters"] = [
        {
            "name": "predicate",
            "kind": "semantic",
            "value_type": "predicate",
            "value": "always_true",
        }
    ]
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(noop)
    assert "operator_soup_or_noop:filter_visits" in exc_info.value.errors

    bad_context = valid_payload()
    bad_context["nodes"][0]["parameters"][0]["value"] = "missing_context"
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(bad_context)
    assert any(item.startswith("unknown_context_parameter") for item in exc_info.value.errors)


def test_validation_rejects_cycle_and_unsupported_primitive() -> None:
    cyclic = valid_payload()
    cyclic["nodes"][0]["inputs"] = [{"kind": "node", "ref": "winner"}]
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(cyclic)
    assert "cyclic_program" in exc_info.value.errors

    unsupported = valid_payload()
    unsupported["nodes"][0]["op"] = "EXECUTE_PYTHON"
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(unsupported)
    assert "unsupported_primitive:filter_visits:EXECUTE_PYTHON" in exc_info.value.errors


def test_output_bindings_are_small_unique_and_closed_typed() -> None:
    too_few = valid_payload()
    too_few["answer_fields"] = too_few["answer_fields"][:1]
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(too_few)
    assert "answer_field_count_must_be_2_to_5" in exc_info.value.errors

    too_many = valid_payload()
    prototype = too_many["answer_fields"][0]
    too_many["answer_fields"] = [
        {**prototype, "name": f"field_{index}", "column": f"column_{index}"}
        for index in range(6)
    ]
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(too_many)
    assert "answer_field_count_must_be_2_to_5" in exc_info.value.errors

    duplicate = valid_payload()
    duplicate["checkpoint_fields"][0]["name"] = duplicate["answer_fields"][0]["name"]
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(duplicate)
    assert "duplicate_binding_name:winning_genre" in exc_info.value.errors

    unsupported = valid_payload()
    unsupported["answer_fields"][0]["value_type"] = "json"
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(unsupported)
    assert "unsupported_output_value_type:winning_genre:json" in exc_info.value.errors

    schema = task_program_tool_schema()
    binding_schema = schema["properties"]["answer_fields"]
    assert binding_schema["minItems"] == 2
    assert binding_schema["maxItems"] == 5
    assert set(binding_schema["items"]["properties"]["value_type"]["enum"]) == set(
        OUTPUT_VALUE_TYPES
    )

    nonfinite = valid_payload()
    nonfinite["nodes"][-1]["parameters"][0]["value"] = float("nan")
    with pytest.raises(ProgramValidationError) as exc_info:
        TaskProgramIR.from_dict(nonfinite)
    assert any(item.startswith("nonfinite_parameter_value") for item in exc_info.value.errors)


def test_task_program_tool_schema_declares_items_for_every_array() -> None:
    schema = task_program_tool_schema()
    missing: list[str] = []

    def visit(value: object, path: str) -> None:
        if isinstance(value, dict):
            if value.get("type") == "array" and "items" not in value:
                missing.append(path)
            for key, child in value.items():
                visit(child, f"{path}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")

    visit(schema, "schema")
    assert missing == []
