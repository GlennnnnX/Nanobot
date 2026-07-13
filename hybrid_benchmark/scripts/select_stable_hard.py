from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Sequence

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.scoring.json_utils import strict_json_loads
from hybrid_benchmark.experiment_manifest import load_and_validate_manifest
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import validate_evaluation_manifest
from hybrid_benchmark.stable_hard import (
    RunEvidence,
    build_repeat_queue,
    select_stable_hard,
)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"invalid JSON artifact {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"JSON artifact must contain one object: {path}")
    return value


def _index(rows: list[dict[str, Any]], *, side: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"{side} row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = row
    return indexed


def _load_runs(run_dirs: list[Path], gold_path: Path) -> list[RunEvidence]:
    if len(run_dirs) < 3:
        raise ValueError("stable-hard selection requires at least three --run-dir values")
    gold_by_id = _index(read_jsonl(gold_path), side="gold")
    runs: list[RunEvidence] = []
    for run_dir in run_dirs:
        manifest = load_and_validate_manifest(run_dir / "experiment_manifest.json")
        evaluation = _read_json(run_dir / "evaluation_manifest.json")
        results = read_jsonl(run_dir / "results.jsonl")
        scores = read_jsonl(run_dir / "scores.jsonl")
        result_by_id = _index(results, side="result")
        score_by_id = _index(scores, side="score")
        if set(result_by_id) != set(score_by_id):
            raise ValueError(f"{run_dir}: result/score task_id mismatch")
        unknown = sorted(set(result_by_id) - set(gold_by_id))
        if unknown:
            raise ValueError(
                f"{run_dir}: results missing evaluator-only gold: {','.join(unknown)}"
            )
        selected_gold = [
            gold_by_id[task_id]
            for task_id in manifest.get("selected_task_ids", [])
            if task_id in gold_by_id
        ]
        validate_evaluation_manifest(
            evaluation,
            run_manifest=manifest,
            agent_tasks=None,
            gold_rows=selected_gold,
            results=results,
            scores=scores,
        )
        runs.extend(
            RunEvidence(
                run_manifest=manifest,
                evaluation_manifest=evaluation,
                result=result,
                score=score_by_id[task_id],
                gold=gold_by_id[task_id],
            )
            for task_id, result in result_by_id.items()
        )
    return runs


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build a reasoning-only repeat queue or stable-hard portfolio."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    repeat = commands.add_parser("repeat-queue")
    repeat.add_argument("--results", type=Path, required=True)
    repeat.add_argument("--scores", type=Path, required=True)
    repeat.add_argument("--out", type=Path, required=True)

    select = commands.add_parser("select")
    select.add_argument("--run-dir", type=Path, action="append", required=True)
    select.add_argument("--gold-key", type=Path, required=True)
    select.add_argument("--out", type=Path, required=True)
    select.add_argument("--minimum-reasoning-failures", type=int, default=2)
    select.add_argument("--maximum-passes", type=int, default=1)
    select.add_argument("--minimum-portfolio-size", type=int, default=12)
    select.add_argument("--maximum-portfolio-size", type=int, default=20)
    select.add_argument("--minimum-datasets", type=int, default=3)
    select.add_argument("--minimum-families", type=int, default=4)
    select.add_argument("--maximum-per-family", type=int, default=4)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "repeat-queue":
        queue = build_repeat_queue(
            read_jsonl(args.results),
            read_jsonl(args.scores),
        )
        write_jsonl(args.out, queue)
        return 0

    runs = _load_runs(args.run_dir, args.gold_key)
    selected = select_stable_hard(
        runs,
        minimum_reasoning_failures=args.minimum_reasoning_failures,
        maximum_passes=args.maximum_passes,
        minimum_portfolio_size=args.minimum_portfolio_size,
        maximum_portfolio_size=args.maximum_portfolio_size,
        minimum_datasets=args.minimum_datasets,
        minimum_families=args.minimum_families,
        maximum_per_family=args.maximum_per_family,
    )
    write_jsonl(args.out, selected)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
