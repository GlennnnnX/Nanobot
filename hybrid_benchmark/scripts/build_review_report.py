from __future__ import annotations

import argparse
from pathlib import Path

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

    task_path = args.tasks or args.pool
    html = build_review_report_html(
        results=read_jsonl(args.results),
        scores=read_jsonl(args.scores),
        tasks=_read_optional_jsonl(task_path),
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
