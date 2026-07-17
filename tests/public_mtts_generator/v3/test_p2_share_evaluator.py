import json

from public_mtts_generator.v3.p2_hybrid import (
    EVALUATOR_CONTRACT as CORE_CONTRACT,
    EVALUATOR_CONTRACT_SHA256 as CORE_CONTRACT_SHA256,
)
from public_mtts_generator.v3.p2_share_evaluator import (
    EVALUATOR_CONTRACT,
    EVALUATOR_CONTRACT_SHA256,
    finalize,
    prepare,
)


def _task(task_id: str = "task-1") -> dict:
    return {
        "task_id": task_id,
        "question": "Analyze the supplied tables.",
        "input_files": ["inputs/recruit/visits.csv"],
        "answer_contract": "raw_json",
        "expected_output_schema": {"type": "object"},
    }


def _answer() -> str:
    return json.dumps(
        {
            "decision": "Choose store A.",
            "metric_definition": "Rank total visitors by store.",
            "temporal_scope": "Use 2017-01-01 inclusive to 2017-02-01 exclusive.",
            "evidence": ["A has 10 visitors.", "B has 8 visitors."],
            "uncertainties": ["Missing days may affect the ranking."],
        }
    )


def _response(request_id: str) -> dict:
    return {
        "request_id": request_id,
        "scores": {
            "intent_alignment": 2,
            "metric_operationality": 2,
            "temporal_coherence": 1,
            "evidence_support": 2,
            "uncertainty_handling": 1,
        },
        "rationale": "The analysis is operational and internally supported.",
    }


def _audit() -> dict:
    scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 1,
        "evidence_support": 2,
        "uncertainty_handling": 1,
    }
    return {
        "task_id": "task-1",
        "strict_contract": "pass",
        "scores": scores,
        "total": sum(scores.values()),
        "rubric_status": "pass",
        "factual_evidence_status": "verified",
        "rationale": "Checked against the source CSV.",
        "evidence_checks": ["Recomputed totals for A and B."],
        "audit_protocol": "blind_source_csv_v1",
    }


def test_share_contract_exactly_matches_frozen_core_contract() -> None:
    assert EVALUATOR_CONTRACT == CORE_CONTRACT
    assert EVALUATOR_CONTRACT_SHA256 == CORE_CONTRACT_SHA256


def test_prepare_and_finalize_require_human_audit_for_final_pass() -> None:
    deterministic, requests = prepare(
        [_task()], [{"task_id": "task-1", "final_answer": _answer()}]
    )
    responses = [_response(request["request_id"]) for request in requests]

    triage = finalize(deterministic, responses)
    audited = finalize(deterministic, responses, [_audit()])

    assert len(requests) == 3
    assert triage[0]["status"] == "needs_review"
    assert triage[0]["semantic_judge"]["source_blind_triage_pass"] is True
    assert audited[0]["status"] == "pass"


def test_invalid_output_does_not_create_llm_requests() -> None:
    deterministic, requests = prepare(
        [_task()], [{"task_id": "task-1", "final_answer": "not json"}]
    )

    scores = finalize(deterministic, [])

    assert requests == []
    assert scores[0]["status"] == "fail"
    assert scores[0]["failure_type"] == "schema_mismatch"
