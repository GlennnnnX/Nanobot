from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any


def _table(title: str, rows: list[tuple[str, int]]) -> list[str]:
    lines = [f"## {title}", "", "| name | count |", "|---|---:|"]
    if rows:
        for name, count in rows:
            lines.append(f"| {name} | {count} |")
    else:
        lines.append("| none | 0 |")
    lines.append("")
    return lines


def build_summary_markdown(
    *,
    source_counts: dict[str, int],
    skipped_sources: dict[str, str],
    tasks: list[dict[str, Any]],
    canonical_paths: dict[str, str],
    pool_path: str,
) -> str:
    track_counts = Counter(task["track"] for task in tasks)
    skill_counts = Counter(tag for task in tasks for tag in task.get("skill_tags", []))
    failure_counts = Counter(mode for task in tasks for mode in task.get("failure_modes", []))
    contract_counts = Counter(task["answer_contract"] for task in tasks)
    external_pending = sum(
        1 for task in tasks if task.get("validation", {}).get("external_evaluator_pending") is True
    )

    lines = [
        "# Benchmark Pool Summary",
        "",
        f"- build_timestamp_utc: `{datetime.now(timezone.utc).isoformat()}`",
        f"- total_tasks: `{len(tasks)}`",
        f"- merged_pool: `{pool_path}`",
        f"- external_evaluator_pending: `{external_pending}`",
        "",
    ]
    lines.extend(_table("Source Counts", sorted(source_counts.items())))
    lines.extend(["## Skipped Sources", ""])
    if skipped_sources:
        for source, reason in sorted(skipped_sources.items()):
            lines.append(f"- `{source}`: {reason}")
    else:
        lines.append("- none")
    lines.append("")
    lines.extend(_table("Track Counts", sorted(track_counts.items())))
    lines.extend(_table("Skill Tag Coverage", sorted(skill_counts.items())))
    lines.extend(_table("Failure Mode Coverage", sorted(failure_counts.items())))
    lines.extend(_table("Answer Contract Counts", sorted(contract_counts.items())))
    lines.extend(["## Canonical Files", ""])
    if canonical_paths:
        for source, path in sorted(canonical_paths.items()):
            lines.append(f"- `{source}`: `{path}`")
    else:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)
