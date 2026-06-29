from __future__ import annotations

from typing import Any


ERROR_TAGS = [
    "wrong_table_or_column",
    "wrong_temporal_scope",
    "wrong_denominator",
    "rule_scope_leakage",
    "causal_overclaim",
    "driver_ranking_error",
    "boundary_inflation",
    "missing_abstention",
    "over_abstention",
    "schema_violation",
    "tool_misuse",
    "final_answer_missing",
]


def classify_errors(output: dict[str, Any], validation: dict[str, Any]) -> tuple[list[str], str]:
    tags: list[str] = []
    answer = (output.get("agent_final_answer") or "").strip()
    error = output.get("error")
    schema = validation.get("schema", {})
    temporal = validation.get("temporal", {})
    abstention = validation.get("abstention", {})
    evidence = validation.get("evidence", {})
    numeric = validation.get("numeric", {})

    if not answer:
        tags.append("final_answer_missing")
    if error:
        if "timeout" in str(error).lower():
            tags.append("tool_misuse")
        if not answer:
            tags.append("final_answer_missing")
    if not schema.get("schema_pass", True):
        tags.append("schema_violation")
    if temporal.get("temporal_score") is not None and temporal.get("temporal_score", 0) < 1:
        tags.append("wrong_temporal_scope")
    if temporal.get("boundary_iou_avg") is not None and temporal.get("boundary_iou_avg", 1) < 0.7:
        tags.append("boundary_inflation")
    if abstention.get("missing_abstention"):
        tags.append("missing_abstention")
    if abstention.get("over_abstention"):
        tags.append("over_abstention")
    if evidence.get("missing_tables") or evidence.get("missing_columns"):
        tags.append("wrong_table_or_column")
    if evidence.get("wrong_denominator"):
        tags.append("wrong_denominator")
    if evidence.get("rule_scope_leakage"):
        tags.append("rule_scope_leakage")
    if evidence.get("causal_overclaim"):
        tags.append("causal_overclaim")
    if evidence.get("boundary_inflation"):
        tags.append("boundary_inflation")
    if (
        numeric.get("numeric_total", 0)
        and numeric.get("numeric_score") == 0
        and "wrong_denominator" not in tags
    ):
        tags.append("tool_misuse")

    ordered = [tag for tag in ERROR_TAGS if tag in set(tags)]
    if not ordered:
        return [], "ok"
    reason_map = {
        "final_answer_missing": "empty final answer",
        "schema_violation": "schema contract failed",
        "missing_abstention": "should have abstained",
        "over_abstention": "abstained when evidence was sufficient",
        "wrong_denominator": "denominator/proportion rule issue",
        "wrong_temporal_scope": "temporal scope or boundary issue",
        "causal_overclaim": "overstated causality",
        "wrong_table_or_column": "missing required table/column evidence",
        "boundary_inflation": "incident boundary likely inflated",
        "rule_scope_leakage": "rule applied outside intended scope",
        "tool_misuse": "runtime/tool/config failure signal",
    }
    return ordered, reason_map.get(ordered[0], ordered[0])
