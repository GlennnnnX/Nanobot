from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from hybrid_benchmark.reporting_policy import read_effective_policy


def _table(title: str, rows: list[tuple[str, int]]) -> list[str]:
    lines = [f"## {title}", "", "| name | count |", "|---|---:|"]
    if rows:
        for name, count in rows:
            lines.append(f"| {name or 'none'} | {count} |")
    else:
        lines.append("| none | 0 |")
    lines.append("")
    return lines


def _score_by_task_id(scores: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(score.get("task_id")): score for score in scores if score.get("task_id")}


def _run_matrix(
    title: str,
    rows: list[dict[str, Any]],
    score_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    rows_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        rows_by_source[str(row.get("source", "unknown"))].append(row)
    lines = [
        f"## {title}",
        "",
        "| source | total | ok | failed | fail | needs_review | pass |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for source, source_rows in sorted(rows_by_source.items()):
        source_scores = [score_by_id.get(str(row.get("task_id")), {}) for row in source_rows]
        run_counts = Counter(str(row.get("run_status") or "unknown") for row in source_rows)
        source_score_counts = Counter(str(score.get("status") or "missing") for score in source_scores)
        lines.append(
            "| {source} | {total} | {ok} | {failed} | {fail} | {needs_review} | {passed} |".format(
                source=source,
                total=len(source_rows),
                ok=run_counts.get("ok", 0),
                failed=run_counts.get("failed", 0),
                fail=source_score_counts.get("fail", 0),
                needs_review=source_score_counts.get("needs_review", 0),
                passed=source_score_counts.get("pass", 0),
            )
        )
    if not rows_by_source:
        lines.append("| none | 0 | 0 | 0 | 0 | 0 | 0 |")
    lines.append("")
    return lines


def build_result_summary_markdown(
    *,
    results: list[dict[str, Any]],
    scores: list[dict[str, Any]],
    results_path: str,
    scores_path: str,
    max_failure_examples: int = 20,
) -> str:
    score_by_id = _score_by_task_id(scores)
    source_counts = Counter(str(result.get("source", "unknown")) for result in results)
    run_status_counts = Counter(str(result.get("run_status") or "unknown") for result in results)
    run_error_counts = Counter(str(result.get("run_error") or "") for result in results)
    score_counts = Counter(str(score.get("status") or "unknown") for score in scores)

    headline_results = [
        result for result in results if read_effective_policy(result)["headline_eligible"]
    ]
    headline_ids = {str(result.get("task_id")) for result in headline_results}
    headline_scores = [
        score for score in scores if str(score.get("task_id")) in headline_ids
    ]
    headline_passes = sum(1 for score in headline_scores if score.get("status") == "pass")
    headline_rate = (
        f"{headline_passes / len(headline_results):.4f}" if headline_results else "n/a"
    )
    excluded_from_headline = Counter(
        (
            str(result.get("source", "unknown")),
            str(read_effective_policy(result)["exclusion_reason"]),
        )
        for result in results
        if not read_effective_policy(result)["headline_eligible"]
    )

    lines = [
        "# Benchmark Run Summary",
        "",
        f"- build_timestamp_utc: `{datetime.now(timezone.utc).isoformat()}`",
        f"- total_results: `{len(results)}`",
        f"- total_scores: `{len(scores)}`",
        f"- headline_total_results: `{len(headline_results)}`",
        f"- headline_total_scores: `{len(headline_scores)}`",
        f"- headline_strict_pass: `{headline_passes}`",
        f"- headline_strict_pass_rate: `{headline_rate}`",
        f"- results: `{results_path}`",
        f"- scores: `{scores_path}`",
        "",
    ]
    lines.extend(_table("All-Source Source Counts", sorted(source_counts.items())))
    lines.extend(_table("All-Source Run Status Counts", sorted(run_status_counts.items())))
    lines.extend(_table("All-Source Run Error Counts", sorted(run_error_counts.items())))
    lines.extend(_table("All-Source Score Counts", sorted(score_counts.items())))
    lines.extend(_run_matrix("All-Source Run Matrix", results, score_by_id))
    lines.extend(_run_matrix("Headline-Only Run Matrix", headline_results, score_by_id))
    lines.extend(["## Excluded From Headline", ""])
    if excluded_from_headline:
        lines.extend(["| source | reason | count |", "|---|---|---:|"])
        lines.extend(
            f"| {source} | {reason} | {count} |"
            for (source, reason), count in sorted(excluded_from_headline.items())
        )
    else:
        lines.append("- none")
    lines.append("")

    failing_rows = [
        result
        for result in results
        if str(result.get("run_status") or "unknown") != "ok"
    ][:max_failure_examples]
    lines.extend(["## All-Source Runner Failure Examples", ""])
    if failing_rows:
        for result in failing_rows:
            task_id = str(result.get("task_id"))
            score = score_by_id.get(task_id, {})
            lines.append(
                "- `{task_id}` source=`{source}` run_error=`{run_error}` score=`{score}` reason={reason}".format(
                    task_id=task_id,
                    source=result.get("source", "unknown"),
                    run_error=result.get("run_error") or "",
                    score=score.get("status", "missing"),
                    reason=score.get("reason", ""),
                )
            )
    else:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)
