from __future__ import annotations

from copy import deepcopy

import pytest

from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.models import TaskProgramIR
from public_mtts_generator.v3.semantics import (
    SemanticValidationError,
    validate_executable_program,
)


def _valid_payload() -> dict:
    return deepcopy(manual_recruit_holiday_cascade_program().to_dict())


def _semantic_errors(payload: dict, *, frozen: bool = False) -> tuple[str, ...]:
    program = TaskProgramIR.from_dict(payload)
    with pytest.raises(SemanticValidationError) as exc_info:
        validate_executable_program(program, require_frozen_context=frozen)
    return exc_info.value.errors


def test_frozen_context_domains_ignore_order_but_reject_duplicate_padding() -> None:
    reordered = _valid_payload()
    for parameter in reordered["context_search"]["parameters"]:
        parameter["values"].reverse()
    validate_executable_program(
        TaskProgramIR.from_dict(reordered), require_frozen_context=True
    )

    duplicated = _valid_payload()
    window_start = next(
        item
        for item in duplicated["context_search"]["parameters"]
        if item["name"] == "window_start"
    )
    window_start["values"].append(window_start["values"][0])
    errors = _semantic_errors(duplicated, frozen=True)
    assert "drifted_frozen_context_domain:window_start" in errors


def test_semantics_rejects_fake_scope_and_unused_context() -> None:
    fake_scope = _valid_payload()
    join = next(node for node in fake_scope["nodes"] if node["id"] == "visits_with_store")
    join["inputs"][1]["dependency"] = "scope"
    errors = _semantic_errors(fake_scope)
    assert "unsupported_scope_edge:visits_with_store:1" in errors

    unused_context = _valid_payload()
    genre_filter = next(
        node for node in unused_context["nodes"] if node["id"] == "genre_visits"
    )
    genre_value = next(
        item for item in genre_filter["parameters"] if item["name"] == "value"
    )
    genre_value.update(kind="literal", value="Dining bar")
    errors = _semantic_errors(unused_context)
    assert "unused_context_parameters:genre" in errors


def test_semantics_rejects_ranking_and_candidate_contract_mismatch() -> None:
    ranking_mismatch = _valid_payload()
    ranking_mismatch["ranking"]["directions"] = ["asc"]
    errors = _semantic_errors(ranking_mismatch)
    assert "ranking_directions_disagree_with_select_top" in errors

    candidate_mismatch = _valid_payload()
    candidate_mismatch["candidate_contract"]["node_id"] = "selected_store"
    errors = _semantic_errors(candidate_mismatch)
    assert "candidate_node_must_feed_final_select_top" in errors


def test_semantics_rejects_checkpoint_only_operator_branch() -> None:
    payload = _valid_payload()
    payload["nodes"].append(
        {
            "id": "checkpoint_only",
            "op": "FILTER",
            "inputs": [{"kind": "node", "ref": "daily", "dependency": "data"}],
            "parameters": [
                {
                    "name": "mode",
                    "kind": "semantic",
                    "value_type": "string",
                    "value": "predicate",
                },
                {
                    "name": "column",
                    "kind": "column",
                    "value_type": "string",
                    "value": "holiday_flg",
                },
                {
                    "name": "predicate",
                    "kind": "semantic",
                    "value_type": "predicate",
                    "value": "eq",
                },
                {
                    "name": "value",
                    "kind": "literal",
                    "value_type": "integer",
                    "value": 0,
                },
            ],
        }
    )
    payload["checkpoint_fields"].append(
        {
            "name": "irrelevant_holiday_flag",
            "node_id": "checkpoint_only",
            "column": "holiday_flg",
            "value_type": "integer",
        }
    )

    errors = _semantic_errors(payload)
    assert "checkpoint_only_branch:checkpoint_only" in errors
