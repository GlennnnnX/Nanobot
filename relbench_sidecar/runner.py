from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from relbench_sidecar.catalog import TaskDefinition
from relbench_sidecar.prepare import PreparedTask, write_agent_bundle


@dataclass(frozen=True)
class AgentResult:
    status: str
    returncode: int
    duration_s: float
    stdout: str
    stderr: str
    timeout_s: int
    session_id: str
    submission_path: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def build_agent_prompt(definition: TaskDefinition) -> str:
    contract = definition.agent_spec()["prediction_contract"]
    return "\n".join(
        [
            "You are implementing a native relational prediction submission.",
            f"Dataset: {definition.dataset_name}",
            f"Task: {definition.task_name}",
            f"Task type: {definition.task_type}",
            f"Official metrics: {', '.join(definition.metrics)}",
            f"Prediction contract: {json.dumps(contract, sort_keys=True)}",
            "Visible inputs:",
            "- task_spec.json",
            "- schema.json",
            "- train_table.parquet",
            "- validation_queries.parquet",
            "- development_database/*.parquet",
            "Create submission.py in the workspace root with exactly:",
            "def fit(train_db, train_table, task_spec):",
            "    ...",
            "def predict(model, db_snapshot, query_table, task_spec):",
            "    ...",
            "The runtime calls predict once per seed time and concatenates results.",
            "Do not use network access or download packages/data.",
            "Do not read files outside this workspace.",
            "Do not call the RelBench evaluator.",
            "End your response with: Final answer: submission.py created",
        ]
    )


def run_nanobot_authoring(
    *,
    prepared: PreparedTask,
    config_path: Path,
    workspace: Path,
    attempt: int,
    timeout_s: int,
    command_runner=subprocess.run,
) -> AgentResult:
    if workspace.exists() and any(workspace.iterdir()):
        raise ValueError(f"agent workspace is not empty: {workspace}")
    write_agent_bundle(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        schema=prepared.schema,
        validation_cutoff=prepared.validation_cutoff,
        workspace=workspace,
    )
    api_text = (
        "# Submission API\n\n"
        "def fit(train_db, train_table, task_spec)\n\n"
        "def predict(model, db_snapshot, query_table, task_spec)\n"
    )
    (workspace / "SUBMISSION_API.md").write_text(api_text, encoding="utf-8")
    agent_cache = workspace / "agent_cache"
    agent_cache.mkdir(exist_ok=True)
    agent_home = workspace / "agent_home"
    python_userbase = agent_home / ".local"
    xdg_cache = agent_home / ".cache"
    uv_cache = xdg_cache / "uv"
    for local_directory in (python_userbase, uv_cache):
        local_directory.mkdir(parents=True, exist_ok=True)
    prompt = build_agent_prompt(prepared.definition)
    session_id = f"relbench:{prepared.definition.task_name}:attempt-{attempt}"
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        session_id,
        "--logs",
        "--no-markdown",
        "-m",
        prompt,
    ]
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(agent_home.resolve()),
            "RELBENCH_CACHE_DIR": str(agent_cache.resolve()),
            "PIP_NO_INDEX": "1",
            "PIP_REQUIRE_VIRTUALENV": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_CONFIG_FILE": os.devnull,
            "PIP_USER": "1",
            "PYTHONUSERBASE": str(python_userbase.resolve()),
            "PYTHONNOUSERSITE": "1",
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(uv_cache.resolve()),
            "XDG_CACHE_HOME": str(xdg_cache.resolve()),
        }
    )
    started = time.monotonic()
    try:
        process = command_runner(
            cmd,
            cwd=workspace,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout_s,
        )
        returncode = int(process.returncode)
        stdout = str(process.stdout or "")
        stderr = str(process.stderr or "")
        status = "authored" if returncode == 0 else "agent_error"
    except subprocess.TimeoutExpired as exc:
        returncode = 124
        stdout = str(exc.stdout or "")
        stderr = str(exc.stderr or f"timeout after {timeout_s}s")
        status = "agent_timeout"
    submission = workspace / "submission.py"
    if status == "authored" and not submission.is_file():
        status = "missing_submission"
    return AgentResult(
        status=status,
        returncode=returncode,
        duration_s=round(time.monotonic() - started, 4),
        stdout=stdout,
        stderr=stderr,
        timeout_s=timeout_s,
        session_id=session_id,
        submission_path=str(submission) if submission.is_file() else "",
    )
