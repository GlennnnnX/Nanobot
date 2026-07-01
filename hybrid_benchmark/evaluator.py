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
    matches = list(_FINAL_ANSWER_PREFIX_RE.finditer(stdout))
    if not matches:
        return stdout.strip()
    return stdout[matches[-1].end() :].strip()


def _answer_text(result: dict[str, Any]) -> str:
    final_answer = result.get("final_answer")
    if isinstance(final_answer, str) and final_answer.strip():
        return final_answer.strip()
    return _final_answer_payload(str(result.get("stdout", "")).strip())


def _normalize_option_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value).strip().lower())


def _matched_multiple_choice_option(text: str, options: list[Any]) -> str | None:
    normalized_text = _normalize_option_text(text).strip(" .。:：")
    matches = [
        _normalize_option_text(option)
        for option in options
        if _normalize_option_text(option) == normalized_text
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _question_type(task: dict[str, Any]) -> str:
    return _normalize_option_text((task.get("input_context") or {}).get("question_type"))


def _score_multiple_choice_free_form(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    input_context = task.get("input_context") or {}
    options = input_context.get("options") or []
    if _question_type(task) not in {"multiple-choice", "multiple_choice"} or not isinstance(options, list):
        return None

    observed = _matched_multiple_choice_option(answer_text, options)
    expected = _normalize_option_text(_gold_value(task.get("gold_answer")))
    if observed is None or not expected:
        return None
    if observed == expected:
        return {
            "task_id": task.get("task_id"),
            "status": "pass",
            "reason": "multiple-choice option matched",
        }
    return {
        "task_id": task.get("task_id"),
        "status": "fail",
        "reason": "multiple-choice option mismatch",
    }


def _score_scalar_answer(task: dict[str, Any], answer_text: str) -> dict[str, Any] | None:
    expected = _gold_value(task.get("gold_answer"))
    if expected is None or isinstance(expected, (dict, list, tuple)):
        return None
    normalized_expected = _normalize_option_text(expected)
    normalized_answer = _normalize_option_text(answer_text).strip(" .。:：")
    if not normalized_expected or not normalized_answer:
        return None
    try:
        expected_number = float(expected)
    except (TypeError, ValueError):
        expected_number = None
    observed_number_match = _NUMBER_RE.fullmatch(normalized_answer)
    if expected_number is not None and observed_number_match is not None:
        observed_number = float(normalized_answer)
        tolerance = float(task.get("validation", {}).get("numeric_tolerance", 1e-6))
        if abs(observed_number - expected_number) <= tolerance:
            return {"task_id": task.get("task_id"), "status": "pass", "reason": "scalar numeric matched"}
    if normalized_answer == normalized_expected:
        return {"task_id": task.get("task_id"), "status": "pass", "reason": "scalar answer matched"}
    return None


def _flatten_interval_values(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, dict):
        terms: list[str] = []
        for item in value.values():
            terms.extend(_flatten_interval_values(item))
        return terms
    if isinstance(value, (list, tuple)):
        terms = []
        for item in value:
            terms.extend(_flatten_interval_values(item))
        return terms
    text = str(value).strip()
    return [text] if text else []


def _interval_terms(task: dict[str, Any]) -> list[str]:
    terms = _flatten_interval_values(task.get("gold_answer"))
    for evidence in task.get("gold_evidence") or []:
        if isinstance(evidence, dict):
            terms.extend(_flatten_interval_values(evidence.get("value")))
        else:
            terms.extend(_flatten_interval_values(evidence))
    return sorted({term for term in terms if term})


def _normalize_sql(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(str(item) for item in value)
    return re.sub(r"\s+", " ", str(value).strip().rstrip(";").lower())


def _gold_sql_candidates(task: dict[str, Any]) -> list[str]:
    candidates: list[str] = []
    for key in ("gold_answer", "gold_program"):
        value = task.get(key)
        if not value:
            continue
        if isinstance(value, list):
            candidates.extend(str(item) for item in value if str(item).strip())
        else:
            candidates.append(str(value))
    return [_normalize_sql(candidate) for candidate in candidates if _normalize_sql(candidate)]


def evaluate_one(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    contract = task.get("answer_contract", "unknown")
    answer_text = _answer_text(result)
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
        observed = _first_number(answer_text)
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
            json.loads(answer_text)
        except json.JSONDecodeError:
            return {
                "task_id": task_id,
                "status": "fail",
                "reason": "final answer is not raw JSON",
            }
        return {"task_id": task_id, "status": "pass", "reason": "raw JSON parsed"}

    if contract == "ranked_list":
        expected = _top_expected_item(task.get("gold_answer"))
        if expected is not None and str(expected).lower() in answer_text.lower():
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
        terms = [term.lower() for term in _interval_terms(task)]
        if terms and all(term in answer_text.lower() for term in terms):
            return {
                "task_id": task_id,
                "status": "pass",
                "reason": "interval evidence matched",
            }
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "interval evidence not fully matched",
        }

    if contract == "sql":
        observed_sql = _normalize_sql(answer_text)
        candidates = _gold_sql_candidates(task)
        if candidates and observed_sql in candidates:
            return {"task_id": task_id, "status": "pass", "reason": "sql normalized exact match"}
        return {
            "task_id": task_id,
            "status": "needs_review",
            "reason": "sql execution evaluator not wired",
        }

    if contract == "free_form":
        multiple_choice_score = _score_multiple_choice_free_form(task, answer_text)
        if multiple_choice_score is not None:
            return multiple_choice_score
        scalar_score = _score_scalar_answer(task, answer_text)
        if scalar_score is not None:
            return scalar_score

    return {
        "task_id": task_id,
        "status": "needs_review",
        "reason": "free-form heuristic review",
    }
