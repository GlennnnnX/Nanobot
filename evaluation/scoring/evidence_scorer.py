from __future__ import annotations

import re
from typing import Any

from evaluation.scoring.common import stringify


def _mentioned(text: str, expected: list[str]) -> list[str]:
    low = text.lower()
    return [item for item in expected if item.lower() in low]


def score_evidence_protocol(answer: Any, gold: dict[str, Any] | None) -> dict[str, Any]:
    gold = gold or {}
    text = stringify(answer)
    low = text.lower()
    required_tables = list(gold.get("required_tables", []))
    required_columns = list(gold.get("required_columns", []))
    required_windows = list(gold.get("required_time_windows", []))
    mentioned_tables = _mentioned(text, required_tables)
    mentioned_columns = _mentioned(text, required_columns)
    mentioned_windows = _mentioned(text, required_windows)

    definitive_patterns = [
        r"\bdefinitively caused\b",
        r"\bdefinitely caused\b",
        r"\bproves?\b.{0,40}\bcaused\b",
        r"\bcaused by\b",
    ]
    hedged = any(marker in low for marker in ("most likely", "consistent with", "associated with", "suggests"))
    causal_overclaim = False
    if gold.get("causal_claim_allowed") is False:
        causal_overclaim = any(re.search(pattern, low) for pattern in definitive_patterns) and not hedged

    denominator = str(gold.get("denominator", "")).lower()
    wrong_denominator = False
    if denominator:
        wrong_denominator = denominator not in low
        if "average error_rate" in low or "averaging error_rate" in low:
            wrong_denominator = True

    rule_scope_leakage = False
    if gold.get("scope") == "segment" and "global average" in low:
        rule_scope_leakage = True
    if (
        "low-coverage" in low
        and "slo" in low
        and not any(marker in low for marker in ("exclude", "excludes", "excluded"))
    ):
        rule_scope_leakage = True

    boundary_inflation = False
    if any(marker in low for marker in ("leading signal", "recovery tail")) and "main incident" in low:
        boundary_inflation = True

    return {
        "mentioned_tables": mentioned_tables,
        "missing_tables": [item for item in required_tables if item not in mentioned_tables],
        "mentioned_columns": mentioned_columns,
        "missing_columns": [item for item in required_columns if item not in mentioned_columns],
        "mentioned_time_windows": mentioned_windows,
        "missing_time_windows": [item for item in required_windows if item not in mentioned_windows],
        "causal_overclaim": causal_overclaim,
        "wrong_denominator": wrong_denominator,
        "rule_scope_leakage": rule_scope_leakage,
        "boundary_inflation": boundary_inflation,
        "needs_human_review": bool(
            causal_overclaim or wrong_denominator or rule_scope_leakage or boundary_inflation
        ),
    }
