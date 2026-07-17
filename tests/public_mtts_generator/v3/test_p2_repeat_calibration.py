from public_mtts_generator.v3.p2_repeat_calibration import compare_repeats


def _label(task_id: str, factual: str = "verified") -> dict:
    scores = {
        "intent_alignment": 2,
        "metric_operationality": 2,
        "temporal_coherence": 2,
        "evidence_support": 2,
        "uncertainty_handling": 2,
    }
    return {
        "audit_protocol": "blind_source_csv_v1",
        "evidence_checks": ["checked"],
        "factual_evidence_status": factual,
        "rationale": "audited",
        "rubric_status": "pass",
        "scores": scores,
        "strict_contract": "pass",
        "task_id": task_id,
        "total": 10,
    }


def _score(task_id: str, triage: bool, *, audited: bool) -> dict:
    label = _label(task_id)
    return {
        "deterministic": {"status": "pass"},
        "human_audit": label if audited else None,
        "semantic_judge": {"source_blind_triage_pass": triage},
        "status": "pass" if audited and triage else "needs_review" if triage else "fail",
        "task_id": task_id,
    }


def test_compare_repeats_reports_final_and_triage_agreement() -> None:
    labels = [_label("stable"), _label("flip")]
    first = [_score("stable", True, audited=False), _score("flip", False, audited=False)]
    second = [_score("stable", True, audited=True), _score("flip", True, audited=True)]

    rows, aggregate = compare_repeats(first, second, labels)

    assert [row["triage_agree"] for row in rows] == [True, False]
    assert aggregate["triage_agreement"]["rate"] == 0.5
    assert aggregate["exact_final_status_agreement"]["rate"] == 0.5
    assert aggregate["pass_boolean_agreement"]["rate"] == 0.5
    assert aggregate["calibration_gate"] == "fail"


def test_compare_repeats_keeps_partially_verified_as_needs_review() -> None:
    label = _label("partial", factual="partially_verified")
    first = [_score("partial", True, audited=False)]
    second = [_score("partial", True, audited=True)]
    second[0]["human_audit"] = label
    second[0]["status"] = "needs_review"

    rows, aggregate = compare_repeats(first, second, [label])

    assert rows[0]["first_derived_final_status"] == "needs_review"
    assert rows[0]["exact_final_status_agree"] is True
    assert aggregate["calibration_gate"] == "pass"
