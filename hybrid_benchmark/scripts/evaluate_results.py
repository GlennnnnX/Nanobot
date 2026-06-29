from __future__ import annotations

import argparse
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", type=Path, default=Path("data/pool/benchmark_pool.jsonl"))
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/evaluation_scores.jsonl"))
    args = parser.parse_args()

    tasks = {task["task_id"]: task for task in read_jsonl(args.pool)}
    scores = [
        evaluate_one(tasks[result["task_id"]], result)
        for result in read_jsonl(args.results)
        if result.get("task_id") in tasks
    ]
    write_jsonl(args.out, scores)
    print(f"wrote {len(scores)} scores to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
