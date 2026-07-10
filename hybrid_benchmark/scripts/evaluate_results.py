from __future__ import annotations

import argparse
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.task_views import join_agent_gold, to_agent_task, to_gold_key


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


def _select_requested_tasks(
    agent_tasks: list[dict],
    gold_rows: list[dict],
    raw_ids: str | None,
) -> tuple[list[dict], list[dict]]:
    if raw_ids is None:
        return agent_tasks, gold_rows
    wanted = {task_id.strip() for task_id in raw_ids.split(",") if task_id.strip()}
    if not wanted:
        raise ValueError("--ids must contain at least one task_id")
    available = {
        task["task_id"]
        for task in agent_tasks
        if isinstance(task.get("task_id"), str)
    }
    unknown = sorted(wanted - available)
    if unknown:
        raise ValueError(f"unknown --ids task_id: {','.join(unknown)}")
    return (
        [task for task in agent_tasks if task.get("task_id") in wanted],
        [row for row in gold_rows if row.get("task_id") in wanted],
    )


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
    parser.add_argument("--ids", help="Comma-separated task_ids to evaluate.")
    parser.add_argument("--out", type=Path, default=Path("outputs/evaluation_scores.jsonl"))
    args = parser.parse_args()

    if args.pool is not None:
        if args.agent_tasks is not None or args.gold_key is not None:
            parser.error("--pool cannot be combined with --agent-tasks or --gold-key")
        authoring_tasks = read_jsonl(args.pool)
        agent_tasks = [to_agent_task(task) for task in authoring_tasks]
        gold_rows = [to_gold_key(task) for task in authoring_tasks]
    else:
        agent_tasks_path = args.agent_tasks or DEFAULT_AGENT_TASKS_PATH
        gold_key_path = args.gold_key or DEFAULT_GOLD_KEY_PATH
        agent_tasks = read_jsonl(agent_tasks_path)
        gold_rows = read_jsonl(gold_key_path)
    agent_tasks, gold_rows = _select_requested_tasks(agent_tasks, gold_rows, args.ids)
    scores = _evaluate_exact(agent_tasks, gold_rows, read_jsonl(args.results))
    write_jsonl(args.out, scores)
    print(f"wrote {len(scores)} scores to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
