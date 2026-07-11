import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import SnapshotProvider
from relbench_sidecar.runner import build_agent_prompt, run_nanobot_authoring


def prepared_task():
    definition = get_task_definition("driver-position")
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
                "position": [4.0],
            }
        ),
        validation_input=pd.DataFrame(
            {
                "date": [pd.Timestamp("2020-01-01")],
                "driverId": [2],
            }
        ),
        validation_target_table=SimpleNamespace(
            df=pd.DataFrame({"position": [987654.321]})
        ),
        baseline_score=0.123456789,
        schema={"drivers": {"time_col": None}},
        validation_cutoff=pd.Timestamp("2020-01-01"),
    )


def test_prompt_contains_contract_but_no_f1_solution_hints() -> None:
    prompt = build_agent_prompt(get_task_definition("driver-position"))

    assert "submission.py" in prompt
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


def test_successful_authoring_returns_complete_result(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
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
        config_path=tmp_path / "config.json",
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
    } == set(authored.to_dict())
    assert authored.session_id == "relbench:driver-position:attempt-2"
    assert observed["cmd"][:2] == ["nanobot", "agent"]
    assert observed["cwd"] == workspace
    assert observed["text"] is True
    assert observed["capture_output"] is True
    assert observed["timeout"] == 11


def test_success_without_submission_is_classified_missing(tmp_path: Path) -> None:
    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    missing = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=tmp_path / "config.json",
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
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert timed_out.status == "agent_timeout"
    assert timed_out.returncode == 124


def test_nonzero_process_is_classified_agent_error(tmp_path: Path) -> None:
    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        return subprocess.CompletedProcess(cmd, 7, "", "agent failed")

    nonzero = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=tmp_path / "config.json",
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
            config_path=tmp_path / "config.json",
            workspace=workspace,
            attempt=1,
            timeout_s=10,
        )


def test_workspace_is_label_safe_and_child_cache_is_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = tmp_path / "workspace"
    host_paths = {
        "HOME": tmp_path / "host-home",
        "PIP_CONFIG_FILE": tmp_path / "host-pip.conf",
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
    monkeypatch.setenv("OPENAI_API_KEY", "provider-secret")

    def command_runner(cmd, cwd, env, text, capture_output, timeout):
        agent_home = (workspace / "agent_home").resolve()
        child_cache = Path(env["RELBENCH_CACHE_DIR"])
        assert {
            "HOME": str(agent_home),
            "PIP_NO_INDEX": "1",
            "PIP_REQUIRE_VIRTUALENV": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_USER": "1",
            "PYTHONUSERBASE": str(agent_home / ".local"),
            "PYTHONNOUSERSITE": "1",
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(agent_home / ".cache" / "uv"),
            "XDG_CACHE_HOME": str(agent_home / ".cache"),
        } == {
            name: env[name]
            for name in [
                "HOME",
                "PIP_NO_INDEX",
                "PIP_REQUIRE_VIRTUALENV",
                "PIP_DISABLE_PIP_VERSION_CHECK",
                "PIP_CONFIG_FILE",
                "PIP_USER",
                "PYTHONUSERBASE",
                "PYTHONNOUSERSITE",
                "UV_OFFLINE",
                "UV_CACHE_DIR",
                "XDG_CACHE_HOME",
            ]
        }
        assert env["OPENAI_API_KEY"] == "provider-secret"
        assert agent_home.is_dir()
        assert (agent_home / ".local").is_dir()
        assert (agent_home / ".cache" / "uv").is_dir()
        assert child_cache == (workspace / "agent_cache").resolve()
        assert list(child_cache.iterdir()) == []
        (Path(cwd) / "submission.py").write_text("# authored\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    result = run_nanobot_authoring(
        prepared=prepared_task(),
        config_path=tmp_path / "config.json",
        workspace=workspace,
        attempt=1,
        timeout_s=10,
        command_runner=command_runner,
    )

    assert result.status == "authored"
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
    assert json.loads(task_spec_text)["task_name"] == "driver-position"
