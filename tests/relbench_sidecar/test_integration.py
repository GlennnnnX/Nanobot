import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import relbench_sidecar.cli as cli_module
from relbench_sidecar.catalog import TaskDefinition
from relbench_sidecar.cli import (
    PilotDependencies,
    build_parser,
    run_pilot,
    run_prepare,
    run_report,
)
from relbench_sidecar.prepare import PreparedTask, SnapshotProvider
from relbench_sidecar.runner import AgentResult
from relbench_sidecar.submission_api import (
    SubmissionExecutionInput,
    SubmissionExecutionResult,
    execute_submission,
)


VALID_SUBMISSION = """
def fit(train_db, train_table, task_spec):
    return float(train_table[task_spec["target_col"]].mean())

def predict(model, db_snapshot, query_table, task_spec):
    return [model] * len(query_table)
"""


class FakeOfficialTask:
    def __init__(self, definition: TaskDefinition) -> None:
        self.definition = definition
        self.calls: list[np.ndarray] = []

    def evaluate(self, predictions, target_table):
        self.calls.append(predictions.copy())
        sequence = [0.50, 0.51, 0.52, 0.80]
        primary = sequence[min(len(self.calls) - 1, len(sequence) - 1)]
        return {
            metric: primary if metric == self.definition.primary_metric else 1.0
            for metric in self.definition.metrics
        }


def make_prepared(definition: TaskDefinition, *, rows: int = 2) -> PreparedTask:
    dates = pd.date_range("2020-01-01", periods=rows)
    entities = list(range(1, rows + 1))
    if definition.task_type == "regression":
        train_target = [2.0, 4.0]
        validation_target = [987654.321] * rows
    elif definition.task_type == "binary_classification":
        train_target = [0.0, 1.0]
        validation_target = [index % 2 for index in range(rows)]
    else:
        train_target = [[0, 1], [1, 2]]
        validation_target = [[index % 2] for index in range(rows)]
    train = pd.DataFrame(
        {
            definition.time_col: pd.to_datetime(["2019-01-01", "2019-02-01"]),
            definition.entity_col: [1, 2],
            definition.target_col: train_target,
        }
    )
    validation_input = pd.DataFrame(
        {definition.time_col: dates, definition.entity_col: entities}
    )
    target_table = SimpleNamespace(
        df=pd.DataFrame(
            {
                definition.time_col: dates,
                definition.entity_col: entities,
                definition.target_col: validation_target,
            }
        )
    )
    return PreparedTask(
        definition=definition,
        task=FakeOfficialTask(definition),
        provider=SnapshotProvider(
            tables={"drivers": pd.DataFrame({"driverId": entities})},
            time_columns={"drivers": None},
        ),
        train_table=train,
        validation_input=validation_input,
        validation_target_table=target_table,
        schema={"drivers": {"time_col": None}},
        validation_cutoff=pd.Timestamp("2020-01-01"),
        row_order=np.arange(rows, dtype=np.int64),
        num_destination_nodes=12 if definition.task_type == "link_prediction" else None,
    )


class FakeLoader:
    def __init__(self, events: list[str] | None = None, *, rows: int = 2) -> None:
        self.events = events
        self.rows = rows
        self.calls: list[tuple[str, bool]] = []
        self.prepared: list[PreparedTask] = []

    def __call__(self, definition, cache_dir, download=True):
        self.calls.append((definition.task_name, download))
        if self.events is not None:
            self.events.append(f"load:{definition.task_name}")
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / f"{definition.task_name}.cache").write_text(
            definition.task_name, encoding="utf-8"
        )
        prepared = make_prepared(definition, rows=self.rows)
        self.prepared.append(prepared)
        return prepared


class FakeAuthor:
    def __init__(
        self,
        *,
        fail_task: str | None = None,
        events: list[str] | None = None,
    ) -> None:
        self.fail_task = fail_task
        self.events = events
        self.calls: list[tuple[str, int]] = []
        self.profiles: list[str] = []

    def __call__(
        self,
        *,
        prepared,
        config_path,
        workspace,
        attempt,
        timeout_s,
        profile_name="baseline",
    ) -> AgentResult:
        task_name = prepared.definition.task_name
        self.calls.append((task_name, attempt))
        self.profiles.append(profile_name)
        if self.events is not None:
            self.events.append(f"author:{task_name}:{attempt}")
        workspace.mkdir(parents=True, exist_ok=True)
        submission = workspace / "submission.py"
        if task_name == self.fail_task:
            status = "missing_submission"
            submission_path = ""
        else:
            submission.write_text(VALID_SUBMISSION, encoding="utf-8")
            status = "authored"
            submission_path = str(submission)
        return AgentResult(
            status=status,
            returncode=0,
            duration_s=0.01,
            stdout="offline fake",
            stderr="",
            timeout_s=timeout_s,
            session_id=f"relbench:{task_name}:attempt-{attempt}",
            submission_path=submission_path,
            profile=profile_name,
        )


class FakeExecutor:
    def __init__(self, *, partial_failure: bool = False) -> None:
        self.partial_failure = partial_failure
        self.calls: list[str] = []

    def __call__(
        self,
        submission_path: Path,
        execution_input: SubmissionExecutionInput,
        *,
        timeout_s: float,
        predictions_path: Path,
    ) -> SubmissionExecutionResult:
        self.calls.append(execution_input.definition.task_name)
        if self.partial_failure:
            np.save(predictions_path, np.array([3.0]))
            return SubmissionExecutionResult(
                status="prediction_contract_error",
                duration_s=0.01,
                error="partial predictions",
                predictions_path="",
            )
        np.save(predictions_path, np.full(len(execution_input.validation_input), 3.0))
        return SubmissionExecutionResult(
            status="prediction_ready",
            duration_s=0.01,
            error="",
            predictions_path=str(predictions_path),
        )


def pilot_args(
    tmp_path: Path,
    *,
    tasks: str = "driver-position",
    attempts: int = 1,
    resume: bool = False,
    profile: str = "baseline",
):
    config = tmp_path / "config.json"
    if not config.exists():
        config.write_text('{"model":"offline"}\n', encoding="utf-8")
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    (cache / "seed.cache").write_text("seed", encoding="utf-8")
    argv = [
        "pilot",
        "--tasks",
        tasks,
        "--attempts",
        str(attempts),
        "--nanobot-config",
        str(config),
        "--run-id",
        "pilot",
        "--cache-dir",
        str(cache),
        "--output-root",
        str(tmp_path / "outputs"),
        "--workspace-root",
        str(tmp_path / "workspaces"),
        "--agent-timeout-s",
        "10",
        "--prediction-timeout-s",
        "5",
        "--profile",
        profile,
    ]
    if resume:
        argv.append("--resume")
    return build_parser().parse_args(argv)


def test_pilot_persists_and_propagates_combined_profile(tmp_path: Path) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(
        tmp_path,
        attempts=2,
        profile="relbench_contract_stop_v1",
    )

    assert run_pilot(args, dependencies(loader, author, executor)) == 0

    manifest = json.loads(
        (args.output_root / args.run_id / "run_manifest.json").read_text()
    )
    assert manifest["skill_profile"] == "relbench_contract_stop_v1"
    assert manifest["skill_cards"] == [
        "relbench_contract_guard_v1",
        "relbench_stop_submit_v1",
    ]
    assert author.profiles == [
        "relbench_contract_stop_v1",
        "relbench_contract_stop_v1",
    ]


@pytest.mark.parametrize("key", ["skill_profile", "skill_cards"])
def test_pilot_resume_rejects_profile_lineage_drift_before_agent(
    tmp_path: Path,
    key: str,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(tmp_path, profile="relbench_contract_stop_v1")
    deps = dependencies(loader, author, executor)

    assert run_pilot(args, deps) == 0
    manifest_path = args.output_root / args.run_id / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest[key] = "baseline" if key == "skill_profile" else []
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    calls_before = len(author.calls)

    assert run_pilot(pilot_args(tmp_path, resume=True, profile=args.profile), deps) == 1
    assert len(author.calls) == calls_before
    error = json.loads(
        (args.output_root / args.run_id / "setup_error.json").read_text()
    )
    assert key in error["error"]


def dependencies(loader, author, executor) -> PilotDependencies:
    return PilotDependencies(
        load_prepared_task=loader,
        run_nanobot_authoring=author,
        execute_submission=executor,
    )


def test_temporal_reasoning_profile_rejects_other_task_before_setup(
    tmp_path: Path,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(
        tmp_path,
        tasks="driver-dnf",
        profile="relbench_circuit_temporal_reasoning_v1",
    )

    assert run_pilot(args, dependencies(loader, author, executor)) == 1
    assert loader.calls == []
    assert author.calls == []
    assert executor.calls == []
    assert not (args.output_root / args.run_id).exists()


def test_prepare_writes_hash_manifest_without_live_relbench(
    tmp_path: Path, capsys
) -> None:
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "setup_error.json").write_text("stale", encoding="utf-8")
    args = build_parser().parse_args(
        ["prepare", "--dataset", "rel-f1", "--cache-dir", str(cache)]
    )
    loader = FakeLoader()

    assert run_prepare(args, load_task=loader) == 0

    manifest_path = cache / "prepare_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert [name for name, _ in loader.calls] == [
        "driver-position",
        "driver-dnf",
        "driver-circuit-compete",
    ]
    assert all(download is True for _, download in loader.calls)
    assert manifest["dataset"] == "rel-f1"
    assert manifest["task_rows"] == {
        "driver-circuit-compete": 2,
        "driver-dnf": 2,
        "driver-position": 2,
    }
    assert set(manifest["cache_hashes"]) == {
        "driver-position.cache",
        "driver-dnf.cache",
        "driver-circuit-compete.cache",
    }
    assert not (cache / "setup_error.json").exists()
    assert str(manifest_path) in capsys.readouterr().out


def test_prepare_failure_writes_setup_error(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    args = build_parser().parse_args(
        ["prepare", "--dataset", "rel-f1", "--cache-dir", str(cache)]
    )

    def fail_load(*args, **kwargs):
        raise RuntimeError("offline setup failed")

    assert run_prepare(args, load_task=fail_load) == 1
    error = json.loads((cache / "setup_error.json").read_text(encoding="utf-8"))
    assert error["status"] == "setup_error"
    assert "offline setup failed" in error["error"]


def test_synthetic_regression_writes_exact_artifact_layout(tmp_path: Path) -> None:
    args = pilot_args(tmp_path)
    loader = FakeLoader()
    author = FakeAuthor()
    deps = dependencies(loader, author, execute_submission)

    assert run_pilot(args, deps) == 0

    run_dir = args.output_root / args.run_id
    attempt_dir = run_dir / "attempts/driver-position/attempt_1"
    for relative in (
        "run_manifest.json",
        "baseline_scores.json",
        "attempts/driver-position/attempt_1/submission.py",
        "attempts/driver-position/attempt_1/agent_result.json",
        "attempts/driver-position/attempt_1/prediction_contract.json",
        "attempts/driver-position/attempt_1/predictions.npy",
        "attempts/driver-position/attempt_1/scores.json",
        "hard_cases.jsonl",
        "summary.md",
    ):
        assert (run_dir / relative).exists(), relative
    assert np.load(attempt_dir / "predictions.npy").tolist() == [3.0, 3.0]
    assert json.loads((attempt_dir / "scores.json").read_text())["status"] == "scored"
    manifest = json.loads((run_dir / "run_manifest.json").read_text())
    assert manifest["validation_rows"] == {"driver-position": 2}
    assert set(manifest["attempt_artifact_hashes"]["driver-position"]["1"]) == {
        "agent_result.json",
        "prediction_contract.json",
        "predictions.npy",
        "scores.json",
        "submission.py",
    }
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "leaderboard_comparable=false" in summary
    files = [path for path in run_dir.rglob("*") if path.is_file()]
    assert not any("gold" in path.name.lower() for path in files)
    assert all(b"987654.321" not in path.read_bytes() for path in files)
    assert all(str(args.cache_dir).encode() not in path.read_bytes() for path in files)


def test_run_attempt_propagates_profile_and_executes_salvaged_submission(
    tmp_path: Path,
) -> None:
    definition = cli_module.get_task_definition("driver-position")
    prepared = make_prepared(definition)
    executor = FakeExecutor()
    observed_profiles: list[str] = []

    def author(
        *,
        prepared,
        config_path,
        workspace,
        attempt,
        timeout_s,
        profile_name="baseline",
    ):
        observed_profiles.append(profile_name)
        workspace.mkdir(parents=True)
        submission = workspace / "submission.py"
        submission.write_text(VALID_SUBMISSION, encoding="utf-8")
        return AgentResult(
            status="authored",
            returncode=124,
            duration_s=10.0,
            stdout="partial",
            stderr="timeout after 10s",
            timeout_s=timeout_s,
            session_id="relbench:driver-position:attempt-1",
            submission_path=str(submission),
            profile=profile_name,
            agent_timed_out=True,
            submission_salvaged=True,
            submission_created_after_s=1.25,
        )

    attempt_dir = tmp_path / "attempt"
    status, _, _ = cli_module._run_attempt(
        prepared=prepared,
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        attempt_dir=attempt_dir,
        attempt=1,
        agent_timeout_s=10,
        prediction_timeout_s=5,
        profile_name="relbench_stop_submit_v1",
        dependencies=dependencies(FakeLoader(), author, executor),
    )

    assert status == "scored"
    assert observed_profiles == ["relbench_stop_submit_v1"]
    assert executor.calls == ["driver-position"]
    assert json.loads((attempt_dir / "agent_result.json").read_text()) == {
        "agent_timed_out": True,
        "duration_s": 10.0,
        "profile": "relbench_stop_submit_v1",
        "returncode": 124,
        "session_id": "relbench:driver-position:attempt-1",
        "status": "authored",
        "stderr": "timeout after 10s",
        "stdout": "partial",
        "submission_created_after_s": 1.25,
        "submission_path": str(tmp_path / "workspace/submission.py"),
        "submission_salvaged": True,
        "timeout_s": 10,
    }


def test_resume_skips_only_hash_valid_attempts(tmp_path: Path) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    deps = dependencies(loader, author, executor)

    assert run_pilot(pilot_args(tmp_path), deps) == 0
    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 0
    assert len(author.calls) == 1
    assert len(executor.calls) == 1

    submission = (
        tmp_path / "outputs/pilot/attempts/driver-position/attempt_1/submission.py"
    )
    submission.write_text("# tampered\n", encoding="utf-8")

    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 0
    assert len(author.calls) == 2
    assert len(executor.calls) == 2


def test_resume_report_ignores_unledgered_stale_attempt_directory(
    tmp_path: Path,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    deps = dependencies(loader, author, executor)
    args = pilot_args(tmp_path)

    assert run_pilot(args, deps) == 0
    stale_dir = args.output_root / args.run_id / "attempts/driver-position/attempt_99"
    stale_dir.mkdir()
    (stale_dir / "scores.json").write_text(
        json.dumps({"status": "agent_error", "scores": {}}),
        encoding="utf-8",
    )

    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 0
    summary = (args.output_root / args.run_id / "summary.md").read_text()
    assert "attempt=99" not in summary
    assert len(author.calls) == 1


def test_resume_rejects_config_and_derived_lineage_drift(tmp_path: Path) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    deps = dependencies(loader, author, executor)
    args = pilot_args(tmp_path)
    original_config = args.nanobot_config.read_bytes()

    assert run_pilot(args, deps) == 0
    calls_before = len(author.calls)
    run_dir = args.output_root / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    original_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    changed_rows = dict(original_manifest)
    changed_rows["validation_rows"] = {"driver-position": 999}
    manifest_path.write_text(json.dumps(changed_rows), encoding="utf-8")
    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 1
    assert len(author.calls) == calls_before

    manifest_path.write_text(json.dumps(original_manifest), encoding="utf-8")
    baseline_path = run_dir / "baseline_scores.json"
    original_baseline = baseline_path.read_bytes()
    baseline_path.write_text("{}\n", encoding="utf-8")
    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 1
    assert len(author.calls) == calls_before

    baseline_path.write_bytes(original_baseline)
    (tmp_path / "config.json").write_text('{"model":"changed"}\n', encoding="utf-8")
    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 1
    error = json.loads((run_dir / "setup_error.json").read_text(encoding="utf-8"))
    assert error["status"] == "setup_error"
    assert "nanobot_config_hash" in error["error"]
    failed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert failed_manifest["run_status"] == "setup_error"
    assert "nanobot_config_hash" in failed_manifest["run_error"]
    assert len(author.calls) == calls_before

    args.nanobot_config.write_bytes(original_config)
    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 0
    recovered_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert recovered_manifest["run_status"] == "ready"
    assert "run_error" not in recovered_manifest
    assert not (run_dir / "setup_error.json").exists()
    assert len(author.calls) == calls_before


@pytest.mark.parametrize(
    ("key", "drifted_value"),
    [
        ("git_commit", "different-commit"),
        ("git_dirty", "different-dirty-state"),
        ("python_version", "0.0.0"),
        ("sidecar_version", "different-sidecar-version"),
        ("sidecar_source_hashes", {"relbench_sidecar/cli.py": "different"}),
    ],
)
def test_resume_rejects_runtime_lineage_drift_before_agent(
    tmp_path: Path,
    key: str,
    drifted_value: object,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    deps = dependencies(loader, author, executor)
    args = pilot_args(tmp_path)

    assert run_pilot(args, deps) == 0
    run_dir = args.output_root / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest[key] = drifted_value
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    calls_before = (len(author.calls), len(executor.calls))

    assert run_pilot(pilot_args(tmp_path, resume=True), deps) == 1
    assert (len(author.calls), len(executor.calls)) == calls_before
    error = json.loads((run_dir / "setup_error.json").read_text(encoding="utf-8"))
    assert key in error["error"]


def test_evaluation_error_is_terminal_for_new_and_resumed_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    deps = dependencies(loader, author, executor)
    args = pilot_args(
        tmp_path,
        tasks="driver-position,driver-dnf",
        attempts=2,
    )

    def fail_evaluation(*args, **kwargs):
        raise RuntimeError("synthetic evaluator failure")

    monkeypatch.setattr(cli_module, "evaluate_predictions", fail_evaluation)

    assert run_pilot(args, deps) == 1
    first_error = capsys.readouterr().err
    assert "evaluation_error" in first_error
    assert "new run id" in first_error
    assert author.calls == [("driver-position", 1)]
    assert executor.calls == ["driver-position"]

    run_dir = args.output_root / args.run_id
    attempt_dir = run_dir / "attempts/driver-position/attempt_1"
    assert json.loads((attempt_dir / "scores.json").read_text()) == {
        "scores": {},
        "status": "evaluation_error",
    }
    assert (attempt_dir / "predictions.npy").exists()
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["run_status"] == "ready"
    assert "run_error" not in manifest
    assert set(manifest["attempt_artifact_hashes"]) == {"driver-position"}
    assert set(manifest["attempt_artifact_hashes"]["driver-position"]) == {"1"}
    assert (run_dir / "summary.md").exists()
    assert "status=evaluation_error" in (run_dir / "summary.md").read_text()
    assert not (run_dir / "attempts/driver-position/attempt_2").exists()
    assert not (run_dir / "attempts/driver-dnf").exists()
    assert not (run_dir / "setup_error.json").exists()

    calls_before = (len(author.calls), len(executor.calls))
    assert (
        run_pilot(
            pilot_args(
                tmp_path,
                tasks="driver-position,driver-dnf",
                attempts=2,
                resume=True,
            ),
            deps,
        )
        == 1
    )
    resume_error = capsys.readouterr().err
    assert "evaluation_error" in resume_error
    assert "new run id" in resume_error
    assert (len(author.calls), len(executor.calls)) == calls_before
    resumed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert resumed_manifest["run_status"] == "ready"
    assert "run_error" not in resumed_manifest
    assert not (run_dir / "setup_error.json").exists()


def test_later_missing_submission_preserves_scored_sibling(tmp_path: Path) -> None:
    events: list[str] = []
    loader = FakeLoader(events)
    author = FakeAuthor(fail_task="driver-dnf", events=events)
    executor = FakeExecutor()
    args = pilot_args(tmp_path, tasks="driver-position,driver-dnf")

    assert run_pilot(args, dependencies(loader, author, executor)) == 0

    assert events[:2] == ["load:driver-position", "load:driver-dnf"]
    run_dir = args.output_root / args.run_id
    scored = run_dir / "attempts/driver-position/attempt_1"
    failed = run_dir / "attempts/driver-dnf/attempt_1"
    assert (scored / "predictions.npy").exists()
    assert json.loads((scored / "scores.json").read_text())["status"] == "scored"
    failed_scores = json.loads((failed / "scores.json").read_text())
    assert failed_scores == {"scores": {}, "status": "missing_submission"}
    assert not (failed / "predictions.npy").exists()
    manifest = json.loads((run_dir / "run_manifest.json").read_text())
    assert manifest["run_status"] == "ready"
    assert "run_error" not in manifest
    assert "status=missing_submission" in (run_dir / "summary.md").read_text()


def test_partial_predictions_are_removed_and_never_scored(tmp_path: Path) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor(partial_failure=True)
    args = pilot_args(tmp_path)

    assert run_pilot(args, dependencies(loader, author, executor)) == 0

    attempt_dir = args.output_root / args.run_id / "attempts/driver-position/attempt_1"
    assert not (attempt_dir / "predictions.npy").exists()
    assert json.loads((attempt_dir / "scores.json").read_text()) == {
        "scores": {},
        "status": "prediction_contract_error",
    }
    assert len(loader.prepared[0].task.calls) == 1


def test_setup_error_returns_nonzero_without_attempt_directories(
    tmp_path: Path,
) -> None:
    args = pilot_args(tmp_path)
    args.nanobot_config.unlink()
    loader = FakeLoader()
    author = FakeAuthor()

    assert run_pilot(args, dependencies(loader, author, FakeExecutor())) == 1

    run_dir = args.output_root / args.run_id
    assert (run_dir / "setup_error.json").exists()
    assert not (run_dir / "attempts").exists()
    assert loader.calls == []
    assert author.calls == []


def test_programmatic_unsafe_run_id_cannot_delete_outside_sentinel(
    tmp_path: Path,
) -> None:
    args = pilot_args(tmp_path)
    args.run_id = "../outside"
    args.output_root = tmp_path / "output_parent/outputs"
    args.workspace_root = tmp_path / "workspace_parent/workspaces"
    outside_workspace = tmp_path / "workspace_parent/outside/driver-position/attempt_1"
    outside_workspace.mkdir(parents=True)
    sentinel = outside_workspace / "sentinel.txt"
    sentinel.write_text("must survive", encoding="utf-8")
    author = FakeAuthor()

    result = run_pilot(
        args,
        dependencies(FakeLoader(), author, FakeExecutor()),
    )

    assert result == 1
    assert sentinel.read_text(encoding="utf-8") == "must survive"
    assert author.calls == []


@pytest.mark.parametrize("ledger_task", ["driver-dnf", "../../outside"])
def test_report_rejects_ledger_tasks_outside_manifest_allowlist(
    tmp_path: Path,
    ledger_task: str,
) -> None:
    args = pilot_args(tmp_path)
    assert (
        run_pilot(
            args,
            dependencies(FakeLoader(), FakeAuthor(), FakeExecutor()),
        )
        == 0
    )
    run_dir = args.output_root / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = run_dir / "attempts/driver-position/attempt_1"
    destination = run_dir / "attempts" / ledger_task / "attempt_1"
    shutil.copytree(source, destination)
    manifest["attempt_artifact_hashes"][ledger_task] = {
        "1": dict(manifest["attempt_artifact_hashes"]["driver-position"]["1"])
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report_args = build_parser().parse_args(
        ["report", "--run-dir", str(run_dir), "--cache-dir", str(args.cache_dir)]
    )

    assert run_report(report_args, load_task=FakeLoader()) == 1


@pytest.mark.parametrize("attempt_key", ["0", "-1", "01", "2"])
def test_report_rejects_noncanonical_or_out_of_range_ledger_attempts(
    tmp_path: Path,
    attempt_key: str,
) -> None:
    args = pilot_args(tmp_path)
    assert (
        run_pilot(
            args,
            dependencies(FakeLoader(), FakeAuthor(), FakeExecutor()),
        )
        == 0
    )
    run_dir = args.output_root / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = run_dir / "attempts/driver-position/attempt_1"
    attempt_number = int(attempt_key)
    destination = run_dir / "attempts/driver-position" / f"attempt_{attempt_number}"
    if destination != source:
        shutil.copytree(source, destination)
    manifest["attempt_artifact_hashes"]["driver-position"][attempt_key] = dict(
        manifest["attempt_artifact_hashes"]["driver-position"]["1"]
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report_args = build_parser().parse_args(
        ["report", "--run-dir", str(run_dir), "--cache-dir", str(args.cache_dir)]
    )

    assert run_report(report_args, load_task=FakeLoader()) == 1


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
@pytest.mark.parametrize("mutation", ["drift", "missing"])
def test_report_rejects_runtime_lineage_drift_before_artifact_rewrite(
    tmp_path: Path,
    key: str,
    mutation: str,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(tmp_path)

    assert run_pilot(args, dependencies(loader, author, executor)) == 0
    run_dir = args.output_root / args.run_id
    summary_path = run_dir / "summary.md"
    hard_cases_path = run_dir / "hard_cases.jsonl"
    report_bytes = {
        "summary.md": summary_path.read_bytes(),
        "hard_cases.jsonl": hard_cases_path.read_bytes(),
    }
    calls_before = len(author.calls)
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if mutation == "missing":
        manifest.pop(key)
    elif key == "git_dirty":
        manifest[key] = not manifest[key]
    elif key == "sidecar_source_hashes":
        manifest[key] = {"relbench_sidecar/cli.py": "drifted"}
    else:
        manifest[key] = "drifted"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report_args = build_parser().parse_args(
        ["report", "--run-dir", str(run_dir), "--cache-dir", str(args.cache_dir)]
    )

    assert run_report(report_args, load_task=FakeLoader()) == 1
    assert summary_path.read_bytes() == report_bytes["summary.md"]
    assert hard_cases_path.read_bytes() == report_bytes["hard_cases.jsonl"]
    assert len(author.calls) == calls_before
    setup_error = json.loads((run_dir / "setup_error.json").read_text())
    assert key in setup_error["error"]
    failed_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert failed_manifest["run_status"] == "setup_error"
    assert key in failed_manifest["run_error"]


@pytest.mark.parametrize(
    ("mutation", "error_fragment"),
    [
        ("unsupported_profile", "unsupported RelBench profile"),
        ("skill_cards", "skill_cards"),
        ("attempt_profile", "attempt profile"),
    ],
)
def test_report_rejects_profile_lineage_before_artifact_rewrite(
    tmp_path: Path,
    mutation: str,
    error_fragment: str,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    args = pilot_args(tmp_path)
    assert run_pilot(args, dependencies(loader, author, FakeExecutor())) == 0

    run_dir = args.output_root / args.run_id
    summary_path = run_dir / "summary.md"
    hard_cases_path = run_dir / "hard_cases.jsonl"
    report_bytes = {
        "summary.md": summary_path.read_bytes(),
        "hard_cases.jsonl": hard_cases_path.read_bytes(),
    }
    calls_before = len(author.calls)
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if mutation == "unsupported_profile":
        manifest["skill_profile"] = "unsupported"
    elif mutation == "skill_cards":
        manifest["skill_cards"] = ["relbench_stop_submit_v1"]
    else:
        agent_result_path = (
            run_dir / "attempts/driver-position/attempt_1/agent_result.json"
        )
        agent_result = json.loads(agent_result_path.read_text(encoding="utf-8"))
        agent_result["profile"] = "relbench_stop_submit_v1"
        agent_result_path.write_text(json.dumps(agent_result), encoding="utf-8")
        manifest["attempt_artifact_hashes"]["driver-position"]["1"][
            "agent_result.json"
        ] = cli_module.sha256_file(agent_result_path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    report_args = build_parser().parse_args(
        ["report", "--run-dir", str(run_dir), "--cache-dir", str(args.cache_dir)]
    )

    assert run_report(report_args, load_task=FakeLoader()) == 1
    assert summary_path.read_bytes() == report_bytes["summary.md"]
    assert hard_cases_path.read_bytes() == report_bytes["hard_cases.jsonl"]
    assert len(author.calls) == calls_before
    setup_error = json.loads((run_dir / "setup_error.json").read_text())
    assert error_fragment in setup_error["error"]


def test_report_rebuild_uses_no_agent_and_keeps_point_zero_two_gate(
    tmp_path: Path,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(tmp_path, attempts=3)

    assert run_pilot(args, dependencies(loader, author, executor)) == 0
    calls_before = len(author.calls)
    run_dir = args.output_root / args.run_id
    score_bytes = {
        path.name + path.parent.name: path.read_bytes()
        for path in run_dir.glob("attempts/*/attempt_*/scores.json")
    }
    (run_dir / "summary.md").unlink()
    (run_dir / "hard_cases.jsonl").unlink()
    report_args = build_parser().parse_args(
        ["report", "--run-dir", str(run_dir), "--cache-dir", str(args.cache_dir)]
    )

    assert run_report(report_args, load_task=FakeLoader()) == 0
    assert len(author.calls) == calls_before
    assert "stable_reasoning_hard" in (run_dir / "summary.md").read_text()
    assert {
        path.name + path.parent.name: path.read_bytes()
        for path in run_dir.glob("attempts/*/attempt_*/scores.json")
    } == score_bytes

    predictions = run_dir / "attempts/driver-position/attempt_1/predictions.npy"
    original_predictions = predictions.read_bytes()
    predictions.write_bytes(b"tampered")
    assert run_report(report_args, load_task=FakeLoader()) == 1
    assert len(author.calls) == calls_before
    failed_manifest = json.loads(
        (run_dir / "run_manifest.json").read_text(encoding="utf-8")
    )
    assert failed_manifest["run_status"] == "setup_error"
    assert "attempt artifact drift" in failed_manifest["run_error"]
    assert (run_dir / "setup_error.json").exists()

    predictions.write_bytes(original_predictions)
    assert run_report(report_args, load_task=FakeLoader()) == 0
    recovered_manifest = json.loads(
        (run_dir / "run_manifest.json").read_text(encoding="utf-8")
    )
    assert recovered_manifest["run_status"] == "ready"
    assert "run_error" not in recovered_manifest
    assert not (run_dir / "setup_error.json").exists()
    assert len(author.calls) == calls_before
