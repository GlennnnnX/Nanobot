from __future__ import annotations

from typing import Any

from evaluation.analysis.error_taxonomy import classify_errors
from evaluation.scoring.abstention_scorer import score_abstention
from evaluation.scoring.evidence_scorer import score_evidence_protocol
from evaluation.scoring.numeric_scorer import score_numeric_answers
from evaluation.scoring.schema_validator import parse_answer, validate_output_schema
from evaluation.scoring.temporal_scorer import score_temporal_answers


def _gold_section(item: dict[str, Any], key: str) -> Any:
    gold = item.get("gold_answer") or {}
    if isinstance(gold, dict) and key in gold:
        return gold[key]
    return item.get(key)


def _evidence_gold(item: dict[str, Any]) -> dict[str, Any]:
    raw_gold = item.get("gold_answer") or {}
    gold = raw_gold if isinstance(raw_gold, dict) else {}
    evidence = dict(gold.get("evidence") or item.get("evidence") or {})
    for key in (
        "required_tables",
        "required_columns",
        "required_time_windows",
        "denominator",
        "causal_claim_allowed",
        "scope",
    ):
        if key in gold and key not in evidence:
            evidence[key] = gold[key]
        if key in item and key not in evidence:
            evidence[key] = item[key]
    return evidence


def _overall_score(parts: list[float | None]) -> float | None:
    active = [part for part in parts if part is not None]
    if not active:
        return None
    return sum(active) / len(active)


def score_case(
    item: dict[str, Any],
    output: dict[str, Any],
    config_snapshot: dict[str, Any],
) -> dict[str, Any]:
    item_id = item.get("id", item.get("task_id"))
    output_mode = item.get("output_mode") or config_snapshot.get("output_mode", "json")
    final_answer = output.get("agent_final_answer") or ""
    parsed = output.get("agent_parsed_answer")
    if parsed is None:
        parsed = parse_answer(final_answer, output_mode=output_mode).value

    schema = validate_output_schema(
        final_answer,
        item.get("expected_output_schema"),
        output_mode=output_mode,
    )
    numeric = score_numeric_answers(parsed, _gold_section(item, "numeric_answers"))
    temporal = score_temporal_answers(parsed, _gold_section(item, "temporal"))
    abstention = score_abstention(parsed if parsed is not None else final_answer, item.get("gold_answer"))
    evidence = score_evidence_protocol(parsed if parsed is not None else final_answer, _evidence_gold(item))

    parts: list[float | None] = []
    if item.get("expected_output_schema"):
        parts.append(1.0 if schema["schema_pass"] else 0.0)
    parts.append(numeric["numeric_score"])
    parts.append(temporal["temporal_score"])
    if abstention["should_abstain"] or abstention["did_abstain"]:
        parts.append(1.0 if abstention["abstention_pass"] else 0.0)
    score = _overall_score(parts)

    validation: dict[str, Any] = {
        "id": item_id,
        "run_id": output.get("run_id"),
        "track": item.get("track", item.get("tier")),
        "source": item.get("source", item.get("source_prompt_id")),
        "task_family": item.get("task_family"),
        "difficulty": item.get("difficulty"),
        "required_skills": item.get("required_skills", item.get("skill_tags", [])),
        "expected_failure_modes": item.get("expected_failure_modes", item.get("failure_modes", [])),
        "schema": schema,
        "numeric": numeric,
        "temporal": temporal,
        "abstention": abstention,
        "evidence": evidence,
        "score": score,
    }
    tags, short_reason = classify_errors(output, validation)
    validation["error_tags"] = tags
    validation["short_reason"] = short_reason
    if output.get("error") or "final_answer_missing" in tags:
        overall = "fail"
    elif score is not None and score >= 0.999 and not tags:
        overall = "pass"
    elif score is not None and score >= 0.5:
        overall = "partial"
    elif score is None and not tags:
        overall = "pass"
    else:
        overall = "fail"
    validation["overall_status"] = overall
    return validation
