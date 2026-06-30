from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any


DEFAULT_EXCLUDED_SOURCES = ("private_telecom", "ts_skill")


def build_stratified_plan(
    tasks: list[dict[str, Any]],
    *,
    per_source: int,
    include_sources: list[str] | None = None,
    exclude_sources: list[str] | None = None,
) -> dict[str, Any]:
    if per_source <= 0:
        raise ValueError("per_source must be positive")

    excluded = set(DEFAULT_EXCLUDED_SOURCES if exclude_sources is None else exclude_sources)
    included = set(include_sources or [])
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    source_order: list[str] = []
    skipped_counts: Counter[str] = Counter()

    for task in tasks:
        source = str(task.get("source", "unknown"))
        if included and source not in included:
            skipped_counts[source] += 1
            continue
        if source in excluded:
            skipped_counts[source] += 1
            continue
        if source not in by_source:
            source_order.append(source)
        by_source[source].append(task)

    selected: list[dict[str, Any]] = []
    for source in source_order:
        selected.extend(by_source[source][:per_source])

    source_counts = Counter(str(task["source"]) for task in selected)
    selected_ids = [str(task["task_id"]) for task in selected]
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_per_source": per_source,
        "total_selected": len(selected_ids),
        "selected_ids": selected_ids,
        "source_counts": dict(sorted(source_counts.items())),
        "source_order": source_order,
        "included_sources": sorted(included),
        "excluded_sources": sorted(excluded),
        "skipped_counts": dict(sorted(skipped_counts.items())),
    }


def build_plan_markdown(plan: dict[str, Any]) -> str:
    lines = [
        "# Stratified Baseline Plan",
        "",
        f"- generated_at_utc: `{plan['generated_at_utc']}`",
        f"- target_per_source: `{plan['target_per_source']}`",
        f"- total_selected: `{plan['total_selected']}`",
        f"- excluded_sources: `{', '.join(plan['excluded_sources']) or 'none'}`",
        "",
        "## Source Counts",
        "",
        "| source | count |",
        "|---|---:|",
    ]
    for source, count in plan["source_counts"].items():
        lines.append(f"| {source} | {count} |")

    lines.extend(
        [
            "",
            "## Runner Command",
            "",
            "```bash",
            "IDS=$(paste -sd, baseline_ids.txt)",
            "python3 -m hybrid_benchmark.scripts.run_nanobot_pool \\",
            "  --pool outputs/benchmark_pool/benchmark_pool.jsonl \\",
            "  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \\",
            "  --workspace outputs/benchmark_pool/baseline_workspace \\",
            "  --out outputs/benchmark_pool/baseline_results.jsonl \\",
            '  --ids "$IDS" \\',
            "  --timeout-s 240",
            "```",
            "",
            "## Evaluate And Summarize",
            "",
            "```bash",
            "python3 -m hybrid_benchmark.scripts.evaluate_results \\",
            "  --pool outputs/benchmark_pool/benchmark_pool.jsonl \\",
            "  --results outputs/benchmark_pool/baseline_results.jsonl \\",
            "  --out outputs/benchmark_pool/baseline_scores.jsonl",
            "",
            "python3 -m hybrid_benchmark.scripts.summarize_results \\",
            "  --results outputs/benchmark_pool/baseline_results.jsonl \\",
            "  --scores outputs/benchmark_pool/baseline_scores.jsonl \\",
            "  --out outputs/benchmark_pool/baseline_summary.md",
            "```",
            "",
            "## Selected Task IDs",
            "",
        ]
    )
    lines.extend(f"- `{task_id}`" for task_id in plan["selected_ids"])
    lines.append("")
    return "\n".join(lines)
