from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.scoring.json_utils import strict_json_dumps, strict_json_loads
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.runner import run_task_with_nanobot, _sanitize_task_id
from hybrid_benchmark.task_views import assert_agent_safe_task
from skills.render_skill_prompt import render_skill_prompt


def filter_tasks(
    tasks: list[dict[str, Any]],
    *,
    ids: str | None,
    source: str | None,
    track: str | None,
    limit: int | None,
) -> list[dict[str, Any]]:
    selected = tasks
    if ids:
        wanted = {item.strip() for item in ids.split(",") if item.strip()}
        selected = [task for task in selected if task["task_id"] in wanted]
    if source:
        selected = [task for task in selected if task["source"] == source]
    if track:
        selected = [task for task in selected if task["track"] == track]
    if limit is not None:
        selected = selected[:limit]
    return selected


def _read_existing_results(path: Path, *, repair_trailing_partial: bool = False) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    truncate_at: int | None = None
    with path.open("rb") as handle:
        line_number = 0
        while True:
            offset = handle.tell()
            line = handle.readline()
            if not line:
                break
            line_number += 1
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rows.append(strict_json_loads(stripped.decode("utf-8")))
            except json.JSONDecodeError as exc:
                remainder = handle.read()
                if repair_trailing_partial and not remainder.strip():
                    truncate_at = offset
                    break
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
            except UnicodeDecodeError as exc:
                remainder = handle.read()
                if repair_trailing_partial and not line.endswith(b"\n") and not remainder:
                    truncate_at = offset
                    break
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
    if truncate_at is not None:
        with path.open("r+b") as handle:
            handle.truncate(truncate_at)
    return rows


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(strict_json_dumps(row, ensure_ascii=False) + "\n")
        handle.flush()


def _workspace_for_task(base_workspace: Path, task: dict[str, Any], *, parallel: bool) -> Path:
    if not parallel:
        return base_workspace
    return base_workspace / "parallel_workspaces" / _sanitize_task_id(str(task["task_id"]))


def _run_one(
    *,
    task: dict[str, Any],
    config_path: Path,
    workspace: Path,
    timeout_s: int,
    skill_prompt: str,
    skill_profile: str,
    skill_cards: list[str],
) -> dict[str, Any]:
    return run_task_with_nanobot(
        task=task,
        config_path=config_path,
        workspace=workspace,
        timeout_s=timeout_s,
        skill_prompt=skill_prompt,
        skill_profile=skill_profile,
        skill_cards=skill_cards,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--pool",
        type=Path,
        default=Path("outputs/benchmark_pool/agent_tasks.jsonl"),
        help="Gold-free agent task JSONL path.",
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/nanobot_results.jsonl"))
    parser.add_argument("--ids")
    parser.add_argument("--source")
    parser.add_argument("--track")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout-s", type=int, default=300)
    parser.add_argument(
        "--incremental",
        action="store_true",
        help="Append each result as soon as a task finishes instead of writing only at the end.",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip task_ids already present in --out and preserve existing rows.",
    )
    parser.add_argument("--parallel-workers", type=int, default=1)
    parser.add_argument(
        "--skill-profile",
        default="baseline",
        help="Optional intervention skill profile to inject into the task prompt.",
    )
    parser.add_argument(
        "--skill-card",
        action="append",
        dest="skill_cards",
        help="Optional explicit skill card name; can be passed multiple times.",
    )
    args = parser.parse_args()

    pool_tasks = read_jsonl(args.pool)
    for task in pool_tasks:
        assert_agent_safe_task(task)
    tasks = filter_tasks(
        pool_tasks,
        ids=args.ids,
        source=args.source,
        track=args.track,
        limit=args.limit,
    )
    if args.parallel_workers < 1:
        parser.error("--parallel-workers must be >= 1")
    existing_results = (
        _read_existing_results(args.out, repair_trailing_partial=True) if args.resume else []
    )
    completed_ids = {str(result.get("task_id")) for result in existing_results}
    remaining_tasks = [
        task for task in tasks if not args.resume or str(task["task_id"]) not in completed_ids
    ]
    results = list(existing_results)
    parallel = args.parallel_workers > 1
    skill_cards = list(args.skill_cards or [])
    skill_profile = args.skill_profile
    skill_prompt = ""
    if skill_profile.strip().lower() not in {"", "baseline", "v0"} or skill_cards:
        try:
            skill_prompt = render_skill_prompt(skill_profile, skill_names=skill_cards or None)
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    if args.incremental and not args.resume:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("", encoding="utf-8")

    def run_task(task: dict[str, Any]) -> dict[str, Any]:
        return _run_one(
            task=task,
            config_path=args.config,
            workspace=_workspace_for_task(args.workspace, task, parallel=parallel),
            timeout_s=args.timeout_s,
            skill_prompt=skill_prompt,
            skill_profile=skill_profile,
            skill_cards=skill_cards,
        )

    if parallel:
        with ThreadPoolExecutor(max_workers=args.parallel_workers) as executor:
            future_to_task = {executor.submit(run_task, task): task for task in remaining_tasks}
            for future in as_completed(future_to_task):
                result = future.result()
                results.append(result)
                if args.incremental:
                    _append_jsonl(args.out, result)
                print(
                    "completed "
                    f"{len(results)}/{len(tasks)} {result['task_id']} "
                    f"run_status={result.get('run_status')} "
                    f"run_error={result.get('run_error') or 'none'}",
                    flush=True,
                )
    else:
        for task in remaining_tasks:
            result = run_task(task)
            results.append(result)
            if args.incremental:
                _append_jsonl(args.out, result)
            print(
                "completed "
                f"{len(results)}/{len(tasks)} {result['task_id']} "
                f"run_status={result.get('run_status')} "
                f"run_error={result.get('run_error') or 'none'}",
                flush=True,
            )

    if not args.incremental:
        write_jsonl(args.out, results)
    print(
        f"wrote {len(results)} results to {args.out} "
        f"({len(existing_results)} resumed, {len(remaining_tasks)} newly run)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
