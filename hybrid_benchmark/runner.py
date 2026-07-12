from __future__ import annotations

import json
import hashlib
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


_FINAL_ANSWER_RE = re.compile(
    r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_`~]*"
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
    return text[matches[-1].end() :].strip()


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
    if "error calling llm" in combined:
        return "failed", "llm_error"
    if any(pattern in combined for pattern in _EMPTY_FINAL_RESPONSE_PATTERNS):
        if "finish_reason=length" in combined or "finish_reason='length'" in combined:
            return "failed", "empty_content_length_exhausted"
        if (
            "empty response on turn" in combined
            or "attempting finalization" in combined
        ):
            return "failed", "empty_final_response"
        return "failed", "missing_final_answer"
    if not final_answer:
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

    return {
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
