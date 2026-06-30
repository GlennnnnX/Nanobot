from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


_FINAL_ANSWER_RE = re.compile(r"(?im)^\s*[*_`~]*\s*final answer\s*[*_`~]*\s*:\s*[*_`~]*")
_EMPTY_FINAL_RESPONSE_PATTERNS = (
    "couldn't produce a final answer",
    "could not produce a final answer",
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


def _classify_run(
    *,
    returncode: int,
    timed_out: bool,
    stdout: str,
    stderr: str,
) -> tuple[str, str]:
    if timed_out:
        return "failed", "timeout"
    if returncode != 0:
        return "failed", f"returncode_{returncode}"

    combined = f"{stdout}\n{stderr}".lower()
    if "error calling llm" in combined:
        return "failed", "llm_error"
    if any(pattern in combined for pattern in _EMPTY_FINAL_RESPONSE_PATTERNS):
        if "finish_reason=length" in combined or "finish_reason='length'" in combined:
            return "failed", "empty_content_length_exhausted"
        if "empty response on turn" in combined or "attempting finalization" in combined:
            return "failed", "empty_final_response"
        return "failed", "missing_final_answer"
    if not _FINAL_ANSWER_RE.search(stdout):
        return "failed", "missing_final_answer"
    return "ok", ""


def expose_inputs(task: dict[str, Any], workspace: Path) -> list[Path]:
    input_dir = workspace / "benchmark_input" / _sanitize_task_id(str(task["task_id"]))
    input_dir.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    for raw_path in task.get("input_files", []):
        source = Path(raw_path)
        target = input_dir / source.name
        shutil.copyfile(source, target)
        copied.append(target)
    return copied


def build_prompt(task: dict[str, Any], exposed_input_paths: list[Path]) -> str:
    input_context = json.dumps(task.get("input_context", {}), ensure_ascii=False, sort_keys=True)
    lines = [
        "You are running a hybrid benchmark task.",
        "Use the exposed input files as evidence. Do not invent missing data.",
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
    lines.extend(
        [
            "Input context:",
            input_context,
            "Question:",
            str(task["question"]),
            "Output requirement:",
            "End your response with a single line starting exactly with `Final answer:` followed by the answer.",
        ]
    )
    return "\n".join(lines)


def run_task_with_nanobot(
    *,
    task: dict[str, Any],
    config_path: Path,
    workspace: Path,
    timeout_s: int,
) -> dict[str, Any]:
    exposed_input_paths = expose_inputs(task, workspace)
    prompt = build_prompt(task, exposed_input_paths)
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        f"hybrid:{task['task_id']}",
        "--logs",
        "--no-markdown",
        "-m",
        prompt,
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
    run_status, run_error = _classify_run(
        returncode=returncode,
        timed_out=timed_out,
        stdout=clean_stdout,
        stderr=clean_stderr,
    )

    return {
        "task_id": task["task_id"],
        "source": task["source"],
        "track": task["track"],
        "returncode": returncode,
        "duration_s": round(time.monotonic() - start, 4),
        "stdout": clean_stdout,
        "stderr": clean_stderr,
        "runner_backend": "nanobot",
        "run_status": run_status,
        "run_error": run_error,
        "timeout_s": timeout_s,
        "timed_out": timed_out,
        "prompt_metadata": {
            "answer_contract": task["answer_contract"],
            "input_file_count": len(exposed_input_paths),
            "input_files": [str(path) for path in exposed_input_paths],
        },
    }
