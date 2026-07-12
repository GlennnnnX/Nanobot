from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable

import pytest

import public_mtts_generator.v2.static.pipeline as pipeline
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.bdg2 import (
    BDG2_LOAD_SHAPE_DIVERGENCE,
    BDG2_POST_SHOCK_DEVIATION,
    BDG2_RECOVERY_METADATA,
    BDG2_WEATHER_SHOCK_RECOVERY,
)
from public_mtts_generator.v2.static.operators.recruit import (
    RECRUIT_CROSS_PLATFORM,
    RECRUIT_CROSS_PLATFORM_METADATA,
    RECRUIT_HOLIDAY_LEADTIME,
)
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_COMPETING_OUTCOME,
    REL_STACK_ORDERED_LIFECYCLE,
)
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
    WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
)
from public_mtts_generator.v2.static.pipeline import (
    CandidateRecord,
    ExecutorPair,
    PRODUCTION_EXECUTORS,
    PRODUCTION_METADATA,
    build_default_runtimes,
    build_worker_job,
    bundle_from_payload,
    bundle_to_payload,
    canonical_context_key,
    execute_worker_job,
    oracle_run_from_payload,
    oracle_run_to_payload,
    rank_inventory_records,
    scan_family_candidates,
    semantic_episode_key,
    semantic_group_id,
    supervise_process,
    validate_worker_job,
    validate_worker_result,
)


WORKER_PROTOCOL = pipeline.WORKER_PROTOCOL
WORKER_RESULT_PROTOCOL = pipeline.WORKER_PROTOCOL


def _run(
    *,
    winner: str = "entity-a",
    candidate_count: int = 12,
    winner_margin: float = 1.5,
) -> OracleRun:
    return OracleRun(
        full_answer={
            "entity_id": winner,
            "score": winner_margin,
            "hidden_checkpoint": "must-not-enter-inventory",
        },
        candidate_count=candidate_count,
        winner_key=(winner, "2020-01-01"),
        runner_up_key=("entity-runner-up", "2020-01-01"),
        winner_margin=winner_margin,
        candidate_relation_sha256="a" * 64,
    )


def _bundle(tmp_path: Path, *, context_id: str = "a") -> MaterializedBundle:
    bundle_dir = tmp_path / f"bundle-{context_id}"
    bundle_dir.mkdir(parents=True, exist_ok=True)
    return MaterializedBundle(
        context={"context_id": context_id, "nested": {"z": 2, "a": 1}},
        table_roles={
            role: f"{role}.csv"
            for role in RECRUIT_CROSS_PLATFORM_METADATA.required_table_roles
        },
        diagnostics={"entity_count": 9, "window_count": 4},
        bundle_dir=bundle_dir,
    )


def _job(tmp_path: Path, *, context_id: str = "a") -> dict[str, Any]:
    return build_worker_job(
        RECRUIT_CROSS_PLATFORM,
        _bundle(tmp_path, context_id=context_id),
    )


def _ok_result(job: dict[str, Any], run: OracleRun) -> dict[str, Any]:
    payload = oracle_run_to_payload(run)
    return {
        "protocol": WORKER_RESULT_PROTOCOL,
        "job_id": job["job_id"],
        "outcome": "accepted",
        "phase": "complete",
        "reject_code": None,
        "fatal": False,
        "duration_ms": 10,
        "primary": {
            "status": "ok",
            "duration_ms": 1,
            "error_type": None,
            "error_message": None,
            "run": payload,
        },
        "oracle": {
            "status": "ok",
            "duration_ms": 1,
            "error_type": None,
            "error_message": None,
            "run": payload,
        },
        "comparison": {"status": "ok"},
    }


def _primary_rejected_result(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol": WORKER_RESULT_PROTOCOL,
        "job_id": job["job_id"],
        "outcome": "rejected",
        "phase": "primary",
        "reject_code": "primary_rejected",
        "fatal": False,
        "primary": {
            "status": "rejected",
            "duration_ms": 1,
            "error_type": "ValueError",
            "error_message": "fixture rejection",
            "run": None,
        },
        "oracle": {
            "status": "not_run",
            "duration_ms": 0,
            "error_type": None,
            "error_message": None,
            "run": None,
        },
        "duration_ms": 10,
        "comparison": {"status": "not_run"},
    }


def test_oracle_run_wire_roundtrip_preserves_tuple_keys() -> None:
    run = _run()

    payload = oracle_run_to_payload(run)

    assert payload == {
        "full_answer": run.full_answer,
        "candidate_count": 12,
        "winner_key": ["entity-a", "2020-01-01"],
        "runner_up_key": ["entity-runner-up", "2020-01-01"],
        "winner_margin": 1.5,
        "candidate_relation_sha256": "a" * 64,
    }
    assert oracle_run_from_payload(json.loads(json.dumps(payload))) == run


def test_bundle_wire_roundtrip_preserves_path_and_nested_data(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path)

    payload = bundle_to_payload(bundle)

    assert payload == {
        "context": bundle.context,
        "table_roles": bundle.table_roles,
        "diagnostics": bundle.diagnostics,
        "bundle_dir": str(bundle.bundle_dir),
    }
    assert bundle_from_payload(json.loads(json.dumps(payload))) == bundle


def test_production_maps_are_closed_to_exactly_eight_families() -> None:
    assert set(PRODUCTION_EXECUTORS) == {
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_HOLIDAY_LEADTIME,
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_WEATHER_SHOCK_RECOVERY,
        REL_STACK_ORDERED_LIFECYCLE,
        REL_STACK_COMPETING_OUTCOME,
        WALMART_MARKDOWN_DELAYED_REBOUND,
    }
    assert set(PRODUCTION_METADATA) == set(PRODUCTION_EXECUTORS)
    assert PRODUCTION_METADATA[WALMART_MARKDOWN_DELAYED_REBOUND] is (
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA
    )


def test_default_runtimes_share_one_adapter_per_dataset_and_label_pools(
    tmp_path: Path,
) -> None:
    runtimes = build_default_runtimes(
        {
            "recruit": tmp_path / "recruit",
            "bdg2": tmp_path / "bdg2",
            "rel_stack": tmp_path / "rel-stack",
            "walmart": tmp_path / "walmart",
        }
    )

    assert [runtime.family for runtime in runtimes] == [
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_HOLIDAY_LEADTIME,
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_WEATHER_SHOCK_RECOVERY,
        REL_STACK_ORDERED_LIFECYCLE,
        REL_STACK_COMPETING_OUTCOME,
        WALMART_MARKDOWN_DELAYED_REBOUND,
    ]
    assert runtimes[0].adapter is runtimes[1].adapter
    assert runtimes[2].adapter is runtimes[3].adapter is runtimes[4].adapter
    assert runtimes[5].adapter is runtimes[6].adapter
    assert runtimes[7].metadata is WALMART_MARKDOWN_DELAYED_REBOUND_METADATA
    assert runtimes[7].metadata.required_table_roles == (
        "train",
        "features",
        "stores",
    )
    recovery_runtimes = [
        runtime for runtime in runtimes if runtime.family == BDG2_WEATHER_SHOCK_RECOVERY
    ]
    assert len(recovery_runtimes) == 1
    assert recovery_runtimes[0].metadata is BDG2_RECOVERY_METADATA
    assert [runtime.context_pool_policy for runtime in runtimes] == [
        "enumerated_recipe_pool",
        "enumerated_recipe_pool",
        "frozen_calibrated_anchor_pool",
        "frozen_calibrated_anchor_pool",
        "frozen_calibrated_anchor_pool",
        "frozen_calibrated_anchor_pool",
        "frozen_calibrated_anchor_pool",
        "frozen_calibrated_anchor_pool",
    ]


@pytest.mark.parametrize(
    "roots",
    [
        {"recruit", "bdg2", "rel_stack"},
        {"recruit", "bdg2", "rel_stack", "walmart", "unknown"},
    ],
)
def test_default_runtimes_require_exact_four_dataset_roots(
    tmp_path: Path,
    roots: set[str],
) -> None:
    with pytest.raises(ValueError, match="dataset_roots must contain exactly"):
        build_default_runtimes({name: tmp_path / name for name in roots})


def test_semantic_episode_deduplicates_winner_not_context() -> None:
    run = _run()

    assert semantic_episode_key(RECRUIT_CROSS_PLATFORM_METADATA, run) == (
        semantic_episode_key(
            RECRUIT_CROSS_PLATFORM_METADATA,
            replace(run, full_answer={**run.full_answer, "context_id": "other"}),
        )
    )
    assert semantic_episode_key(RECRUIT_CROSS_PLATFORM_METADATA, run) != (
        semantic_episode_key(
            RECRUIT_CROSS_PLATFORM_METADATA,
            replace(run, winner_key=("entity-b", "2020-01-01")),
        )
    )
    assert semantic_group_id(
        RECRUIT_CROSS_PLATFORM_METADATA,
        {"context_id": "a"},
    ) != semantic_group_id(
        RECRUIT_CROSS_PLATFORM_METADATA,
        {"context_id": "b"},
    )


def test_validate_worker_job_accepts_only_the_closed_wire_contract(
    tmp_path: Path,
) -> None:
    job = _job(tmp_path)

    validate_worker_job(job)

    for forbidden_key in ("executor_module", "policy"):
        invalid = {**job, forbidden_key: "attacker-controlled"}
        with pytest.raises(ValueError, match="exact keys"):
            validate_worker_job(invalid)


def test_validate_worker_job_rejects_unknown_family(tmp_path: Path) -> None:
    job = {**_job(tmp_path), "family": "unknown_family"}

    with pytest.raises(ValueError, match="family"):
        validate_worker_job(job)


def test_validate_worker_job_accepts_bdg2_recovery_family(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "recovery-bundle"
    bundle_dir.mkdir()
    bundle = MaterializedBundle(
        context={
            "site_id": "Fox",
            "start": "2017-09-11",
            "end": "2017-12-04",
        },
        table_roles={
            "electricity": "electricity.csv",
            "metadata": "metadata.csv",
            "weather": "weather.csv",
        },
        diagnostics={"horizon_start": "2017-09-11"},
        bundle_dir=bundle_dir,
    )

    job = build_worker_job(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert validate_worker_job(job) == job


def test_validate_worker_job_uses_closed_walmart_role_set(tmp_path: Path) -> None:
    bundle = MaterializedBundle(
        context={
            "window_start": "2011-11-04",
            "window_end": "2012-02-24",
            "horizon_start": "2011-10-07",
            "horizon_end": "2012-03-16",
        },
        table_roles={
            "train": "train.csv",
            "features": "features.csv",
            "stores": "stores.csv",
        },
        diagnostics={},
        bundle_dir=tmp_path,
    )

    assert WALMART_MARKDOWN_DELAYED_REBOUND_METADATA.required_table_roles == (
        "train",
        "features",
        "stores",
    )
    valid = build_worker_job(WALMART_MARKDOWN_DELAYED_REBOUND, bundle)
    assert validate_worker_job(valid) == valid

    for role in WALMART_MARKDOWN_DELAYED_REBOUND_METADATA.required_table_roles:
        missing_roles = dict(bundle.table_roles)
        missing_roles.pop(role)
        job = build_worker_job(
            WALMART_MARKDOWN_DELAYED_REBOUND,
            replace(bundle, table_roles=missing_roles),
        )
        with pytest.raises(ValueError, match="roles"):
            validate_worker_job(job)

    extra = build_worker_job(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        replace(
            bundle,
            table_roles={**bundle.table_roles, "unexpected": "unexpected.csv"},
        ),
    )
    with pytest.raises(ValueError, match="roles"):
        validate_worker_job(extra)


def test_validate_worker_job_rejects_missing_required_role(tmp_path: Path) -> None:
    bundle = _bundle(tmp_path)
    roles = dict(bundle.table_roles)
    roles.pop(RECRUIT_CROSS_PLATFORM_METADATA.required_table_roles[0])
    invalid_bundle = replace(bundle, table_roles=roles)
    job = build_worker_job(RECRUIT_CROSS_PLATFORM, invalid_bundle)

    with pytest.raises(ValueError, match="roles"):
        validate_worker_job(job)


def test_validate_worker_result_rejects_extra_fields_and_false_agreement(
    tmp_path: Path,
) -> None:
    job = _job(tmp_path)
    valid = _ok_result(job, _run())

    assert validate_worker_result(valid, expected_job_id=job["job_id"]) == valid
    with pytest.raises(ValueError, match="exact keys"):
        validate_worker_result(
            {**valid, "executor_module": "attacker-controlled"},
            expected_job_id=job["job_id"],
        )

    false_agreement = json.loads(json.dumps(valid))
    false_agreement["oracle"]["run"]["winner_margin"] = 99.0
    with pytest.raises(AssertionError, match="winner_margin mismatch"):
        validate_worker_result(
            false_agreement,
            expected_job_id=job["job_id"],
        )


@pytest.mark.parametrize("job_id", ["", "bad id", "../escape"])
def test_validate_worker_job_rejects_unsafe_job_id(
    tmp_path: Path,
    job_id: str,
) -> None:
    job = {**_job(tmp_path), "job_id": job_id}

    with pytest.raises(ValueError, match="job_id"):
        validate_worker_job(job)


def test_execute_worker_job_primary_rejection_skips_oracle(tmp_path: Path) -> None:
    calls = {"primary": 0, "oracle": 0}

    def primary(_family: str, _bundle: MaterializedBundle) -> OracleRun:
        calls["primary"] += 1
        raise ValueError("fixture primary rejection")

    def oracle(_family: str, _bundle: MaterializedBundle) -> OracleRun:
        calls["oracle"] += 1
        return _run()

    result = execute_worker_job(
        _job(tmp_path),
        executors={RECRUIT_CROSS_PLATFORM: ExecutorPair(primary, oracle)},
    )

    assert calls == {"primary": 1, "oracle": 0}
    assert result["outcome"] == "rejected"
    assert result["reject_code"] == "primary_rejected"
    assert result["fatal"] is False
    assert result["primary"]["status"] == "rejected"
    assert result["oracle"]["status"] == "not_run"


def test_execute_worker_job_distinguishes_oracle_rejection_from_mismatch(
    tmp_path: Path,
) -> None:
    def primary(_family: str, _bundle: MaterializedBundle) -> OracleRun:
        return _run()

    def rejecting_oracle(_family: str, _bundle: MaterializedBundle) -> OracleRun:
        raise ValueError("fixture oracle rejection")

    rejected = execute_worker_job(
        _job(tmp_path),
        executors={RECRUIT_CROSS_PLATFORM: ExecutorPair(primary, rejecting_oracle)},
    )

    def mismatching_oracle(_family: str, _bundle: MaterializedBundle) -> OracleRun:
        return replace(_run(), winner_margin=9.0)

    mismatched = execute_worker_job(
        _job(tmp_path),
        executors={RECRUIT_CROSS_PLATFORM: ExecutorPair(primary, mismatching_oracle)},
    )

    assert rejected["outcome"] == "rejected"
    assert rejected["reject_code"] == "oracle_rejected"
    assert rejected["fatal"] is False
    assert rejected["primary"]["status"] == "ok"
    assert rejected["oracle"]["status"] == "rejected"
    assert mismatched["outcome"] == "error"
    assert mismatched["reject_code"] == "oracle_mismatch"
    assert mismatched["fatal"] is True


def test_supervise_process_uses_closed_json_subprocess_protocol(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, Any] = {}

    class FakePopen:
        returncode = 0
        pid = 43210

        def __init__(self, command: list[str], **kwargs: Any) -> None:
            observed["command"] = command
            observed["kwargs"] = kwargs
            job_path = Path(command[command.index("--worker-job") + 1])
            result_path = Path(command[command.index("--worker-result") + 1])
            job = json.loads(job_path.read_text(encoding="utf-8"))
            result_path.write_text(
                json.dumps(_primary_rejected_result(job)),
                encoding="utf-8",
            )

        def communicate(self, timeout: float) -> tuple[str, str]:
            observed["timeout"] = timeout
            return "", ""

    monkeypatch.setattr(pipeline.subprocess, "Popen", FakePopen)
    job = _job(tmp_path)

    result = supervise_process(
        job,
        timeout_seconds=1.25,
        scratch_dir=tmp_path / "worker-scratch",
    )

    assert observed["command"][:3] == [
        pipeline.sys.executable,
        "-m",
        "public_mtts_generator.v2.static.pipeline",
    ]
    assert observed["kwargs"]["start_new_session"] is True
    assert observed["kwargs"]["shell"] is False
    assert observed["kwargs"]["cwd"] == Path(pipeline.__file__).resolve().parents[3]
    assert observed["kwargs"]["env"]["PYTHONPATH"].split(os.pathsep)[0] == str(
        Path(pipeline.__file__).resolve().parents[3]
    )
    assert observed["timeout"] == 1.25
    assert result["job_id"] == job["job_id"]
    assert result["outcome"] == "rejected"
    assert result["duration_ms"] >= 0


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX process groups")
def test_timeout_cleanup_kills_sigterm_ignoring_grandchild(tmp_path: Path) -> None:
    pid_path = tmp_path / "grandchild.pid"
    child_code = (
        "import signal,time;"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
        "time.sleep(60)"
    )
    parent_code = "\n".join(
        (
            "import pathlib,signal,subprocess,sys,time",
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)",
            f"child=subprocess.Popen([sys.executable,'-c',{child_code!r}])",
            "pathlib.Path(sys.argv[1]).write_text(str(child.pid), encoding='utf-8')",
            "time.sleep(60)",
        )
    )
    process = subprocess.Popen(
        [sys.executable, "-c", parent_code, str(pid_path)],
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 3.0
        while not pid_path.is_file() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid_path.is_file()

        pipeline._terminate_process_group(process, grace_seconds=0.05)

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            try:
                os.killpg(process.pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.01)
        else:
            pytest.fail("timed-out worker process group still exists")
        assert process.poll() is not None
    finally:
        if process.poll() is None:
            os.killpg(process.pid, 9)
            process.wait()


class _FixtureAdapter:
    dataset = "recruit"

    def __init__(self) -> None:
        self.scanned: list[str] = []
        self.materialized: list[str] = []

    def scan_contexts(self, family: str) -> list[dict[str, str]]:
        assert family == RECRUIT_CROSS_PLATFORM
        self.scanned.append(family)
        return [
            {"context_id": context_id} for context_id in ("z", "a", "d", "b", "e", "c")
        ]

    def contexts(self, _family: str) -> list[dict[str, str]]:
        raise AssertionError("scan_contexts must be preferred when present")

    def materialize(
        self,
        family: str,
        context: dict[str, Any],
        output_dir: Path,
    ) -> MaterializedBundle:
        assert family == RECRUIT_CROSS_PLATFORM
        context_id = str(context["context_id"])
        self.materialized.append(context_id)
        output_dir.mkdir(parents=True, exist_ok=False)
        table_roles = {
            role: f"{role}.csv"
            for role in RECRUIT_CROSS_PLATFORM_METADATA.required_table_roles
        }
        for filename in table_roles.values():
            (output_dir / filename).write_text("fixture\n", encoding="utf-8")
        return MaterializedBundle(
            context=dict(context),
            table_roles=table_roles,
            diagnostics={"entity_count": 9, "window_count": 4},
            bundle_dir=output_dir,
        )


def _scan_supervisor(
    seen: list[str],
) -> Callable[..., dict[str, Any]]:
    scores = {
        "a": (10, 1.0),
        "b": (8, 2.0),
        "c": (9, 2.0),
        "d": (9, 2.0),
    }

    def fake_supervise(
        job: dict[str, Any],
        *,
        timeout_seconds: float,
        scratch_dir: Path,
    ) -> dict[str, Any]:
        assert timeout_seconds == 3.0
        assert scratch_dir.name == ".workers"
        context_id = str(job["bundle"]["context"]["context_id"])
        seen.append(context_id)
        if context_id == "z":
            return _primary_rejected_result(job)
        if context_id == "e":
            return {
                "protocol": WORKER_RESULT_PROTOCOL,
                "job_id": job["job_id"],
                "outcome": "timeout",
                "phase": "worker",
                "reject_code": "context_timeout",
                "fatal": False,
                "primary": {
                    "status": "unknown_due_to_timeout",
                    "duration_ms": 0,
                    "error_type": None,
                    "error_message": None,
                    "run": None,
                },
                "oracle": {
                    "status": "unknown_due_to_timeout",
                    "duration_ms": 0,
                    "error_type": None,
                    "error_message": None,
                    "run": None,
                },
                "duration_ms": 3000,
                "comparison": {"status": "not_run"},
            }
        count, margin = scores[context_id]
        return _ok_result(
            job,
            _run(
                winner=f"winner-{context_id}",
                candidate_count=count,
                winner_margin=margin,
            ),
        )

    return fake_supervise


def test_canonical_context_key_is_sorted_compact_json() -> None:
    assert canonical_context_key({"z": 2, "a": {"y": 1, "b": 0}}) == (
        '{"a":{"b":0,"y":1},"z":2}'
    )


def test_scan_family_candidates_scans_all_before_ranking_and_sanitizes_inventory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _FixtureAdapter()
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "supervise_process", _scan_supervisor(seen))

    records = scan_family_candidates(
        family=RECRUIT_CROSS_PLATFORM,
        adapter=adapter,
        per_operator=2,
        timeout_seconds=3.0,
        scratch_root=tmp_path / "scan",
    )

    assert all(isinstance(record, CandidateRecord) for record in records)
    assert adapter.scanned == [RECRUIT_CROSS_PLATFORM]
    assert seen == ["a", "b", "c", "d", "e", "z"]
    assert adapter.materialized == seen
    by_context = {record.context["context_id"]: record for record in records}
    assert {key: record.status for key, record in by_context.items()} == {
        "a": "reserve",
        "b": "reserve",
        "c": "selected",
        "d": "selected",
        "e": "timeout",
        "z": "rejected",
    }
    assert by_context["c"].primary_run is not None
    assert by_context["c"].primary_run.full_answer["hidden_checkpoint"] == (
        "must-not-enter-inventory"
    )

    inventory_rows = [record.inventory_row() for record in records]
    serialized_inventory = json.dumps(inventory_rows, sort_keys=True)
    assert '"full_answer":' not in serialized_inventory
    assert "must-not-enter-inventory" not in serialized_inventory
    assert all("duration_ms" in row for row in inventory_rows)
    assert all("canonical_context_key" in row for row in inventory_rows)
    assert all("primary" in row and "oracle" in row for row in inventory_rows)


def test_scan_records_unexpected_context_error_and_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    normal = _scan_supervisor(seen)

    def flaky_supervisor(
        job: dict[str, Any],
        *,
        timeout_seconds: float,
        scratch_dir: Path,
    ) -> dict[str, Any]:
        context_id = str(job["bundle"]["context"]["context_id"])
        if context_id == "b":
            seen.append(context_id)
            raise RuntimeError("fixture supervisor crash")
        return normal(
            job,
            timeout_seconds=timeout_seconds,
            scratch_dir=scratch_dir,
        )

    monkeypatch.setattr(pipeline, "supervise_process", flaky_supervisor)
    records = scan_family_candidates(
        family=RECRUIT_CROSS_PLATFORM,
        adapter=_FixtureAdapter(),
        per_operator=2,
        timeout_seconds=3.0,
        scratch_root=tmp_path / "scan",
    )

    by_context = {record.context["context_id"]: record for record in records}
    assert seen == ["a", "b", "c", "d", "e", "z"]
    assert by_context["b"].status == "rejected"
    assert by_context["b"].reject_code == "worker_error"
    assert by_context["b"].fatal is True
    assert by_context["c"].primary_run is not None


def test_rank_inventory_records_applies_quota_after_complete_scan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(pipeline, "supervise_process", _scan_supervisor(seen))
    records = scan_family_candidates(
        family=RECRUIT_CROSS_PLATFORM,
        adapter=_FixtureAdapter(),
        per_operator=4,
        timeout_seconds=3.0,
        scratch_root=tmp_path / "scan",
    )

    complete_unranked_pool = [
        replace(record, status="admitted", rank=None)
        if record.status in {"selected", "reserve"}
        else record
        for record in records
    ]
    reranked = rank_inventory_records(complete_unranked_pool, per_operator=2)

    by_context = {record.context["context_id"]: record for record in reranked}
    assert {
        context_id: (by_context[context_id].status, by_context[context_id].rank)
        for context_id in ("a", "b", "c", "d")
    } == {
        "a": ("reserve", 4),
        "b": ("reserve", 3),
        "c": ("selected", 1),
        "d": ("selected", 2),
    }
    assert seen == ["a", "b", "c", "d", "e", "z"]
