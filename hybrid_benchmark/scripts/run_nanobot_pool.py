from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evaluation.scoring.json_utils import strict_json_dumps, strict_json_loads
from hybrid_benchmark.experiment_manifest import (
    build_experiment_manifest,
    sha256_file,
    write_or_validate_manifest,
)
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import (
    bind_result_lineage,
    build_runtime_plan,
    stable_task_slug,
    validate_result_rows,
    validate_run_id,
)
from hybrid_benchmark.runner import (
    build_prompt,
    materialize_task_inputs,
    plan_task_inputs,
    prepare_task_workspace,
    run_task_with_nanobot,
)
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
        if not wanted:
            raise ValueError("--ids must contain at least one task_id")
        available = {str(task.get("task_id")) for task in tasks}
        unknown = sorted(wanted - available)
        if unknown:
            raise ValueError(f"unknown --ids task_id: {','.join(unknown)}")
        selected = [task for task in selected if task["task_id"] in wanted]
    if source:
        selected = [task for task in selected if task["source"] == source]
    if track:
        selected = [task for task in selected if task["track"] == track]
    if limit is not None:
        selected = selected[:limit]
    return selected


def _scan_existing_results(
    path: Path,
    *,
    allow_trailing_partial: bool = False,
) -> tuple[list[dict[str, Any]], int | None]:
    if not path.exists():
        return [], None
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
                if allow_trailing_partial and not remainder.strip():
                    truncate_at = offset
                    break
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
            except UnicodeDecodeError as exc:
                remainder = handle.read()
                if (
                    allow_trailing_partial
                    and not line.endswith(b"\n")
                    and not remainder
                ):
                    truncate_at = offset
                    break
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
    return rows, truncate_at


def _apply_trailing_repair(path: Path, truncate_at: int) -> None:
    with path.open("r+b") as handle:
        handle.truncate(truncate_at)


def _read_existing_results(
    path: Path,
    *,
    repair_trailing_partial: bool = False,
) -> list[dict[str, Any]]:
    """Compatibility wrapper; official resume validates before applying repair."""
    rows, truncate_at = _scan_existing_results(
        path,
        allow_trailing_partial=repair_trailing_partial,
    )
    if truncate_at is not None:
        _apply_trailing_repair(path, truncate_at)
    return rows


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(strict_json_dumps(row, ensure_ascii=False) + "\n")
        handle.flush()


def _workspace_for_task(
    base_workspace: Path,
    runtime_entry: dict[str, Any],
) -> Path:
    return base_workspace / str(runtime_entry["task_workspace_relpath"])


def _run_one(
    *,
    task: dict[str, Any],
    config_path: Path,
    workspace: Path,
    timeout_s: int,
    skill_prompt: str,
    skill_profile: str,
    skill_cards: list[str],
    prompt: str,
    exposed_input_paths: list[Path],
    session_id: str,
    session_file: Path,
) -> dict[str, Any]:
    return run_task_with_nanobot(
        task=task,
        config_path=config_path,
        workspace=workspace,
        timeout_s=timeout_s,
        skill_prompt=skill_prompt,
        skill_profile=skill_profile,
        skill_cards=skill_cards,
        prompt=prompt,
        exposed_input_paths=exposed_input_paths,
        session_id=session_id,
        session_file=session_file,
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
    parser.add_argument(
        "--out", type=Path, default=Path("outputs/nanobot_results.jsonl")
    )
    parser.add_argument("--run-id")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--input-root", type=Path)
    parser.add_argument(
        "--source-manifest",
        type=Path,
        action="append",
        dest="source_manifests",
    )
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

    repo_root = Path(__file__).resolve().parents[2]
    pool_path = args.pool.resolve()
    config_path = args.config.resolve()
    base_workspace = args.workspace.resolve()
    out_path = args.out.resolve()
    manifest_path = (
        args.manifest.resolve()
        if args.manifest is not None
        else out_path.parent / "experiment_manifest.json"
    )
    input_root = args.input_root.resolve() if args.input_root is not None else repo_root
    run_id = validate_run_id(args.run_id or out_path.stem)

    pool_tasks = read_jsonl(pool_path)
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
    if not tasks:
        raise ValueError("selected task slice is empty")
    if not args.resume and out_path.exists():
        raise FileExistsError(f"result output already exists: {out_path}")

    parallel = args.parallel_workers > 1
    skill_cards = list(args.skill_cards or [])
    skill_profile = args.skill_profile
    skill_prompt = ""
    if skill_profile.strip().lower() not in {"", "baseline", "v0"} or skill_cards:
        try:
            skill_prompt = render_skill_prompt(
                skill_profile, skill_names=skill_cards or None
            )
        except (FileNotFoundError, ValueError) as exc:
            parser.error(str(exc))

    input_plans: dict[str, list[dict[str, Any]]] = {}
    exposed_paths_by_task: dict[str, list[Path]] = {}
    prompts: dict[str, str] = {}
    prompt_hashes: dict[str, str] = {}
    for task in tasks:
        task_id = str(task["task_id"])
        slug = stable_task_slug(task_id)
        input_plan = plan_task_inputs(
            task,
            input_root=input_root,
            task_slug=slug,
        )
        exposed_paths = [Path(entry["exposed_path"]) for entry in input_plan]
        prompt = build_prompt(
            task,
            exposed_paths,
            skill_prompt=skill_prompt,
            skill_profile=skill_profile,
        )
        input_plans[task_id] = input_plan
        exposed_paths_by_task[task_id] = exposed_paths
        prompts[task_id] = prompt
        prompt_hashes[task_id] = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

    runtime_plan = build_runtime_plan(
        run_id=run_id,
        tasks=tasks,
        exposed_paths_by_task=exposed_paths_by_task,
        prompt_hashes=prompt_hashes,
    )
    manifest = build_experiment_manifest(
        root=repo_root,
        run_id=run_id,
        tasks=tasks,
        config_path=config_path,
        input_root=input_root,
        skill_profile=skill_profile,
        skill_cards=skill_cards,
        skill_prompt=skill_prompt,
        prompts=prompts,
        timeout_s=args.timeout_s,
        parallel_workers=args.parallel_workers,
        runtime_plan=runtime_plan,
        agent_tasks_path=pool_path,
        source_manifest_paths=[
            path.resolve() for path in (args.source_manifests or [])
        ],
    )
    write_or_validate_manifest(manifest_path, manifest, resume=args.resume)

    lock_handle = manifest_path.open("rb")
    try:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        if args.resume:
            existing_results, truncate_at = _scan_existing_results(
                out_path,
                allow_trailing_partial=True,
            )
            validate_result_rows(
                existing_results,
                manifest=manifest,
                require_complete=False,
            )
            if truncate_at is not None:
                _apply_trailing_repair(out_path, truncate_at)
        else:
            existing_results = []

        completed_ids = {str(result["task_id"]) for result in existing_results}
        remaining_tasks = [
            task for task in tasks if str(task["task_id"]) not in completed_ids
        ]
        results = list(existing_results)

        if args.incremental and not args.resume:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text("", encoding="utf-8")

        tasks_root = base_workspace / "runs" / run_id / "tasks"

        def run_task(task: dict[str, Any]) -> dict[str, Any]:
            task_id = str(task["task_id"])
            entry = runtime_plan[task_id]
            task_workspace = _workspace_for_task(base_workspace, entry)
            prepare_task_workspace(
                tasks_root=tasks_root,
                task_workspace=task_workspace,
            )
            exposed_paths = materialize_task_inputs(
                input_plan=input_plans[task_id],
                workspace=task_workspace,
            )
            if sha256_file(config_path) != manifest["config"]["file_sha256"]:
                raise ValueError(f"Nanobot config drift before task {task_id}")
            raw_result = _run_one(
                task=task,
                config_path=config_path,
                workspace=task_workspace,
                timeout_s=args.timeout_s,
                skill_prompt=skill_prompt,
                skill_profile=skill_profile,
                skill_cards=skill_cards,
                prompt=prompts[task_id],
                exposed_input_paths=exposed_paths,
                session_id=str(entry["session_id"]),
                session_file=Path(str(entry["session_file"])),
            )
            return bind_result_lineage(
                raw_result,
                manifest=manifest,
                task_id=task_id,
            )

        if parallel:
            with ThreadPoolExecutor(max_workers=args.parallel_workers) as executor:
                future_to_task = {
                    executor.submit(run_task, task): task for task in remaining_tasks
                }
                for future in as_completed(future_to_task):
                    result = future.result()
                    results.append(result)
                    if args.incremental:
                        _append_jsonl(out_path, result)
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
                    _append_jsonl(out_path, result)
                print(
                    "completed "
                    f"{len(results)}/{len(tasks)} {result['task_id']} "
                    f"run_status={result.get('run_status')} "
                    f"run_error={result.get('run_error') or 'none'}",
                    flush=True,
                )

        indexed_results = validate_result_rows(
            results,
            manifest=manifest,
            require_complete=True,
        )
        ordered_results = [indexed_results[str(task["task_id"])] for task in tasks]
        if not args.incremental:
            write_jsonl(out_path, ordered_results)
        print(
            f"wrote {len(ordered_results)} results to {out_path} "
            f"({len(existing_results)} resumed, {len(remaining_tasks)} newly run)"
        )
    finally:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
        lock_handle.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
