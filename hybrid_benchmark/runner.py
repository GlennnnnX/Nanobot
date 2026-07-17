from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


_FINAL_ANSWER_RE = re.compile(
    r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_~]*"
)
_EXACT_JSON_FENCE_RE = re.compile(
    r"\A```(?:json)?[ \t]*\r?\n(?P<body>.*)\r?\n```[ \t]*\Z",
    flags=re.IGNORECASE | re.DOTALL,
)
_EMPTY_FINAL_RESPONSE_PATTERNS = (
    "couldn't produce a final answer",
    "could not produce a final answer",
)
_PROVIDER_QUOTA_PATTERNS = (
    "accountquotaexceeded",
    "quotaexceeded",
    "quota exceeded",
    "out of quota",
    "account is in arrears",
    "billing status",
    "insufficient_quota",
)


def _sanitize_task_id(task_id: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", task_id).strip("_")
    return sanitized or "task"


def _clean_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return value.strip()


def _final_answer_payload(text: str) -> str:
    matches = list(_FINAL_ANSWER_RE.finditer(text))
    if not matches:
        return ""
    payload = text[matches[-1].end() :].strip()
    fenced = _EXACT_JSON_FENCE_RE.fullmatch(payload)
    return fenced.group("body").strip() if fenced else payload


def _session_path(
    workspace: Path,
    task_id: str,
    *,
    session_file: Path | None = None,
) -> Path:
    if session_file is not None:
        if session_file.is_absolute() or ".." in session_file.parts:
            raise ValueError(f"invalid session file path: {session_file}")
        return workspace / session_file
    return workspace / "sessions" / f"hybrid_{_sanitize_task_id(task_id)}.jsonl"


def _read_session_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _configured_bot_header(config_path: Path) -> str:
    name = "nanobot"
    icon = "🐈"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        defaults = config.get("agents", {}).get("defaults", {})
        configured_name = defaults.get("botName", defaults.get("bot_name"))
        configured_icon = defaults.get("botIcon", defaults.get("bot_icon"))
        if isinstance(configured_name, str):
            name = os.path.expandvars(configured_name)
        if isinstance(configured_icon, str):
            icon = os.path.expandvars(configured_icon)
    except (OSError, AttributeError, json.JSONDecodeError):
        pass
    return f"{icon} {name}" if icon else name


def _session_final_answer(
    workspace: Path,
    task_id: str,
    *,
    session_file: Path | None = None,
) -> str:
    rows = _read_session_rows(
        _session_path(workspace, task_id, session_file=session_file)
    )
    for row in reversed(rows):
        if row.get("role") != "assistant":
            continue
        content = row.get("content")
        if not isinstance(content, str):
            continue
        payload = _final_answer_payload(content)
        if payload:
            return payload
    return ""


def _build_timeout_diagnostics(
    *,
    session_rows_before: list[dict[str, Any]],
    session_rows_after: list[dict[str, Any]],
    effective_prompt: str,
    bot_header: str,
    stdout: str,
    stderr: str,
) -> dict[str, Any]:
    before_messages = [row for row in session_rows_before if row.get("role")]
    after_messages = [row for row in session_rows_after if row.get("role")]
    before_prompt_count = sum(
        row.get("role") == "user" and row.get("content") == effective_prompt
        for row in before_messages
    )
    after_prompt_indices = [
        index
        for index, row in enumerate(after_messages)
        if row.get("role") == "user" and row.get("content") == effective_prompt
    ]
    prompt_boundary = (
        after_prompt_indices[-1]
        if len(after_prompt_indices) > before_prompt_count
        else None
    )
    new_messages = (
        after_messages[prompt_boundary:] if prompt_boundary is not None else []
    )
    prompt_persisted = any(row.get("role") == "user" for row in new_messages)
    assistant_rows = sum(row.get("role") == "assistant" for row in new_messages)
    tool_rows = sum(row.get("role") == "tool" for row in new_messages)
    tool_call_lines = re.findall(r"(?m)^.*\bTool call:\s*([^\n]+)$", stderr)
    logged_tool_calls = len(tool_call_lines)
    tool_call_types = [
        match.group(1)
        for line in tool_call_lines
        if (match := re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", line))
    ]
    tool_call_type_counts = {
        tool_name: tool_call_types.count(tool_name)
        for tool_name in sorted(set(tool_call_types))
    }
    repeated_tool_call_count = logged_tool_calls - len(set(tool_call_lines))
    provider_transient_error_count = len(
        re.findall(r"(?im)\bLLM transient error\b", stderr)
    )

    def runtime_checkpoint(rows: list[dict[str, Any]]) -> dict[str, Any]:
        checkpoint: dict[str, Any] = {}
        for row in rows:
            metadata = row.get("metadata")
            if not isinstance(metadata, dict):
                continue
            candidate = metadata.get("runtime_checkpoint")
            if isinstance(candidate, dict):
                checkpoint = candidate
        return checkpoint

    checkpoint_before = runtime_checkpoint(session_rows_before)
    checkpoint_after = runtime_checkpoint(session_rows_after)
    checkpoint = checkpoint_after if checkpoint_after != checkpoint_before else {}

    marker = f"\n{bot_header}\n"
    marker_index = stdout.find(marker)
    stdout_model_output = (
        marker_index >= 0 and bool(stdout[marker_index + len(marker) :].strip())
    )

    checkpoint_phase = checkpoint.get("phase")
    if not isinstance(checkpoint_phase, str):
        checkpoint_phase = None
    checkpoint_iteration = checkpoint.get("iteration")
    if not isinstance(checkpoint_iteration, int) or isinstance(
        checkpoint_iteration, bool
    ):
        checkpoint_iteration = None

    observable_trajectory = bool(
        checkpoint
        or logged_tool_calls
        or stdout_model_output
        or assistant_rows
        or tool_rows
    )
    if logged_tool_calls or checkpoint_phase in {"awaiting_tools", "tools_completed"}:
        last_observable_phase = "agent_tool_loop"
    elif stdout_model_output:
        last_observable_phase = "model_stream_output"
    elif observable_trajectory:
        last_observable_phase = "agent_trajectory"
    elif prompt_persisted:
        last_observable_phase = "initial_model_response_pending"
    elif "Processing message" in stderr:
        last_observable_phase = "message_processing"
    else:
        last_observable_phase = "subprocess_startup"

    if not observable_trajectory:
        likely_attribution = (
            "provider_or_transport_wait"
            if provider_transient_error_count
            else "startup_or_initial_response_wait"
        )
    elif repeated_tool_call_count >= 3:
        likely_attribution = (
            "mixed_agent_loop_and_provider_delay"
            if provider_transient_error_count
            else "agent_loop_or_nonconvergence"
        )
    elif provider_transient_error_count:
        likely_attribution = "mixed_long_trajectory_and_provider_delay"
    else:
        likely_attribution = "long_running_agent_trajectory"

    return {
        "classification": (
            "timeout_with_observable_trajectory"
            if observable_trajectory
            else "timeout_without_observable_trajectory"
        ),
        "last_observable_phase": last_observable_phase,
        "prompt_persisted": prompt_persisted,
        "checkpoint_phase": checkpoint_phase,
        "checkpoint_iteration": checkpoint_iteration,
        "logged_tool_call_count": logged_tool_calls,
        "tool_call_type_counts": tool_call_type_counts,
        "repeated_tool_call_count": repeated_tool_call_count,
        "provider_transient_error_count": provider_transient_error_count,
        "likely_timeout_attribution": likely_attribution,
        "stdout_model_output_present": stdout_model_output,
        "session_assistant_row_count": assistant_rows,
        "session_tool_row_count": tool_rows,
    }
def _classify_run(
    *,
    returncode: int,
    timed_out: bool,
    stdout: str,
    stderr: str,
    final_answer: str,
) -> tuple[str, str]:
    if timed_out:
        return "failed", "timeout"
    if returncode != 0:
        return "failed", f"returncode_{returncode}"

    combined = f"{stdout}\n{stderr}".lower()
    if not final_answer and any(
        pattern in combined for pattern in _PROVIDER_QUOTA_PATTERNS
    ):
        return "failed", "provider_quota_exceeded"
    if not final_answer:
        if "error calling llm" in combined:
            return "failed", "llm_error"
        if any(pattern in combined for pattern in _EMPTY_FINAL_RESPONSE_PATTERNS):
            if (
                "finish_reason=length" in combined
                or "finish_reason='length'" in combined
            ):
                return "failed", "empty_content_length_exhausted"
            if (
                "empty response on turn" in combined
                or "attempting finalization" in combined
            ):
                return "failed", "empty_final_response"
            return "failed", "missing_final_answer"
        return "failed", "missing_final_answer"
    return "ok", ""


def expose_inputs(task: dict[str, Any], workspace: Path) -> list[Path]:
    relative_input_dir = Path("benchmark_input") / _sanitize_task_id(
        str(task["task_id"])
    )
    input_dir = workspace / relative_input_dir
    input_dir.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for raw_path in task.get("input_files", []):
        source = Path(raw_path)
        target = input_dir / source.name
        shutil.copyfile(source, target)
        copied.append(relative_input_dir / source.name)
    return copied


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def plan_task_inputs(
    task: dict[str, Any],
    *,
    input_root: Path,
    task_slug: str,
) -> list[dict[str, Any]]:
    """Resolve and hash task inputs without mutating the filesystem."""
    task_id = str(task.get("task_id") or "unknown")
    root = input_root.expanduser().resolve()
    raw_files = task.get("input_files") or []
    if not isinstance(raw_files, list):
        raise ValueError(f"task {task_id} input_files must be a list")

    planned: list[dict[str, Any]] = []
    basenames: set[str] = set()
    for raw_value in raw_files:
        raw_text = str(raw_value)
        raw_path = Path(raw_text).expanduser()
        if raw_path.is_absolute():
            source = raw_path.resolve()
        else:
            source = (root / raw_path).resolve()
            try:
                source.relative_to(root)
            except ValueError as exc:
                raise ValueError(
                    f"task {task_id} input path escapes input_root: {raw_text}"
                ) from exc
        if not source.is_file():
            raise FileNotFoundError(f"task {task_id} input file not found: {source}")
        basename = source.name
        if basename in basenames:
            raise ValueError(f"task {task_id} has duplicate input basename: {basename}")
        basenames.add(basename)
        planned.append(
            {
                "declared_path": raw_text,
                "source_path": source,
                "exposed_path": Path("benchmark_input") / task_slug / basename,
                "size": source.stat().st_size,
                "sha256": _sha256_file(source),
            }
        )
    return planned


def materialize_task_inputs(
    *,
    input_plan: list[dict[str, Any]],
    workspace: Path,
) -> list[Path]:
    """Copy a pre-hashed input plan and reject source or target drift."""
    copied: list[Path] = []
    workspace_resolved = workspace.resolve()
    for entry in input_plan:
        source = Path(entry["source_path"])
        expected_size = int(entry["size"])
        expected_hash = str(entry["sha256"])
        if (
            not source.is_file()
            or source.stat().st_size != expected_size
            or _sha256_file(source) != expected_hash
        ):
            raise ValueError(f"source input drift: {source}")

        exposed_path = Path(entry["exposed_path"])
        if exposed_path.is_absolute() or ".." in exposed_path.parts:
            raise ValueError(f"invalid exposed input path: {exposed_path}")
        target = (workspace / exposed_path).resolve()
        try:
            target.relative_to(workspace_resolved)
        except ValueError as exc:
            raise ValueError(
                f"exposed input path escapes workspace: {exposed_path}"
            ) from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        if (
            target.stat().st_size != expected_size
            or _sha256_file(target) != expected_hash
        ):
            raise ValueError(f"copied input hash mismatch: {target}")
        copied.append(exposed_path)
    return copied


def prepare_task_workspace(*, tasks_root: Path, task_workspace: Path) -> None:
    """Recreate one direct task directory without following symlinks."""
    root = tasks_root.absolute()
    target = task_workspace.absolute()
    if target.parent != root:
        raise ValueError(
            f"task workspace must be a direct child of tasks root: {target}"
        )
    if tasks_root.is_symlink():
        raise ValueError(f"tasks root must not be a symlink: {tasks_root}")
    tasks_root.mkdir(parents=True, exist_ok=True)
    if task_workspace.is_symlink():
        raise ValueError(f"task workspace must not be a symlink: {task_workspace}")
    if task_workspace.exists():
        if not task_workspace.is_dir():
            raise ValueError(f"task workspace must be a directory: {task_workspace}")
        shutil.rmtree(task_workspace)
    task_workspace.mkdir()


def build_prompt(
    task: dict[str, Any],
    exposed_input_paths: list[Path],
    *,
    skill_prompt: str = "",
    skill_profile: str = "baseline",
) -> str:
    raw_input_context = task.get("input_context", {})
    input_context = json.dumps(raw_input_context, ensure_ascii=False, sort_keys=True)
    lines = [
        "You are running a hybrid benchmark task.",
        "Use the exposed input files as evidence. Do not invent missing data.",
        "If the input context already contains the needed evidence, use it directly.",
        "Do not search for raw files, databases, or traces that were not exposed in the input file list.",
        f"Task id: {task['task_id']}",
        f"Source: {task['source']}",
        f"Track: {task['track']}",
        f"Answer contract: {task['answer_contract']}",
        "Input file paths:",
    ]
    if exposed_input_paths:
        lines.extend(f"- {path}" for path in exposed_input_paths)
    else:
        lines.append("- none")
    lines.extend(["Input context:", input_context])
    if task.get("answer_contract") == "raw_json":
        expected_output_schema = task.get("expected_output_schema")
        if (
            not isinstance(expected_output_schema, dict) or not expected_output_schema
        ) and isinstance(raw_input_context, dict):
            expected_output_schema = raw_input_context.get("expected_output_schema")
        if isinstance(expected_output_schema, dict) and expected_output_schema:
            lines.extend(
                [
                    "Expected output JSON Schema:",
                    json.dumps(
                        expected_output_schema, ensure_ascii=False, sort_keys=True
                    ),
                ]
            )
    lines.extend(
        [
            "Question:",
            str(task["question"]),
            "Output requirement:",
            "End your response with a single line starting exactly with `Final answer:` followed by the answer.",
        ]
    )
    if task.get("answer_contract") == "raw_json":
        lines.append(
            "For raw_json tasks, the text after `Final answer:` must be one parseable JSON value with no prose."
        )
    if task.get("answer_contract") == "sql":
        lines.append(
            "For sql tasks, output the SQL query; if no database file is exposed, do not try to locate one."
        )
    if skill_prompt.strip():
        lines.extend(
            [
                "Intervention skill guidance:",
                f"Skill profile: {skill_profile}",
                skill_prompt.strip(),
            ]
        )
    return "\n".join(lines)


def run_task_with_nanobot(
    *,
    task: dict[str, Any],
    config_path: Path,
    workspace: Path,
    timeout_s: int,
    skill_prompt: str = "",
    skill_profile: str = "baseline",
    skill_cards: list[str] | None = None,
    prompt: str | None = None,
    exposed_input_paths: list[Path] | None = None,
    session_id: str | None = None,
    session_file: Path | None = None,
) -> dict[str, Any]:
    if prompt is None:
        effective_input_paths = expose_inputs(task, workspace)
        effective_prompt = build_prompt(
            task,
            effective_input_paths,
            skill_prompt=skill_prompt,
            skill_profile=skill_profile,
        )
    else:
        if exposed_input_paths is None or session_id is None or session_file is None:
            raise ValueError(
                "prebuilt prompt requires exposed_input_paths, session_id, and session_file"
            )
        effective_input_paths = list(exposed_input_paths)
        effective_prompt = prompt
    effective_session_id = session_id or f"hybrid:{task['task_id']}"
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        effective_session_id,
        "--logs",
        "--no-markdown",
        "-m",
        effective_prompt,
    ]
    effective_session_path = _session_path(
        workspace,
        str(task["task_id"]),
        session_file=session_file,
    )
    session_rows_before = _read_session_rows(effective_session_path)
    bot_header = _configured_bot_header(config_path)

    start = time.monotonic()
    timed_out = False
    try:
        proc = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            timeout=timeout_s,
        )
        returncode = proc.returncode
        stdout = proc.stdout
        stderr = proc.stderr
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = 124
        stdout = exc.stdout or exc.output
        stderr = exc.stderr or f"timeout after {timeout_s}s"

    clean_stdout = _clean_output(stdout)
    clean_stderr = _clean_output(stderr)
    session_rows_after = _read_session_rows(effective_session_path)
    session_final_answer = _session_final_answer(
        workspace,
        str(task["task_id"]),
        session_file=session_file,
    )
    stdout_final_answer = _final_answer_payload(clean_stdout)
    final_answer = session_final_answer or stdout_final_answer
    final_answer_source = (
        "session" if session_final_answer else "stdout" if stdout_final_answer else ""
    )
    run_status, run_error = _classify_run(
        returncode=returncode,
        timed_out=timed_out,
        stdout=clean_stdout,
        stderr=clean_stderr,
        final_answer=final_answer,
    )

    result = {
        "task_id": task["task_id"],
        "source": task["source"],
        "track": task["track"],
        "returncode": returncode,
        "duration_s": round(time.monotonic() - start, 4),
        "stdout": clean_stdout,
        "stderr": clean_stderr,
        "final_answer": final_answer,
        "final_answer_source": final_answer_source,
        "runner_backend": "nanobot",
        "run_status": run_status,
        "run_error": run_error,
        "timeout_s": timeout_s,
        "timed_out": timed_out,
        "prompt_metadata": {
            "answer_contract": task["answer_contract"],
            "input_file_count": len(effective_input_paths),
            "input_files": [str(path) for path in effective_input_paths],
            "skill_profile": skill_profile,
            "skill_cards": list(skill_cards or []),
            "prompt_sha256": hashlib.sha256(
                effective_prompt.encode("utf-8")
            ).hexdigest(),
        },
    }
    if timed_out:
        result["timeout_diagnostics"] = _build_timeout_diagnostics(
            session_rows_before=session_rows_before,
            session_rows_after=session_rows_after,
            effective_prompt=effective_prompt,
            bot_header=bot_header,
            stdout=clean_stdout,
            stderr=clean_stderr,
        )
    return result
