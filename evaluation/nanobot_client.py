from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluation.config import EvalConfig
from evaluation.io_utils import resolve_path
from evaluation.scoring.schema_validator import parse_answer


@dataclass(frozen=True)
class ClientPaths:
    repo_root: Path
    run_dir: Path
    workspace: Path


def _session_filename(session_id: str) -> str:
    return session_id.replace(":", "_").replace("/", "_") + ".jsonl"


def _ensure_text(text: str | bytes | None) -> str:
    if text is None:
        return ""
    if isinstance(text, bytes):
        return text.decode("utf-8", errors="replace")
    return text


def _strip_ansi(text: str | bytes | None) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", _ensure_text(text))


def extract_final_answer(stdout: str) -> str:
    text = _strip_ansi(stdout).strip()
    if not text:
        return ""
    lines = text.splitlines()
    header_index = None
    for index, line in enumerate(lines):
        clean = line.strip()
        if "nanobot" in clean.lower() and len(clean) <= 80:
            header_index = index
    if header_index is not None and header_index + 1 < len(lines):
        return "\n".join(lines[header_index + 1 :]).strip()
    return text


def _compact(value: Any, limit: int = 800) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[: limit - 3] + "..."
    if isinstance(value, dict):
        return {key: _compact(child, limit=limit) for key, child in value.items()}
    if isinstance(value, list):
        return [_compact(child, limit=limit) for child in value[:20]]
    return value


def summarize_session(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not path.exists():
        return {"session_path": str(path), "session_found": False, "scrubbed": True}, []
    messages = []
    tool_calls: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            role = row.get("role") or row.get("_type")
            entry: dict[str, Any] = {"role": role}
            if role in {"user", "assistant"}:
                entry["content_excerpt"] = _compact(row.get("content", ""), limit=500)
            if row.get("tool_calls"):
                calls = []
                for call in row.get("tool_calls", []):
                    function = call.get("function", {})
                    clean_call = {
                        "id": call.get("id"),
                        "name": function.get("name"),
                        "arguments": _compact(function.get("arguments", ""), limit=500),
                    }
                    calls.append(clean_call)
                    tool_calls.append(clean_call)
                entry["tool_calls"] = calls
            if role == "tool":
                entry["name"] = row.get("name")
                entry["content_excerpt"] = _compact(row.get("content", ""), limit=500)
            messages.append(entry)
    return {
        "session_path": str(path),
        "session_found": True,
        "scrubbed": True,
        "message_count": len(messages),
        "messages": messages,
    }, tool_calls


def _jsonable_answer(value: Any, output_mode: str) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def case_id(item: dict[str, Any]) -> str:
    return str(item.get("id") or item.get("task_id") or "")


class MockNanobotClient:
    def __init__(self, config: EvalConfig, paths: ClientPaths):
        self.config = config
        self.paths = paths

    def run_case(self, item: dict[str, Any], run_id: str) -> dict[str, Any]:
        start = time.monotonic()
        output_mode = item.get("output_mode") or self.config.output_mode
        gold_answer = item.get("gold_answer")
        if "mock_answer_text" in item:
            final_answer = str(item["mock_answer_text"])
        elif "mock_answer" in item:
            final_answer = _jsonable_answer(item["mock_answer"], output_mode)
        elif isinstance(gold_answer, dict) and item.get("expected_output_schema"):
            final_answer = _jsonable_answer(gold_answer, output_mode)
        elif isinstance(gold_answer, dict) and gold_answer.get("should_abstain"):
            final_answer = json.dumps(
                {"answer": "Insufficient evidence in the provided tables.", "insufficient_evidence": True},
                separators=(",", ":"),
            )
        elif gold_answer is not None:
            final_answer = _jsonable_answer(gold_answer, output_mode)
        else:
            final_answer = json.dumps({"answer": (item.get("gold_facts") or [""])[0]}, separators=(",", ":"))
        parsed = parse_answer(final_answer, output_mode=output_mode).value
        mock_tool_calls = item.get("mock_tool_calls", [])
        return {
            "id": case_id(item),
            "run_id": run_id,
            "question": item.get("question", ""),
            "agent_final_answer": final_answer,
            "agent_parsed_answer": parsed,
            "raw_messages_or_trace": {"client": "mock", "source": "mock_answer", "scrubbed": True},
            "tool_calls": mock_tool_calls,
            "error": item.get("mock_error"),
            "latency_seconds": round(time.monotonic() - start, 4),
            "num_tool_calls": len(mock_tool_calls),
            "num_retries": 0,
            "finish_reason": "mock_stop",
            "config_snapshot": self.config.snapshot(),
        }


class NanobotCliClient:
    def __init__(self, config: EvalConfig, paths: ClientPaths):
        self.config = config
        self.paths = paths
        self.paths.workspace.mkdir(parents=True, exist_ok=True)
        self.runtime_config_path = self._write_runtime_config()

    def _write_runtime_config(self) -> Path:
        base: dict[str, Any] = {}
        if self.config.nanobot_config_path:
            config_path = resolve_path(self.config.nanobot_config_path, self.paths.repo_root)
            if config_path.exists():
                base = json.loads(config_path.read_text(encoding="utf-8"))
        defaults = base.setdefault("agents", {}).setdefault("defaults", {})
        defaults["workspace"] = str(self.paths.workspace)
        defaults["provider"] = self.config.provider
        defaults["model"] = self.config.model
        defaults["maxTokens"] = self.config.max_tokens
        defaults["temperature"] = self.config.temperature
        defaults["maxToolIterations"] = self.config.max_tool_rounds
        if self.config.reasoning_effort is not None:
            defaults["reasoningEffort"] = self.config.reasoning_effort
        defaults.setdefault("timezone", "Asia/Shanghai")
        defaults.setdefault("botName", "NanobotEval")
        defaults.setdefault("botIcon", "NB")
        defaults.setdefault("dream", {"enabled": False})
        base.setdefault("channels", {}).update(
            {"showReasoning": False, "sendProgress": False, "sendToolHints": True}
        )
        base.setdefault("tools", {})["restrictToWorkspace"] = True
        path = self.paths.run_dir / "nanobot_runtime_config.json"
        path.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def _prepare_data_files(self, item: dict[str, Any]) -> list[Path]:
        data_files = list(self.config.data_files)
        data_files.extend(item.get("data_files", []))
        if not data_files:
            return []
        target_dir = self.paths.workspace / "eval_inputs"
        target_dir.mkdir(parents=True, exist_ok=True)
        copied: list[Path] = []
        for raw_path in data_files:
            source = resolve_path(raw_path, self.paths.repo_root)
            if not source.exists():
                continue
            target = target_dir / source.name
            if source.resolve() != target.resolve():
                shutil.copyfile(source, target)
            copied.append(target)
        return copied

    def _build_prompt(self, item: dict[str, Any], data_paths: list[Path]) -> str:
        output_mode = item.get("output_mode") or self.config.output_mode
        parts = [
            self.config.prompt_preamble,
            f"Skill profile: {self.config.skill_profile}",
            f"Task id: {item.get('id')}",
            f"Question: {item.get('question', '')}",
        ]
        if data_paths:
            parts.append("Data files:")
            parts.extend(f"- {path.name}: {path}" for path in data_paths)
        if self.config.force_final_json or output_mode in {"json", "raw_json"}:
            parts.append("Return a final JSON answer. Do not stop after tool use.")
        if output_mode == "raw_json":
            parts.append("Strict output contract: final answer must be raw JSON only, with no markdown fence or prose.")
        schema = item.get("expected_output_schema")
        if schema:
            parts.append("Expected output JSON Schema:")
            parts.append(json.dumps(schema, ensure_ascii=False, indent=2))
        if self.config.include_inline_data:
            for path in data_paths:
                parts.append(f"Inline content for {path.name}:")
                parts.append(path.read_text(encoding="utf-8", errors="replace"))
        return "\n".join(parts)

    def _run_subprocess(self, item: dict[str, Any], run_id: str, attempt: int) -> dict[str, Any]:
        item_id = case_id(item)
        session_id = f"eval:{run_id}:{item_id}:{attempt}"
        data_paths = self._prepare_data_files(item)
        prompt = self._build_prompt(item, data_paths)
        cmd = [
            self.config.nanobot_executable,
            "agent",
            "--config",
            str(self.runtime_config_path),
            "--workspace",
            str(self.paths.workspace),
            "--session",
            session_id,
            "--no-markdown",
            "--no-logs",
            "-m",
            prompt,
        ]
        env = os.environ.copy()
        env.setdefault("NO_PROXY", "127.0.0.1,localhost")
        env.setdefault("no_proxy", "127.0.0.1,localhost")
        start = time.monotonic()
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.paths.repo_root),
                env=env,
                text=True,
                capture_output=True,
                timeout=self.config.timeout_seconds,
            )
            latency = round(time.monotonic() - start, 4)
            error = None if proc.returncode == 0 else (proc.stderr.strip() or f"returncode {proc.returncode}")
            stdout = proc.stdout
            stderr = proc.stderr
            finish_reason = "stop" if proc.returncode == 0 else "runtime_error"
        except subprocess.TimeoutExpired as exc:
            latency = float(self.config.timeout_seconds)
            error = f"timeout after {self.config.timeout_seconds}s"
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            finish_reason = "timeout"
        final_answer = extract_final_answer(stdout)
        session_path = self.paths.workspace / "sessions" / _session_filename(session_id)
        trace, tool_calls = summarize_session(session_path)
        trace.update(
            {
                "stdout_excerpt": _compact(stdout, limit=800),
                "stderr_excerpt": _compact(stderr, limit=800),
                "runtime_config_path": str(self.runtime_config_path),
            }
        )
        output_mode = item.get("output_mode") or self.config.output_mode
        parsed = parse_answer(final_answer, output_mode=output_mode).value
        return {
            "id": item_id,
            "run_id": run_id,
            "question": item.get("question", ""),
            "agent_final_answer": final_answer,
            "agent_parsed_answer": parsed,
            "raw_messages_or_trace": trace,
            "tool_calls": tool_calls,
            "error": error,
            "latency_seconds": latency,
            "num_tool_calls": len(tool_calls),
            "num_retries": attempt,
            "finish_reason": finish_reason,
            "config_snapshot": self.config.snapshot(),
        }

    def run_case(self, item: dict[str, Any], run_id: str) -> dict[str, Any]:
        max_retries = int(self.config.retry_policy.get("max_retries", 0))
        retry_on = str(self.config.retry_policy.get("retry_on", "timeout,empty_final,runtime_error"))
        last = self._run_subprocess(item, run_id, 0)
        for attempt in range(1, max_retries + 1):
            should_retry = False
            if "empty_final" in retry_on and not (last.get("agent_final_answer") or "").strip():
                should_retry = True
            if "timeout" in retry_on and last.get("finish_reason") == "timeout":
                should_retry = True
            if "runtime_error" in retry_on and last.get("error"):
                should_retry = True
            if not should_retry:
                break
            last = self._run_subprocess(item, run_id, attempt)
        return last


def build_client(config: EvalConfig, paths: ClientPaths, *, force_mock: bool = False):
    if force_mock or config.client_mode == "mock":
        return MockNanobotClient(config, paths)
    return NanobotCliClient(config, paths)
