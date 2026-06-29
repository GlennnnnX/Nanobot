from __future__ import annotations

from typing import Any


def _fmt_rate(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%"


def _fmt_float(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.3f}"


def _status_table(title: str, grouped: dict[str, dict[str, int]]) -> list[str]:
    lines = [f"## {title}", "", "| group | pass | partial | fail | total |", "|---|---:|---:|---:|---:|"]
    if not grouped:
        lines.append("| n/a | 0 | 0 | 0 | 0 |")
        lines.append("")
        return lines
    for key, counts in grouped.items():
        passed = counts.get("pass", 0)
        partial = counts.get("partial", 0)
        failed = counts.get("fail", 0)
        lines.append(f"| {key} | {passed} | {partial} | {failed} | {passed + partial + failed} |")
    lines.append("")
    return lines


def build_summary_report(run_id: str, config_snapshot: dict[str, Any], aggregate: dict[str, Any]) -> str:
    status = aggregate["status_counts"]
    total = aggregate["total_cases"]
    lines = [
        f"# Nanobot Evaluation Summary: {run_id}",
        "",
        "## Run Config",
        "",
        f"- provider/model: `{config_snapshot.get('provider')}` / `{config_snapshot.get('model')}`",
        f"- output_mode: `{config_snapshot.get('output_mode')}`",
        f"- force_final_json: `{config_snapshot.get('force_final_json')}`",
        f"- skill_profile: `{config_snapshot.get('skill_profile')}`",
        f"- maxTokens: `{config_snapshot.get('maxTokens')}`",
        f"- reasoningEffort: `{config_snapshot.get('reasoningEffort')}`",
        "",
        "## Overall",
        "",
        f"- cases: {total}",
        f"- pass/partial/fail: {status.get('pass', 0)} / {status.get('partial', 0)} / {status.get('fail', 0)}",
        f"- schema pass rate: {_fmt_rate(aggregate.get('schema_pass_rate'))}",
        f"- abstention precision/recall: {_fmt_rate(aggregate.get('abstention_precision'))} / {_fmt_rate(aggregate.get('abstention_recall'))}",
        f"- causal overclaim rate: {_fmt_rate(aggregate.get('causal_overclaim_rate'))}",
        f"- boundary IoU average: {_fmt_float(aggregate.get('boundary_iou_average'))}",
        f"- denominator error count: {aggregate.get('denominator_error_count', 0)}",
        "",
    ]
    lines.extend(_status_table("By Track", aggregate.get("by_track", {})))
    lines.extend(_status_table("By Source", aggregate.get("by_source", {})))
    lines.extend(_status_table("By Task Family", aggregate.get("by_task_family", {})))
    lines.extend(_status_table("By Difficulty", aggregate.get("by_difficulty", {})))
    lines.extend(_status_table("By Required Skills", aggregate.get("by_required_skills", {})))
    lines.extend(_status_table("By Expected Failure Modes", aggregate.get("by_expected_failure_modes", {})))

    lines.extend(["## Failure Modes", ""])
    error_counts = aggregate.get("error_counts", {})
    if error_counts:
        for tag, count in sorted(error_counts.items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"- {tag}: {count}")
    else:
        lines.append("- none")
    lines.append("")

    lines.extend(["## Tool Usage", ""])
    usage = aggregate.get("tool_usage", {})
    lines.append(f"- total tool calls: {usage.get('total_tool_calls', 0)}")
    lines.append(f"- avg tool calls: {_fmt_float(usage.get('avg_tool_calls'))}")
    lines.append(f"- max tool calls: {usage.get('max_tool_calls', 0)}")
    lines.append(f"- avg latency seconds: {_fmt_float(usage.get('avg_latency_seconds'))}")
    lines.append("")

    lines.extend(["## Config Failure Statistics", ""])
    failures = aggregate.get("config_failures", {})
    for key in ("empty_final_answer", "timeout", "parse_failure", "runtime_error"):
        lines.append(f"- {key}: {failures.get(key, 0)}")
    lines.append("")

    lines.extend(["## Top Failed Cases", ""])
    failed = aggregate.get("top_failed_cases", [])
    if not failed:
        lines.append("- none")
    else:
        for row in failed:
            tags = ",".join(row.get("error_tags", [])) or "none"
            score = row.get("score")
            score_text = "n/a" if score is None else f"{score:.2f}"
            lines.append(
                f"- `{row.get('id')}` status={row.get('overall_status')} score={score_text} "
                f"reason={row.get('short_reason')} tags={tags}"
            )
    lines.append("")
    lines.append("Trace note: reports include only trace paths/summaries and visible tool-call metadata, not hidden chain-of-thought.")
    return "\n".join(lines) + "\n"

