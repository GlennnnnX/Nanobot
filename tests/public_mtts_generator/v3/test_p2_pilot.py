from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.llm.client import StructuredCall
from public_mtts_generator.v3.p2_hybrid import deterministic_check, evaluate_one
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


def test_p2_hybrid_status_uses_local_threshold() -> None:
    result = {"run_status": "ok", "final_answer": _answer()}
    passing_scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 1,
        "evidence_support": 1,
        "uncertainty_handling": 1,
    }
    failing_scores = {**passing_scores, "temporal_coherence": 0}

    passing = evaluate_one(_task(), result, client=_FakeClient(passing_scores))
    failing = evaluate_one(_task(), result, client=_FakeClient(failing_scores))

    assert passing["status"] == "pass"
    assert passing["semantic_judge"]["total_score"] == 7
    assert failing["status"] == "fail"
    assert failing["failure_type"] == "semantic_coherence_failure"
    assert failing["semantic_judge"]["failed_dimensions"] == ["temporal_coherence"]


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
