from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any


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

    rows_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for result in results:
        rows_by_source[str(result.get("source", "unknown"))].append(result)

    lines = [
        "# Benchmark Run Summary",
        "",
        f"- build_timestamp_utc: `{datetime.now(timezone.utc).isoformat()}`",
        f"- total_results: `{len(results)}`",
        f"- total_scores: `{len(scores)}`",
        f"- results: `{results_path}`",
        f"- scores: `{scores_path}`",
        "",
    ]
    lines.extend(_table("Source Counts", sorted(source_counts.items())))
    lines.extend(_table("Run Status Counts", sorted(run_status_counts.items())))
    lines.extend(_table("Run Error Counts", sorted(run_error_counts.items())))
    lines.extend(_table("Score Counts", sorted(score_counts.items())))

    lines.extend(
        [
            "## Source Run Matrix",
            "",
            "| source | total | ok | failed | fail | needs_review | pass |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for source, rows in sorted(rows_by_source.items()):
        source_scores = [score_by_id.get(str(row.get("task_id")), {}) for row in rows]
        run_counts = Counter(str(row.get("run_status") or "unknown") for row in rows)
        source_score_counts = Counter(str(score.get("status") or "missing") for score in source_scores)
        lines.append(
            "| {source} | {total} | {ok} | {failed} | {fail} | {needs_review} | {passed} |".format(
                source=source,
                total=len(rows),
                ok=run_counts.get("ok", 0),
                failed=run_counts.get("failed", 0),
                fail=source_score_counts.get("fail", 0),
                needs_review=source_score_counts.get("needs_review", 0),
                passed=source_score_counts.get("pass", 0),
            )
        )
    lines.append("")

    failing_rows = [
        result
        for result in results
        if str(result.get("run_status") or "unknown") != "ok"
    ][:max_failure_examples]
    lines.extend(["## Runner Failure Examples", ""])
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
