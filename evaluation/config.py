from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _parse_scalar(value: str) -> Any:
    value = value.strip()
    if value == "":
        return ""
    lower = value.lower()
    if lower in {"true", "false"}:
        return lower == "true"
    if lower in {"null", "none"}:
        return None
    if value[0:1] in {'"', "'"} and value[-1:] == value[0]:
        if value[0] == '"':
            return json.loads(value)
        return value[1:-1]
    if value[0:1] in {"[", "{"}:
        return json.loads(value)
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        return value


def load_simple_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if path.suffix == ".json" or stripped.startswith("{"):
        return json.loads(text)

    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        line = raw_line.strip()
        if ":" not in line:
            raise ValueError(f"Unsupported YAML line in {path}: {raw_line!r}")
        key, value = line.split(":", 1)
        key = key.strip()
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]
        if value.strip() == "":
            child: dict[str, Any] = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _parse_scalar(value)
    return root


def _dump_scalar(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if not text or text.strip() != text or text[0] in "[{#:" or ": " in text:
        return json.dumps(text, ensure_ascii=False)
    return text


def dump_simple_yaml(data: dict[str, Any], indent: int = 0) -> str:
    lines: list[str] = []
    prefix = " " * indent
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            lines.append(dump_simple_yaml(value, indent + 2).rstrip())
        elif isinstance(value, list):
            lines.append(f"{prefix}{key}: {json.dumps(value, ensure_ascii=False)}")
        else:
            lines.append(f"{prefix}{key}: {_dump_scalar(value)}")
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class EvalConfig:
    client_mode: str = "nanobot_cli"
    provider: str = "auto"
    model: str = ""
    max_tokens: int = 8192
    reasoning_effort: str | None = None
    temperature: float = 0.1
    force_final_json: bool = False
    max_tool_rounds: int = 20
    timeout_seconds: int = 180
    retry_policy: dict[str, Any] = field(default_factory=lambda: {"max_retries": 0})
    output_mode: str = "prose"
    skill_profile: str = "baseline"
    nanobot_config_path: str | None = None
    nanobot_executable: str = "nanobot"
    workspace_root: str = "outputs/eval_runs/{run_id}/workspace"
    include_inline_data: bool = False
    data_files: list[str] = field(default_factory=list)
    prompt_preamble: str = (
        "You are evaluating an industrial multi-table time-series benchmark. "
        "Use table evidence, exact windows, correct denominators, and cautious causal language."
    )

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "EvalConfig":
        max_tokens = data.get("maxTokens", data.get("max_tokens", cls.max_tokens))
        reasoning_effort = data.get("reasoningEffort", data.get("reasoning_effort"))
        retry_policy = data.get("retry_policy") or data.get("retryPolicy") or {"max_retries": 0}
        if not isinstance(retry_policy, dict):
            retry_policy = {"max_retries": int(retry_policy)}
        data_files = data.get("data_files") or data.get("dataFiles") or []
        if isinstance(data_files, str):
            data_files = [item.strip() for item in data_files.split(",") if item.strip()]
        return cls(
            client_mode=str(data.get("client_mode", data.get("clientMode", "nanobot_cli"))),
            provider=str(data.get("provider", "auto")),
            model=str(data.get("model", "")),
            max_tokens=int(max_tokens),
            reasoning_effort=reasoning_effort if reasoning_effort not in {"", "null"} else None,
            temperature=float(data.get("temperature", 0.1)),
            force_final_json=bool(data.get("force_final_json", data.get("forceFinalJson", False))),
            max_tool_rounds=int(data.get("max_tool_rounds", data.get("maxToolRounds", 20))),
            timeout_seconds=int(data.get("timeout_seconds", data.get("timeoutSeconds", 180))),
            retry_policy=retry_policy,
            output_mode=str(data.get("output_mode", data.get("outputMode", "prose"))),
            skill_profile=str(data.get("skill_profile", data.get("skillProfile", "baseline"))),
            nanobot_config_path=data.get("nanobot_config_path", data.get("nanobotConfigPath")),
            nanobot_executable=str(data.get("nanobot_executable", data.get("nanobotExecutable", "nanobot"))),
            workspace_root=str(data.get("workspace_root", data.get("workspaceRoot", cls.workspace_root))),
            include_inline_data=bool(data.get("include_inline_data", data.get("includeInlineData", False))),
            data_files=list(data_files),
            prompt_preamble=str(data.get("prompt_preamble", data.get("promptPreamble", cls.prompt_preamble))),
        )

    @classmethod
    def load(cls, path: Path) -> "EvalConfig":
        return cls.from_mapping(load_simple_yaml(path))

    def snapshot(self) -> dict[str, Any]:
        return {
            "client_mode": self.client_mode,
            "provider": self.provider,
            "model": self.model,
            "maxTokens": self.max_tokens,
            "reasoningEffort": self.reasoning_effort,
            "temperature": self.temperature,
            "force_final_json": self.force_final_json,
            "max_tool_rounds": self.max_tool_rounds,
            "timeout_seconds": self.timeout_seconds,
            "retry_policy": self.retry_policy,
            "output_mode": self.output_mode,
            "skill_profile": self.skill_profile,
            "nanobot_config_path": self.nanobot_config_path,
            "nanobot_executable": self.nanobot_executable,
            "workspace_root": self.workspace_root,
            "include_inline_data": self.include_inline_data,
            "data_files": self.data_files,
            "prompt_preamble": self.prompt_preamble,
        }

