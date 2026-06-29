from __future__ import annotations

import math
import re
from typing import Any

from evaluation.scoring.common import get_path, stringify


_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _as_number(value: Any, *, expected: float | int, normalize_percentage: bool) -> float | None:
    had_percent = False
    if isinstance(value, str):
        had_percent = "%" in value
        match = _NUMBER_RE.search(value.replace(",", ""))
        if not match:
            return None
        number = float(match.group(0))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        text = stringify(value)
        match = _NUMBER_RE.search(text.replace(",", ""))
        if not match:
            return None
        number = float(match.group(0))

    if normalize_percentage:
        if had_percent:
            number /= 100.0
        elif abs(expected) <= 1 and abs(number) > 1:
            number /= 100.0
        elif abs(expected) > 1 and abs(number) <= 1:
            number *= 100.0
    return number


def _is_pass(actual: float, expected: float, spec: dict[str, Any]) -> bool:
    if "absolute_tolerance" in spec:
        return abs(actual - expected) <= float(spec["absolute_tolerance"])
    if "relative_tolerance" in spec:
        if expected == 0:
            return actual == 0
        return abs(actual - expected) / abs(expected) <= float(spec["relative_tolerance"])
    if spec.get("exact", True):
        return math.isclose(actual, expected, rel_tol=0, abs_tol=0)
    return False


def score_numeric_answers(parsed: Any, gold_specs: list[dict[str, Any]] | None) -> dict[str, Any]:
    specs = gold_specs or []
    details: list[dict[str, Any]] = []
    passed = 0
    partial = 0
    for spec in specs:
        expected = spec.get("expected")
        actual_raw = get_path(parsed, spec.get("path")) if spec.get("path") else parsed
        actual = _as_number(
            actual_raw,
            expected=float(expected),
            normalize_percentage=bool(spec.get("normalize_percentage", False)),
        )
        status = "fail"
        if actual is not None:
            if spec.get("integer_count"):
                diff = abs(round(actual) - int(expected))
                if diff == 0:
                    status = "pass"
                    passed += 1
                elif diff == 1:
                    status = "partial"
                    partial += 1
            elif _is_pass(actual, float(expected), spec):
                status = "pass"
                passed += 1
        details.append(
            {
                "name": spec.get("name", spec.get("path", "numeric")),
                "expected": expected,
                "actual": actual,
                "status": status,
                "path": spec.get("path"),
            }
        )
    total = len(specs)
    score = (passed + 0.5 * partial) / total if total else None
    return {
        "numeric_total": total,
        "numeric_pass": passed,
        "numeric_partial": partial,
        "numeric_score": score,
        "details": details,
    }

