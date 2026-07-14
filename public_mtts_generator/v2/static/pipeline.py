from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any
import uuid

from evaluation.scoring.json_utils import strict_json_dumps, strict_json_loads
from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from public_mtts_generator.v2.artifacts import tree_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter
from public_mtts_generator.v2.static.operators.bdg2 import (
    BDG2_LOAD_SHAPE_DIVERGENCE,
    BDG2_LOAD_SHAPE_METADATA,
    BDG2_POST_SHOCK_DEVIATION,
    BDG2_POST_SHOCK_METADATA,
    BDG2_RECOVERY_METADATA,
    BDG2_WEATHER_SHOCK_RECOVERY,
    bdg2_question,
)
from public_mtts_generator.v2.static.operators.recruit import (
    RECRUIT_CROSS_PLATFORM,
    RECRUIT_CROSS_PLATFORM_METADATA,
    RECRUIT_HOLIDAY_LEADTIME,
    RECRUIT_HOLIDAY_LEADTIME_METADATA,
    recruit_question,
)
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_COMPETING_OUTCOME,
    REL_STACK_COMPETING_OUTCOME_METADATA,
    REL_STACK_ORDERED_LIFECYCLE,
    REL_STACK_ORDERED_LIFECYCLE_METADATA,
    rel_stack_question,
)
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
    WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
    walmart_question,
)
from public_mtts_generator.v2.static.oracles.bdg2 import (
    execute_bdg2_duckdb,
    execute_bdg2_pandas,
)
from public_mtts_generator.v2.static.oracles.recruit import (
    execute_recruit_duckdb,
    execute_recruit_pandas,
)
from public_mtts_generator.v2.static.oracles.rel_stack import (
    execute_rel_stack_duckdb,
    execute_rel_stack_pandas,
)
from public_mtts_generator.v2.static.oracles.walmart import (
    execute_walmart_duckdb,
    execute_walmart_pandas,
)
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match


WORKER_PROTOCOL = "static_context_worker_v1"
_HEX = frozenset("0123456789abcdef")


OracleExecutor = Callable[[str, MaterializedBundle], OracleRun]
QuestionBuilder = Callable[[str, Mapping[str, Any]], str]


@dataclass(frozen=True)
class ExecutorPair:
    primary: OracleExecutor
    oracle: OracleExecutor


PRODUCTION_EXECUTORS: dict[str, ExecutorPair] = {
    RECRUIT_CROSS_PLATFORM: ExecutorPair(
        execute_recruit_pandas,
        execute_recruit_duckdb,
    ),
    RECRUIT_HOLIDAY_LEADTIME: ExecutorPair(
        execute_recruit_pandas,
        execute_recruit_duckdb,
    ),
    BDG2_POST_SHOCK_DEVIATION: ExecutorPair(
        execute_bdg2_pandas,
        execute_bdg2_duckdb,
    ),
    BDG2_LOAD_SHAPE_DIVERGENCE: ExecutorPair(
        execute_bdg2_pandas,
        execute_bdg2_duckdb,
    ),
    BDG2_WEATHER_SHOCK_RECOVERY: ExecutorPair(
        execute_bdg2_pandas,
        execute_bdg2_duckdb,
    ),
    REL_STACK_ORDERED_LIFECYCLE: ExecutorPair(
        execute_rel_stack_pandas,
        execute_rel_stack_duckdb,
    ),
    REL_STACK_COMPETING_OUTCOME: ExecutorPair(
        execute_rel_stack_pandas,
        execute_rel_stack_duckdb,
    ),
    WALMART_MARKDOWN_DELAYED_REBOUND: ExecutorPair(
        execute_walmart_pandas,
        execute_walmart_duckdb,
    ),
}


PRODUCTION_METADATA = {
    RECRUIT_CROSS_PLATFORM: RECRUIT_CROSS_PLATFORM_METADATA,
    RECRUIT_HOLIDAY_LEADTIME: RECRUIT_HOLIDAY_LEADTIME_METADATA,
    BDG2_POST_SHOCK_DEVIATION: BDG2_POST_SHOCK_METADATA,
    BDG2_LOAD_SHAPE_DIVERGENCE: BDG2_LOAD_SHAPE_METADATA,
    BDG2_WEATHER_SHOCK_RECOVERY: BDG2_RECOVERY_METADATA,
    REL_STACK_ORDERED_LIFECYCLE: REL_STACK_ORDERED_LIFECYCLE_METADATA,
    REL_STACK_COMPETING_OUTCOME: REL_STACK_COMPETING_OUTCOME_METADATA,
    WALMART_MARKDOWN_DELAYED_REBOUND: (WALMART_MARKDOWN_DELAYED_REBOUND_METADATA),
}


@dataclass(frozen=True)
class FamilyRuntime:
    family: str
    adapter: Any
    metadata: Any
    question_builder: QuestionBuilder
    executors: ExecutorPair
    context_pool_policy: str


def build_default_runtimes(
    dataset_roots: Mapping[str, Path],
) -> tuple[FamilyRuntime, ...]:
    expected = {"recruit", "bdg2", "rel_stack", "walmart"}
    if set(dataset_roots) != expected:
        raise ValueError(
            "dataset_roots must contain exactly: " + ", ".join(sorted(expected))
        )
    recruit = RecruitAdapter(Path(dataset_roots["recruit"]))
    bdg2 = BDG2Adapter(Path(dataset_roots["bdg2"]))
    rel_stack = RelStackAdapter(Path(dataset_roots["rel_stack"]))
    walmart = WalmartAdapter(Path(dataset_roots["walmart"]))
    definitions = (
        (
            RECRUIT_CROSS_PLATFORM_METADATA,
            recruit,
            recruit_question,
            "enumerated_recipe_pool",
        ),
        (
            RECRUIT_HOLIDAY_LEADTIME_METADATA,
            recruit,
            recruit_question,
            "enumerated_recipe_pool",
        ),
        (
            BDG2_POST_SHOCK_METADATA,
            bdg2,
            bdg2_question,
            "frozen_calibrated_anchor_pool",
        ),
        (
            BDG2_LOAD_SHAPE_METADATA,
            bdg2,
            bdg2_question,
            "frozen_calibrated_anchor_pool",
        ),
        (
            BDG2_RECOVERY_METADATA,
            bdg2,
            bdg2_question,
            "frozen_calibrated_anchor_pool",
        ),
        (
            REL_STACK_ORDERED_LIFECYCLE_METADATA,
            rel_stack,
            rel_stack_question,
            "frozen_calibrated_anchor_pool",
        ),
        (
            REL_STACK_COMPETING_OUTCOME_METADATA,
            rel_stack,
            rel_stack_question,
            "frozen_calibrated_anchor_pool",
        ),
        (
            WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
            walmart,
            walmart_question,
            "frozen_calibrated_anchor_pool",
        ),
    )
    return tuple(
        FamilyRuntime(
            family=metadata.family,
            adapter=adapter,
            metadata=metadata,
            question_builder=question_builder,
            executors=PRODUCTION_EXECUTORS[metadata.family],
            context_pool_policy=context_pool_policy,
        )
        for metadata, adapter, question_builder, context_pool_policy in definitions
    )


def semantic_episode_key(metadata: Any, run: OracleRun) -> str:
    return (
        "se_"
        + canonical_sha256(
            {
                "protocol": "static_v1",
                "dataset": metadata.dataset,
                "family": metadata.family,
                "operator_version": metadata.version,
                "winner_key": list(run.winner_key),
            }
        )[:24]
    )


def semantic_group_id(metadata: Any, context: Mapping[str, Any]) -> str:
    return (
        "sg_"
        + canonical_sha256(
            {
                "protocol": "static_v1",
                "dataset": metadata.dataset,
                "family": metadata.family,
                "operator_version": metadata.version,
                "context": dict(context),
            }
        )[:24]
    )


def canonical_context_key(context: Mapping[str, Any]) -> str:
    return strict_json_dumps(
        dict(context),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def oracle_run_to_payload(run: OracleRun) -> dict[str, Any]:
    return {
        "full_answer": run.full_answer,
        "candidate_count": run.candidate_count,
        "winner_key": list(run.winner_key),
        "runner_up_key": (
            list(run.runner_up_key) if run.runner_up_key is not None else None
        ),
        "winner_margin": run.winner_margin,
        "candidate_relation_sha256": run.candidate_relation_sha256,
    }


def _require_exact_keys(
    payload: Mapping[str, Any],
    expected: set[str],
    *,
    owner: str,
) -> None:
    if set(payload) != expected:
        raise ValueError(f"{owner} requires exact keys: {', '.join(sorted(expected))}")


def oracle_run_from_payload(payload: Mapping[str, Any]) -> OracleRun:
    _require_exact_keys(
        payload,
        {
            "full_answer",
            "candidate_count",
            "winner_key",
            "runner_up_key",
            "winner_margin",
            "candidate_relation_sha256",
        },
        owner="OracleRun payload",
    )
    full_answer = payload["full_answer"]
    candidate_count = payload["candidate_count"]
    winner_key = payload["winner_key"]
    runner_up_key = payload["runner_up_key"]
    winner_margin = payload["winner_margin"]
    relation_hash = payload["candidate_relation_sha256"]
    if not isinstance(full_answer, dict):
        raise ValueError("OracleRun full_answer must be an object")
    if (
        isinstance(candidate_count, bool)
        or not isinstance(candidate_count, int)
        or candidate_count < 0
    ):
        raise ValueError("OracleRun candidate_count must be a non-negative integer")
    if not isinstance(winner_key, list):
        raise ValueError("OracleRun winner_key must be an array")
    if runner_up_key is not None and not isinstance(runner_up_key, list):
        raise ValueError("OracleRun runner_up_key must be an array or null")
    if winner_margin is not None and (
        isinstance(winner_margin, bool) or not isinstance(winner_margin, (int, float))
    ):
        raise ValueError("OracleRun winner_margin must be numeric or null")
    if (
        not isinstance(relation_hash, str)
        or len(relation_hash) != 64
        or any(character not in _HEX for character in relation_hash)
    ):
        raise ValueError("OracleRun candidate relation hash must be lowercase sha256")
    run = OracleRun(
        full_answer=dict(full_answer),
        candidate_count=candidate_count,
        winner_key=tuple(winner_key),
        runner_up_key=(tuple(runner_up_key) if runner_up_key is not None else None),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )
    canonical_sha256(oracle_run_to_payload(run))
    return run


def bundle_to_payload(bundle: MaterializedBundle) -> dict[str, Any]:
    return {
        "context": bundle.context,
        "table_roles": bundle.table_roles,
        "diagnostics": bundle.diagnostics,
        "bundle_dir": str(Path(bundle.bundle_dir).resolve()),
    }


def bundle_from_payload(payload: Mapping[str, Any]) -> MaterializedBundle:
    _require_exact_keys(
        payload,
        {"context", "table_roles", "diagnostics", "bundle_dir"},
        owner="MaterializedBundle payload",
    )
    context = payload["context"]
    table_roles = payload["table_roles"]
    diagnostics = payload["diagnostics"]
    bundle_dir = payload["bundle_dir"]
    if not isinstance(context, dict):
        raise ValueError("bundle context must be an object")
    if (
        not isinstance(table_roles, dict)
        or not table_roles
        or not all(
            isinstance(role, str)
            and role
            and isinstance(filename, str)
            and filename
            and Path(filename).name == filename
            for role, filename in table_roles.items()
        )
    ):
        raise ValueError("bundle table_roles must map roles to local filenames")
    if not isinstance(diagnostics, dict):
        raise ValueError("bundle diagnostics must be an object")
    if not isinstance(bundle_dir, str) or not Path(bundle_dir).is_absolute():
        raise ValueError("bundle_dir must be an absolute path")
    canonical_sha256({"context": context, "diagnostics": diagnostics})
    return MaterializedBundle(
        context=dict(context),
        table_roles=dict(table_roles),
        diagnostics=dict(diagnostics),
        bundle_dir=Path(bundle_dir),
    )


def _job_identity(payload: Mapping[str, Any]) -> str:
    return canonical_sha256(
        {key: value for key, value in payload.items() if key != "job_id"}
    )


def build_worker_job(family: str, bundle: MaterializedBundle) -> dict[str, Any]:
    payload = {
        "protocol": WORKER_PROTOCOL,
        "family": family,
        "bundle": bundle_to_payload(bundle),
    }
    return {**payload, "job_id": canonical_sha256(payload)}


def validate_worker_job(job: Mapping[str, Any]) -> dict[str, Any]:
    _require_exact_keys(
        job,
        {"protocol", "job_id", "family", "bundle"},
        owner="worker job",
    )
    if job["protocol"] != WORKER_PROTOCOL:
        raise ValueError("worker job protocol mismatch")
    family = job["family"]
    if not isinstance(family, str) or family not in PRODUCTION_EXECUTORS:
        raise ValueError("worker job family is not in the closed production set")
    job_id = job["job_id"]
    if not isinstance(job_id, str) or job_id != _job_identity(job):
        raise ValueError("worker job_id mismatch")
    bundle = bundle_from_payload(job["bundle"])
    required_roles = set(PRODUCTION_METADATA[family].required_table_roles)
    if set(bundle.table_roles) != required_roles:
        raise ValueError("worker bundle roles do not match family metadata")
    return dict(job)


def _phase(
    status: str,
    *,
    duration_ms: int = 0,
    run: OracleRun | None = None,
    error: BaseException | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "duration_ms": duration_ms,
        "error_type": type(error).__name__ if error is not None else None,
        "error_message": str(error) if error is not None else None,
        "run": oracle_run_to_payload(run) if run is not None else None,
    }


def _worker_result(
    *,
    job_id: str,
    outcome: str,
    phase: str,
    reject_code: str | None,
    fatal: bool,
    duration_ms: int,
    primary: dict[str, Any],
    oracle: dict[str, Any],
    comparison: str,
) -> dict[str, Any]:
    return {
        "protocol": WORKER_PROTOCOL,
        "job_id": job_id,
        "outcome": outcome,
        "phase": phase,
        "reject_code": reject_code,
        "fatal": fatal,
        "duration_ms": duration_ms,
        "primary": primary,
        "oracle": oracle,
        "comparison": {"status": comparison},
    }


def execute_worker_job(
    job: Mapping[str, Any],
    *,
    executors: Mapping[str, ExecutorPair] | None = None,
) -> dict[str, Any]:
    validated = validate_worker_job(job)
    family = str(validated["family"])
    bundle = bundle_from_payload(validated["bundle"])
    dispatch = PRODUCTION_EXECUTORS if executors is None else executors
    pair = dispatch.get(family)
    if not isinstance(pair, ExecutorPair):
        raise ValueError("worker executor override missing family")
    started = time.monotonic()
    primary_started = time.monotonic()
    try:
        primary_run = pair.primary(family, bundle)
    except ValueError as exc:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="rejected",
            phase="primary",
            reject_code="primary_rejected",
            fatal=False,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=_phase(
                "rejected",
                duration_ms=int((time.monotonic() - primary_started) * 1000),
                error=exc,
            ),
            oracle=_phase("not_run"),
            comparison="not_run",
        )
    except Exception as exc:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="error",
            phase="primary",
            reject_code="worker_error",
            fatal=True,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=_phase("error", error=exc),
            oracle=_phase("not_run"),
            comparison="not_run",
        )
    primary_phase = _phase(
        "ok",
        duration_ms=int((time.monotonic() - primary_started) * 1000),
        run=primary_run,
    )
    oracle_started = time.monotonic()
    try:
        oracle_run = pair.oracle(family, bundle)
    except ValueError as exc:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="rejected",
            phase="oracle",
            reject_code="oracle_rejected",
            fatal=False,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=primary_phase,
            oracle=_phase(
                "rejected",
                duration_ms=int((time.monotonic() - oracle_started) * 1000),
                error=exc,
            ),
            comparison="not_run",
        )
    except Exception as exc:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="error",
            phase="oracle",
            reject_code="worker_error",
            fatal=True,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=primary_phase,
            oracle=_phase("error", error=exc),
            comparison="not_run",
        )
    oracle_phase = _phase(
        "ok",
        duration_ms=int((time.monotonic() - oracle_started) * 1000),
        run=oracle_run,
    )
    try:
        assert_oracle_runs_match(primary_run, oracle_run)
    except AssertionError:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="error",
            phase="comparison",
            reject_code="oracle_mismatch",
            fatal=True,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=primary_phase,
            oracle=oracle_phase,
            comparison="mismatch",
        )
    return _worker_result(
        job_id=str(validated["job_id"]),
        outcome="accepted",
        phase="complete",
        reject_code=None,
        fatal=False,
        duration_ms=int((time.monotonic() - started) * 1000),
        primary=primary_phase,
        oracle=oracle_phase,
        comparison="ok",
    )


def _write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        strict_json_dumps(dict(payload), ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(temporary, path)


def _worker_entry(job_path: Path, result_path: Path) -> int:
    raw_job: Any = None
    try:
        raw_job = strict_json_loads(job_path.read_text(encoding="utf-8"))
        if not isinstance(raw_job, dict):
            raise ValueError("worker job must be an object")
        result = execute_worker_job(raw_job)
    except Exception as exc:
        result = _worker_result(
            job_id=(
                raw_job.get("job_id")
                if isinstance(raw_job, dict) and isinstance(raw_job.get("job_id"), str)
                else ""
            ),
            outcome="error",
            phase="protocol",
            reject_code="worker_protocol_error",
            fatal=True,
            duration_ms=0,
            primary=_phase("not_run", error=exc),
            oracle=_phase("not_run"),
            comparison="not_run",
        )
    _write_json_atomic(result_path, result)
    return 0


def _timeout_result(job_id: str, *, duration_ms: int) -> dict[str, Any]:
    return _worker_result(
        job_id=job_id,
        outcome="timeout",
        phase="worker",
        reject_code="context_timeout",
        fatal=False,
        duration_ms=duration_ms,
        primary=_phase("unknown_due_to_timeout"),
        oracle=_phase("unknown_due_to_timeout"),
        comparison="not_run",
    )


def _validated_result_phase(
    payload: Any,
    *,
    owner: str,
) -> tuple[str, OracleRun | None]:
    if not isinstance(payload, dict):
        raise ValueError(f"worker result {owner} must be an object")
    _require_exact_keys(
        payload,
        {
            "status",
            "duration_ms",
            "error_type",
            "error_message",
            "run",
        },
        owner=f"worker result {owner}",
    )
    status = payload["status"]
    if status not in {
        "ok",
        "rejected",
        "not_run",
        "unknown_due_to_timeout",
        "error",
    }:
        raise ValueError(f"worker result {owner} has invalid status")
    duration_ms = payload["duration_ms"]
    if (
        isinstance(duration_ms, bool)
        or not isinstance(duration_ms, int)
        or duration_ms < 0
    ):
        raise ValueError(f"worker result {owner} duration_ms is invalid")
    for field_name in ("error_type", "error_message"):
        value = payload[field_name]
        if value is not None and not isinstance(value, str):
            raise ValueError(f"worker result {owner} {field_name} is invalid")
    run_payload = payload["run"]
    run = (
        oracle_run_from_payload(run_payload) if isinstance(run_payload, dict) else None
    )
    if status == "ok" and run is None:
        raise ValueError(f"worker result {owner} ok status requires a run")
    if status != "ok" and run_payload is not None:
        raise ValueError(f"worker result {owner} non-ok status forbids a run")
    return str(status), run


def validate_worker_result(
    result: Mapping[str, Any],
    *,
    expected_job_id: str | None = None,
) -> dict[str, Any]:
    _require_exact_keys(
        result,
        {
            "protocol",
            "job_id",
            "outcome",
            "phase",
            "reject_code",
            "fatal",
            "duration_ms",
            "primary",
            "oracle",
            "comparison",
        },
        owner="worker result",
    )
    if result["protocol"] != WORKER_PROTOCOL:
        raise ValueError("worker result protocol mismatch")
    job_id = result["job_id"]
    if not isinstance(job_id, str) or (
        expected_job_id is not None and job_id != expected_job_id
    ):
        raise ValueError("worker result job_id mismatch")
    outcome = result["outcome"]
    if outcome not in {"accepted", "rejected", "error", "timeout"}:
        raise ValueError("worker result outcome is invalid")
    if not isinstance(result["phase"], str) or not result["phase"]:
        raise ValueError("worker result phase is invalid")
    if not isinstance(result["fatal"], bool):
        raise ValueError("worker result fatal must be boolean")
    duration_ms = result["duration_ms"]
    if (
        isinstance(duration_ms, bool)
        or not isinstance(duration_ms, int)
        or duration_ms < 0
    ):
        raise ValueError("worker result duration_ms is invalid")
    reject_code = result["reject_code"]
    if reject_code is not None and not isinstance(reject_code, str):
        raise ValueError("worker result reject_code is invalid")
    primary_status, primary_run = _validated_result_phase(
        result["primary"], owner="primary"
    )
    oracle_status, oracle_run = _validated_result_phase(
        result["oracle"], owner="oracle"
    )
    comparison = result["comparison"]
    if not isinstance(comparison, dict):
        raise ValueError("worker result comparison must be an object")
    _require_exact_keys(comparison, {"status"}, owner="worker result comparison")
    comparison_status = comparison["status"]
    if comparison_status not in {"ok", "mismatch", "not_run"}:
        raise ValueError("worker result comparison status is invalid")

    if outcome == "accepted":
        if not (
            result["phase"] == "complete"
            and reject_code is None
            and result["fatal"] is False
            and primary_status == oracle_status == "ok"
            and comparison_status == "ok"
            and primary_run is not None
            and oracle_run is not None
        ):
            raise ValueError("accepted worker result is internally inconsistent")
        assert_oracle_runs_match(primary_run, oracle_run)
    elif outcome == "timeout":
        if not (
            reject_code == "context_timeout"
            and result["fatal"] is False
            and primary_status == oracle_status == "unknown_due_to_timeout"
            and comparison_status == "not_run"
        ):
            raise ValueError("timeout worker result is internally inconsistent")
    elif outcome == "rejected":
        if reject_code == "primary_rejected":
            consistent = (
                result["fatal"] is False
                and primary_status == "rejected"
                and oracle_status == "not_run"
                and comparison_status == "not_run"
            )
        elif reject_code == "oracle_rejected":
            consistent = (
                result["fatal"] is False
                and primary_status == "ok"
                and oracle_status == "rejected"
                and comparison_status == "not_run"
            )
        else:
            consistent = False
        if not consistent:
            raise ValueError("rejected worker result is internally inconsistent")
    else:
        allowed_errors = {
            "oracle_mismatch",
            "worker_protocol_error",
            "worker_error",
            "worker_crash",
        }
        if reject_code not in allowed_errors or result["fatal"] is not True:
            raise ValueError("error worker result is internally inconsistent")
        if reject_code == "oracle_mismatch" and not (
            primary_status == oracle_status == "ok" and comparison_status == "mismatch"
        ):
            raise ValueError("oracle mismatch result is internally inconsistent")
    return dict(result)


def _terminate_process_group(
    process: subprocess.Popen[str],
    *,
    grace_seconds: float = 0.5,
) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.communicate(timeout=grace_seconds)
    except subprocess.TimeoutExpired:
        pass
    # The direct worker may exit on SIGTERM while a descendant ignores it.
    # Always target the original process group with SIGKILL after the grace
    # period, even when the direct child has already been reaped.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.communicate()


def supervise_process(
    job: Mapping[str, Any],
    *,
    timeout_seconds: float,
    scratch_dir: Path,
) -> dict[str, Any]:
    validated = validate_worker_job(job)
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")
    scratch_dir = Path(scratch_dir)
    scratch_dir.mkdir(parents=True, exist_ok=True)
    nonce = uuid.uuid4().hex
    job_path = scratch_dir / f"worker-{nonce}.job.json"
    result_path = scratch_dir / f"worker-{nonce}.result.json"
    _write_json_atomic(job_path, validated)
    argv = [
        sys.executable,
        "-m",
        "public_mtts_generator.v2.static.pipeline",
        "--worker-job",
        str(job_path),
        "--worker-result",
        str(result_path),
    ]
    repo_root = Path(__file__).resolve().parents[3]
    worker_env = dict(os.environ)
    existing_pythonpath = worker_env.get("PYTHONPATH")
    worker_env["PYTHONPATH"] = str(repo_root) + (
        os.pathsep + existing_pythonpath if existing_pythonpath else ""
    )
    started = time.monotonic()
    process = subprocess.Popen(
        argv,
        cwd=repo_root,
        env=worker_env,
        shell=False,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        _, stderr = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _terminate_process_group(process)
        return _timeout_result(
            str(validated["job_id"]),
            duration_ms=int((time.monotonic() - started) * 1000),
        )
    if process.returncode != 0 or not result_path.is_file():
        error = RuntimeError((stderr or "worker produced no result")[-8192:])
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="error",
            phase="worker",
            reject_code="worker_crash",
            fatal=True,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=_phase("not_run", error=error),
            oracle=_phase("not_run"),
            comparison="not_run",
        )
    try:
        result = strict_json_loads(result_path.read_text(encoding="utf-8"))
        if not isinstance(result, dict):
            raise ValueError("worker result must be an object")
        return validate_worker_result(
            result,
            expected_job_id=str(validated["job_id"]),
        )
    except (OSError, ValueError, AssertionError) as exc:
        return _worker_result(
            job_id=str(validated["job_id"]),
            outcome="error",
            phase="protocol",
            reject_code="worker_protocol_error",
            fatal=True,
            duration_ms=int((time.monotonic() - started) * 1000),
            primary=_phase("not_run", error=exc),
            oracle=_phase("not_run"),
            comparison="not_run",
        )


def _oracle_digest(run: OracleRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    return {
        "candidate_count": run.candidate_count,
        "winner_key": list(run.winner_key),
        "runner_up_key": (
            list(run.runner_up_key) if run.runner_up_key is not None else None
        ),
        "winner_margin": run.winner_margin,
        "candidate_relation_sha256": run.candidate_relation_sha256,
        "full_answer_sha256": canonical_sha256(run.full_answer),
    }


@dataclass(frozen=True)
class CandidateRecord:
    dataset: str
    family: str
    context: dict[str, Any]
    canonical_context_key: str
    scan_index: int
    status: str
    duration_ms: int
    reject_code: str | None
    fatal: bool
    error_type: str | None
    error_message: str | None
    bundle: MaterializedBundle | None = field(default=None, repr=False)
    primary_run: OracleRun | None = field(default=None, repr=False)
    oracle_run: OracleRun | None = field(default=None, repr=False)
    rank: int | None = None
    selected_slot: int | None = None
    semantic_episode_key: str | None = None
    task_id: str | None = None
    post_validation: dict[str, Any] | None = None

    def inventory_row(self) -> dict[str, Any]:
        table_hashes: dict[str, str] | None = None
        table_roles: dict[str, str] | None = None
        diagnostics: dict[str, Any] | None = None
        bundle_tree_hash: str | None = None
        if self.bundle is not None:
            table_roles = dict(self.bundle.table_roles)
            diagnostics = dict(self.bundle.diagnostics)
            table_hashes = {
                role: sha256_file(self.bundle.bundle_dir / filename)
                for role, filename in self.bundle.table_roles.items()
            }
            bundle_tree_hash = tree_sha256(self.bundle.bundle_dir)
        return {
            "schema_version": "static_candidate_inventory_v1",
            "dataset": self.dataset,
            "family": self.family,
            "context": self.context,
            "canonical_context_key": self.canonical_context_key,
            "context_sha256": canonical_sha256(self.context),
            "scan_index": self.scan_index,
            "status": self.status,
            "rank": self.rank,
            "selected_slot": self.selected_slot,
            "duration_ms": self.duration_ms,
            "reject_code": self.reject_code,
            "fatal": self.fatal,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "bundle": {
                "status": "ok" if self.bundle is not None else "not_available",
                "table_roles": table_roles,
                "table_sha256": table_hashes,
                "diagnostics": diagnostics,
                "tree_sha256": bundle_tree_hash,
            },
            "primary": _oracle_digest(self.primary_run),
            "oracle": _oracle_digest(self.oracle_run),
            "agreement": (
                "match"
                if self.primary_run is not None and self.oracle_run is not None
                else "not_run"
            ),
            "semantic_episode_key": self.semantic_episode_key,
            "task_id": self.task_id,
            "post_validation": self.post_validation,
        }


def _phase_error(result: Mapping[str, Any]) -> tuple[str | None, str | None]:
    for name in ("primary", "oracle"):
        phase = result.get(name)
        if isinstance(phase, dict) and phase.get("error_type") is not None:
            return str(phase.get("error_type")), str(phase.get("error_message"))
    return None, None


def rank_inventory_records(
    records: Sequence[CandidateRecord],
    *,
    per_operator: int = 5,
) -> list[CandidateRecord]:
    if per_operator < 1:
        raise ValueError("per_operator must be positive")
    admitted = [record for record in records if record.status == "admitted"]
    admitted.sort(
        key=lambda record: (
            -(
                float(record.primary_run.winner_margin)
                if record.primary_run is not None
                and record.primary_run.winner_margin is not None
                else float("-inf")
            ),
            -(
                record.primary_run.candidate_count
                if record.primary_run is not None
                else -1
            ),
            record.canonical_context_key,
        )
    )
    ranked = {
        record.canonical_context_key: replace(
            record,
            status="selected" if index <= per_operator else "reserve",
            rank=index,
        )
        for index, record in enumerate(admitted, start=1)
    }
    return [ranked.get(record.canonical_context_key, record) for record in records]


def _scanned_contexts(adapter: Any, family: str) -> list[dict[str, Any]]:
    provider = getattr(adapter, "scan_contexts", None)
    raw_contexts = provider(family) if callable(provider) else adapter.contexts(family)
    contexts = [dict(context) for context in raw_contexts]
    keyed = [(canonical_context_key(context), context) for context in contexts]
    if len({key for key, _ in keyed}) != len(keyed):
        raise ValueError(f"{family}: duplicate scan context")
    return [context for _, context in sorted(keyed)]


def scan_family_candidates(
    *,
    family: str,
    adapter: Any,
    per_operator: int,
    timeout_seconds: float,
    scratch_root: Path,
) -> list[CandidateRecord]:
    if family not in PRODUCTION_EXECUTORS:
        raise ValueError("family is not in the closed production set")
    records: list[CandidateRecord] = []
    contexts = _scanned_contexts(adapter, family)
    family_root = Path(scratch_root) / canonical_sha256({"family": family})[:16]
    family_root.mkdir(parents=True, exist_ok=True)
    for scan_index, context in enumerate(contexts):
        key = canonical_context_key(context)
        started = time.monotonic()
        bundle_dir = family_root / canonical_sha256(context)[:24]
        try:
            bundle = adapter.materialize(family, context, bundle_dir)
        except ValueError as exc:
            records.append(
                CandidateRecord(
                    dataset=str(adapter.dataset),
                    family=family,
                    context=context,
                    canonical_context_key=key,
                    scan_index=scan_index,
                    status="rejected",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    reject_code="materialization_rejected",
                    fatal=False,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
            )
            continue
        except Exception as exc:
            records.append(
                CandidateRecord(
                    dataset=str(adapter.dataset),
                    family=family,
                    context=context,
                    canonical_context_key=key,
                    scan_index=scan_index,
                    status="rejected",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    reject_code="materialization_error",
                    fatal=True,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
            )
            continue
        try:
            result = supervise_process(
                build_worker_job(family, bundle),
                timeout_seconds=timeout_seconds,
                scratch_dir=family_root / ".workers",
            )
        except Exception as exc:
            records.append(
                CandidateRecord(
                    dataset=str(adapter.dataset),
                    family=family,
                    context=context,
                    canonical_context_key=key,
                    scan_index=scan_index,
                    status="rejected",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    reject_code="worker_error",
                    fatal=True,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    bundle=bundle,
                )
            )
            continue
        try:
            if not isinstance(result, dict):
                raise ValueError("worker supervisor returned a non-object")
            error_type, error_message = _phase_error(result)
            primary_payload = result.get("primary", {}).get("run")
            oracle_payload = result.get("oracle", {}).get("run")
            primary_run = (
                oracle_run_from_payload(primary_payload)
                if isinstance(primary_payload, dict)
                else None
            )
            oracle_run = (
                oracle_run_from_payload(oracle_payload)
                if isinstance(oracle_payload, dict)
                else None
            )
            if result.get("outcome") == "accepted":
                if primary_run is None or oracle_run is None:
                    raise ValueError("accepted worker result omitted oracle runs")
                assert_oracle_runs_match(primary_run, oracle_run)
        except (ValueError, AssertionError, AttributeError, TypeError) as exc:
            records.append(
                CandidateRecord(
                    dataset=str(adapter.dataset),
                    family=family,
                    context=context,
                    canonical_context_key=key,
                    scan_index=scan_index,
                    status="rejected",
                    duration_ms=int((time.monotonic() - started) * 1000),
                    reject_code="worker_protocol_error",
                    fatal=True,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    bundle=bundle,
                )
            )
            continue
        outcome = result.get("outcome")
        status = (
            "admitted"
            if outcome == "accepted"
            else "timeout"
            if outcome == "timeout"
            else "rejected"
        )
        records.append(
            CandidateRecord(
                dataset=str(adapter.dataset),
                family=family,
                context=context,
                canonical_context_key=key,
                scan_index=scan_index,
                status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                reject_code=result.get("reject_code"),
                fatal=result.get("fatal") is True,
                error_type=error_type,
                error_message=error_message,
                bundle=bundle,
                primary_run=primary_run,
                oracle_run=oracle_run,
            )
        )
    return rank_inventory_records(records, per_operator=per_operator)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker-job", type=Path)
    parser.add_argument("--worker-result", type=Path)
    args = parser.parse_args(argv)
    if (args.worker_job is None) != (args.worker_result is None):
        parser.error("--worker-job and --worker-result must be supplied together")
    if args.worker_job is None:
        parser.error("pipeline module is only the internal worker entrypoint")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    return _worker_entry(args.worker_job, args.worker_result)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
