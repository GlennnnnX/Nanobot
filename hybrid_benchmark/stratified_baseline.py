from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from hybrid_benchmark.reporting_policy import read_effective_policy


DEFAULT_EXCLUDED_SOURCES: tuple[str, ...] = ()


def build_stratified_plan(
    tasks: list[dict[str, Any]],
    *,
    per_source: int,
    include_sources: list[str] | None = None,
    exclude_sources: list[str] | None = None,
    include_headline_ineligible: bool = False,
) -> dict[str, Any]:
    if per_source <= 0:
        raise ValueError("per_source must be positive")

    excluded = set(
        DEFAULT_EXCLUDED_SOURCES if exclude_sources is None else exclude_sources
    )
    included = set(include_sources or [])
    by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    source_order: list[str] = []
    skipped_counts: Counter[str] = Counter()
    headline_excluded_counts: Counter[str] = Counter()
    headline_exclusion_reasons: dict[str, set[str]] = defaultdict(set)

    for task in tasks:
        source = str(task.get("source", "unknown"))
        if included and source not in included:
            skipped_counts[source] += 1
            continue
        if source in excluded:
            skipped_counts[source] += 1
            continue
        policy = read_effective_policy(task)
        if not policy["headline_eligible"] and not include_headline_ineligible:
            skipped_counts[source] += 1
            headline_excluded_counts[source] += 1
            headline_exclusion_reasons[source].add(str(policy["exclusion_reason"]))
            continue
        if source not in by_source:
            source_order.append(source)
        by_source[source].append(task)

    selected: list[dict[str, Any]] = []
    for source in source_order:
        selected.extend(by_source[source][:per_source])

    source_counts = Counter(str(task["source"]) for task in selected)
    selected_ids = [str(task["task_id"]) for task in selected]
    selected_headline_ineligible_counts = Counter(
        str(task["source"])
        for task in selected
        if not read_effective_policy(task)["headline_eligible"]
    )
    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "target_per_source": per_source,
        "total_selected": len(selected_ids),
        "selected_ids": selected_ids,
        "source_counts": dict(sorted(source_counts.items())),
        "source_order": source_order,
        "included_sources": sorted(included),
        "excluded_sources": sorted(excluded),
        "include_headline_ineligible": include_headline_ineligible,
        "skipped_counts": dict(sorted(skipped_counts.items())),
        "headline_excluded_counts": dict(sorted(headline_excluded_counts.items())),
        "headline_exclusion_reasons": {
            source: sorted(reasons)
            for source, reasons in sorted(headline_exclusion_reasons.items())
        },
        "selected_headline_ineligible_counts": dict(
            sorted(selected_headline_ineligible_counts.items())
        ),
    }


def build_plan_markdown(plan: dict[str, Any]) -> str:
    lines = [
        "# Stratified Baseline Plan",
        "",
        f"- generated_at_utc: `{plan['generated_at_utc']}`",
        f"- target_per_source: `{plan['target_per_source']}`",
        f"- total_selected: `{plan['total_selected']}`",
        f"- excluded_sources: `{', '.join(plan['excluded_sources']) or 'none'}`",
        f"- include_headline_ineligible: `{str(plan['include_headline_ineligible']).lower()}`",
        "",
        "## Source Counts",
        "",
        "| source | count |",
        "|---|---:|",
    ]
    for source, count in plan["source_counts"].items():
        lines.append(f"| {source} | {count} |")

    lines.extend(["", "## Headline Policy Exclusions", ""])
    if plan["headline_excluded_counts"]:
        lines.extend(["| source | count | reasons |", "|---|---:|---|"])
        for source, count in plan["headline_excluded_counts"].items():
            reasons = ", ".join(plan["headline_exclusion_reasons"].get(source, []))
            lines.append(f"| {source} | {count} | {reasons} |")
    else:
        lines.append("- none")

    if plan["selected_headline_ineligible_counts"]:
        lines.extend(
            [
                "",
                "> **AUXILIARY PLAN:** this selection contains headline-ineligible tasks. "
                "They remain excluded from headline reporting.",
            ]
        )

    lines.extend(
        [
            "",
            "## Runner Command",
            "",
            "```bash",
            "IDS=$(paste -sd, baseline_ids.txt)",
            "python3 -m hybrid_benchmark.scripts.run_nanobot_pool \\",
            "  --pool outputs/benchmark_pool/agent_tasks.jsonl \\",
            "  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \\",
            "  --workspace outputs/benchmark_pool/baseline_workspace \\",
            "  --out outputs/benchmark_pool/baseline_results.jsonl \\",
            "  --run-id baseline-v1 \\",
            "  --manifest outputs/benchmark_pool/experiment_manifest.json \\",
            '  --ids "$IDS" \\',
            "  --timeout-s 240",
            "```",
            "",
            "## Evaluate And Summarize",
            "",
            "```bash",
            "python3 -m hybrid_benchmark.scripts.evaluate_results \\",
            "  --agent-tasks outputs/benchmark_pool/agent_tasks.jsonl \\",
            "  --gold-key outputs/benchmark_pool/gold_key.jsonl \\",
            "  --results outputs/benchmark_pool/baseline_results.jsonl \\",
            "  --manifest outputs/benchmark_pool/experiment_manifest.json \\",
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
