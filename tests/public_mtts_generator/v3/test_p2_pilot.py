from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import pytest

from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.llm.client import StructuredCall
from public_mtts_generator.v3.models import TaskProgramIR
from public_mtts_generator.v3.p2_calibration import calibrate
from public_mtts_generator.v3.p2_hybrid import (
    EVALUATOR_CONTRACT,
    EVALUATOR_CONTRACT_SHA256,
    deterministic_check,
    evaluate_one,
)
from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v3.semantics import ALLOWED_SOURCE_COLUMNS
import public_mtts_generator.v3.p2_intent as p2_intent


def _task() -> dict[str, Any]:
    return {
        "task_id": "p2-test",
        "question": "Choose and justify a defensible business analysis.",
        "expected_output_schema": p2_intent.OUTPUT_SCHEMA,
    }


def _answer() -> str:
    return (
        '{"decision":"Choose store A because its response is strongest.",'
        '"metric_definition":"Rank stores by visit change after booking activity.",'
        '"temporal_scope":"Use 2026-01-01 inclusive through 2026-02-01 exclusive; '
        'compare the first two later visit dates.",'
        '"evidence":["Store A changed by 20 visitors.",'
        '"The comparison store changed by 5 visitors."],'
        '"uncertainties":["Another response horizon could change the ranking."]}'
    )


@dataclass
class _FakeClient:
    scores: dict[str, int]

    def manifest_metadata(self) -> dict[str, Any]:
        return {"provider": "fake", "model": "fake"}

    def call(self, **kwargs: Any) -> StructuredCall:
        assert kwargs["temperature"] == 0.0
        return StructuredCall(
            arguments={"scores": self.scores, "rationale": "Concise rationale."},
            request_sha256="1" * 64,
            response_sha256="2" * 64,
            model="fake",
            usage={},
            attempts=1,
            duration_seconds=0.1,
        )


class _SequenceFakeClient:
    def __init__(self, scores: list[dict[str, int]]) -> None:
        self.scores = list(scores)

    def manifest_metadata(self) -> dict[str, Any]:
        return {"provider": "fake", "model": "fake"}

    def call(self, **kwargs: Any) -> StructuredCall:
        return _FakeClient(self.scores.pop(0)).call(**kwargs)


def test_intent_renderer_hides_prescribed_analysis_contract(monkeypatch: Any) -> None:
    monkeypatch.setattr(
        p2_intent,
        "business_objective",
        lambda program, context: "Find a defensible strongest demand response.",
    )
    text = p2_intent.render_intent_only(
        manual_recruit_holiday_cascade_program(),
        {
            "window_start": "2016-04-01",
            "window_end": "2016-06-01",
            "genre": "Dining bar",
        },
    )

    assert "Business intent:" in text
    assert "does not prescribe a metric formula" in text
    assert "Metric contract:" not in text
    assert "Decision target:" not in text
    assert "SELECT_TOP" not in text
    assert "node_id" not in text
    assert list(p2_intent.OUTPUT_SCHEMA["required"]) == list(p2_intent.OUTPUT_FIELDS)


def _generic_program(*, canaries: bool = False) -> TaskProgramIR:
    payload = deepcopy(manual_recruit_holiday_cascade_program().to_dict())
    for node in payload["nodes"]:
        if node["op"] == "CALENDAR_SHIFT":
            for parameter in node["parameters"]:
                if parameter["name"] == "days":
                    parameter["value"] += 1
                    break
            break
    if canaries:
        payload["program_id"] = "CANARY_PROGRAM"
        payload["rationale"] = "CANARY_RATIONALE join successor pipeline"
        for index, binding in enumerate(payload["answer_fields"]):
            binding["name"] = f"CANARY_ANSWER_{index}"
        for index, binding in enumerate(payload["checkpoint_fields"]):
            binding["name"] = f"CANARY_CHECKPOINT_{index}"
        payload["source_roles"].reverse()
        for source in payload["source_roles"]:
            source["required_columns"] = list(ALLOWED_SOURCE_COLUMNS[source["role"]])
    return TaskProgramIR.from_dict(payload)


def test_generic_intent_renderer_uses_only_audited_coarse_projection() -> None:
    context = {
        "window_start": "2016-04-01",
        "window_end": "2016-06-01",
        "genre": "Dining bar",
    }
    base = p2_intent.render_intent_only(_generic_program(), context)
    canary = p2_intent.render_intent_only(_generic_program(canaries=True), context)

    assert base == canary
    assert p2_intent.RENDER_CONTRACT == "intent_only_feasibility_v3_bounded_execution"
    assert "Business intent:" in base
    assert "columns air_store_id, genre, area_name, latitude, longitude" in base
    assert "CANARY" not in base
    intent_line = next(
        line for line in base.splitlines() if line.startswith("Business intent:")
    )
    for forbidden in (
        "join",
        "successor",
        "pipeline",
        "checkpoint",
    ):
        assert forbidden not in intent_line
    assert "Metric contract:" not in base
    assert "Decision target:" not in base
    assert "within 480 seconds and at most 60 tool calls" in base
    assert "remaining limitations under `uncertainties`" in base


def test_generic_intent_renderer_fails_closed_on_invalid_context() -> None:
    context = {
        "window_start": "2016-04-01",
        "window_end": "2016-06-01",
        "genre": "not-a-declared-genre",
    }

    with pytest.raises(
        p2_intent.CompactRenderError, match="p2_context_outside_domain: genre"
    ):
        p2_intent.render_intent_only(_generic_program(), context)


def test_p2_materializer_rejects_duplicate_agent_surfaces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = {
        "window_start": "2016-04-01",
        "window_end": "2016-06-01",
        "genre": "Dining bar",
    }
    program = manual_recruit_holiday_cascade_program().to_dict()
    agents = [
        {
            "task_id": task_id,
            "input_context": {"context": context},
            "input_files": ["inputs/recruit/visits.csv"],
        }
        for task_id in ("duplicate-a", "duplicate-b")
    ]
    gold = [
        {
            "task_id": task_id,
            "gold_program": {"task_program_ir": program, "context": context},
            "scoring": {},
            "provenance": {},
            "validation": {},
        }
        for task_id in ("duplicate-a", "duplicate-b")
    ]
    monkeypatch.setattr(p2_intent, "assert_agent_safe_task", lambda row: None)
    monkeypatch.setattr(p2_intent, "assert_gold_safe_row", lambda row: None)
    monkeypatch.setattr(
        p2_intent, "render_intent_only", lambda program, context: "same question"
    )

    with pytest.raises(
        p2_intent.CompactRenderError,
        match="p2_duplicate_agent_surface: duplicate-a,duplicate-b",
    ):
        p2_intent.materialize_p2_slice(
            agents,
            gold,
            task_ids=["duplicate-a", "duplicate-b"],
        )


def test_p2_deterministic_contract_rejects_bad_evidence_count() -> None:
    result = {"run_status": "ok", "final_answer": _answer()}
    assert deterministic_check(_task(), result)["status"] == "pass"

    result["final_answer"] = _answer().replace(
        '["Store A changed by 20 visitors.","The comparison store changed by 5 visitors."]',
        '["Only one observation."]',
    )
    checked = deterministic_check(_task(), result)
    assert checked["status"] == "invalid_output"
    assert checked["failure_type"] == "evidence_count"


def test_p2_evaluator_contract_binds_all_admission_layers() -> None:
    assert EVALUATOR_CONTRACT_SHA256 == canonical_sha256(EVALUATOR_CONTRACT)
    assert EVALUATOR_CONTRACT["deterministic"]["required_list_fields"] == {
        "evidence": {"minimum": 2, "maximum": 6},
        "uncertainties": {"minimum": 1, "maximum": 4},
    }
    assert EVALUATOR_CONTRACT["semantic_triage"]["minimum_total"] == 8
    assert EVALUATOR_CONTRACT["semantic_triage"]["replicates_per_answer"] == 3
    assert EVALUATOR_CONTRACT["semantic_triage"]["aggregation"] == (
        "per_dimension_median_then_threshold"
    )
    assert EVALUATOR_CONTRACT["semantic_triage"][
        "final_pass_allowed_without_human_audit"
    ] is False
    assert EVALUATOR_CONTRACT["human_audit"]["minimum_total"] == 7
    assert EVALUATOR_CONTRACT["human_audit"][
        "final_pass_factual_status"
    ] == "verified"


def test_p2_hybrid_status_uses_local_threshold() -> None:
    result = {"run_status": "ok", "final_answer": _answer()}
    passing_scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 2,
        "evidence_support": 2,
        "uncertainty_handling": 1,
    }
    failing_scores = {**passing_scores, "temporal_coherence": 0}

    passing = evaluate_one(_task(), result, client=_FakeClient(passing_scores))
    failing = evaluate_one(_task(), result, client=_FakeClient(failing_scores))

    assert passing["status"] == "needs_review"
    assert passing["failure_type"] == "factual_evidence_unverified"
    assert passing["semantic_judge"]["total_score"] == 9
    assert len(passing["semantic_judge"]["replicates"]) == 3
    assert failing["status"] == "fail"
    assert failing["failure_type"] == "semantic_coherence_failure"
    assert failing["semantic_judge"]["failed_dimensions"] == ["temporal_coherence"]


def test_p2_hybrid_median_ignores_one_judge_outlier() -> None:
    passing = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 2,
        "evidence_support": 2,
        "uncertainty_handling": 1,
    }
    outlier = {name: 0 for name in passing}

    scored = evaluate_one(
        _task(),
        {"run_status": "ok", "final_answer": _answer()},
        client=_SequenceFakeClient([passing, outlier, passing]),
    )

    assert scored["status"] == "needs_review"
    assert scored["semantic_judge"]["scores"] == passing
    assert [
        replicate["scores"] for replicate in scored["semantic_judge"]["replicates"]
    ] == [passing, outlier, passing]


def _human_audit(
    *, factual_status: str = "verified", rubric_status: str = "pass"
) -> dict[str, Any]:
    scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 2,
        "evidence_support": 2 if rubric_status == "pass" else 0,
        "uncertainty_handling": 2,
    }
    return {
        "task_id": "p2-test",
        "strict_contract": "pass",
        "scores": scores,
        "total": sum(scores.values()),
        "rubric_status": rubric_status,
        "factual_evidence_status": factual_status,
        "rationale": "Independent source-data audit.",
        "evidence_checks": ["Recomputed the declared ranking across eligible candidates."],
        "audit_protocol": "blind_source_csv_v1",
    }


def test_p2_hybrid_human_audit_controls_final_admission() -> None:
    scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 2,
        "evidence_support": 2,
        "uncertainty_handling": 2,
    }
    result = {"run_status": "ok", "final_answer": _answer()}

    verified = evaluate_one(
        _task(), result, client=_FakeClient(scores), human_audit=_human_audit()
    )
    partial = evaluate_one(
        _task(),
        result,
        client=_FakeClient(scores),
        human_audit=_human_audit(factual_status="partially_verified"),
    )
    contradicted = evaluate_one(
        _task(),
        result,
        client=_FakeClient(scores),
        human_audit=_human_audit(factual_status="contradicted"),
    )

    assert verified["status"] == "pass"
    assert partial["status"] == "needs_review"
    assert partial["failure_type"] == "factual_evidence_not_verified"
    assert contradicted["status"] == "fail"
    assert contradicted["failure_type"] == "factual_evidence_contradicted"


def test_p2_hybrid_rejects_human_contract_disagreement() -> None:
    audit = _human_audit()
    audit["strict_contract"] = "fail"
    scores = audit["scores"]

    try:
        evaluate_one(
            _task(),
            {"run_status": "ok", "final_answer": _answer()},
            client=_FakeClient(scores),
            human_audit=audit,
        )
    except ValueError as exc:
        assert "strict_contract disagrees" in str(exc)
    else:
        raise AssertionError("expected contract disagreement to fail closed")


def test_p2_runner_failure_never_calls_judge() -> None:
    result = {"run_status": "failed", "run_error": "timeout", "final_answer": ""}
    score = evaluate_one(
        _task(),
        result,
        client=_FakeClient(
            {
                "intent_alignment": 2,
                "metric_operationality": 2,
                "temporal_coherence": 2,
                "evidence_support": 2,
                "uncertainty_handling": 2,
            }
        ),
    )

    assert score["status"] == "fail"
    assert score["failure_type"] == "timeout"
    assert score["semantic_judge"] is None


def test_p2_posthoc_calibration_counts_v1_false_positives() -> None:
    labels = [
        _human_audit(factual_status="partially_verified", rubric_status="fail"),
        {**_human_audit(factual_status="contradicted", rubric_status="fail"), "task_id": "p2-other"},
    ]
    scores = [
        {"task_id": "p2-test", "status": "pass", "deterministic": {"status": "pass"}},
        {"task_id": "p2-other", "status": "pass", "deterministic": {"status": "pass"}},
    ]

    rows, aggregate = calibrate(scores, labels)

    assert [row["confusion_cell"] for row in rows] == ["false_positive"] * 2
    assert aggregate["confusion"] == {
        "true_positive": 0,
        "false_positive": 2,
        "true_negative": 0,
        "false_negative": 0,
    }
    assert aggregate["v1_pass_precision"] == 0.0
    assert aggregate["calibration_gate"] == "fail"
