import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.reporting import (
    ATTEMPT_STATUSES,
    FRAMEWORK_FAILURES,
    IMMUTABLE_MANIFEST_KEYS,
    RUN_STATUSES,
    classify_task,
    create_run_manifest,
    extract_hard_cases,
    sha256_file,
    validate_resume_manifest,
    write_report,
)


def test_status_taxonomy_is_exact() -> None:
    assert RUN_STATUSES == {"ready", "setup_error"}
    assert ATTEMPT_STATUSES == {
        "agent_timeout",
        "agent_error",
        "missing_submission",
        "submission_import_error",
        "prediction_timeout",
        "prediction_contract_error",
        "evaluation_error",
        "scored",
    }
    assert FRAMEWORK_FAILURES == {
        "agent_timeout",
        "agent_error",
        "missing_submission",
        "submission_import_error",
        "prediction_timeout",
        "prediction_contract_error",
    }


def test_reasoning_hard_requires_three_scored_attempts_and_two_near_baseline() -> None:
    attempts = [
        {"status": "scored", "scores": {"roc_auc": 0.51}},
        {"status": "scored", "scores": {"roc_auc": 0.52}},
        {"status": "scored", "scores": {"roc_auc": 0.80}},
    ]

    assert (
        classify_task(
            attempts,
            baseline_score=0.50,
            primary_metric="roc_auc",
            margin=0.02,
        )
        == "stable_reasoning_hard"
    )


def test_framework_failure_requires_two_repeat_failures() -> None:
    attempts = [
        {"status": "missing_submission", "scores": {}},
        {"status": "prediction_contract_error", "scores": {}},
        {"status": "scored", "scores": {"r2": 0.2}},
    ]

    assert (
        classify_task(
            attempts,
            baseline_score=0.0,
            primary_metric="r2",
            margin=0.02,
        )
        == "stable_framework_failure"
    )


@pytest.mark.parametrize(
    ("attempts", "expected"),
    [
        ([{"status": "scored", "scores": {"r2": 0.0}}], "insufficient_repeats"),
        (
            [
                {"status": "scored", "scores": {"r2": 0.0}},
                {"status": "evaluation_error", "scores": {}},
                {"status": "scored", "scores": {"r2": 0.0}},
            ],
            "inconclusive",
        ),
        (
            [
                {"status": "scored", "scores": {"r2": 0.03}},
                {"status": "scored", "scores": {"r2": 0.04}},
                {"status": "scored", "scores": {"r2": 0.05}},
            ],
            "not_stably_hard",
        ),
    ],
)
def test_hardness_gate_outcomes(attempts, expected: str) -> None:
    assert (
        classify_task(
            attempts,
            baseline_score=0.0,
            primary_metric="r2",
            margin=0.02,
        )
        == expected
    )


def test_sha256_file_and_manifest_capture_sorted_lineage(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text('{"model":"baseline"}\n', encoding="utf-8")

    manifest = create_run_manifest(
        run_id="run-001",
        git_commit="abc123",
        git_dirty=False,
        python_version="3.14.6",
        sidecar_version="0.1.0",
        sidecar_source_hashes={
            "relbench_sidecar/z.py": "z",
            "relbench_sidecar/a.py": "a",
        },
        relbench_version="1.1.0",
        relbench_source_hashes={"z.py": "z", "a.py": "a"},
        cache_hashes={"z.parquet": "z", "a.parquet": "a"},
        row_order_hashes={"driver-position": "row-hash"},
        tasks=["driver-position", "driver-dnf"],
        nanobot_config_path=config,
        agent_timeout_s=300,
        prediction_timeout_s=60,
        attempts=3,
        output_root=tmp_path / "runs",
        workspace_root=tmp_path / "workspaces",
        skill_profile="relbench_contract_stop_v1",
        skill_cards=("relbench_contract_guard_v1", "relbench_stop_submit_v1"),
    )

    assert sha256_file(config) == manifest["nanobot_config_hash"]
    assert manifest["tasks"] == ["driver-dnf", "driver-position"]
    assert list(manifest["relbench_source_hashes"]) == ["a.py", "z.py"]
    assert list(manifest["sidecar_source_hashes"]) == [
        "relbench_sidecar/a.py",
        "relbench_sidecar/z.py",
    ]
    assert list(manifest["cache_hashes"]) == ["a.parquet", "z.parquet"]
    assert manifest["dataset"] == "rel-f1"
    assert manifest["split"] == "val"
    assert manifest["protocol"] == "nanobot_relbench_sidecar_v1"
    assert manifest["leaderboard_comparable"] is False
    assert manifest["attempts_requested"] == 3
    assert manifest["skill_profile"] == "relbench_contract_stop_v1"
    assert manifest["skill_cards"] == [
        "relbench_contract_guard_v1",
        "relbench_stop_submit_v1",
    ]
    assert manifest["run_status"] == "ready"


def test_manifest_profile_defaults_and_cards_are_immutable(tmp_path: Path) -> None:
    config = tmp_path / "config.json"
    config.write_text("{}\n", encoding="utf-8")
    manifest = create_run_manifest(
        run_id="baseline",
        git_commit="abc123",
        git_dirty=False,
        python_version="3.14.6",
        sidecar_version="0.1.0",
        sidecar_source_hashes={},
        relbench_version="1.1.0",
        relbench_source_hashes={},
        cache_hashes={},
        row_order_hashes={},
        tasks=["driver-position"],
        nanobot_config_path=config,
        agent_timeout_s=300,
        prediction_timeout_s=60,
        attempts=1,
        output_root=tmp_path / "runs",
        workspace_root=tmp_path / "workspaces",
    )

    assert manifest["skill_profile"] == "baseline"
    assert manifest["skill_cards"] == []
    assert {"skill_profile", "skill_cards"} <= IMMUTABLE_MANIFEST_KEYS


@pytest.mark.parametrize("key", ["skill_profile", "skill_cards"])
def test_resume_rejects_profile_lineage_drift(key: str) -> None:
    existing = {"skill_profile": "baseline", "skill_cards": []}
    expected = {"skill_profile": "baseline", "skill_cards": []}
    existing[key] = "drifted" if key == "skill_profile" else ["drifted"]

    with pytest.raises(ValueError, match=key):
        validate_resume_manifest(existing, expected)


def test_resume_rejects_immutable_manifest_drift() -> None:
    existing = {"dataset": "rel-f1", "split": "val", "nanobot_config_hash": "a"}
    expected = {"dataset": "rel-f1", "split": "val", "nanobot_config_hash": "b"}

    with pytest.raises(ValueError, match="nanobot_config_hash"):
        validate_resume_manifest(existing, expected)


@pytest.mark.parametrize(
    "key",
    [
        "git_commit",
        "git_dirty",
        "python_version",
        "sidecar_version",
        "sidecar_source_hashes",
    ],
)
def test_resume_rejects_runtime_lineage_drift(key: str) -> None:
    assert key in IMMUTABLE_MANIFEST_KEYS
    existing = {key: "old"}
    expected = {key: "new"}

    with pytest.raises(ValueError, match=key):
        validate_resume_manifest(existing, expected)


def test_resume_accepts_mutable_manifest_drift() -> None:
    existing = {"run_id": "old", "dataset": "rel-f1", "split": "val"}
    expected = {"run_id": "new", "dataset": "rel-f1", "split": "val"}

    validate_resume_manifest(existing, expected)


def _attempts() -> list[dict[str, object]]:
    return [
        {"attempt": 1, "status": "scored", "scores": {}},
        {"attempt": 2, "status": "scored", "scores": {}},
        {"attempt": 3, "status": "scored", "scores": {}},
        {"attempt": 4, "status": "prediction_contract_error", "scores": {}},
    ]


def test_extract_regression_hard_cases_requires_two_scored_occurrences() -> None:
    query = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01", "2020-01-02"]),
            "driverId": [10, 11],
        }
    )
    predictions = {
        1: np.array([10.0, 1.0]),
        2: np.array([9.0, 1.0]),
        3: np.array([1.0, 8.0]),
        4: np.array([999.0, 999.0]),
    }

    observed = extract_hard_cases(
        definition=get_task_definition("driver-position"),
        query_table=query,
        target=np.array([0.0, 0.0]),
        baseline_predictions=np.array([0.0, 0.0]),
        attempts=_attempts(),
        predictions_by_attempt=predictions,
    )

    assert observed == [
        {
            "task": "driver-position",
            "entity_id": 10,
            "seed_time": "2020-01-01T00:00:00",
            "error_type": "regression_tail_worse_than_baseline",
            "attempt_count": 2,
            "prediction_summary": "[10.0,9.0,1.0]",
        }
    ]


def test_extract_hard_cases_sorts_by_seed_time_then_entity() -> None:
    query = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-03-01", "2020-01-01", "2020-02-01"]),
            "driverId": [3, 1, 2],
        }
    )

    observed = extract_hard_cases(
        definition=get_task_definition("driver-position"),
        query_table=query,
        target=np.zeros(3),
        baseline_predictions=np.zeros(3),
        attempts=_attempts(),
        predictions_by_attempt={
            1: np.array([10.0, 10.0, 1.0]),
            2: np.array([9.0, 1.0, 1.0]),
            3: np.array([1.0, 8.0, 7.0]),
            4: np.array([999.0, 999.0, 999.0]),
        },
    )

    assert [row["entity_id"] for row in observed] == [1, 3]


def test_extract_binary_hard_cases_requires_two_scored_occurrences() -> None:
    query = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01", "2020-01-02", "2020-01-03"]),
            "driverId": [10, 11, 12],
        }
    )
    predictions = {
        1: np.array([0.9, 0.9, 0.1]),
        2: np.array([0.7, 0.1, 0.9]),
        3: np.array([0.6, 0.1, 0.4]),
        4: np.array([0.99, 0.01, 0.99]),
    }

    observed = extract_hard_cases(
        definition=get_task_definition("driver-dnf"),
        query_table=query,
        target=np.array([0, 1, 0]),
        baseline_predictions=np.zeros(3),
        attempts=_attempts(),
        predictions_by_attempt=predictions,
    )

    assert [row["entity_id"] for row in observed] == [11]
    assert observed[0]["error_type"] == "high_confidence_binary_error"
    assert observed[0]["attempt_count"] == 2
    assert len(observed[0]["prediction_summary"]) <= 200


def test_extract_link_hard_cases_requires_two_scored_occurrences() -> None:
    query = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01", "2020-01-02"]),
            "driverId": [10, 11],
        }
    )
    predictions = {
        1: np.array([[4, 5], [4, 5]]),
        2: np.array([[1, 5], [4, 5]]),
        3: np.array([[1, 5], [2, 5]]),
        4: np.array([[4, 5], [4, 5]]),
    }

    observed = extract_hard_cases(
        definition=get_task_definition("driver-circuit-compete"),
        query_table=query,
        target=[[1], [2]],
        baseline_predictions=np.zeros((2, 2), dtype=np.int64),
        attempts=_attempts(),
        predictions_by_attempt=predictions,
    )

    assert [row["entity_id"] for row in observed] == [11]
    assert observed[0]["error_type"] == "zero_hit_link_prediction"
    assert observed[0]["attempt_count"] == 2


def test_write_report_is_sorted_and_deterministic(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    manifest = {
        "dataset": "rel-f1",
        "split": "val",
        "protocol": "nanobot_relbench_sidecar_v1",
        "tasks": ["driver-position"],
    }
    baseline_scores = {"driver-position": {"mae": 1.0, "r2": 0.5, "rmse": 2.0}}
    attempts = {
        "driver-position": [
            {"attempt": 1, "status": "scored", "scores": {"r2": 0.50}},
            {"attempt": 2, "status": "scored", "scores": {"r2": 0.51}},
            {"attempt": 3, "status": "scored", "scores": {"r2": 0.80}},
        ]
    }
    hard_cases = [
        {
            "task": "driver-position",
            "entity_id": 2,
            "seed_time": "2020-02-01T00:00:00",
            "error_type": "regression_tail_worse_than_baseline",
            "attempt_count": 2,
            "prediction_summary": "[1.0,2.0,3.0]",
        },
        {
            "task": "driver-position",
            "entity_id": 1,
            "seed_time": "2020-01-01T00:00:00",
            "error_type": "regression_tail_worse_than_baseline",
            "attempt_count": 2,
            "prediction_summary": "[4.0,5.0,6.0]",
        },
    ]

    write_report(
        run_dir=run_dir,
        manifest=manifest,
        baseline_scores=baseline_scores,
        attempts_by_task=attempts,
        hard_cases=hard_cases,
    )
    first = {
        path.name: path.read_bytes()
        for path in (
            run_dir / "baseline_scores.json",
            run_dir / "hard_cases.jsonl",
            run_dir / "summary.md",
        )
    }

    assert json.loads(first["baseline_scores.json"]) == baseline_scores
    hard_case_rows = [
        json.loads(line) for line in first["hard_cases.jsonl"].decode().splitlines()
    ]
    assert [row["entity_id"] for row in hard_case_rows] == [1, 2]
    summary = first["summary.md"].decode()
    assert "- scope=full_validation" in summary
    assert "- leaderboard_comparable=false" in summary
    assert "| driver-position | 0.500000 | 3 | stable_reasoning_hard |" in summary
    assert "driver-position attempt=3 status=scored scores={'r2': 0.8}" in summary

    write_report(
        run_dir=run_dir,
        manifest=manifest,
        baseline_scores=baseline_scores,
        attempts_by_task=attempts,
        hard_cases=hard_cases,
    )
    assert {
        path.name: path.read_bytes()
        for path in (
            run_dir / "baseline_scores.json",
            run_dir / "hard_cases.jsonl",
            run_dir / "summary.md",
        )
    } == first


def _write_delivery_attempt(
    run_dir: Path,
    attempt: int,
    *,
    agent_status: str,
    final_status: str,
    agent_timed_out: bool,
    submission_salvaged: bool,
    submission_created_after_s: float | None,
    contract_status: str | None,
) -> None:
    attempt_dir = run_dir / f"attempts/driver-position/attempt_{attempt}"
    attempt_dir.mkdir(parents=True)
    (attempt_dir / "agent_result.json").write_text(
        json.dumps(
            {
                "status": agent_status,
                "agent_timed_out": agent_timed_out,
                "submission_salvaged": submission_salvaged,
                "submission_created_after_s": submission_created_after_s,
            }
        ),
        encoding="utf-8",
    )
    if contract_status is not None:
        (attempt_dir / "prediction_contract.json").write_text(
            json.dumps({"status": contract_status}), encoding="utf-8"
        )
    (attempt_dir / "scores.json").write_text(
        json.dumps({"status": final_status, "scores": {}}), encoding="utf-8"
    )


def _delivery_manifest(*, attempts_requested: int) -> dict[str, object]:
    return {
        "dataset": "rel-f1",
        "split": "val",
        "protocol": "nanobot_relbench_sidecar_v1",
        "tasks": ["driver-position"],
        "attempts_requested": attempts_requested,
        "attempt_artifact_hashes": {
            "driver-position": {
                str(attempt): {} for attempt in range(1, attempts_requested + 1)
            }
        },
    }


def test_write_report_aggregates_ledger_backed_delivery_metrics(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "run"
    _write_delivery_attempt(
        run_dir,
        1,
        agent_status="authored",
        final_status="prediction_contract_error",
        agent_timed_out=False,
        submission_salvaged=False,
        submission_created_after_s=1.0,
        contract_status="prediction_contract_error",
    )
    _write_delivery_attempt(
        run_dir,
        2,
        agent_status="authored",
        final_status="scored",
        agent_timed_out=True,
        submission_salvaged=True,
        submission_created_after_s=3.0,
        contract_status="prediction_ready",
    )
    _write_delivery_attempt(
        run_dir,
        3,
        agent_status="agent_error",
        final_status="agent_error",
        agent_timed_out=False,
        submission_salvaged=False,
        submission_created_after_s=None,
        contract_status=None,
    )

    write_report(
        run_dir=run_dir,
        manifest=_delivery_manifest(attempts_requested=3),
        baseline_scores={"driver-position": {"r2": 0.5}},
        attempts_by_task={
            "driver-position": [
                {
                    "attempt": 1,
                    "status": "prediction_contract_error",
                    "scores": {},
                },
                {"attempt": 2, "status": "scored", "scores": {"r2": 0.4}},
                {"attempt": 3, "status": "agent_error", "scores": {}},
            ]
        },
        hard_cases=[],
    )

    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Delivery Metrics" in summary
    assert "- authored_rate=0.666667" in summary
    assert "- contract_pass_rate=0.500000" in summary
    assert "- scored_attempt_rate=0.333333" in summary
    assert "- agent_timeout_rate=0.333333" in summary
    assert "- submission_salvage_rate=1.000000" in summary
    assert "- median_submission_created_after_s=2.000000" in summary


def test_write_report_renders_na_for_zero_delivery_denominators(
    tmp_path: Path,
) -> None:
    no_authored_dir = tmp_path / "no-authored"
    _write_delivery_attempt(
        no_authored_dir,
        1,
        agent_status="agent_error",
        final_status="agent_error",
        agent_timed_out=False,
        submission_salvaged=False,
        submission_created_after_s=None,
        contract_status=None,
    )
    write_report(
        run_dir=no_authored_dir,
        manifest=_delivery_manifest(attempts_requested=1),
        baseline_scores={"driver-position": {"r2": 0.5}},
        attempts_by_task={
            "driver-position": [{"attempt": 1, "status": "agent_error", "scores": {}}]
        },
        hard_cases=[],
    )
    no_authored = (no_authored_dir / "summary.md").read_text(encoding="utf-8")
    assert "- contract_pass_rate=n/a" in no_authored
    assert "- median_submission_created_after_s=n/a" in no_authored
    assert "- submission_salvage_rate=n/a" in no_authored

    no_timeout_dir = tmp_path / "no-timeout"
    _write_delivery_attempt(
        no_timeout_dir,
        1,
        agent_status="authored",
        final_status="prediction_contract_error",
        agent_timed_out=False,
        submission_salvaged=False,
        submission_created_after_s=2.0,
        contract_status="prediction_contract_error",
    )
    write_report(
        run_dir=no_timeout_dir,
        manifest=_delivery_manifest(attempts_requested=1),
        baseline_scores={"driver-position": {"r2": 0.5}},
        attempts_by_task={
            "driver-position": [
                {
                    "attempt": 1,
                    "status": "prediction_contract_error",
                    "scores": {},
                }
            ]
        },
        hard_cases=[],
    )
    no_timeout = (no_timeout_dir / "summary.md").read_text(encoding="utf-8")
    assert "- submission_salvage_rate=n/a" in no_timeout
