from __future__ import annotations

import argparse
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.result_summary import build_result_summary_markdown


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    markdown = build_result_summary_markdown(
        results=read_jsonl(args.results),
        scores=read_jsonl(args.scores),
        results_path=str(args.results),
        scores_path=str(args.scores),
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown, encoding="utf-8")
    print(f"wrote run summary to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
