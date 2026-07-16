from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import shutil
from typing import Any, Iterable, Mapping

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl

from .p2_intent import materialize_p2_slice, write_p2_artifact


COHORT_PROTOCOL = "generator_v3_p2_fixed_cohort_v2"
REQUIRED_SHARED_MANIFEST_FIELDS = (
    "protocol",
    "git_sha",
    "implementation_sha256",
    "dataset_profile_sha256",
    "llm_profile_sha256",
    "source_binding",
    "view_manifest",
    "provider",
    "model",
    "codex_reasoning_effort",
    "request_controls_sha256",
    "episodes_per_program",
)


def select_fixed_cohort(
    rows: Iterable[tuple[dict[str, Any], dict[str, Any]]],
    *,
    count: int,
    excluded_task_ids: set[str],
    max_episodes_per_program: int,
    surface_sha256_by_task_id: Mapping[str, str] | None = None,
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[dict[str, Any]]]:
    if count < 1 or max_episodes_per_program < 1:
        raise ValueError("count and max_episodes_per_program must be positive")
    unique: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    inventory: list[dict[str, Any]] = []
    for agent, gold in rows:
        task_id = str(agent.get("task_id") or "")
        if not task_id or gold.get("task_id") != task_id:
            raise ValueError("agent/gold task_id mismatch")
        existing = unique.get(task_id)
        if existing:
            if existing != (agent, gold):
                raise ValueError(f"conflicting duplicate task_id: {task_id}")
            inventory.append({"task_id": task_id, "status": "duplicate_exact"})
            continue
        unique[task_id] = (deepcopy(agent), deepcopy(gold))

    eligible: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for task_id, pair in unique.items():
        provenance = pair[1].get("provenance", {})
        program_sha = provenance.get("program_sha256")
        episode_sha = provenance.get("episode_sha256")
        if not isinstance(program_sha, str) or len(program_sha) != 64:
            raise ValueError(f"invalid program_sha256: {task_id}")
        if not isinstance(episode_sha, str) or len(episode_sha) != 64:
            raise ValueError(f"invalid episode_sha256: {task_id}")
        if task_id in excluded_task_ids:
            inventory.append(
                {
                    "task_id": task_id,
                    "program_sha256": program_sha,
                    "episode_sha256": episode_sha,
                    "status": "excluded_calibration_split",
                }
            )
            continue
        eligible[program_sha].append(pair)

    for program_rows in eligible.values():
        program_rows.sort(
            key=lambda pair: (
                pair[1]["provenance"]["episode_sha256"],
                pair[0]["task_id"],
            )
        )
    selected: list[tuple[dict[str, Any], dict[str, Any]]] = []
    selected_surfaces: dict[str, str] = {}
    duplicate_surfaces: dict[str, str] = {}
    for episode_index in range(max_episodes_per_program):
        for program_sha in sorted(eligible):
            program_rows = eligible[program_sha]
            if episode_index < len(program_rows):
                pair = program_rows[episode_index]
                task_id = str(pair[0]["task_id"])
                if surface_sha256_by_task_id is not None:
                    surface_sha256 = surface_sha256_by_task_id.get(task_id)
                    if not isinstance(surface_sha256, str) or len(surface_sha256) != 64:
                        raise ValueError(f"invalid P2 agent surface sha256: {task_id}")
                    duplicate_of = selected_surfaces.get(surface_sha256)
                    if duplicate_of is not None:
                        duplicate_surfaces[task_id] = duplicate_of
                        continue
                    selected_surfaces[surface_sha256] = task_id
                selected.append(pair)
                if len(selected) == count:
                    break
        if len(selected) == count:
            break
    if len(selected) < count:
        raise ValueError(
            f"insufficient eligible tasks: required={count} observed={len(selected)}"
        )

    selected_ids = {pair[0]["task_id"] for pair in selected}
    for task_id, pair in unique.items():
        if task_id in excluded_task_ids:
            continue
        provenance = pair[1]["provenance"]
        row = {
                "task_id": task_id,
                "program_sha256": provenance["program_sha256"],
                "episode_sha256": provenance["episode_sha256"],
                "status": (
                    "selected"
                    if task_id in selected_ids
                    else (
                        "rejected_duplicate_agent_surface"
                        if task_id in duplicate_surfaces
                        else "not_selected_fixed_count"
                    )
                ),
            }
        if task_id in duplicate_surfaces:
            row["duplicate_surface_of_task_id"] = duplicate_surfaces[task_id]
        inventory.append(row)
    inventory.sort(key=lambda row: (row["task_id"], row["status"]))
    return selected, inventory


def _load_generation_artifacts(
    paths: list[Path],
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[dict[str, Any]]]:
    if not paths:
        raise ValueError("at least one generation artifact is required")
    all_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    source_records: list[dict[str, Any]] = []
    reference: dict[str, Any] | None = None
    occupied_slots: set[int] = set()
    for path in paths:
        manifest_path = path / "generation_manifest.json"
        agent_path = path / "agent_tasks.jsonl"
        gold_path = path / "gold_key.jsonl"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("run_status") not in {"completed", "retryable_provider_failure"}:
            raise ValueError(f"generation artifact is not finalized: {path}")
        if sha256_file(agent_path) != manifest.get("agent_tasks_sha256"):
            raise ValueError(f"agent task hash mismatch: {path}")
        if sha256_file(gold_path) != manifest.get("gold_key_sha256"):
            raise ValueError(f"gold hash mismatch: {path}")
        shared = {key: manifest.get(key) for key in REQUIRED_SHARED_MANIFEST_FIELDS}
        if reference is None:
            reference = shared
        elif shared != reference:
            raise ValueError(f"generation shard metadata drift: {path}")
        start = int(manifest["proposal_slot_offset"])
        count = int(manifest["proposal_count"])
        slots = set(range(start, start + count))
        if occupied_slots & slots:
            raise ValueError("generation shard proposal slots overlap")
        occupied_slots.update(slots)
        agents = read_jsonl(agent_path)
        gold = read_jsonl(gold_path)
        if [row["task_id"] for row in agents] != [row["task_id"] for row in gold]:
            raise ValueError(f"generation agent/gold order mismatch: {path}")
        all_pairs.extend(zip(agents, gold, strict=True))
        source_records.append(
            {
                "path": str(path),
                "generation_manifest_sha256": sha256_file(manifest_path),
                "run_status": manifest["run_status"],
                "proposal_slot_offset": start,
                "proposal_count": count,
                "agent_tasks_sha256": manifest["agent_tasks_sha256"],
                "gold_key_sha256": manifest["gold_key_sha256"],
            }
        )
    return all_pairs, source_records


def _copy_bound_views(source_artifact: Path, p2_root: Path) -> dict[str, str]:
    source_dir = source_artifact / "inputs" / "recruit"
    target_dir = p2_root / "inputs" / "recruit"
    target_dir.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for source in sorted(source_dir.iterdir()):
        if not source.is_file():
            continue
        target = target_dir / source.name
        shutil.copyfile(source, target)
        hashes[source.name] = sha256_file(target)
    if not hashes:
        raise ValueError("bound Recruit views are missing")
    return hashes


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--generation-artifact", type=Path, action="append", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--max-episodes-per-program", type=int, default=2)
    parser.add_argument("--exclude-task-id", action="append", default=[])
    args = parser.parse_args()
    if args.output_dir.exists() and any(args.output_dir.iterdir()):
        raise ValueError("output directory must be absent or empty")

    pairs, source_records = _load_generation_artifacts(args.generation_artifact)
    surface_sha256_by_task_id: dict[str, str] = {}
    for agent, gold in pairs:
        task_id = str(agent["task_id"])
        if task_id in surface_sha256_by_task_id:
            continue
        _, rendered_gold = materialize_p2_slice(
            [agent],
            [gold],
            task_ids=[task_id],
        )
        surface_sha256_by_task_id[task_id] = rendered_gold[0]["provenance"][
            "p2_agent_surface_sha256"
        ]
    selected, inventory = select_fixed_cohort(
        pairs,
        count=args.count,
        excluded_task_ids=set(args.exclude_task_id),
        max_episodes_per_program=args.max_episodes_per_program,
        surface_sha256_by_task_id=surface_sha256_by_task_id,
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    source_root = args.output_dir / "source"
    source_root.mkdir()
    source_agents = [pair[0] for pair in selected]
    source_gold = [pair[1] for pair in selected]
    source_agent_path = source_root / "agent_tasks.jsonl"
    source_gold_path = source_root / "gold_key.jsonl"
    write_jsonl(source_agent_path, source_agents)
    write_jsonl(source_gold_path, source_gold)
    selection_ids = [row["task_id"] for row in source_agents]
    p2_agents, p2_gold = materialize_p2_slice(
        source_agents,
        source_gold,
        task_ids=selection_ids,
    )
    p2_root = args.output_dir / "p2"
    p2_manifest = write_p2_artifact(
        agents=p2_agents,
        gold=p2_gold,
        output_dir=p2_root,
        source_agent_path=source_agent_path,
        source_gold_path=source_gold_path,
        artifact_kind="generator_v3_p2_measured_hard_development_cohort",
        status="prebaseline_frozen_non_unique_reference_hybrid_evaluation_only",
    )
    view_hashes = _copy_bound_views(args.generation_artifact[0], p2_root)
    inventory_path = args.output_dir / "candidate_inventory.jsonl"
    write_jsonl(inventory_path, inventory)
    manifest = {
        "cohort_protocol": COHORT_PROTOCOL,
        "cohort_implementation_sha256": sha256_file(Path(__file__)),
        "status": "prebaseline_frozen",
        "task_count": len(p2_agents),
        "selection_policy": (
            "program_sha256_round_robin_then_episode_sha256_"
            "skip_duplicate_p2_agent_surface_v2"
        ),
        "max_episodes_per_program": args.max_episodes_per_program,
        "excluded_task_ids": sorted(set(args.exclude_task_id)),
        "selection_order_task_ids": selection_ids,
        "materialized_task_ids": p2_manifest["selected_task_ids"],
        "distinct_program_count": len(
            {row["provenance"]["program_sha256"] for row in source_gold}
        ),
        "source_generation_artifacts": source_records,
        "files": {
            "source/agent_tasks.jsonl": sha256_file(source_agent_path),
            "source/gold_key.jsonl": sha256_file(source_gold_path),
            "p2/p2_intent_manifest.json": sha256_file(
                p2_root / "p2_intent_manifest.json"
            ),
            "p2/agent_tasks.p2_intent_only.jsonl": sha256_file(
                p2_root / "agent_tasks.p2_intent_only.jsonl"
            ),
            "p2/gold_key.p2_intent_only.jsonl": sha256_file(
                p2_root / "gold_key.p2_intent_only.jsonl"
            ),
            "candidate_inventory.jsonl": sha256_file(inventory_path),
        },
        "bound_view_sha256": view_hashes,
        "baseline_outcomes_used_for_selection": False,
        "stable_hard_claim_allowed": False,
    }
    manifest["identity_sha256"] = canonical_sha256(manifest)
    (args.output_dir / "cohort_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"task_count": len(p2_agents), "identity": manifest["identity_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
