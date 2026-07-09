from __future__ import annotations

import argparse
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.task_views import join_agent_gold


DEFAULT_AGENT_TASKS_PATH = Path("outputs/benchmark_pool/agent_tasks.jsonl")
DEFAULT_GOLD_KEY_PATH = Path("outputs/benchmark_pool/gold_key.jsonl")


def _index_results(results: list[dict]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for row_number, result in enumerate(results, start=1):
        task_id = result.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"result row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate result task_id: {task_id}")
        indexed[task_id] = result
    return indexed


def _evaluate_exact(
    agent_tasks: list[dict], gold_rows: list[dict], results: list[dict]
) -> list[dict]:
    tasks = join_agent_gold(agent_tasks, gold_rows)
    tasks_by_id = {task["task_id"]: task for task in tasks}
    results_by_id = _index_results(results)
    task_ids = set(tasks_by_id)
    result_ids = set(results_by_id)
    if task_ids != result_ids:
        details: list[str] = []
        missing_results = sorted(task_ids - result_ids)
        unknown_results = sorted(result_ids - task_ids)
        if missing_results:
            details.append(f"missing results={','.join(missing_results)}")
        if unknown_results:
            details.append(f"unknown results={','.join(unknown_results)}")
        raise ValueError(f"task/result task_id mismatch: {'; '.join(details)}")
    return [
        evaluate_one(task, results_by_id[task["task_id"]])
        for task in tasks
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-tasks", type=Path)
    parser.add_argument("--gold-key", type=Path)
    parser.add_argument(
        "--pool",
        type=Path,
        help="Legacy combined authoring pool input; do not use for agent execution.",
    )
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/evaluation_scores.jsonl"))
    args = parser.parse_args()

    if args.pool is not None:
        if args.agent_tasks is not None or args.gold_key is not None:
            parser.error("--pool cannot be combined with --agent-tasks or --gold-key")
        tasks = {task["task_id"]: task for task in read_jsonl(args.pool)}
        scores = [
            evaluate_one(tasks[result["task_id"]], result)
            for result in read_jsonl(args.results)
            if result.get("task_id") in tasks
        ]
    else:
        agent_tasks_path = args.agent_tasks or DEFAULT_AGENT_TASKS_PATH
        gold_key_path = args.gold_key or DEFAULT_GOLD_KEY_PATH
        scores = _evaluate_exact(
            read_jsonl(agent_tasks_path),
            read_jsonl(gold_key_path),
            read_jsonl(args.results),
        )
    write_jsonl(args.out, scores)
    print(f"wrote {len(scores)} scores to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
