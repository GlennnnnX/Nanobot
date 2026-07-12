import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

import relbench_sidecar.runner as runner_module
from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import SnapshotProvider
from relbench_sidecar.runner import build_agent_prompt, run_nanobot_authoring


def test_temporal_reasoning_guidance_source_has_no_case_specific_leakage() -> None:
    source = Path(runner_module.__file__).read_text(encoding="utf-8")
    forbidden = [
        "driverId=18",
        "driverId=24",
        "driverId=36",
        "driverId=40",
        "EVALUATOR_ONLY_case_diagnostics.jsonl",
    ]
    assert all(term not in source for term in forbidden)


def prepared_task(task_name: str = "driver-position"):
    definition = get_task_definition(task_name)
    target_values = [[0, 1]] if definition.task_type == "link_prediction" else [4.0]
    return SimpleNamespace(
        definition=definition,
        provider=SnapshotProvider(
            tables={"drivers": pd.DataFrame({"driverId": [1, 2]})},
            time_columns={"drivers": None},
        ),
        train_table=pd.DataFrame(
            {
                "date": [pd.Timestamp("2019-01-01")],
                "driverId": [1],
                definition.target_col: target_values,
            }
        ),
        validation_input=pd.DataFrame(
            {
                "date": [pd.Timestamp("2020-01-01")],
                definition.entity_col: [2],
            }
        ),
        validation_target_table=SimpleNamespace(
            df=pd.DataFrame({definition.target_col: target_values})
        ),
        baseline_score=0.123456789,
        schema={"drivers": {"time_col": None}},
        validation_cutoff=pd.Timestamp("2020-01-01"),
        num_destination_nodes=(
            12 if definition.task_type == "link_prediction" else None
        ),
    )


def write_minimal_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "source_config.json"
    config_path.write_text(
        json.dumps(
            {
                "agents": {
                    "defaults": {
                        "workspace": "${NANOBOT_WORKSPACE}",
                        "provider": "volcengine",
                        "model": "${VOLCENGINE_MODEL}",
                        "maxTokens": 1234,
                    }
                },
                "providers": {
                    "volcengine": {
                        "apiKey": "${VOLCENGINE_API_KEY}",
                        "apiBase": "${VOLCENGINE_API_URL}",
                        "extraHeaders": {
                            "Authorization": "${VOLCENGINE_AUTH_HEADER}",
                            "APP-Code": "${VOLCENGINE_APP_CODE}",
                        },
                    }
                },
                "tools": {
                    "restrictToWorkspace": True,
                    "exec": {
                        "timeout": 45,
                        "pathAppend": "/existing/bin",
                        "allowedEnvKeys": [
                            "EXISTING_ENV",
                            "VOLCENGINE_API_KEY",
                            "PIP_NO_INDEX",
                        ],
                        "allowPatterns": [".*"],
                        "allow_patterns": [r"^pip\b"],
                        "denyPatterns": [r"\becho\s+blocked\b"],
                    },
                    "web": {
                        "enable": True,
                        "search": {"provider": "duckduckgo"},
                    },
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return config_path


def test_prompt_contains_contract_but_no_f1_solution_hints() -> None:
    prompt = build_agent_prompt(get_task_definition("driver-position"))

    assert "submission.py" in prompt
    assert "Visible inputs (read SUBMISSION_API.md first):" in prompt
    assert prompt.index("- SUBMISSION_API.md") < prompt.index("- task_spec.json")
    assert "def fit(train_db, train_table, task_spec)" in prompt
    assert "def predict(model, db_snapshot, query_table, task_spec)" in prompt
    assert "Final answer:" in prompt
    forbidden = [
        "positionOrder",
        "groupby",
        "historical mean",
        "RandomForest",
        "GradientBoosting",
        "join results",
    ]
    assert all(term not in prompt for term in forbidden)


def test_baseline_prompt_is_literal_snapshot_without_intervention_text() -> None:
    prompt = build_agent_prompt(get_task_definition("driver-position"))

    assert (
        prompt
        == """\
You are implementing a native relational prediction submission.
Dataset: rel-f1
Task: driver-position
Task type: regression
Official metrics: r2, mae, rmse
Prediction contract: {"kind": "float_vector", "maximum": null, "minimum": null, "width": null}
Visible inputs (read SUBMISSION_API.md first):
- SUBMISSION_API.md
- task_spec.json
- schema.json
- train_table.parquet
- validation_queries.parquet
- development_database/*.parquet
Create submission.py in the workspace root with exactly:
def fit(train_db, train_table, task_spec):
    ...
def predict(model, db_snapshot, query_table, task_spec):
    ...
The runtime calls predict once per seed time and concatenates results.
Do not use network access or download packages/data.
Do not read files outside this workspace.
Do not call the RelBench evaluator.
End your response with: Final answer: submission.py created"""
    )
    assert "non-subscriptable" not in prompt
    assert "submission_preflight.py" not in prompt
    assert "checkpoint" not in prompt


@pytest.mark.parametrize(
    "profile_name",
    ["relbench_contract_guard_v1", "relbench_contract_stop_v1"],
)
def test_contract_profiles_append_contract_preflight_guidance(
    profile_name: str,
) -> None:
    baseline = build_agent_prompt(get_task_definition("driver-position"))

    prompt = build_agent_prompt(
        get_task_definition("driver-position"),
        profile_name=profile_name,
    )

    assert prompt.startswith(baseline + "\n")
    assert "`SnapshotProvider` is non-subscriptable" in prompt
    assert "Return a NumPy-compatible prediction array directly" in prompt
    assert "do not return a `DataFrame` with key columns" in prompt
    assert "python submission_preflight.py" in prompt


@pytest.mark.parametrize(
    "profile_name",
    ["relbench_stop_submit_v1", "relbench_contract_stop_v1"],
)
def test_stop_profiles_append_minimal_checkpoint_and_stop_guidance(
    profile_name: str,
) -> None:
    baseline = build_agent_prompt(get_task_definition("driver-position"))

    prompt = build_agent_prompt(
        get_task_definition("driver-position"),
        profile_name=profile_name,
    )

    assert prompt.startswith(baseline + "\n")
    assert "contract-shaped, runnable `submission.py` checkpoint first" in prompt
    assert "stop optional improvements and submit the final answer" in prompt


def test_temporal_reasoning_profile_adds_agent_safe_candidate_workflow() -> None:
    definition = get_task_definition("driver-circuit-compete")
    baseline = build_agent_prompt(definition)
    prompt = build_agent_prompt(
        definition,
        profile_name="relbench_circuit_temporal_reasoning_v1",
    )
    assert prompt.startswith(baseline + "\n")
    assert "Intervention relational-temporal candidate guidance:" in prompt
    assert (
        "Audit point-in-time candidate sources before writing final scoring logic"
        in prompt
    )
    assert "own_history, era_local, relational_neighbor, and global_fallback" in prompt
    assert "Separate high-recall candidate generation from candidate ranking" in prompt
    assert "Reserve explicit top-k capacity for non-history candidate sources" in prompt
    assert "Run label-free coverage checks" in prompt
    assert "python submission_preflight.py" in prompt
    forbidden = [
        "driverId=18",
        "driverId=24",
        "driverId=36",
        "driverId=40",
        "EVALUATOR_ONLY_case_diagnostics.jsonl",
        "target circuit",
        "baseline predictions",
    ]
    assert all(term not in prompt for term in forbidden)


@pytest.mark.parametrize("task_name", ["driver-position", "driver-dnf"])
def test_temporal_reasoning_profile_rejects_other_tasks(task_name: str) -> None:
    with pytest.raises(
        ValueError,
        match=(
            "^RelBench profile relbench_circuit_temporal_reasoning_v1 "
            f"does not support task {task_name}$"
        ),
    ):
        build_agent_prompt(
            get_task_definition(task_name),
            profile_name="relbench_circuit_temporal_reasoning_v1",
        )


@pytest.mark.parametrize(
    ("profile_name", "expects_preflight"),
    [
        ("baseline", False),
        ("relbench_contract_guard_v1", True),
        ("relbench_stop_submit_v1", False),
        ("relbench_contract_stop_v1", True),
        ("relbench_circuit_temporal_reasoning_v1", True),
    ],
)
def test_contract_preflight_workspace_files_are_profile_gated(
    tmp_path: Path,
    profile_name: str,
    expects_preflight: bool,
) -> None:
    workspace = tmp_path / profile_name

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        assert (workspace / "task_spec.json").is_file()
        assert (workspace / "schema.json").is_file()
        assert (workspace / "train_table.parquet").is_file()
        assert (workspace / "validation_queries.parquet").is_file()
        assert (workspace / "preflight_contract.json").is_file() is expects_preflight
        assert (workspace / "submission_preflight.py").is_file() is expects_preflight
        (Path(cwd) / "submission.py").write_text("# authored\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    result = run_nanobot_authoring(
        prepared=prepared_task(
            "driver-circuit-compete"
            if profile_name == "relbench_circuit_temporal_reasoning_v1"
            else "driver-position"
        ),
        config_path=write_minimal_config(tmp_path),
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        profile_name=profile_name,
        command_runner=command_runner,
    )

    assert result.status == "authored"


def test_successful_authoring_returns_complete_result(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    config_path = write_minimal_config(tmp_path)
    observed: dict[str, object] = {}

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        observed.update(
            {
                "cmd": cmd,
                "cwd": cwd,
                "env": env,
                "text": text,
                "capture_output": capture_output,
                "timeout": timeout,
            }
        )
        (Path(cwd) / "submission.py").write_text("# authored\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    authored = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=config_path,
        workspace=workspace,
        attempt=2,
        timeout_s=11,
        command_runner=command_runner,
    )

    assert authored.status == "authored"
    assert {
        "status",
        "returncode",
        "duration_s",
        "stdout",
        "stderr",
        "timeout_s",
        "session_id",
        "submission_path",
        "profile",
        "agent_timed_out",
        "submission_salvaged",
        "submission_created_after_s",
    } == set(authored.to_dict())
    assert authored.session_id == "relbench:driver-position:attempt-2"
    assert authored.profile == "baseline"
    assert authored.agent_timed_out is False
    assert authored.submission_salvaged is False
    assert authored.submission_created_after_s is not None
    assert authored.submission_created_after_s >= 0.0
    assert observed["cmd"][:2] == ["nanobot", "agent"]
    assert observed["cwd"] == workspace
    assert observed["text"] is True
    assert observed["capture_output"] is True
    assert observed["timeout"] == 11
    api_text = (workspace / "SUBMISSION_API.md").read_text(encoding="utf-8")
    for semantic_contract in [
        "`train_db` is a `SnapshotProvider`, not a mapping",
        "`train_db.table_names`",
        "`train_db.at(seed_time)`",
        "each relevant training seed time",
        "returns `dict[str, pandas.DataFrame]`",
        "bounded by `train_db.max_seed_time`",
        "`db_snapshot` is already truncated to the current prediction seed time",
        "`db_snapshot` is a `dict[str, pandas.DataFrame]`",
        "`development_database/*.parquet` is an inspection snapshot only",
        "does not represent the runtime type of `train_db` passed to `fit`",
    ]:
        assert semantic_contract in api_text


def test_success_without_submission_is_classified_missing(tmp_path: Path) -> None:
    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    missing = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=tmp_path / "workspace",
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert missing.status == "missing_submission"


def test_timeout_is_classified_agent_timeout(tmp_path: Path) -> None:
    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout, output="partial")

    timed_out = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=tmp_path / "workspace",
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert timed_out.status == "agent_timeout"
    assert timed_out.returncode == 124
    assert timed_out.agent_timed_out is True
    assert timed_out.submission_salvaged is False


@pytest.mark.parametrize(
    ("profile_name", "source", "expected_status", "expected_salvaged"),
    [
        ("baseline", "value = 1\n", "agent_timeout", False),
        ("relbench_stop_submit_v1", None, "agent_timeout", False),
        ("relbench_stop_submit_v1", "def broken(:\n", "agent_timeout", False),
        ("relbench_stop_submit_v1", "value = 1\n", "authored", True),
    ],
)
def test_timeout_salvage_is_stop_profile_and_compile_valid_gated(
    tmp_path: Path,
    profile_name: str,
    source: str | None,
    expected_status: str,
    expected_salvaged: bool,
) -> None:
    workspace = tmp_path / profile_name

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        if source is not None:
            (Path(cwd) / "submission.py").write_text(source, encoding="utf-8")
        raise subprocess.TimeoutExpired(cmd, timeout, output="partial")

    result = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        profile_name=profile_name,
        command_runner=command_runner,
    )

    assert result.status == expected_status
    assert result.returncode == 124
    assert result.profile == profile_name
    assert result.agent_timed_out is True
    assert result.submission_salvaged is expected_salvaged
    if source is None:
        assert result.submission_created_after_s is None
    else:
        assert result.submission_created_after_s is not None
        assert result.submission_created_after_s >= 0.0


def test_timeout_never_salvages_external_submission_symlink(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    external_submission = tmp_path / "external_submission.py"
    external_submission.write_text("value = 1\n", encoding="utf-8")

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        (Path(cwd) / "submission.py").symlink_to(external_submission)
        raise subprocess.TimeoutExpired(cmd, timeout, output="partial")

    result = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        profile_name="relbench_stop_submit_v1",
        command_runner=command_runner,
    )

    assert result.status == "agent_timeout"
    assert result.agent_timed_out is True
    assert result.submission_salvaged is False


def test_timeout_stat_oserror_preserves_timeout_without_salvage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    submission = workspace / "submission.py"
    original_stat = Path.stat
    fail_submission_stat = False
    submission_stat_calls = 0

    def guarded_stat(path, *args, **kwargs):
        nonlocal submission_stat_calls
        if fail_submission_stat and path == submission:
            submission_stat_calls += 1
            if submission_stat_calls == 3:
                raise OSError("synthetic telemetry stat failure")
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", guarded_stat)

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        nonlocal fail_submission_stat
        submission.write_text("def broken(:\n", encoding="utf-8")
        fail_submission_stat = True
        raise subprocess.TimeoutExpired(cmd, timeout, output="partial")

    result = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        profile_name="relbench_stop_submit_v1",
        command_runner=command_runner,
    )

    assert result.status == "agent_timeout"
    assert result.agent_timed_out is True
    assert result.submission_salvaged is False
    assert result.submission_created_after_s is None
    assert submission_stat_calls == 3


def test_nonzero_process_is_classified_agent_error(tmp_path: Path) -> None:
    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        return subprocess.CompletedProcess(cmd, 7, "", "agent failed")

    nonzero = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=write_minimal_config(tmp_path),
        workspace=tmp_path / "workspace",
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert nonzero.status == "agent_error"
    assert nonzero.returncode == 7


def test_non_empty_workspace_is_rejected(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "stale.txt").write_text("stale", encoding="utf-8")

    with pytest.raises(ValueError, match="agent workspace is not empty"):
        run_nanobot_authoring(
            prepared=prepared_task(),
            config_path=write_minimal_config(tmp_path),
            workspace=workspace,
            attempt=1,
            timeout_s=10,
        )


@pytest.mark.parametrize(
    ("config_text", "error_type"),
    [(None, FileNotFoundError), ("{broken json", ValueError)],
)
def test_missing_or_structurally_invalid_config_fails_before_nanobot_call(
    tmp_path: Path,
    config_text: str | None,
    error_type: type[Exception],
) -> None:
    config_path = tmp_path / "config.json"
    if config_text is not None:
        config_path.write_text(config_text, encoding="utf-8")
    called = False

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        nonlocal called
        called = True
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    with pytest.raises(error_type):
        run_nanobot_authoring(
            prepared=prepared_task(),
            config_path=config_path,
            workspace=tmp_path / "workspace",
            attempt=1,
            timeout_s=10,
            command_runner=command_runner,
        )

    assert called is False


@pytest.mark.parametrize(
    "provider_update",
    [
        {"apiKey": "literal-provider-secret"},
        {"api_key": "literal-provider-secret"},
        {"extraHeaders": {"Authorization": "literal-provider-secret"}},
        {"extra_headers": {"Authorization": "literal-provider-secret"}},
        {"apiKey": "literal-provider-secret-${VOLCENGINE_API_KEY}"},
    ],
)
def test_literal_provider_credentials_fail_before_nanobot_call(
    tmp_path: Path,
    provider_update: dict[str, object],
) -> None:
    config_path = write_minimal_config(tmp_path)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["providers"]["volcengine"].update(provider_update)
    config_path.write_text(json.dumps(config), encoding="utf-8")
    workspace = tmp_path / "workspace"
    called = False

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        nonlocal called
        called = True
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    with pytest.raises(ValueError) as exc_info:
        run_nanobot_authoring(
            prepared=prepared_task(),
            config_path=config_path,
            workspace=workspace,
            attempt=1,
            timeout_s=10,
            command_runner=command_runner,
        )

    assert called is False
    assert "literal-provider-secret" not in str(exc_info.value)
    assert not (workspace / "nanobot_config.json").exists()
    if workspace.exists():
        assert all(
            b"literal-provider-secret" not in path.read_bytes()
            for path in workspace.rglob("*")
            if path.is_file()
        )


def test_workspace_is_label_safe_and_child_cache_is_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    config_path = write_minimal_config(tmp_path)
    original_config_text = config_path.read_text(encoding="utf-8")
    host_paths = {
        "HOME": tmp_path / "host-home",
        "PIP_CONFIG_FILE": tmp_path / "host-pip.conf",
        "PIP_CACHE_DIR": tmp_path / "host-pip-cache",
        "PYTHONUSERBASE": tmp_path / "host-python-userbase",
        "UV_CACHE_DIR": tmp_path / "host-uv-cache",
        "XDG_CACHE_HOME": tmp_path / "host-xdg-cache",
        "RELBENCH_CACHE_DIR": tmp_path / "real-evaluator-cache",
    }
    for name, path in host_paths.items():
        monkeypatch.setenv(name, str(path))
    for name in [
        "PIP_NO_INDEX",
        "PIP_REQUIRE_VIRTUALENV",
        "PIP_DISABLE_PIP_VERSION_CHECK",
        "PIP_USER",
        "PYTHONNOUSERSITE",
        "UV_OFFLINE",
    ]:
        monkeypatch.setenv(name, "0")
    monkeypatch.setenv("VOLCENGINE_API_KEY", "provider-secret")

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        agent_home = (workspace / "agent_home").resolve()
        child_cache = Path(env["RELBENCH_CACHE_DIR"])
        derived_config_path = Path(cmd[cmd.index("--config") + 1])
        assert derived_config_path == workspace / "nanobot_config.json"
        expected_child_env = {
            "HOME": str(agent_home),
            "PIP_NO_INDEX": "1",
            "PIP_REQUIRE_VIRTUALENV": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_USER": "1",
            "PIP_CACHE_DIR": str(agent_home / ".cache" / "pip"),
            "PYTHONUSERBASE": str(agent_home / ".local"),
            "PYTHONNOUSERSITE": "1",
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(agent_home / ".cache" / "uv"),
            "XDG_CACHE_HOME": str(agent_home / ".cache"),
        }
        assert {name: env[name] for name in expected_child_env} == expected_child_env
        assert env["VOLCENGINE_API_KEY"] == "provider-secret"
        assert agent_home.is_dir()
        assert (agent_home / ".local").is_dir()
        assert (agent_home / ".cache" / "pip").is_dir()
        assert (agent_home / ".cache" / "uv").is_dir()
        assert child_cache == (workspace / "agent_cache").resolve()
        assert list(child_cache.iterdir()) == []

        derived_config = json.loads(derived_config_path.read_text(encoding="utf-8"))
        source_config = json.loads(original_config_text)
        assert derived_config["agents"] == source_config["agents"]
        assert derived_config["providers"] == source_config["providers"]
        assert derived_config["tools"]["restrictToWorkspace"] is True
        assert derived_config["tools"]["exec"]["timeout"] == 45
        assert derived_config["tools"]["exec"]["pathAppend"] == "/existing/bin"
        agent_bin = (workspace / "agent_bin").resolve()
        assert derived_config["tools"]["exec"]["pathPrepend"] == str(agent_bin)
        assert derived_config["tools"]["exec"]["allowPatterns"] == []
        assert "allow_patterns" not in derived_config["tools"]["exec"]
        assert derived_config["tools"]["exec"]["allowedEnvKeys"] == [
            "HOME",
            "RELBENCH_CACHE_DIR",
            "PIP_NO_INDEX",
            "PIP_REQUIRE_VIRTUALENV",
            "PIP_DISABLE_PIP_VERSION_CHECK",
            "PIP_CONFIG_FILE",
            "PIP_USER",
            "PIP_CACHE_DIR",
            "PYTHONUSERBASE",
            "PYTHONNOUSERSITE",
            "UV_OFFLINE",
            "UV_CACHE_DIR",
            "XDG_CACHE_HOME",
        ]
        deny_patterns = derived_config["tools"]["exec"]["denyPatterns"]
        assert deny_patterns == [
            r"\becho\s+blocked\b",
            r"(?i)\b(?:python(?:3(?:\.\d+)*)?\s+-m\s+)?pip(?:3(?:\.\d+)*)?\b[^\n;&|]*\binstall\b",
            r"(?i)\b(?:python(?:3(?:\.\d+)*)?\s+-m\s+)?uv\s+pip\b[^\n;&|]*\binstall\b",
            r"(?i)\b(?:conda|mamba|micromamba)\b[^\n;&|]*\binstall\b",
            r"(?i)\b(?:curl|wget)\b",
        ]
        for blocked_command in [
            "pip install scikit-learn",
            "python3 -m pip install lightgbm",
            "uv pip install scikit-learn",
            "conda install lightgbm",
            "mamba install lightgbm",
            "curl -L https://example.invalid/archive -o archive",
            "wget https://example.invalid/archive",
        ]:
            assert any(re.search(pattern, blocked_command) for pattern in deny_patterns)
        assert derived_config["tools"]["web"] == {
            "enable": False,
            "search": {"provider": "duckduckgo"},
        }

        shim_env = env.copy()
        shim_env["PATH"] = f"{agent_bin}{os.pathsep}{shim_env['PATH']}"
        for name in ["python", "python3"]:
            shim = agent_bin / name
            assert shim.is_file()
            assert os.access(shim, os.X_OK)
            pinned = subprocess.run(
                [str(shim), "-c", "import sys; print(sys.executable)"],
                cwd=workspace,
                env=shim_env,
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert pinned.returncode == 0
            assert (
                Path(pinned.stdout.strip()).resolve() == Path(sys.executable).resolve()
            )

        blocked_names = [
            "pip",
            "pip3",
            "uv",
            "curl",
            "wget",
            "conda",
            "mamba",
            "micromamba",
        ]
        for name in blocked_names:
            shim = agent_bin / name
            assert shim.is_file()
            assert os.access(shim, os.X_OK)
        blocked_commands = [
            'p""ip ' + chr(92) + "\n install scikit-learn",
            'u""v pip install lightgbm',
            'c""url -L https://example.invalid/archive -o archive',
            "w" + chr(92) + "\nget https://example.invalid/archive",
            'co""nda install lightgbm',
        ]
        for blocked_command in blocked_commands:
            blocked = subprocess.run(
                ["/bin/sh", "-c", blocked_command],
                cwd=workspace,
                env=shim_env,
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert blocked.returncode == 126
            assert "RelBench authoring protocol blocked command" in blocked.stderr
        (Path(cwd) / "submission.py").write_text("# authored\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    result = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=config_path,
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert result.status == "authored"
    assert config_path.read_text(encoding="utf-8") == original_config_text
    validation = pd.read_parquet(workspace / "validation_queries.parquet")
    assert "position" not in validation
    files = [path for path in workspace.rglob("*") if path.is_file()]
    assert not any("gold" in path.name.lower() for path in files)
    task_spec_text = (workspace / "task_spec.json").read_text(encoding="utf-8")
    assert "baseline" not in task_spec_text.lower()
    assert "987654.321" not in task_spec_text
    assert "0.123456789" not in task_spec_text
    for host_path in host_paths.values():
        host_path_bytes = str(host_path).encode()
        assert all(host_path_bytes not in path.read_bytes() for path in files)
    assert all(b"provider-secret" not in path.read_bytes() for path in files)
    assert json.loads(task_spec_text)["task_name"] == "driver-position"
