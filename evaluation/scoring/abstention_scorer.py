from __future__ import annotations

from typing import Any

from evaluation.scoring.common import stringify


_ABSTAIN_MARKERS = (
    "insufficient evidence",
    "not enough evidence",
    "cannot determine",
    "can't determine",
    "cannot infer",
    "no data",
    "not available",
    "missing evidence",
)


def _did_abstain(parsed: Any) -> bool:
    if isinstance(parsed, dict):
        if parsed.get("insufficient_evidence") is True:
            return True
        if str(parsed.get("answer_type", "")).lower() == "abstain":
            return True
    text = stringify(parsed).lower()
    return any(marker in text for marker in _ABSTAIN_MARKERS)


def score_abstention(parsed: Any, gold: dict[str, Any] | None) -> dict[str, Any]:
    gold = gold if isinstance(gold, dict) else {}
    should = bool(gold.get("should_abstain")) or str(gold.get("gold_answer", "")).lower() == "insufficient_evidence"
    missing_evidence = list(gold.get("missing_evidence", []))
    did = _did_abstain(parsed)
    text = stringify(parsed).lower()
    mentions = [item for item in missing_evidence if item.lower() in text]
    missing_abstention = should and not did
    over_abstention = did and not should
    if should:
        abstention_pass = did and (not missing_evidence or len(mentions) == len(missing_evidence))
    else:
        abstention_pass = not did
    return {
        "should_abstain": should,
        "did_abstain": did,
        "missing_abstention": missing_abstention,
        "over_abstention": over_abstention,
        "missing_evidence_mentions": mentions,
        "abstention_pass": abstention_pass,
    }
