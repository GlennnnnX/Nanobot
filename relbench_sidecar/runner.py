from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from relbench_sidecar.catalog import TaskDefinition
from relbench_sidecar.interventions import get_profile, write_contract_preflight
from relbench_sidecar.prepare import PreparedTask, write_agent_bundle


_AUTHORING_ENV_KEYS = [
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
_AUTHORING_DENY_PATTERNS = [
    r"(?i)\b(?:python(?:3(?:\.\d+)*)?\s+-m\s+)?pip(?:3(?:\.\d+)*)?\b[^\n;&|]*\binstall\b",
    r"(?i)\b(?:python(?:3(?:\.\d+)*)?\s+-m\s+)?uv\s+pip\b[^\n;&|]*\binstall\b",
    r"(?i)\b(?:conda|mamba|micromamba)\b[^\n;&|]*\binstall\b",
    r"(?i)\b(?:curl|wget)\b",
]
_ENV_PLACEHOLDER = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*\}")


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
    profile: str = "baseline"
    agent_timed_out: bool = False
    submission_salvaged: bool = False
    submission_created_after_s: float | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def build_agent_prompt(
    definition: TaskDefinition,
    profile_name: str = "baseline",
) -> str:
    profile = get_profile(profile_name)
    profile.require_task(definition.task_name)
    contract = definition.agent_spec()["prediction_contract"]
    baseline_prompt = "\n".join(
        [
            "You are implementing a native relational prediction submission.",
            f"Dataset: {definition.dataset_name}",
            f"Task: {definition.task_name}",
            f"Task type: {definition.task_type}",
            f"Official metrics: {', '.join(definition.metrics)}",
            f"Prediction contract: {json.dumps(contract, sort_keys=True)}",
            "Visible inputs (read SUBMISSION_API.md first):",
            "- SUBMISSION_API.md",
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
    guidance: list[str] = []
    if profile.contract_guard:
        guidance.extend(
            [
                "Intervention contract guidance:",
                "- `SnapshotProvider` is non-subscriptable; never use `train_db[...]`.",
                "- Return a NumPy-compatible prediction array directly from `predict`; "
                "do not return a `DataFrame` with key columns.",
                "- Run `python submission_preflight.py` before your final response.",
            ]
        )
    if profile.stop_submit:
        guidance.extend(
            [
                "Intervention stop-submit guidance:",
                "- Write a minimal, contract-shaped, runnable `submission.py` checkpoint "
                "first.",
                "- Once a usable submission exists, stop optional improvements and "
                "submit the final answer.",
            ]
        )
    if profile.reasoning_guidance:
        guidance.extend(
            [
                "Intervention relational-temporal candidate guidance:",
                "- Audit point-in-time candidate sources before writing final "
                "scoring logic: own history, cutoff-bounded era-local active "
                "destinations, relational-neighbor destinations from schema-valid "
                "joins, and a cold-start fallback.",
                "- Use only bounded `SnapshotProvider` / `db_snapshot` tables; "
                "never use future rows or validation labels.",
                "- Separate high-recall candidate generation from candidate "
                "ranking. Tag candidates as own_history, era_local, "
                "relational_neighbor, and global_fallback when those sources are "
                "available.",
                "- Reserve explicit top-k capacity for non-history candidate "
                "sources before filling remaining positions by score; do not let "
                "own history or global popularity occupy every slot by "
                "construction.",
                "- Rank the candidate union with interpretable signals such as "
                "frequency, query-relative recency, activity-gap or career-era "
                "compatibility, time-local destination activity, and "
                "relational-neighbor support. Treat global popularity only as one "
                "fallback signal.",
                "- Run label-free coverage checks for history-rich and "
                "history-sparse entities, source monopolies, deterministic output, "
                "and the required shape/dtype/range/uniqueness; then run `python "
                "submission_preflight.py`.",
            ]
        )
    if not guidance:
        return baseline_prompt
    return "\n".join([baseline_prompt, *guidance])


def _write_agent_bin(workspace: Path) -> Path:
    agent_bin = workspace / "agent_bin"
    agent_bin.mkdir(parents=True, exist_ok=True)
    python_wrapper = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n'
    for name in ("python", "python3"):
        wrapper = agent_bin / name
        wrapper.write_text(python_wrapper, encoding="utf-8")
        wrapper.chmod(0o755)
    blocked_wrapper = (
        "#!/bin/sh\n"
        "printf '%s\\n' 'RelBench authoring protocol blocked command' >&2\n"
        "exit 126\n"
    )
    for name in (
        "pip",
        "pip3",
        "uv",
        "curl",
        "wget",
        "conda",
        "mamba",
        "micromamba",
    ):
        wrapper = agent_bin / name
        wrapper.write_text(blocked_wrapper, encoding="utf-8")
        wrapper.chmod(0o755)
    return agent_bin.resolve()


def _validate_provider_credentials(value: object) -> None:
    if isinstance(value, list):
        for item in value:
            _validate_provider_credentials(item)
        return
    if not isinstance(value, dict):
        return
    for key, nested in value.items():
        if key in {"apiKey", "api_key"}:
            if (
                nested is not None
                and nested != ""
                and not (isinstance(nested, str) and _ENV_PLACEHOLDER.fullmatch(nested))
            ):
                raise ValueError(
                    "literal provider credentials are not allowed; use ${ENV_NAME}"
                )
        elif key in {"extraHeaders", "extra_headers"}:
            if not isinstance(nested, dict) or any(
                not isinstance(header_value, str)
                or not _ENV_PLACEHOLDER.fullmatch(header_value)
                for header_value in nested.values()
            ):
                raise ValueError(
                    "literal provider credentials are not allowed; use ${ENV_NAME}"
                )
        else:
            _validate_provider_credentials(nested)


def _write_authoring_config(config_path: Path, workspace: Path) -> Path:
    if not config_path.is_file():
        raise FileNotFoundError(f"Nanobot config does not exist: {config_path}")
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid Nanobot config: {config_path}") from exc
    if not isinstance(config, dict):
        raise ValueError(f"invalid Nanobot config root: {config_path}")
    for section_name in ("agents", "providers"):
        section = config.get(section_name)
        if section is not None and not isinstance(section, dict):
            raise ValueError(f"invalid Nanobot config section: {section_name}")
    _validate_provider_credentials(config.get("providers", {}))

    tools = config.setdefault("tools", {})
    if not isinstance(tools, dict):
        raise ValueError("invalid Nanobot config section: tools")
    exec_config = tools.setdefault("exec", {})
    if not isinstance(exec_config, dict):
        raise ValueError("invalid Nanobot config section: tools.exec")
    web_config = tools.setdefault("web", {})
    if not isinstance(web_config, dict):
        raise ValueError("invalid Nanobot config section: tools.web")

    for key in ("allowedEnvKeys", "allowed_env_keys"):
        exec_config.pop(key, None)
    existing_denied: list[str] = []
    for key in ("denyPatterns", "deny_patterns"):
        values = exec_config.pop(key, [])
        if not isinstance(values, list) or not all(
            isinstance(value, str) for value in values
        ):
            raise ValueError(f"invalid Nanobot config field: tools.exec.{key}")
        existing_denied.extend(values)

    exec_config["allowedEnvKeys"] = list(_AUTHORING_ENV_KEYS)
    exec_config["denyPatterns"] = list(
        dict.fromkeys([*existing_denied, *_AUTHORING_DENY_PATTERNS])
    )
    exec_config.pop("allow_patterns", None)
    exec_config["allowPatterns"] = []
    exec_config.pop("path_prepend", None)
    exec_config["pathPrepend"] = str(_write_agent_bin(workspace))
    web_config["enable"] = False

    derived_path = workspace / "nanobot_config.json"
    derived_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return derived_path


def run_nanobot_authoring(
    *,
    prepared: PreparedTask,
    config_path: Path,
    workspace: Path,
    attempt: int,
    timeout_s: int,
    profile_name: str = "baseline",
    command_runner=subprocess.run,
) -> AgentResult:
    profile = get_profile(profile_name)
    profile.require_task(prepared.definition.task_name)
    if workspace.exists() and any(workspace.iterdir()):
        raise ValueError(f"agent workspace is not empty: {workspace}")
    authoring_config_path = _write_authoring_config(config_path, workspace)
    write_agent_bundle(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        schema=prepared.schema,
        validation_cutoff=prepared.validation_cutoff,
        workspace=workspace,
    )
    if profile.contract_guard:
        write_contract_preflight(workspace, prepared)
    api_text = (
        "# Submission API\n\n"
        "Read this contract before implementing `submission.py`.\n\n"
        "## `fit`\n\n"
        "```python\n"
        "def fit(train_db, train_table, task_spec)\n"
        "```\n\n"
        "- `train_db` is a `SnapshotProvider`, not a mapping.\n"
        "- Inspect available relations with `train_db.table_names`.\n"
        "- For relational training data, call `train_db.at(seed_time)` at each "
        "relevant training seed time; it returns `dict[str, pandas.DataFrame]`.\n\n"
        "- Training access is bounded by `train_db.max_seed_time`; later "
        "`seed_time` requests fail closed.\n\n"
        "## `predict`\n\n"
        "```python\n"
        "def predict(model, db_snapshot, query_table, task_spec)\n"
        "```\n\n"
        "- `db_snapshot` is already truncated to the current prediction seed time.\n"
        "- `db_snapshot` is a `dict[str, pandas.DataFrame]`.\n\n"
        "## Workspace inspection data\n\n"
        "- `development_database/*.parquet` is an inspection snapshot only; it "
        "does not represent the runtime type of `train_db` passed to `fit`.\n"
    )
    (workspace / "SUBMISSION_API.md").write_text(api_text, encoding="utf-8")
    agent_cache = workspace / "agent_cache"
    agent_cache.mkdir(exist_ok=True)
    agent_home = workspace / "agent_home"
    python_userbase = agent_home / ".local"
    xdg_cache = agent_home / ".cache"
    pip_cache = xdg_cache / "pip"
    uv_cache = xdg_cache / "uv"
    for local_directory in (python_userbase, pip_cache, uv_cache):
        local_directory.mkdir(parents=True, exist_ok=True)
    prompt = build_agent_prompt(prepared.definition, profile_name=profile.name)
    session_id = f"relbench:{prepared.definition.task_name}:attempt-{attempt}"
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(authoring_config_path),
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
            "PIP_CACHE_DIR": str(pip_cache.resolve()),
            "PYTHONUSERBASE": str(python_userbase.resolve()),
            "PYTHONNOUSERSITE": "1",
            "UV_OFFLINE": "1",
            "UV_CACHE_DIR": str(uv_cache.resolve()),
            "XDG_CACHE_HOME": str(xdg_cache.resolve()),
        }
    )
    submission = workspace / "submission.py"
    started_wall = time.time()
    started = time.monotonic()
    agent_timed_out = False
    submission_salvaged = False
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
        agent_timed_out = True
        if profile.stop_submit and _is_salvageable_submission(submission, workspace):
            status = "authored"
            submission_salvaged = True
    try:
        submission_exists = submission.is_file()
    except OSError:
        submission_exists = False
    if status == "authored" and not submission_exists:
        status = "missing_submission"
    submission_created_after_s = None
    if submission_exists:
        try:
            submission_mtime = submission.stat().st_mtime
        except OSError:
            pass
        else:
            if submission_mtime >= started_wall:
                submission_created_after_s = round(submission_mtime - started_wall, 4)
    return AgentResult(
        status=status,
        returncode=returncode,
        duration_s=round(time.monotonic() - started, 4),
        stdout=stdout,
        stderr=stderr,
        timeout_s=timeout_s,
        session_id=session_id,
        submission_path=str(submission) if submission_exists else "",
        profile=profile.name,
        agent_timed_out=agent_timed_out,
        submission_salvaged=submission_salvaged,
        submission_created_after_s=submission_created_after_s,
    )


def _is_salvageable_submission(submission: Path, workspace: Path) -> bool:
    try:
        workspace_root = workspace.resolve(strict=True)
        if submission.is_symlink():
            return False
        resolved = submission.resolve(strict=True)
        if resolved.parent != workspace_root or not resolved.is_file():
            return False
        source = resolved.read_text(encoding="utf-8")
        compile(source, str(resolved), "exec")
        if submission.is_symlink():
            return False
        checked = submission.resolve(strict=True)
        return (
            checked == resolved
            and checked.parent == workspace_root
            and checked.is_file()
            and not submission.is_symlink()
        )
    except (OSError, UnicodeError, SyntaxError, ValueError):
        return False
