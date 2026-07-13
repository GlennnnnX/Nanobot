from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
import importlib.metadata
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any
import uuid

from evaluation.scoring.json_utils import strict_json_dumps
from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.task_views import join_agent_gold
from public_mtts_generator.v2.artifacts import (
    tree_sha256,
    write_human_audit_checklist,
)
from public_mtts_generator.v2.static.artifacts import build_static_task_artifacts
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.metamorphic import (
    normalize_shifted_oracle_run,
    shift_bundle_dates,
    shuffle_bundle_rows,
)
from public_mtts_generator.v2.static.operators.bdg2 import register_bdg2
from public_mtts_generator.v2.static.operators.recruit import register_recruit
from public_mtts_generator.v2.static.operators.rel_stack import register_rel_stack
from public_mtts_generator.v2.static.operators.walmart import register_walmart
from public_mtts_generator.v2.static.pipeline import (
    CandidateRecord,
    FamilyRuntime,
    WORKER_PROTOCOL,
    build_default_runtimes,
    build_worker_job,
    oracle_run_from_payload,
    oracle_run_to_payload,
    scan_family_candidates,
    semantic_episode_key,
    semantic_group_id,
    supervise_process,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
)
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match
from public_mtts_generator.v2.validation import assert_agent_artifacts_safe


GENERATOR_VERSION = "2.1-static.2"
DEFAULT_SEED = 20260711


class GenerationFailed(RuntimeError):
    def __init__(self, message: str, *, output_root: Path) -> None:
        super().__init__(message)
        self.output_root = output_root


@dataclass(frozen=True)
class ValidatedCandidate:
    record: CandidateRecord
    shuffle_bundle: MaterializedBundle
    shuffle_primary: OracleRun
    shuffle_oracle: OracleRun
    shift_bundle: MaterializedBundle
    shift_primary: OracleRun
    shift_oracle: OracleRun


@dataclass(frozen=True)
class GenerationResult:
    output_root: Path
    base_task_count: int
    variant_task_count: int
    inventory_count: int
    selected_by_family: dict[str, int]
    status: str
    output_tree_sha256: str


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        strict_json_dumps(
            dict(payload),
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _link_or_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _copy_bundle(
    bundle: MaterializedBundle,
    output_dir: Path,
) -> MaterializedBundle:
    output_dir.mkdir(parents=True, exist_ok=False)
    for filename in dict.fromkeys(bundle.table_roles.values()):
        _link_or_copy(bundle.bundle_dir / filename, output_dir / filename)
    return MaterializedBundle(
        context=dict(bundle.context),
        table_roles=dict(bundle.table_roles),
        diagnostics=dict(bundle.diagnostics),
        bundle_dir=output_dir,
    )


def _run_dual(
    runtime: FamilyRuntime,
    bundle: MaterializedBundle,
    *,
    timeout_seconds: float,
    scratch_dir: Path,
) -> tuple[OracleRun, OracleRun]:
    result = supervise_process(
        build_worker_job(runtime.family, bundle),
        timeout_seconds=timeout_seconds,
        scratch_dir=scratch_dir,
    )
    if result.get("outcome") != "accepted":
        raise AssertionError(
            f"{runtime.family}: variant dual oracle failed: {result.get('reject_code')}"
        )
    primary_payload = result.get("primary", {}).get("run")
    oracle_payload = result.get("oracle", {}).get("run")
    if not isinstance(primary_payload, dict) or not isinstance(oracle_payload, dict):
        raise AssertionError(f"{runtime.family}: worker omitted variant oracle runs")
    primary = oracle_run_from_payload(primary_payload)
    oracle = oracle_run_from_payload(oracle_payload)
    assert_oracle_runs_match(primary, oracle)
    return primary, oracle


def _assert_missing_roles(
    runtime: FamilyRuntime,
    bundle: MaterializedBundle,
    *,
    scratch_root: Path,
) -> int:
    checks = 0
    for role in runtime.metadata.required_table_roles:
        target = scratch_root / role
        target.mkdir(parents=True, exist_ok=False)
        for present_role, filename in bundle.table_roles.items():
            if present_role != role:
                _link_or_copy(bundle.bundle_dir / filename, target / filename)
        counterfactual = replace(bundle, bundle_dir=target)
        for label, executor in (
            ("primary", runtime.executors.primary),
            ("oracle", runtime.executors.oracle),
        ):
            try:
                executor(runtime.family, counterfactual)
            except (FileNotFoundError, ValueError):
                pass
            else:
                raise AssertionError(
                    f"{runtime.family}: {label} accepted missing role {role}"
                )
        checks += 1
        shutil.rmtree(target)
    return checks


def _without_hash_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_hash_fields(child)
            for key, child in value.items()
            if "sha256" not in str(key)
        }
    if isinstance(value, (list, tuple)):
        return [_without_hash_fields(child) for child in value]
    return value


def _relation_hashes(
    value: Any,
    *,
    path: tuple[str, ...] = (),
    within_relation: bool = False,
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if isinstance(value, dict):
        for raw_key, child in value.items():
            key = str(raw_key)
            child_path = (*path, key)
            child_within_relation = within_relation or "relation" in key
            if child_within_relation and isinstance(child, str) and len(child) == 64:
                hashes[".".join(child_path)] = child
            hashes.update(
                _relation_hashes(
                    child,
                    path=child_path,
                    within_relation=child_within_relation,
                )
            )
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            hashes.update(
                _relation_hashes(
                    child,
                    path=(*path, str(index)),
                    within_relation=within_relation,
                )
            )
    return hashes


def _assert_shift_semantics(
    runtime: FamilyRuntime,
    base: OracleRun,
    shifted: OracleRun,
) -> None:
    normalized = normalize_shifted_oracle_run(runtime.family, shifted)
    base_payload = _without_hash_fields(oracle_run_to_payload(base))
    normalized_payload = _without_hash_fields(oracle_run_to_payload(normalized))
    if canonical_sha256(base_payload) != canonical_sha256(normalized_payload):
        raise AssertionError(
            f"{runtime.family}: shifted oracle does not inverse-normalize to base"
        )
    if canonical_sha256(base.full_answer) == canonical_sha256(shifted.full_answer):
        raise AssertionError(f"{runtime.family}: date shift changed no answer fields")
    if base.candidate_relation_sha256 == shifted.candidate_relation_sha256:
        raise AssertionError(
            f"{runtime.family}: date shift did not change raw candidate relation hash"
        )
    base_relation_hashes = _relation_hashes(base.full_answer)
    shifted_relation_hashes = _relation_hashes(shifted.full_answer)
    if set(base_relation_hashes) != set(shifted_relation_hashes):
        raise AssertionError(
            f"{runtime.family}: shifted relation hash fields changed shape"
        )
    unchanged = [
        path
        for path, value in base_relation_hashes.items()
        if shifted_relation_hashes[path] == value
    ]
    if unchanged:
        raise AssertionError(
            f"{runtime.family}: date shift left relation hashes unchanged: "
            + ", ".join(unchanged)
        )


def _validate_candidate(
    runtime: FamilyRuntime,
    record: CandidateRecord,
    *,
    post_root: Path,
    timeout_seconds: float,
    seed: int,
) -> tuple[ValidatedCandidate, int]:
    if record.bundle is None or record.primary_run is None or record.oracle_run is None:
        raise AssertionError("post validation requires an admitted dual-oracle record")
    candidate_root = (
        post_root
        / canonical_sha256({"family": runtime.family, "context": record.context})[:24]
    )
    candidate_root.mkdir(parents=True, exist_ok=False)
    missing_checks = _assert_missing_roles(
        runtime,
        record.bundle,
        scratch_root=candidate_root / "missing_roles",
    )
    shuffle = shuffle_bundle_rows(
        record.bundle,
        candidate_root / "row_order_shuffle",
        seed=seed,
    )
    shuffle_primary, shuffle_oracle = _run_dual(
        runtime,
        shuffle,
        timeout_seconds=timeout_seconds,
        scratch_dir=candidate_root / ".workers-shuffle",
    )
    assert_oracle_runs_match(record.primary_run, shuffle_primary)
    shift = shift_bundle_dates(
        runtime.family,
        record.bundle,
        candidate_root / "date_shift",
    )
    shift_primary, shift_oracle = _run_dual(
        runtime,
        shift,
        timeout_seconds=timeout_seconds,
        scratch_dir=candidate_root / ".workers-shift",
    )
    _assert_shift_semantics(runtime, record.primary_run, shift_primary)
    roundtrip = shift_bundle_dates(
        runtime.family,
        shift,
        candidate_root / "date_shift_roundtrip",
        days=-runtime.metadata.date_shift_days,
    )
    roundtrip_primary, roundtrip_oracle = _run_dual(
        runtime,
        roundtrip,
        timeout_seconds=timeout_seconds,
        scratch_dir=candidate_root / ".workers-roundtrip",
    )
    assert_oracle_runs_match(record.primary_run, roundtrip_primary)
    assert_oracle_runs_match(record.oracle_run, roundtrip_oracle)
    return (
        ValidatedCandidate(
            record=record,
            shuffle_bundle=shuffle,
            shuffle_primary=shuffle_primary,
            shuffle_oracle=shuffle_oracle,
            shift_bundle=shift,
            shift_primary=shift_primary,
            shift_oracle=shift_oracle,
        ),
        missing_checks,
    )


@contextmanager
def _registered_runtimes(runtimes: Sequence[FamilyRuntime]):
    old_datasets = dict(DATASET_REGISTRY)
    old_operators = dict(OPERATOR_REGISTRY)
    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    try:
        adapters_by_dataset: dict[str, Any] = {}
        for runtime in runtimes:
            dataset = runtime.metadata.dataset
            if (
                dataset in adapters_by_dataset
                and adapters_by_dataset[dataset] is not runtime.adapter
            ):
                raise ValueError(f"{dataset}: runtimes use multiple adapters")
            adapters_by_dataset[dataset] = runtime.adapter
        expected = {"recruit", "bdg2", "rel_stack", "walmart"}
        if set(adapters_by_dataset) != expected:
            raise ValueError(
                "runtime datasets must contain exactly: " + ", ".join(sorted(expected))
            )
        register_recruit(adapters_by_dataset["recruit"])
        register_bdg2(adapters_by_dataset["bdg2"])
        register_rel_stack(adapters_by_dataset["rel_stack"])
        register_walmart(adapters_by_dataset["walmart"])
        yield
    finally:
        DATASET_REGISTRY.clear()
        DATASET_REGISTRY.update(old_datasets)
        OPERATOR_REGISTRY.clear()
        OPERATOR_REGISTRY.update(old_operators)


def _code_tree_sha256() -> str:
    repo_root = Path(__file__).resolve().parents[3]
    source_roots = (
        repo_root / "public_mtts_generator" / "v2",
        repo_root / "hybrid_benchmark",
        repo_root / "evaluation" / "scoring",
    )
    files = {
        path.relative_to(repo_root).as_posix(): sha256_file(path)
        for source_root in source_roots
        for path in sorted(source_root.rglob("*.py"))
        if path.is_file()
    }
    return canonical_sha256(files)


def _git_state() -> dict[str, Any]:
    repo = Path(__file__).resolve().parents[3]

    def run(*args: str) -> bytes:
        return subprocess.run(
            ["git", *args],
            cwd=repo,
            check=True,
            capture_output=True,
        ).stdout

    commit_sha = os.fsdecode(run("rev-parse", "HEAD").strip())
    tracked_diff = run("diff", "--binary", "--no-ext-diff", "HEAD", "--")
    untracked_paths = sorted(
        os.fsdecode(item)
        for item in run("ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
        if item
    )
    untracked = [
        {
            "path": relative_path,
            "sha256": sha256_file(repo / relative_path),
        }
        for relative_path in untracked_paths
        if (repo / relative_path).is_file()
    ]
    dirty_payload = {
        "tracked_diff_sha256": canonical_sha256(tracked_diff.hex()),
        "untracked": untracked,
    }
    return {
        "commit_sha": commit_sha,
        "dirty": bool(tracked_diff or untracked),
        "dirty_sha256": canonical_sha256(dirty_payload),
    }


def _source_hashes(
    runtimes: Sequence[FamilyRuntime],
) -> dict[str, dict[str, str]]:
    by_dataset: dict[str, dict[str, str]] = {}
    for runtime in runtimes:
        if runtime.metadata.dataset not in by_dataset:
            hashes = runtime.adapter.source_hashes()
            manifest_path = runtime.adapter.source_manifest_path
            if manifest_path is not None and Path(manifest_path).is_file():
                hashes = {
                    **hashes,
                    "source_manifest.json": sha256_file(Path(manifest_path)),
                }
            by_dataset[runtime.metadata.dataset] = hashes
    return by_dataset


def _fresh_source_hashes(
    dataset_roots: Mapping[str, Path],
) -> dict[str, dict[str, str]]:
    return _source_hashes(build_default_runtimes(dataset_roots))


def _operator_hashes(runtimes: Sequence[FamilyRuntime]) -> dict[str, str]:
    return {
        runtime.family: canonical_sha256(asdict(runtime.metadata))
        for runtime in runtimes
    }


def _oracle_hashes(runtimes: Sequence[FamilyRuntime]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for runtime in runtimes:
        source = inspect.getsourcefile(runtime.executors.primary)
        if source is None:
            raise ValueError(f"{runtime.family}: oracle source file unavailable")
        result[runtime.family] = {
            "module_sha256": sha256_file(Path(source)),
            "primary_qualname": runtime.executors.primary.__qualname__,
            "oracle_qualname": runtime.executors.oracle.__qualname__,
        }
    return result


def _dependencies() -> dict[str, str]:
    return {
        name: importlib.metadata.version(name)
        for name in ("duckdb", "numpy", "pandas", "pyarrow")
    }


def _artifact_hashes(output_root: Path) -> dict[str, str]:
    names = (
        "agent_tasks.jsonl",
        "gold_key.jsonl",
        "metamorphic_agent_tasks.jsonl",
        "metamorphic_gold_key.jsonl",
        "candidate_inventory.jsonl",
        "human_audit_checklist.csv",
        "validation_report.json",
    )
    return {
        name: sha256_file(output_root / name)
        for name in names
        if (output_root / name).is_file()
    }


def _wrong_value(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + max(1.0, abs(value) * 0.5)
    if isinstance(value, str):
        return value + "__wrong"
    if isinstance(value, dict) and value:
        first = next(iter(value))
        return {**value, first: _wrong_value(value[first])}
    if isinstance(value, list) and value:
        return [_wrong_value(value[0]), *value[1:]]
    return "__wrong"


def _assert_scorer_contract(
    agent_tasks: Sequence[dict[str, Any]],
    gold_rows: Sequence[dict[str, Any]],
) -> tuple[int, int]:
    joined = join_agent_gold(list(agent_tasks), list(gold_rows))
    correct_passes = 0
    rejected_mutations = 0
    for task in joined:
        required = task["expected_output_schema"].get("required")
        full_answer = task["gold_program"].get("full_oracle_answer")
        if not isinstance(required, list) or not isinstance(full_answer, dict):
            raise AssertionError(f"{task['task_id']}: scorer contract is incomplete")
        visible = {field: full_answer[field] for field in required}
        correct = evaluate_one(
            task,
            {
                "final_answer": strict_json_dumps(
                    visible,
                    ensure_ascii=False,
                    sort_keys=True,
                )
            },
        )
        if correct.get("status") != "pass":
            raise AssertionError(
                f"{task['task_id']}: verified visible answer failed evaluator"
            )
        correct_passes += 1

        missing = dict(visible)
        missing.pop(required[0])
        extra = {**visible, "unexpected_field": "must_reject"}
        wrong = dict(visible)
        wrong[required[0]] = _wrong_value(wrong[required[0]])
        numeric_field = next(
            (
                field
                for field in required
                if isinstance(visible[field], (int, float))
                and not isinstance(visible[field], bool)
            ),
            None,
        )
        if numeric_field is None:
            raise AssertionError(f"{task['task_id']}: no numeric mutation target")
        nonfinite = dict(visible)
        nonfinite[numeric_field] = float("nan")
        mutation_texts = (
            strict_json_dumps(missing, ensure_ascii=False, sort_keys=True),
            strict_json_dumps(extra, ensure_ascii=False, sort_keys=True),
            strict_json_dumps(wrong, ensure_ascii=False, sort_keys=True),
            json.dumps(nonfinite, ensure_ascii=False, sort_keys=True),
        )
        for mutation in mutation_texts:
            if evaluate_one(task, {"final_answer": mutation}).get("status") == "pass":
                raise AssertionError(
                    f"{task['task_id']}: scorer accepted an invalid mutation"
                )
            rejected_mutations += 1
    return correct_passes, rejected_mutations


def _inventory_rows(
    records: Sequence[CandidateRecord],
    runtimes: Mapping[str, FamilyRuntime],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for record in sorted(
        records,
        key=lambda item: (item.family, item.canonical_context_key),
    ):
        row = record.inventory_row()
        row["context_pool_policy"] = runtimes[record.family].context_pool_policy
        rows.append(row)
    return rows


def _inventory_summary(
    rows: Sequence[Mapping[str, Any]],
    families: Sequence[str],
) -> dict[str, Any]:
    statuses = ("selected", "reserve", "rejected", "timeout")
    by_family: dict[str, dict[str, int]] = {}
    for family in families:
        family_rows = [row for row in rows if row["family"] == family]
        by_family[family] = {
            "declared": len(family_rows),
            **{
                status: sum(row["status"] == status for row in family_rows)
                for status in statuses
            },
        }
    return {
        "declared_contexts": len(rows),
        **{status: sum(row["status"] == status for row in rows) for status in statuses},
        "by_family": by_family,
    }


def _failure_publish(
    *,
    staging_root: Path,
    output_root: Path,
    records: Sequence[CandidateRecord],
    runtimes: Sequence[FamilyRuntime],
    source_hashes: Mapping[str, Any],
    targets: Mapping[str, int],
    reason: str,
) -> None:
    runtime_by_family = {runtime.family: runtime for runtime in runtimes}
    rows = _inventory_rows(records, runtime_by_family)
    shutil.rmtree(staging_root / ".scan", ignore_errors=True)
    shutil.rmtree(staging_root / ".post", ignore_errors=True)
    write_jsonl(staging_root / "candidate_inventory.jsonl", rows)
    deficient = [
        runtime.family
        for runtime in runtimes
        if sum(
            record.status == "selected" and record.family == runtime.family
            for record in records
        )
        < targets[runtime.family]
    ]
    report = {
        "schema_version": "public_mtts_static_validation_report_v1",
        "status": "generation_failed",
        "publishable": False,
        "automated_validity_pass": False,
        "reason": reason,
        "inventory": _inventory_summary(rows, [runtime.family for runtime in runtimes]),
        "deficient_families": deficient,
        "human_review_status": "not_started",
    }
    _write_json(staging_root / "validation_report.json", report)
    manifest = {
        "manifest_schema_version": "public_mtts_static_generation_manifest_v1",
        "protocol": "static_v1",
        "generator_version": GENERATOR_VERSION,
        "publishable": False,
        "failure_reason": reason,
        "requested_by_family": dict(sorted(targets.items())),
        "context_pool_policy": {
            runtime.family: runtime.context_pool_policy for runtime in runtimes
        },
        "source_hashes": source_hashes,
        "git": _git_state(),
        "generator_code_tree_sha256": _code_tree_sha256(),
        "artifact_hashes": _artifact_hashes(staging_root),
    }
    manifest["identity_sha256"] = canonical_sha256(manifest)
    _write_json(staging_root / "generation_manifest.json", manifest)
    os.replace(staging_root, output_root)


def _resolve_family_targets(
    runtimes: Sequence[FamilyRuntime],
    *,
    per_operator: int,
    overrides: Mapping[str, int] | None,
) -> dict[str, int]:
    families = {runtime.family for runtime in runtimes}
    requested = dict(overrides or {})
    unknown = sorted(set(requested) - families)
    if unknown:
        raise ValueError("unknown family target: " + ", ".join(unknown))
    invalid = sorted(
        family
        for family, count in requested.items()
        if isinstance(count, bool) or not isinstance(count, int) or count < 1
    )
    if invalid:
        raise ValueError("family targets must be positive integers: " + ", ".join(invalid))
    return {
        runtime.family: requested.get(runtime.family, per_operator)
        for runtime in runtimes
    }


def generate_static_candidates(
    *,
    dataset_roots: Mapping[str, Path],
    output_root: Path,
    per_operator: int = 5,
    family_targets: Mapping[str, int] | None = None,
    context_timeout_seconds: float = 300.0,
    seed: int = DEFAULT_SEED,
) -> GenerationResult:
    if per_operator < 1:
        raise ValueError("per_operator must be positive")
    if context_timeout_seconds <= 0:
        raise ValueError("context_timeout_seconds must be positive")
    output_root = Path(output_root).resolve()
    if output_root.exists():
        raise FileExistsError(f"static output already exists: {output_root}")
    output_root.parent.mkdir(parents=True, exist_ok=True)
    staging_root = output_root.parent / f".{output_root.name}.tmp-{uuid.uuid4().hex}"
    staging_root.mkdir(parents=True, exist_ok=False)
    scan_root = staging_root / ".scan"
    post_root = staging_root / ".post"
    scan_root.mkdir()
    post_root.mkdir()
    try:
        roots = {name: Path(path).resolve() for name, path in dataset_roots.items()}
        runtimes = build_default_runtimes(roots)
        targets = _resolve_family_targets(
            runtimes,
            per_operator=per_operator,
            overrides=family_targets,
        )
        runtime_by_family = {runtime.family: runtime for runtime in runtimes}
        start_code_hash = _code_tree_sha256()
        source_hashes = _source_hashes(runtimes)
        start_git_state = _git_state()
    except Exception:
        shutil.rmtree(staging_root)
        raise
    records: list[CandidateRecord] = []
    try:
        for runtime in runtimes:
            records.extend(
                scan_family_candidates(
                    family=runtime.family,
                    adapter=runtime.adapter,
                    per_operator=targets[runtime.family],
                    timeout_seconds=context_timeout_seconds,
                    scratch_root=scan_root,
                )
            )
        fatal = any(record.fatal for record in records)
        under_quota = any(
            sum(
                record.status in {"selected", "reserve"}
                and record.family == runtime.family
                for record in records
            )
            < targets[runtime.family]
            for runtime in runtimes
        )
        if fatal or under_quota:
            reason = "fatal_scan_error" if fatal else "insufficient_admitted_contexts"
            _failure_publish(
                staging_root=staging_root,
                output_root=output_root,
                records=records,
                runtimes=runtimes,
                source_hashes=source_hashes,
                targets=targets,
                reason=reason,
            )
            raise GenerationFailed(reason, output_root=output_root)

        validated: dict[tuple[str, str], ValidatedCandidate] = {}
        updated: dict[tuple[str, str], CandidateRecord] = {}
        for runtime in runtimes:
            target = targets[runtime.family]
            admitted = sorted(
                (
                    record
                    for record in records
                    if record.family == runtime.family
                    and record.status in {"selected", "reserve"}
                ),
                key=lambda record: record.rank or 10**9,
            )
            passing_rank = 0
            seen_episodes: set[str] = set()
            for record in admitted:
                identity = (record.family, record.canonical_context_key)
                episode = semantic_episode_key(runtime.metadata, record.primary_run)
                if episode in seen_episodes:
                    updated[identity] = replace(
                        record,
                        status="reserve",
                        reject_code="duplicate_semantic_episode",
                        semantic_episode_key=episode,
                    )
                    continue
                if passing_rank >= target:
                    updated[identity] = replace(
                        record,
                        status="reserve",
                        semantic_episode_key=episode,
                    )
                    continue
                try:
                    candidate, checks = _validate_candidate(
                        runtime,
                        record,
                        post_root=post_root,
                        timeout_seconds=context_timeout_seconds,
                        seed=seed,
                    )
                except (AssertionError, ValueError) as exc:
                    updated[identity] = replace(
                        record,
                        status="rejected",
                        reject_code="post_validation_rejected",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    continue
                passing_rank += 1
                seen_episodes.add(episode)
                post_validation = {
                    "missing_role_checks": checks,
                    "row_shuffle_exact": True,
                    "date_shift_normalized_match": True,
                    "date_shift_roundtrip_exact": True,
                }
                normalized_record = replace(
                    record,
                    status=("selected" if passing_rank <= target else "reserve"),
                    selected_slot=(
                        passing_rank if passing_rank <= target else None
                    ),
                    semantic_episode_key=episode,
                    post_validation=post_validation,
                )
                candidate = replace(candidate, record=normalized_record)
                updated[identity] = normalized_record
                validated[identity] = candidate
        records = [
            updated.get((record.family, record.canonical_context_key), record)
            for record in records
        ]
        missing_role_checks = sum(
            int((record.post_validation or {}).get("missing_role_checks", 0))
            for record in records
            if record.status == "selected"
        )
        deficient = [
            runtime.family
            for runtime in runtimes
            if sum(
                record.family == runtime.family and record.status == "selected"
                for record in records
            )
            < targets[runtime.family]
        ]
        if deficient:
            _failure_publish(
                staging_root=staging_root,
                output_root=output_root,
                records=records,
                runtimes=runtimes,
                source_hashes=source_hashes,
                targets=targets,
                reason="post_validation_quota_failure",
            )
            raise GenerationFailed(
                "post_validation_quota_failure",
                output_root=output_root,
            )

        task_data_root = staging_root / "task_data"
        task_data_root.mkdir()
        base_agents: list[dict[str, Any]] = []
        base_gold: list[dict[str, Any]] = []
        variant_agents: list[dict[str, Any]] = []
        variant_gold: list[dict[str, Any]] = []
        selected_records: dict[tuple[str, str], CandidateRecord] = {}
        with _registered_runtimes(runtimes):
            for runtime in runtimes:
                family_records = sorted(
                    (
                        record
                        for record in records
                        if record.family == runtime.family
                        and record.status == "selected"
                    ),
                    key=lambda record: record.selected_slot or 10**9,
                )
                for record in family_records:
                    identity = (record.family, record.canonical_context_key)
                    candidate = validated[identity]
                    context_slug = canonical_sha256(record.context)[:16]
                    relative_root = Path("task_data") / runtime.family / context_slug
                    base_bundle = _copy_bundle(
                        record.bundle,
                        staging_root / relative_root / "base",
                    )
                    shuffle_bundle = _copy_bundle(
                        candidate.shuffle_bundle,
                        staging_root / relative_root / "row_order_shuffle",
                    )
                    shift_bundle = _copy_bundle(
                        candidate.shift_bundle,
                        staging_root / relative_root / "date_shift",
                    )
                    group_id = semantic_group_id(runtime.metadata, record.context)
                    episode = record.semantic_episode_key
                    if episode is None:
                        raise AssertionError("selected record missing semantic episode")
                    task_variants = (
                        (
                            "base",
                            base_bundle,
                            record.primary_run,
                            record.oracle_run,
                        ),
                        (
                            "row_order_shuffle",
                            shuffle_bundle,
                            candidate.shuffle_primary,
                            candidate.shuffle_oracle,
                        ),
                        (
                            "date_shift",
                            shift_bundle,
                            candidate.shift_primary,
                            candidate.shift_oracle,
                        ),
                    )
                    for variant_kind, bundle, primary, oracle in task_variants:
                        if primary is None or oracle is None:
                            raise AssertionError("selected variant missing oracle run")
                        agent, gold = build_static_task_artifacts(
                            metadata=runtime.metadata,
                            bundle=bundle,
                            bundle_rel_dir=bundle.bundle_dir.relative_to(staging_root),
                            question=runtime.question_builder(
                                runtime.family,
                                bundle.context,
                            ),
                            primary_run=primary,
                            oracle_run=oracle,
                            source_hashes=source_hashes[runtime.metadata.dataset],
                            semantic_group_id=group_id,
                            semantic_episode_key=episode,
                            variant_kind=variant_kind,
                        )
                        gold["provenance"]["context_pool_policy"] = (
                            runtime.context_pool_policy
                        )
                        if variant_kind == "base":
                            base_agents.append(agent)
                            base_gold.append(gold)
                            selected_records[identity] = replace(
                                record,
                                task_id=agent["task_id"],
                            )
                        else:
                            variant_agents.append(agent)
                            variant_gold.append(gold)
        records = [
            selected_records.get((record.family, record.canonical_context_key), record)
            for record in records
        ]
        assert_agent_artifacts_safe([*base_agents, *variant_agents])
        expected_base = sum(targets.values())
        expected_variants = expected_base * 2
        if (
            len(base_agents) != expected_base
            or len(variant_agents) != expected_variants
        ):
            raise AssertionError("generated task counts do not match requested counts")
        all_task_ids = [task["task_id"] for task in [*base_agents, *variant_agents]]
        if len(all_task_ids) != len(set(all_task_ids)):
            raise AssertionError("generated base/variant task_ids are not unique")
        scorer_correct_passes, scorer_mutations_rejected = _assert_scorer_contract(
            [*base_agents, *variant_agents],
            [*base_gold, *variant_gold],
        )
        write_jsonl(staging_root / "agent_tasks.jsonl", base_agents)
        write_jsonl(staging_root / "gold_key.jsonl", base_gold)
        write_jsonl(
            staging_root / "metamorphic_agent_tasks.jsonl",
            variant_agents,
        )
        write_jsonl(
            staging_root / "metamorphic_gold_key.jsonl",
            variant_gold,
        )
        inventory_rows = _inventory_rows(records, runtime_by_family)
        write_jsonl(staging_root / "candidate_inventory.jsonl", inventory_rows)
        write_human_audit_checklist(
            staging_root / "human_audit_checklist.csv",
            [
                {
                    "task_id": agent["task_id"],
                    "dataset": gold["provenance"]["dataset"],
                    "family": gold["provenance"]["family"],
                    "variant_kind": "base",
                }
                for agent, gold in zip(base_agents, base_gold, strict=True)
            ],
        )
        shutil.rmtree(scan_root)
        shutil.rmtree(post_root)
        report = {
            "schema_version": "public_mtts_static_validation_report_v1",
            "status": "automated_pass",
            "publishable": False,
            "automated_validity_pass": True,
            "expected": {
                "family_count": len(runtimes),
                "default_per_family": per_operator,
                "by_family": dict(sorted(targets.items())),
                "base_tasks": expected_base,
                "variant_tasks": expected_variants,
            },
            "inventory": _inventory_summary(
                inventory_rows,
                [runtime.family for runtime in runtimes],
            ),
            "checks": {
                "dual_oracle_base": {
                    "passed": len(base_agents),
                    "expected": expected_base,
                },
                "dual_oracle_variant": {
                    "passed": len(variant_agents),
                    "expected": expected_variants,
                },
                "metamorphic_relation": {
                    "passed": len(variant_agents),
                    "expected": expected_variants,
                },
                "missing_table_rejection": {
                    "passed": missing_role_checks,
                    "expected": sum(
                        len(runtime.metadata.required_table_roles)
                        * targets[runtime.family]
                        for runtime in runtimes
                    ),
                },
                "agent_artifact_leakage_findings": 0,
                "scorer_correct_answer": {
                    "passed": scorer_correct_passes,
                    "expected": expected_base + expected_variants,
                },
                "scorer_invalid_mutations_rejected": {
                    "passed": scorer_mutations_rejected,
                    "expected": (expected_base + expected_variants) * 4,
                },
            },
            "deficient_families": [],
            "candidate_inventory_sha256": sha256_file(
                staging_root / "candidate_inventory.jsonl"
            ),
            "human_review_status": "pending",
            "release_gate": ("closed_pending_human_audit_and_baseline_calibration"),
        }
        _write_json(staging_root / "validation_report.json", report)
        if _fresh_source_hashes(roots) != source_hashes:
            raise RuntimeError("source hashes changed during static generation")
        if _code_tree_sha256() != start_code_hash:
            raise RuntimeError("generator code changed during static generation")
        if _git_state() != start_git_state:
            raise RuntimeError("git state changed during static generation")
        dependencies = _dependencies()
        manifest = {
            "manifest_schema_version": "public_mtts_static_generation_manifest_v1",
            "protocol": "static_v1",
            "generator_version": GENERATOR_VERSION,
            "seed": seed,
            "families": [runtime.family for runtime in runtimes],
            "datasets": sorted({runtime.metadata.dataset for runtime in runtimes}),
            "default_per_family": per_operator,
            "requested_by_family": dict(sorted(targets.items())),
            "counts": {
                "declared_contexts": len(inventory_rows),
                "base_tasks": len(base_agents),
                "variant_tasks": len(variant_agents),
            },
            "git": start_git_state,
            "runtime": {
                "worker_protocol": WORKER_PROTOCOL,
                "worker_mode": "serial_scan_one_fresh_subprocess_per_context",
                "context_timeout_seconds": context_timeout_seconds,
                "parallel_workers": 1,
                "retries": 0,
                "python_executable": sys.executable,
                "python_version": sys.version,
            },
            "dependencies": dependencies,
            "hashes": {
                "generator_code_tree_sha256": start_code_hash,
                "source_by_dataset": source_hashes,
                "operator_contract_by_family": _operator_hashes(runtimes),
                "oracle_implementation_by_family": _oracle_hashes(runtimes),
                "dependency_set_sha256": canonical_sha256(dependencies),
                "task_ids_sha256": canonical_sha256(all_task_ids),
                "task_data_tree_sha256": tree_sha256(task_data_root),
                "artifact_files": _artifact_hashes(staging_root),
            },
            "selection_policy": (
                "winner_margin_desc,candidate_count_desc,canonical_context_key_asc"
            ),
            "context_pool_policy": {
                runtime.family: runtime.context_pool_policy for runtime in runtimes
            },
            "variant_policy": ["row_order_shuffle", "date_shift"],
            "human_review_status": "pending",
            "publishable": False,
            "automated_validity_pass": True,
            "semantic_identity_sha256": canonical_sha256(
                {
                    "task_ids": all_task_ids,
                    "episodes": [
                        gold["provenance"]["semantic_episode_key"] for gold in base_gold
                    ],
                    "source_hashes": source_hashes,
                    "operator_hashes": _operator_hashes(runtimes),
                }
            ),
        }
        manifest["identity_sha256"] = canonical_sha256(manifest)
        _write_json(staging_root / "generation_manifest.json", manifest)
        os.replace(staging_root, output_root)
        selected_by_family = {
            runtime.family: sum(
                record.family == runtime.family and record.status == "selected"
                for record in records
            )
            for runtime in runtimes
        }
        return GenerationResult(
            output_root=output_root,
            base_task_count=len(base_agents),
            variant_task_count=len(variant_agents),
            inventory_count=len(inventory_rows),
            selected_by_family=selected_by_family,
            status="automated_pass",
            output_tree_sha256=tree_sha256(output_root),
        )
    except GenerationFailed:
        raise
    except Exception:
        if staging_root.exists():
            shutil.rmtree(staging_root)
        raise


def _parse_dataset_root(raw: str) -> tuple[str, Path]:
    name, separator, path = raw.partition("=")
    if not separator or not name or not path:
        raise argparse.ArgumentTypeError("dataset root must be NAME=PATH")
    return name, Path(path)


def _parse_family_target(raw: str) -> tuple[str, int]:
    name, separator, count_text = raw.partition("=")
    if not separator or not name or not count_text:
        raise argparse.ArgumentTypeError("family target must be FAMILY=COUNT")
    try:
        count = int(count_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "family target COUNT must be an integer"
        ) from exc
    if count < 1:
        raise argparse.ArgumentTypeError("family target COUNT must be positive")
    return name, count


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate the gold-reliable Public MTTS static30 candidate set."
    )
    parser.add_argument(
        "--dataset-root",
        action="append",
        type=_parse_dataset_root,
        required=True,
    )
    parser.add_argument("--per-operator", type=int, default=5)
    parser.add_argument(
        "--family-target",
        action="append",
        type=_parse_family_target,
        default=[],
    )
    parser.add_argument("--context-timeout-seconds", type=float, default=300.0)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    roots = dict(args.dataset_root)
    if len(roots) != len(args.dataset_root):
        parser.error("duplicate --dataset-root name")
    targets = dict(args.family_target)
    if len(targets) != len(args.family_target):
        parser.error("duplicate --family-target name")
    args.dataset_roots = roots
    args.family_targets = targets
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    result = generate_static_candidates(
        dataset_roots=args.dataset_roots,
        output_root=args.output_root,
        per_operator=args.per_operator,
        family_targets=args.family_targets,
        context_timeout_seconds=args.context_timeout_seconds,
        seed=args.seed,
    )
    print(
        strict_json_dumps(
            {
                "status": result.status,
                "output_root": str(result.output_root),
                "base_task_count": result.base_task_count,
                "variant_task_count": result.variant_task_count,
                "inventory_count": result.inventory_count,
                "output_tree_sha256": result.output_tree_sha256,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
