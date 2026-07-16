from __future__ import annotations

import argparse

import pytest

from public_mtts_generator.v3.run_generation_ablation import (
    _execution_error_codes,
    _validate_args,
    _validate_critic_payload,
)


def test_valid_critic_covers_all_three_lenses() -> None:
    payload = {
        "proposal_id": "p1",
        "decision": "accept",
        "findings": [
            {
                "critic_role": role,
                "code": "ok",
                "severity": "warning",
                "message": "checked",
            }
            for role in ("semantic", "shortcut", "verification")
        ],
    }

    normalized, errors = _validate_critic_payload(payload, {"program_id": "p1"})

    assert errors == []
    assert normalized == payload


def test_invalid_accept_is_forced_to_repair() -> None:
    payload = {
        "proposal_id": "wrong",
        "decision": "accept",
        "findings": [
            {
                "critic_role": "semantic",
                "code": "semantic_error",
                "severity": "error",
                "message": "broken",
            }
        ],
    }

    normalized, errors = _validate_critic_payload(payload, {"program_id": "p1"})

    assert normalized["proposal_id"] == "p1"
    assert normalized["decision"] == "repair"
    assert "critic_proposal_id_mismatch" in errors
    assert "critic_missing_shortcut_finding" in errors
    assert "critic_missing_verification_finding" in errors
    assert "critic_accepts_error_finding" in errors
    assert normalized["findings"][-1]["code"] == "critic_contract_invalid"


def _valid_args(**overrides: object) -> argparse.Namespace:
    values = {
        "proposal_count": 10,
        "proposal_slot_offset": 0,
        "episodes_per_program": 2,
        "max_repair_rounds": 2,
        "provider": "volcengine",
        "approved_external_provider": "volcengine",
        "external_transfer_approval_id": "user-chat-20260715-recruit-profile-v1",
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_external_transfer_approval_must_match_provider() -> None:
    with pytest.raises(ValueError, match="must exactly match"):
        _validate_args(_valid_args(approved_external_provider="dashscope"))


def test_external_transfer_approval_id_must_be_nonempty() -> None:
    with pytest.raises(ValueError, match="must be non-empty"):
        _validate_args(_valid_args(external_transfer_approval_id="  "))


def test_external_transfer_approval_accepts_matching_provider() -> None:
    _validate_args(_valid_args())


def test_codex_subscription_approval_accepts_matching_provider() -> None:
    _validate_args(
        _valid_args(
            provider="codex_subscription",
            approved_external_provider="codex_subscription",
            external_transfer_approval_id="user-current-turn-gpt-5.6-sol-medium",
        )
    )


def test_proposal_slot_offset_must_be_nonnegative() -> None:
    with pytest.raises(ValueError, match="must be non-negative"):
        _validate_args(_valid_args(proposal_slot_offset=-1))


def test_execution_error_codes_preserve_dual_backend_components() -> None:
    codes = _execution_error_codes(
        [
            {
                "error_type": "GoldValidationError",
                "error": (
                    "dual_backend_mismatch:"
                    "node_relation:final_answer,answer,checkpoints"
                ),
            }
        ]
    )

    assert codes == [
        "dual_backend_node_relation_mismatch",
        "dual_backend_answer_mismatch",
        "dual_backend_checkpoint_mismatch",
    ]


def test_execution_error_codes_distinguish_checkpoint_only_noise() -> None:
    codes = _execution_error_codes(
        [
            {
                "error_type": "GoldValidationError",
                "error": "dual_backend_mismatch:checkpoints",
            }
        ]
    )

    assert codes == ["dual_backend_checkpoint_mismatch"]


def test_execution_error_codes_preserve_allowlisted_repair_details() -> None:
    codes = _execution_error_codes(
        [
            {
                "error_type": "ValueError",
                "error": "relation is missing columns: event_date_air",
            },
            {
                "error_type": "ValueError",
                "error": "candidate finite field is invalid: successor_gap_days",
            },
            {
                "error_type": "ValueError",
                "error": (
                    "binding relation must contain exactly one row: "
                    "n_aligned_store_summary"
                ),
            },
        ]
    )

    assert codes == [
        "missing_relation_columns:event_date_air",
        "declared_column_lineage_error",
        "invalid_candidate_finite_field:successor_gap_days",
        "execution_rejected_valueerror",
        "binding_relation_not_singleton:n_aligned_store_summary",
    ]


def test_execution_error_codes_classify_candidate_type_errors() -> None:
    assert _execution_error_codes(
        [
            {
                "error_type": "TypeError",
                "error": "cannot subtract DatetimeArray from ndarray[object]",
            }
        ]
    ) == ["execution_rejected_typeerror"]
