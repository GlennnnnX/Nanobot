from __future__ import annotations

from public_mtts_generator.v3.run_generation_ablation import (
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
