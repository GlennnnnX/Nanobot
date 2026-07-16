from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
from pathlib import Path
from typing import Any


DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def score_result(result: dict[str, Any], gold: dict[str, Any]) -> dict[str, Any]:
    failures: list[dict[str, Any]] = []
    components = {
        "runner": {"status": "pass"},
        "parse": {"status": "pass"},
        "schema": {"status": "pass"},
        "answer": {"status": "pass"},
    }
    if result.get("run_status") != "ok" or result.get("returncode") != 0:
        components["runner"] = {"status": "fail"}
        failures.append(
            {
                "component": "runner",
                "failure_type": "runner_invalid",
                "reason": str(result.get("run_error") or "nonzero runner status"),
            }
        )

    observed: dict[str, Any] | None = None
    raw_answer = result.get("final_answer")
    if not isinstance(raw_answer, str):
        components["parse"] = {"status": "fail"}
        failures.append(
            {
                "component": "parse",
                "failure_type": "missing_final_answer",
                "reason": "runner did not return a final_answer string",
            }
        )
    else:
        try:
            parsed = json.loads(raw_answer, parse_constant=_reject_constant)
            if not isinstance(parsed, dict):
                raise TypeError("final answer must be a JSON object")
            observed = parsed
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            components["parse"] = {"status": "fail"}
            failures.append(
                {
                    "component": "parse",
                    "failure_type": "not_raw_json",
                    "reason": str(exc),
                }
            )

    expected = gold["gold_answer"]
    field_specs = gold["scoring"]["fields"]
    if observed is not None:
        expected_keys = set(expected)
        observed_keys = set(observed)
        if expected_keys != observed_keys:
            components["schema"] = {"status": "fail"}
            failures.append(
                {
                    "component": "schema",
                    "failure_type": "schema_mismatch",
                    "reason": (
                        f"missing={sorted(expected_keys - observed_keys)} "
                        f"extra={sorted(observed_keys - expected_keys)}"
                    ),
                }
            )
        for field in sorted(expected_keys & observed_keys):
            specification = field_specs[field]
            value_type = specification["value_type"]
            actual = observed[field]
            target = expected[field]
            type_reason = _field_type_error(actual, value_type=value_type)
            if type_reason is not None:
                components["schema"] = {"status": "fail"}
                failures.append(
                    {
                        "component": "schema",
                        "failure_type": "type_mismatch",
                        "path": field,
                        "reason": type_reason,
                    }
                )
                continue
            reason = _field_mismatch(
                actual,
                target,
                value_type=value_type,
                absolute_tolerance=float(specification.get("absolute_tolerance", 0)),
            )
            if reason is not None:
                components["answer"] = {"status": "fail"}
                failures.append(
                    {
                        "component": "answer",
                        "failure_type": (
                            "numeric_mismatch"
                            if value_type in {"number", "integer"}
                            else "answer_mismatch"
                        ),
                        "path": field,
                        "reason": reason,
                    }
                )

    strict_pass = not failures
    reasoning_failure = (
        components["runner"]["status"] == "pass"
        and components["parse"]["status"] == "pass"
        and components["schema"]["status"] == "pass"
        and components["answer"]["status"] == "fail"
    )
    return {
        "task_id": gold["task_id"],
        "status": "pass" if strict_pass else "fail",
        "strict_pass": strict_pass,
        "screened_hardness": "reasoning_error" if reasoning_failure else "not_established",
        "components": components,
        "failure_types": list(dict.fromkeys(item["failure_type"] for item in failures)),
        "failures": failures,
        "observed_answer": observed,
        "expected_answer": expected,
    }


def score_files(
    results_path: Path,
    gold_path: Path,
    *,
    selected_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    results = _read_jsonl(results_path)
    gold_rows = _read_jsonl(gold_path)
    results_by_id = _index_unique(results, side="result")
    gold_by_id = _index_unique(gold_rows, side="gold")
    if selected_ids is not None:
        unknown = sorted(selected_ids - set(gold_by_id))
        if unknown:
            raise ValueError(f"unknown selected task_id: {','.join(unknown)}")
        gold_by_id = {
            task_id: gold
            for task_id, gold in gold_by_id.items()
            if task_id in selected_ids
        }
    scores = []
    for gold in gold_by_id.values():
        result = results_by_id.get(gold["task_id"])
        if result is None:
            result = {
                "task_id": gold["task_id"],
                "run_status": "missing",
                "returncode": None,
                "run_error": "missing result row",
            }
        scores.append(score_result(result, gold))
    return scores


def summary(scores: list[dict[str, Any]]) -> dict[str, Any]:
    strict_pass = sum(bool(item["strict_pass"]) for item in scores)
    reasoning_errors = sum(
        item["screened_hardness"] == "reasoning_error" for item in scores
    )
    invalid_or_control = len(scores) - strict_pass - reasoning_errors
    failures: dict[str, int] = {}
    for score in scores:
        for failure_type in score["failure_types"]:
            failures[failure_type] = failures.get(failure_type, 0) + 1
    return {
        "task_count": len(scores),
        "strict_pass": strict_pass,
        "screened_reasoning_errors": reasoning_errors,
        "invalid_or_control_failures": invalid_or_control,
        "failure_type_counts": dict(sorted(failures.items())),
        "interpretation": (
            "One-attempt screened_hardness only; this is not stable-hard evidence."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--ids", help="Comma-separated task_ids to score.")
    args = parser.parse_args()
    selected_ids = None
    if args.ids is not None:
        selected_ids = {item.strip() for item in args.ids.split(",") if item.strip()}
        if not selected_ids:
            parser.error("--ids must contain at least one task_id")
    scores = score_files(args.results, args.gold, selected_ids=selected_ids)
    _write_jsonl(args.out, scores)
    summary_path = args.summary or args.out.with_name("screening_summary.json")
    summary_path.write_text(
        json.dumps(summary(scores), ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary(scores), ensure_ascii=False, sort_keys=True))
    return 0


def _field_mismatch(
    actual: Any,
    expected: Any,
    *,
    value_type: str,
    absolute_tolerance: float,
) -> str | None:
    if value_type == "number":
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return f"expected finite number {expected!r}, observed {actual!r}"
        if not math.isfinite(float(actual)):
            return f"observed non-finite number {actual!r}"
        if abs(float(actual) - float(expected)) > absolute_tolerance:
            return f"expected {expected!r} +/- {absolute_tolerance}, observed {actual!r}"
        return None
    if value_type == "integer":
        if isinstance(actual, bool) or not isinstance(actual, int):
            return f"expected integer {expected!r}, observed {actual!r}"
    if value_type == "date" and (
        not isinstance(actual, str) or DATE_PATTERN.fullmatch(actual) is None
    ):
        return f"expected YYYY-MM-DD {expected!r}, observed {actual!r}"
    if actual != expected:
        return f"expected {expected!r}, observed {actual!r}"
    return None


def _field_type_error(actual: Any, *, value_type: str) -> str | None:
    if value_type == "number":
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return f"expected number, observed {type(actual).__name__}"
        if not math.isfinite(float(actual)):
            return "number must be finite"
        return None
    if value_type == "integer":
        if isinstance(actual, bool) or not isinstance(actual, int):
            return f"expected integer, observed {type(actual).__name__}"
        return None
    if value_type == "boolean":
        return None if isinstance(actual, bool) else f"expected boolean, observed {type(actual).__name__}"
    if not isinstance(actual, str):
        return f"expected string, observed {type(actual).__name__}"
    if value_type == "identifier" and not actual:
        return "identifier must be non-empty"
    if value_type == "date":
        if DATE_PATTERN.fullmatch(actual) is None:
            return "expected YYYY-MM-DD string"
        try:
            if dt.date.fromisoformat(actual).isoformat() != actual:
                return "expected canonical YYYY-MM-DD string"
        except ValueError:
            return "expected valid YYYY-MM-DD string"
    if value_type == "timestamp":
        candidate = actual[:-1] + "+00:00" if actual.endswith("Z") else actual
        try:
            dt.datetime.fromisoformat(candidate)
        except ValueError:
            return "expected ISO-8601 timestamp string"
    return None


def _index_unique(rows: list[dict[str, Any]], *, side: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"{side} row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = row
    return indexed


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON numeric constant: {value}")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line, parse_constant=_reject_constant))
            except (json.JSONDecodeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
    return rows


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(
                json.dumps(
                    row,
                    ensure_ascii=False,
                    allow_nan=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n"
            )


__all__ = ["score_files", "score_result", "summary"]


if __name__ == "__main__":
    raise SystemExit(main())
