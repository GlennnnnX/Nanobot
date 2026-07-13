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
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, score in enumerate(scores, start=1):
        task_id = score.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"score row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate score task_id: {task_id}")
        indexed[task_id] = score
    return indexed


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
        source_scores = [
            score_by_id.get(str(row.get("task_id")), {}) for row in source_rows
        ]
        run_counts = Counter(
            str(row.get("run_status") or "unknown") for row in source_rows
        )
        source_score_counts = Counter(
            str(score.get("status") or "missing") for score in source_scores
        )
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
    authoritative_tasks: dict[str, dict[str, Any]] | None = None,
    trust_status: str = "unmanifested_auxiliary",
    run_id: str | None = None,
    manifest_identity_sha256: str | None = None,
    evaluation_identity_sha256: str | None = None,
) -> str:
    score_by_id = _score_by_task_id(scores)
    result_ids: list[str] = []
    seen_result_ids: set[str] = set()
    trusted_results: list[dict[str, Any]] = []
    for row_number, result in enumerate(results, start=1):
        task_id = result.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"result row {row_number} missing task_id")
        if task_id in seen_result_ids:
            raise ValueError(f"duplicate result task_id: {task_id}")
        seen_result_ids.add(task_id)
        result_ids.append(task_id)
        trusted = dict(result)
        if authoritative_tasks is not None:
            if task_id not in authoritative_tasks:
                raise ValueError(f"result has unknown authoritative task_id: {task_id}")
            contract = authoritative_tasks[task_id]
            for field in ("source", "track", "reporting"):
                trusted[field] = contract[field]
        else:
            trusted["reporting"] = {
                "headline_eligible": False,
                "exclusion_reason": "unmanifested_auxiliary_no_headline",
            }
        trusted_results.append(trusted)
    if set(result_ids) != set(score_by_id):
        missing = sorted(set(result_ids) - set(score_by_id))
        unknown = sorted(set(score_by_id) - set(result_ids))
        details = []
        if missing:
            details.append(f"missing scores={','.join(missing)}")
        if unknown:
            details.append(f"unknown scores={','.join(unknown)}")
        raise ValueError(f"result/score task_id mismatch: {'; '.join(details)}")
    if authoritative_tasks is not None and set(authoritative_tasks) != set(result_ids):
        raise ValueError("authoritative task/result task_id mismatch")

    results = trusted_results
    source_counts = Counter(str(result.get("source", "unknown")) for result in results)
    run_status_counts = Counter(
        str(result.get("run_status") or "unknown") for result in results
    )
    run_error_counts = Counter(str(result.get("run_error") or "") for result in results)
    timeout_diagnostic_counts = Counter()
    for result in results:
        if result.get("run_error") != "timeout":
            continue
        diagnostics = result.get("timeout_diagnostics")
        classification = (
            diagnostics.get("classification")
            if isinstance(diagnostics, dict)
            else None
        )
        timeout_diagnostic_counts[str(classification or "timeout_unclassified")] += 1
    score_counts = Counter(str(score.get("status") or "unknown") for score in scores)

    headline_results = (
        [
            result
            for result in results
            if read_effective_policy(result)["headline_eligible"]
        ]
        if authoritative_tasks is not None
        else []
    )
    headline_ids = {str(result.get("task_id")) for result in headline_results}
    headline_scores = [
        score for score in scores if str(score.get("task_id")) in headline_ids
    ]
    headline_passes = sum(
        1 for score in headline_scores if score.get("status") == "pass"
    )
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
        f"- trust_status: `{trust_status}`",
        f"- run_id: `{run_id or 'n/a'}`",
        f"- manifest_identity_sha256: `{manifest_identity_sha256 or 'n/a'}`",
        f"- evaluation_identity_sha256: `{evaluation_identity_sha256 or 'n/a'}`",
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
    lines.extend(
        _table("All-Source Run Status Counts", sorted(run_status_counts.items()))
    )
    lines.extend(
        _table("All-Source Run Error Counts", sorted(run_error_counts.items()))
    )
    lines.extend(
        _table(
            "All-Source Timeout Diagnostic Counts",
            sorted(timeout_diagnostic_counts.items()),
        )
    )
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
            diagnostics = result.get("timeout_diagnostics")
            timeout_suffix = ""
            if isinstance(diagnostics, dict):
                timeout_suffix = (
                    " timeout_class=`{classification}` timeout_phase=`{phase}` timeout_attribution=`{attribution}`".format(
                        classification=diagnostics.get("classification") or "unknown",
                        phase=diagnostics.get("last_observable_phase") or "unknown",
                        attribution=diagnostics.get("likely_timeout_attribution")
                        or "unknown",
                    )
                )
            lines.append(
                "- `{task_id}` source=`{source}` run_error=`{run_error}` score=`{score}`{timeout_suffix} reason={reason}".format(
                    task_id=task_id,
                    source=result.get("source", "unknown"),
                    run_error=result.get("run_error") or "",
                    score=score.get("status", "missing"),
                    timeout_suffix=timeout_suffix,
                    reason=score.get("reason", ""),
                )
            )
    else:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)
