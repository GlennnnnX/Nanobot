from __future__ import annotations

import argparse
import os
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.experiment_manifest import (
    load_and_validate_manifest,
    verify_current_evaluator,
)
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import (
    build_evaluation_manifest,
    validate_result_rows,
)
from hybrid_benchmark.task_views import join_agent_gold, to_agent_task, to_gold_key
from evaluation.scoring.json_utils import strict_json_dumps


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
    agent_tasks: list[dict],
    gold_rows: list[dict],
    results: list[dict],
    *,
    run_manifest: dict | None = None,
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
    scores = [evaluate_one(task, results_by_id[task["task_id"]]) for task in tasks]
    if run_manifest is None:
        for score in scores:
            score["evaluation_trust"] = "unmanifested_auxiliary"
        return scores

    runtime = run_manifest["runtime_plan"]["by_task"]
    for score in scores:
        entry = runtime[str(score["task_id"])]
        score.update(
            {
                "run_id": run_manifest["run_id"],
                "manifest_identity_sha256": run_manifest["identity_sha256"],
                "evaluator_sha256": run_manifest["evaluator_sha256"],
                "source": entry["source"],
                "track": entry["track"],
                "reporting": entry["reporting"],
                "evaluation_trust": "manifest_bound",
            }
        )
    return scores


def _write_exclusive_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = (
        strict_json_dumps(
            value,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        raise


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
        task["task_id"] for task in agent_tasks if isinstance(task.get("task_id"), str)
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
    parser.add_argument(
        "--out", type=Path, default=Path("outputs/evaluation_scores.jsonl")
    )
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--evaluation-manifest", type=Path)
    parser.add_argument(
        "--allow-unmanifested",
        action="store_true",
        help="Run the legacy auxiliary evaluator without trusted run lineage.",
    )
    args = parser.parse_args()

    if args.allow_unmanifested and args.manifest is not None:
        parser.error("--allow-unmanifested cannot be combined with --manifest")
    if args.pool is not None and not args.allow_unmanifested:
        parser.error("--pool is legacy-only; pass --allow-unmanifested")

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
    results = read_jsonl(args.results)
    run_manifest = None
    evaluation_manifest_path = None
    if args.allow_unmanifested:
        agent_tasks, gold_rows = _select_requested_tasks(
            agent_tasks,
            gold_rows,
            args.ids,
        )
    else:
        manifest_path = (
            args.manifest or args.results.parent / "experiment_manifest.json"
        )
        run_manifest = load_and_validate_manifest(manifest_path)
        verify_current_evaluator(
            run_manifest,
            root=Path(__file__).resolve().parents[2],
        )
        selected = list(run_manifest["selected_task_ids"])
        if args.ids is not None:
            wanted = [item.strip() for item in args.ids.split(",") if item.strip()]
            if not wanted or set(wanted) != set(selected):
                raise ValueError(
                    "official --ids must exactly match manifest selected_task_ids"
                )
        validate_result_rows(
            results,
            manifest=run_manifest,
            require_complete=True,
        )
        agent_tasks, gold_rows = _select_requested_tasks(
            agent_tasks,
            gold_rows,
            ",".join(selected),
        )
        evaluation_manifest_path = (
            args.evaluation_manifest or args.out.parent / "evaluation_manifest.json"
        )
        if args.out.exists():
            raise FileExistsError(f"score output already exists: {args.out}")
        if evaluation_manifest_path.exists():
            raise FileExistsError(
                f"evaluation manifest already exists: {evaluation_manifest_path}"
            )

    scores = _evaluate_exact(
        agent_tasks,
        gold_rows,
        results,
        run_manifest=run_manifest,
    )
    write_jsonl(args.out, scores)
    if run_manifest is not None and evaluation_manifest_path is not None:
        evaluation_manifest = build_evaluation_manifest(
            run_manifest=run_manifest,
            agent_tasks=agent_tasks,
            gold_rows=gold_rows,
            results=results,
            scores=scores,
        )
        _write_exclusive_json(evaluation_manifest_path, evaluation_manifest)
    print(f"wrote {len(scores)} scores to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
