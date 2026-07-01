from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.review_report import build_review_report_html, load_session_rows


def _read_optional_jsonl(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    return read_jsonl(path)


def _read_optional_text(path: Path | None) -> str:
    if path is None or not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _task_lookup(tasks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    lookup: dict[str, dict[str, Any]] = {}
    for task in tasks:
        task_id = task.get("task_id")
        raw_id = task.get("id")
        source = task.get("source")
        if task_id:
            lookup[str(task_id)] = task
        if raw_id:
            lookup[str(raw_id)] = task
        if source and raw_id:
            lookup[f"{source}:{raw_id}"] = task
    return lookup


def _has_task_metadata(task_id: str, lookup: dict[str, dict[str, Any]]) -> bool:
    if task_id in lookup:
        return True
    if ":" in task_id:
        suffix = task_id.rsplit(":", 1)[1]
        return suffix in lookup
    return False


def _missing_task_ids(results: list[dict[str, Any]], tasks: list[dict[str, Any]]) -> list[str]:
    lookup = _task_lookup(tasks)
    return [
        str(result.get("task_id") or "unknown")
        for result in results
        if not _has_task_metadata(str(result.get("task_id") or ""), lookup)
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pool", type=Path)
    parser.add_argument("--tasks", type=Path)
    parser.add_argument("--summary", type=Path)
    parser.add_argument("--sessions", type=Path)
    args = parser.parse_args()

    results = read_jsonl(args.results)
    scores = read_jsonl(args.scores)
    task_path = args.tasks or args.pool
    if results and task_path is None:
        parser.error(
            "review report requires --tasks or --pool so Question, Gold answer, "
            "and Input context can be populated."
        )
    tasks = _read_optional_jsonl(task_path)
    missing_task_ids = _missing_task_ids(results, tasks)
    if missing_task_ids:
        preview = ", ".join(missing_task_ids[:5])
        suffix = "" if len(missing_task_ids) <= 5 else f", ... (+{len(missing_task_ids) - 5} more)"
        parser.error(
            f"task metadata missing for {len(missing_task_ids)} result task(s): "
            f"{preview}{suffix}. Pass the matching --pool or --tasks file."
        )

    html = build_review_report_html(
        results=results,
        scores=scores,
        tasks=tasks,
        sessions_by_task_id=load_session_rows(args.sessions),
        summary_markdown=_read_optional_text(args.summary),
        results_path=str(args.results),
        scores_path=str(args.scores),
        sessions_path=str(args.sessions) if args.sessions else None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    print(f"wrote review report to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
