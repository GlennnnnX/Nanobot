#!/usr/bin/env python3
"""Summarize nanobot time-series probe outputs."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def fact_hits(stdout: str, facts: list[str]) -> tuple[int, list[str]]:
    text = stdout.lower()
    hits = []
    for fact in facts:
        pieces = [p.strip().lower() for p in fact.replace(",", " ").split() if len(p.strip()) >= 3]
        if pieces and sum(1 for p in pieces if p in text) >= max(1, min(3, len(pieces) // 2)):
            hits.append(fact)
    return len(hits), hits


def classify(row: dict) -> dict:
    stdout = row.get("stdout", "")
    stderr = row.get("stderr", "")
    returncode = row.get("returncode")
    hit_count, hits = fact_hits(stdout, row.get("gold_facts", []))
    if returncode != 0:
        status = "runtime_error"
    elif hit_count >= max(1, len(row.get("gold_facts", [])) - 1):
        status = "likely_pass"
    elif hit_count:
        status = "partial"
    else:
        status = "likely_fail"
    observed = []
    low = stdout.lower()
    if returncode != 0:
        observed.append("runtime_or_provider_failure")
    if "average" in row["question"].lower() or "compute" in row["question"].lower():
        if not any(token in low for token in ["87", "average", "mean", "calculation"]):
            observed.append("F4_tool_misuse_or_missing_calculation")
    if row["tier"] >= 2 and hit_count < len(row.get("gold_facts", [])):
        observed.extend(row.get("expected_failure_modes", []))
    if stderr and returncode != 0:
        observed.append(stderr.splitlines()[-1][:120])
    return {"status": status, "hit_count": hit_count, "hits": hits, "observed": observed}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    rows = load_jsonl(args.results)
    summaries = []
    by_tier = defaultdict(Counter)
    failure_counts = Counter()
    for row in rows:
        cls = classify(row)
        summaries.append((row, cls))
        by_tier[row["tier"]][cls["status"]] += 1
        failure_counts.update(cls["observed"])

    lines = ["# Nanobot Probe Summary", ""]
    lines.append(f"- results: `{args.results}`")
    lines.append(f"- cases: {len(rows)}")
    lines.append("")
    lines.append("## Status by Tier")
    lines.append("")
    lines.append("| tier | likely_pass | partial | likely_fail | runtime_error |")
    lines.append("|---:|---:|---:|---:|---:|")
    for tier in sorted(by_tier):
        c = by_tier[tier]
        lines.append(
            f"| {tier} | {c['likely_pass']} | {c['partial']} | {c['likely_fail']} | {c['runtime_error']} |"
        )
    lines.append("")
    lines.append("## Failure Signals")
    lines.append("")
    if failure_counts:
        for name, count in failure_counts.most_common():
            lines.append(f"- {name}: {count}")
    else:
        lines.append("- No obvious failure signals from heuristic checker.")
    lines.append("")
    lines.append("## Case Notes")
    lines.append("")
    for row, cls in summaries:
        lines.append(
            f"- `{row['id']}` tier={row['tier']} status={cls['status']} "
            f"gold_hits={cls['hit_count']}/{len(row.get('gold_facts', []))}"
        )

    report = "\n".join(lines) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
