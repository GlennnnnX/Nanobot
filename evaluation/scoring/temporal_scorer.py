from __future__ import annotations

from typing import Any

from evaluation.scoring.common import get_path, parse_datetime


def _seconds_between(left: str, right: str) -> float:
    return abs((parse_datetime(left) - parse_datetime(right)).total_seconds())


def _interval_iou(a_start: str, a_end: str, b_start: str, b_end: str) -> float:
    a0 = parse_datetime(a_start)
    a1 = parse_datetime(a_end)
    b0 = parse_datetime(b_start)
    b1 = parse_datetime(b_end)
    if a1 < a0:
        a0, a1 = a1, a0
    if b1 < b0:
        b0, b1 = b1, b0
    intersection = max(0.0, (min(a1, b1) - max(a0, b0)).total_seconds())
    union = max((max(a1, b1) - min(a0, b0)).total_seconds(), 0.0)
    if union == 0:
        return 1.0 if intersection == 0 else 0.0
    return intersection / union


def _state_machine_start(spec: dict[str, Any]) -> str | None:
    threshold = float(spec["threshold"])
    consecutive = int(spec.get("consecutive", 1))
    comparator = spec.get("comparator", ">=")
    count = 0
    for sample in spec.get("samples", []):
        value = float(sample["value"])
        active = value >= threshold if comparator == ">=" else value > threshold
        if active:
            count += 1
            if count >= consecutive:
                return str(sample["timestamp"])
        else:
            count = 0
    return None


def score_temporal_answers(parsed: Any, gold: dict[str, Any] | None) -> dict[str, Any]:
    gold = gold or {}
    timestamp_details = []
    timestamp_pass = 0
    for spec in gold.get("timestamps", []):
        actual = get_path(parsed, spec.get("path"))
        expected = spec.get("expected")
        tolerance = float(spec.get("tolerance_seconds", 0))
        ok = actual is not None and expected is not None and _seconds_between(str(actual), str(expected)) <= tolerance
        timestamp_pass += int(ok)
        timestamp_details.append({"name": spec.get("name"), "expected": expected, "actual": actual, "pass": ok})

    interval_details = []
    interval_pass = 0
    ious: list[float] = []
    for spec in gold.get("intervals", []) + gold.get("windows", []):
        actual = get_path(parsed, spec.get("path"))
        if isinstance(actual, dict):
            actual_start = actual.get("start") or actual.get("start_time")
            actual_end = actual.get("end") or actual.get("end_time")
        elif isinstance(actual, list) and len(actual) >= 2:
            actual_start, actual_end = actual[0], actual[1]
        else:
            actual_start = actual_end = None
        if actual_start and actual_end:
            iou = _interval_iou(
                str(actual_start),
                str(actual_end),
                str(spec.get("expected_start")),
                str(spec.get("expected_end")),
            )
        else:
            iou = 0.0
        ok = iou >= float(spec.get("iou_threshold", 0.8))
        interval_pass += int(ok)
        ious.append(iou)
        interval_details.append({"name": spec.get("name"), "iou": iou, "pass": ok})

    state_machine_details = []
    state_machine_pass = 0
    for spec in gold.get("state_machines", []):
        expected = spec.get("expected_start") or _state_machine_start(spec)
        actual = get_path(parsed, spec.get("path"))
        tolerance = float(spec.get("tolerance_seconds", 0))
        ok = actual is not None and expected is not None and _seconds_between(str(actual), str(expected)) <= tolerance
        state_machine_pass += int(ok)
        state_machine_details.append(
            {"name": spec.get("name"), "expected_start": expected, "actual": actual, "pass": ok}
        )

    total = len(timestamp_details) + len(interval_details) + len(state_machine_details)
    passed = timestamp_pass + interval_pass + state_machine_pass
    return {
        "timestamp_total": len(timestamp_details),
        "timestamp_pass": timestamp_pass,
        "interval_total": len(interval_details),
        "interval_pass": interval_pass,
        "state_machine_total": len(state_machine_details),
        "state_machine_pass": state_machine_pass,
        "boundary_iou_avg": sum(ious) / len(ious) if ious else None,
        "temporal_score": passed / total if total else None,
        "timestamp_details": timestamp_details,
        "interval_details": interval_details,
        "state_machine_details": state_machine_details,
    }

