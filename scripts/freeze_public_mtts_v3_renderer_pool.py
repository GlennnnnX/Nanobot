from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any

from public_mtts_generator.v3.models import TaskProgramIR
from public_mtts_generator.v3.render import materialize_episode_rows
from public_mtts_generator.v3.semantic_render import render_semantic_explicit
from public_mtts_generator.v3.validate import find_valid_episodes, validate_episode


KEEP_PROGRAM_IDS = (
    "local_codex_holiday_segment_delayed_response_v1",
    "local-b-01-shifted-booking-two-stage-visit",
    "local-b-02-cross-platform-disagreement-response",
    "local-b-03-holiday-segment-reservation-response",
)
DROP_PROGRAM_IDS = (
    "local_codex_cross_platform_directional_aftermath_repair_v1",
    "local_codex_weekday_bucket_exact_lag_v1",
)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line, parse_constant=_reject_constant)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(
                row,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _worker(job: dict[str, Any]) -> dict[str, Any]:
    source_pool = Path(job["source_pool"])
    program = TaskProgramIR.from_dict(job["program"])
    preflight_context = {
        parameter.name: parameter.values[0]
        for parameter in program.context_search.parameters
    }
    render_semantic_explicit(program, preflight_context)
    source_paths = {
        source.role: source_pool / "inputs" / "recruit" / f"{source.role}.csv"
        for source in program.source_roles
    }
    relative_paths = {
        source.role: f"inputs/recruit/{source.role}.csv"
        for source in program.source_roles
    }
    view_manifest = _read_json(
        source_pool / "inputs" / "recruit" / "view_manifest.json"
    )
    reports: list[dict[str, Any]] = []
    episodes = []
    if job["kind"] == "existing":
        origin = (
            "revalidated_overridden_kept_program"
            if job["overridden"]
            else "revalidated_existing_renderer_supported_program"
        )
        for expected in job["expected"]:
            context = expected["gold_program"]["context"]
            episode = validate_episode(program, context, source_paths)
            observed = episode.result
            comparisons = {
                "answer": observed.answer == expected["gold_answer"],
                "checkpoints": observed.checkpoints
                == expected["gold_program"]["checkpoints"],
                "node_relation_hashes": observed.relation_hashes
                == expected["gold_program"]["node_relation_hashes"],
                "candidate_count": observed.candidate_count
                == expected["gold_program"]["candidate_count"],
            }
            if not all(comparisons.values()):
                raise RuntimeError(
                    f"legacy revalidation drift for {program.program_id}: {comparisons}"
                )
            episodes.append(episode)
            reports.append(
                {
                    "program_id": program.program_id,
                    "origin": origin,
                    "source_task_id": expected["task_id"],
                    "context": episode.context,
                    "legacy_parity": comparisons,
                    "override_program": job["overridden"],
                }
            )
        arm = "renderer_complete_pool_revalidated_existing_v1"
    else:
        profile = _read_json(source_pool / "dataset_profile.json")
        episodes, rejections = find_valid_episodes(
            program,
            profile["contexts"],
            source_paths,
            episode_limit=2,
        )
        if len(episodes) != 2:
            raise RuntimeError(
                f"replacement {program.program_id} yielded {len(episodes)} episodes: "
                f"{rejections[:5]}"
            )
        arm = "blind_local_codex_renderer_replacement_v1"
        for episode in episodes:
            reports.append(
                {
                    "program_id": program.program_id,
                    "origin": "blind_schema_only_proposal_with_sanitized_contract_repair",
                    "source_task_id": None,
                    "context": episode.context,
                    "candidate_rejections_before_acceptance": rejections,
                }
            )

    agent_rows: list[dict[str, Any]] = []
    gold_rows: list[dict[str, Any]] = []
    for episode, report in zip(episodes, reports, strict=True):
        semantic_question = render_semantic_explicit(program, episode.context)
        agent, gold = materialize_episode_rows(
            program,
            episode,
            relative_source_paths=relative_paths,
            view_manifest=view_manifest,
            arm=arm,
            proposal_slot=job["slot"],
        )
        gold["provenance"]["engineering_pool_origin"] = report["origin"]
        report.update(
            {
                "new_task_id": agent["task_id"],
                "candidate_count": episode.result.candidate_count,
                "semantic_explicit_chars": len(semantic_question),
                "select_top_total_order": list(episode.ranking_checks),
                "metamorphic_count": len(episode.metamorphic_variants),
                "necessity_count": len(episode.necessity_checks),
            }
        )
        agent_rows.append(agent)
        gold_rows.append(gold)
    print(
        f"validated {program.program_id}: {len(agent_rows)} episodes",
        flush=True,
    )
    return {
        "slot": job["slot"],
        "program_id": program.program_id,
        "program": program.to_dict(),
        "agents": agent_rows,
        "gold": gold_rows,
        "reports": reports,
    }


def _assert_total_order_validation(results: list[dict[str, Any]]) -> None:
    for result in results:
        select_top_ids = {
            node["id"]
            for node in result["program"]["nodes"]
            if node["op"] == "SELECT_TOP"
        }
        if not select_top_ids:
            raise RuntimeError(
                f"program has no SELECT_TOP validation target: {result['program_id']}"
            )
        for row in result["gold"]:
            checks = row.get("validation", {}).get("select_top_total_order", [])
            observed_ids = [check.get("node_id") for check in checks]
            if (
                len(checks) != len(select_top_ids)
                or set(observed_ids) != select_top_ids
            ):
                raise RuntimeError(
                    "SELECT_TOP total-order validation coverage mismatch for "
                    f"{result['program_id']}:{row.get('task_id')}"
                )
            if any(
                check.get("status") != "pass" or check.get("top_tie_count") != 1
                for check in checks
            ):
                raise RuntimeError(
                    "SELECT_TOP total-order validation failed for "
                    f"{result['program_id']}:{row.get('task_id')}"
                )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-pool", type=Path, required=True)
    parser.add_argument("--program-a", type=Path, required=True)
    parser.add_argument("--program-b", type=Path, required=True)
    parser.add_argument(
        "--override-program",
        type=Path,
        action="append",
        default=[],
        metavar="PATH",
        help=(
            "Replace a kept program by matching program_id; repeat for multiple "
            "programs. Legacy source-pool rows remain the expected validation oracle."
        ),
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    source_pool = args.source_pool.resolve()
    output_dir = args.output_dir.resolve()
    if output_dir.exists():
        raise RuntimeError("output directory must not already exist")

    old_gold = _read_jsonl(source_pool / "gold_key.jsonl")
    by_program: dict[str, list[dict[str, Any]]] = {}
    for row in old_gold:
        program_id = row["gold_program"]["task_program_ir"]["program_id"]
        by_program.setdefault(program_id, []).append(row)
    if set(KEEP_PROGRAM_IDS) - set(by_program):
        raise RuntimeError("source pool is missing a required kept program")
    if set(DROP_PROGRAM_IDS) - set(by_program):
        raise RuntimeError("source pool is missing an expected dropped program")

    override_programs: dict[str, dict[str, Any]] = {}
    override_paths: dict[str, Path] = {}
    for raw_path in args.override_program:
        path = raw_path.resolve()
        program = TaskProgramIR.from_dict(_read_json(path))
        program_id = program.program_id
        if program_id not in KEEP_PROGRAM_IDS:
            raise RuntimeError(
                f"override program_id must name a kept program: {program_id}"
            )
        if program_id in override_programs:
            raise RuntimeError(f"duplicate override for kept program: {program_id}")
        override_programs[program_id] = program.to_dict()
        override_paths[program_id] = path

    jobs: list[dict[str, Any]] = []
    for slot, program_id in enumerate(KEEP_PROGRAM_IDS):
        expected = by_program[program_id]
        if len(expected) != 2:
            raise RuntimeError(f"expected two legacy episodes for {program_id}")
        jobs.append(
            {
                "slot": slot,
                "kind": "existing",
                "source_pool": str(source_pool),
                "program": override_programs.get(
                    program_id, expected[0]["gold_program"]["task_program_ir"]
                ),
                "expected": expected,
                "overridden": program_id in override_programs,
            }
        )
    for offset, path in enumerate((args.program_a, args.program_b), start=len(jobs)):
        jobs.append(
            {
                "slot": offset,
                "kind": "replacement",
                "source_pool": str(source_pool),
                "program": _read_json(path.resolve()),
                "expected": [],
                "overridden": False,
            }
        )

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        results = list(executor.map(_worker, jobs))
    results.sort(key=lambda item: item["slot"])
    agents = [row for result in results for row in result["agents"]]
    gold = [row for result in results for row in result["gold"]]
    reports = [row for result in results for row in result["reports"]]
    if len(agents) != 12 or len(gold) != 12:
        raise RuntimeError("complete pool must contain exactly 12 paired rows")
    task_ids = [row["task_id"] for row in agents]
    if len(task_ids) != len(set(task_ids)) or task_ids != [
        row["task_id"] for row in gold
    ]:
        raise RuntimeError("task ids are not unique and paired")
    _assert_total_order_validation(results)

    with tempfile.TemporaryDirectory(
        prefix="v3-complete-pool-", dir=output_dir.parent
    ) as raw_staging:
        staging = Path(raw_staging) / output_dir.name
        staging.mkdir()
        shutil.copytree(source_pool / "inputs", staging / "inputs")
        shutil.copy2(
            source_pool / "dataset_profile.json", staging / "dataset_profile.json"
        )
        program_dir = staging / "programs"
        program_dir.mkdir()
        for result in results:
            _write_json(
                program_dir / f"{result['slot']:02d}_{result['program_id']}.json",
                result["program"],
            )
        _write_jsonl(staging / "agent_tasks.jsonl", agents)
        _write_jsonl(staging / "gold_key.jsonl", gold)
        _write_jsonl(staging / "revalidation_report.jsonl", reports)
        (staging / "README.md").write_text(
            "# Generator v3 renderer-complete engineering pool\n\n"
            "This is a post-hoc renderer-compatibility pool, not a preregistered or "
            "hardness-screened benchmark. It contains six compositions with two fully "
            "revalidated episodes each. Formal gold validity remains false until blind "
            "human semantic audit.\n",
            encoding="utf-8",
        )
        files = {
            str(path.relative_to(staging)): _sha256(path)
            for path in sorted(staging.rglob("*"))
            if path.is_file()
        }
        git_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True
        ).strip()
        dirty_status = subprocess.check_output(
            ["git", "status", "--porcelain=v1", "-z"], text=False
        )
        dirty_paths = subprocess.check_output(
            [
                "git",
                "ls-files",
                "--modified",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            text=False,
        ).split(b"\0")
        dirty_snapshot = hashlib.sha256()
        dirty_snapshot.update(dirty_status)
        for raw_path in sorted(path for path in dirty_paths if path):
            path = Path(raw_path.decode("utf-8"))
            dirty_snapshot.update(raw_path)
            dirty_snapshot.update(b"\0")
            dirty_snapshot.update(path.read_bytes())
        manifest = {
            "artifact_kind": "generator_v3_renderer_complete_engineering_pool",
            "status": "provisional_verified_not_hardness_screened",
            "formal_gold_valid": False,
            "stable_hard": False,
            "program_count": 6,
            "episode_count": 12,
            "episodes_per_program": 2,
            "selection_disclosure": (
                "post_hoc engineering pool rebuilt before baseline; four renderer-supported "
                "pilot programs retained and two aggregate programs replaced by blind "
                "schema-only proposals"
            ),
            "kept_program_ids": list(KEEP_PROGRAM_IDS),
            "overridden_kept_program_ids": sorted(override_programs),
            "dropped_program_ids": list(DROP_PROGRAM_IDS),
            "drop_reason": "T_semantic_explicit does not support GROUP_AGG",
            "replacement_program_ids": [
                result["program_id"] for result in results if result["slot"] >= 4
            ],
            "validation": {
                "all_episodes_reexecuted": True,
                "pandas_duckdb_node_agreement": True,
                "row_column_metamorphic_per_episode": 2,
                "source_necessity_all_declared_roles": True,
                "select_top_total_order_all_nodes": True,
                "semantic_explicit_renderable_all_episodes": True,
                "blind_human_semantic_audit": False,
            },
            "source": {
                "agent_tasks_sha256": _sha256(source_pool / "agent_tasks.jsonl"),
                "gold_key_sha256": _sha256(source_pool / "gold_key.jsonl"),
                "candidate_pool_manifest_sha256": _sha256(
                    source_pool / "candidate_pool_manifest.json"
                ),
                "replacement_a_sha256": _sha256(args.program_a.resolve()),
                "replacement_b_sha256": _sha256(args.program_b.resolve()),
                "override_program_sha256": {
                    program_id: _sha256(path)
                    for program_id, path in sorted(override_paths.items())
                },
                "freeze_script_sha256": _sha256(Path(__file__).resolve()),
            },
            "validator_git_sha": git_sha,
            "validator_dirty_status_sha256": hashlib.sha256(dirty_status).hexdigest(),
            "validator_dirty_snapshot_sha256": dirty_snapshot.hexdigest(),
            "candidate_counts": [row["candidate_count"] for row in reports],
            "files": files,
        }
        _write_json(staging / "candidate_pool_manifest.json", manifest)
        staging.replace(output_dir)
    print(json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2))
    return 0


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is forbidden: {value}")


if __name__ == "__main__":
    raise SystemExit(main())
