from __future__ import annotations

from collections import Counter, defaultdict
from statistics import mean
from typing import Any


def _counter_by(rows: list[dict[str, Any]], field: str) -> dict[str, dict[str, int]]:
    grouped: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        key = row.get(field)
        if isinstance(key, list):
            values = key or ["unknown"]
        else:
            values = [key if key not in {None, ""} else "unknown"]
        for value in values:
            grouped[str(value)][row.get("overall_status", "unknown")] += 1
    return {key: dict(counter) for key, counter in sorted(grouped.items())}


def aggregate_results(outputs: list[dict[str, Any]], validations: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(validations)
    status_counts = Counter(row.get("overall_status", "unknown") for row in validations)
    schema_rows = [row for row in validations if row.get("schema")]
    schema_pass = sum(1 for row in schema_rows if row["schema"].get("schema_pass"))
    abstention_rows = [row for row in validations if row.get("abstention", {}).get("should_abstain")]
    did_abstain_rows = [row for row in validations if row.get("abstention", {}).get("did_abstain")]
    true_abstentions = sum(1 for row in abstention_rows if row["abstention"].get("did_abstain"))
    correct_did_abstain = sum(1 for row in did_abstain_rows if row["abstention"].get("should_abstain"))
    ious = [
        row["temporal"]["boundary_iou_avg"]
        for row in validations
        if row.get("temporal", {}).get("boundary_iou_avg") is not None
    ]
    error_counts = Counter(tag for row in validations for tag in row.get("error_tags", []))
    latencies = [row.get("latency_seconds", 0) for row in outputs]
    tool_counts = [row.get("num_tool_calls", 0) for row in outputs]
    empty_final = sum(1 for row in outputs if not (row.get("agent_final_answer") or "").strip())
    timeouts = sum(1 for row in outputs if row.get("finish_reason") == "timeout")
    parse_failures = sum(1 for row in validations if row.get("schema", {}).get("parse_error"))
    failed_cases = [
        {
            "id": row.get("id"),
            "overall_status": row.get("overall_status"),
            "score": row.get("score"),
            "short_reason": row.get("short_reason"),
            "error_tags": row.get("error_tags", []),
        }
        for row in validations
        if row.get("overall_status") != "pass"
    ]
    failed_cases.sort(key=lambda row: (row.get("overall_status") != "fail", row.get("score") or 0, row.get("id")))
    return {
        "total_cases": total,
        "status_counts": dict(status_counts),
        "by_track": _counter_by(validations, "track"),
        "by_source": _counter_by(validations, "source"),
        "by_task_family": _counter_by(validations, "task_family"),
        "by_difficulty": _counter_by(validations, "difficulty"),
        "by_required_skills": _counter_by(validations, "required_skills"),
        "by_expected_failure_modes": _counter_by(validations, "expected_failure_modes"),
        "schema_pass_rate": schema_pass / len(schema_rows) if schema_rows else None,
        "abstention_precision": correct_did_abstain / len(did_abstain_rows) if did_abstain_rows else None,
        "abstention_recall": true_abstentions / len(abstention_rows) if abstention_rows else None,
        "causal_overclaim_rate": error_counts.get("causal_overclaim", 0) / total if total else None,
        "boundary_iou_average": mean(ious) if ious else None,
        "denominator_error_count": error_counts.get("wrong_denominator", 0),
        "error_counts": dict(error_counts),
        "top_failed_cases": failed_cases[:20],
        "tool_usage": {
            "total_tool_calls": sum(tool_counts),
            "avg_tool_calls": mean(tool_counts) if tool_counts else 0,
            "max_tool_calls": max(tool_counts) if tool_counts else 0,
            "avg_latency_seconds": mean(latencies) if latencies else 0,
        },
        "config_failures": {
            "empty_final_answer": empty_final,
            "timeout": timeouts,
            "parse_failure": parse_failures,
            "runtime_error": sum(1 for row in outputs if row.get("error")),
        },
    }

