from __future__ import annotations

import json
import re
from typing import Any


_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_FINAL_ANSWER_PREFIX_RE = re.compile(
    r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_`~]*"
)


def _first_number(text: str) -> float | None:
    match = _NUMBER_RE.search(text)
    return float(match.group(0)) if match else None


def _gold_value(gold_answer: Any) -> Any:
    if isinstance(gold_answer, dict) and "value" in gold_answer:
        return gold_answer["value"]
    return gold_answer


def _top_expected_item(gold_answer: Any) -> Any:
    expected = _gold_value(gold_answer)
    if isinstance(expected, (list, tuple)):
        return expected[0] if expected else None
    return expected


def _final_answer_payload(stdout: str) -> str:
    match = _FINAL_ANSWER_PREFIX_RE.search(stdout)
    if match is None:
        return stdout.strip()
    return stdout[match.end() :].strip()


def evaluate_one(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    contract = task.get("answer_contract", "unknown")
    stdout = str(result.get("stdout", "")).strip()
    task_id = task.get("task_id")
    run_status = result.get("run_status")
    if run_status and run_status != "ok":
        run_error = str(result.get("run_error") or run_status)
        return {
            "task_id": task_id,
            "status": "fail",
            "reason": f"runner failed: {run_error}",
        }

    if contract == "numeric":
        observed = _first_number(stdout)
        expected_raw = _gold_value(task.get("gold_answer"))
        tolerance = float(task.get("validation", {}).get("numeric_tolerance", 0.0))
        try:
            expected = float(expected_raw)
        except (TypeError, ValueError):
            return {
                "task_id": task_id,
                "status": "fail",
                "reason": "gold_answer is not numeric",
            }
        if observed is not None and abs(observed - expected) <= tolerance:
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "numeric within tolerance",
            }
        return {
            "task_id": task_id,
            "status": "fail",
            "reason": "numeric outside tolerance",
        }

    if contract == "raw_json":
        try:
            json.loads(_final_answer_payload(stdout))
        except json.JSONDecodeError:
            return {
                "task_id": task_id,
                "status": "fail",
                "reason": "stdout is not raw JSON",
            }
        return {"task_id": task_id, "status": "pass", "reason": "raw JSON parsed"}

    if contract == "ranked_list":
        expected = _top_expected_item(task.get("gold_answer"))
        if expected is not None and str(expected).lower() in stdout.lower():
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "top expected item found",
            }
        return {
            "task_id": task_id,
            "status": "fail",
            "reason": "top expected item missing",
        }

    if contract == "interval":
        evidence = task.get("gold_evidence") or []
        terms = [str(item).strip().lower() for item in evidence[:2] if str(item).strip()]
        if terms and all(term in stdout.lower() for term in terms):
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "interval evidence matched",
            }
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "interval scorer needs source-specific windows",
        }

    if contract == "sql":
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "sql execution evaluator not wired",
        }

    return {
        "task_id": task_id,
        "status": "needs_review",
        "reason": "free-form heuristic review",
    }
