from __future__ import annotations

import hashlib
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

from .client import StructuredCall, StructuredCallError


CODEX_SUBSCRIPTION_POLICY_VERSION = "codex_exec_output_schema_ephemeral_v2"
DEFAULT_CODEX_MODEL = "gpt-5.6-sol"
DEFAULT_CODEX_REASONING_EFFORT = "medium"
DEFAULT_CODEX_MAX_ATTEMPTS = 2
_APP_CODEX_CLI = Path("/Applications/ChatGPT.app/Contents/Resources/codex")
_DISABLED_FEATURES = (
    "plugins",
    "apps",
    "remote_plugin",
    "multi_agent",
    "browser_use",
    "computer_use",
    "in_app_browser",
    "image_generation",
    "goals",
    "workspace_dependencies",
    "shell_tool",
    "unified_exec",
)


class CodexSubscriptionStructuredClient:
    """Structured client backed by the locally authenticated Codex subscription."""

    provider = "codex_subscription"

    def __init__(
        self,
        *,
        timeout_seconds: int = 300,
        cli_path: Path | None = None,
        auth_file: Path | None = None,
        model: str = DEFAULT_CODEX_MODEL,
        reasoning_effort: str = DEFAULT_CODEX_REASONING_EFFORT,
    ) -> None:
        self.cli_path = _resolve_cli_path(cli_path)
        self.cli_version = _cli_version(self.cli_path)
        self.auth_file = (
            Path(auth_file)
            if auth_file is not None
            else Path.home() / ".codex" / "auth.json"
        )
        if not self.auth_file.is_file():
            raise StructuredCallError(
                "Codex subscription auth is unavailable; run `codex login` first"
            )
        self.model = model
        self.reasoning_effort = reasoning_effort
        self.timeout_seconds = timeout_seconds
        self.max_attempts = DEFAULT_CODEX_MAX_ATTEMPTS

    def manifest_metadata(self) -> dict[str, Any]:
        endpoint = "chatgpt_subscription_via_codex_exec"
        controls = {
            "reasoning_effort": self.reasoning_effort,
            "sandbox": "read-only",
            "ephemeral": True,
            "output_schema": True,
            "user_config": "ignored",
            "disabled_features": list(_DISABLED_FEATURES),
            "temperature": "codex_managed_not_configurable",
        }
        return {
            "provider": self.provider,
            "provider_endpoint_sha256": hashlib.sha256(
                endpoint.encode("utf-8")
            ).hexdigest(),
            "model": self.model,
            "structured_client_policy_version": CODEX_SUBSCRIPTION_POLICY_VERSION,
            "request_controls_sha256": _sha256_json(controls),
            "llm_max_attempts": self.max_attempts,
            "codex_cli_path": str(self.cli_path),
            "codex_cli_sha256": _sha256_file(self.cli_path),
            "codex_cli_version": self.cli_version,
            "codex_reasoning_effort": self.reasoning_effort,
            "codex_auth_mode": "chatgpt_subscription_file_link",
        }

    def call(
        self,
        *,
        messages: list[dict[str, str]],
        function_name: str,
        function_description: str,
        parameters_schema: dict[str, Any],
        temperature: float,
        max_tokens: int = 6000,
        max_attempts: int = DEFAULT_CODEX_MAX_ATTEMPTS,
    ) -> StructuredCall:
        prompt = _render_prompt(
            messages,
            function_name=function_name,
            function_description=function_description,
            max_tokens=max_tokens,
        )
        request_payload = {
            "backend": self.provider,
            "cli_version": self.cli_version,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "messages": messages,
            "function_name": function_name,
            "function_description": function_description,
            "parameters_schema": parameters_schema,
            "requested_temperature": temperature,
            "requested_max_tokens": max_tokens,
        }
        request_sha256 = _sha256_json(request_payload)
        started = time.monotonic()
        last_error = "no attempt"
        for attempt in range(1, max_attempts + 1):
            try:
                arguments, response_bytes, usage = self._call_once(
                    prompt=prompt,
                    parameters_schema=parameters_schema,
                )
                return StructuredCall(
                    arguments=arguments,
                    request_sha256=request_sha256,
                    response_sha256=hashlib.sha256(response_bytes).hexdigest(),
                    model=self.model,
                    usage=usage,
                    attempts=attempt,
                    duration_seconds=round(time.monotonic() - started, 6),
                )
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:1000]}"
                if attempt < max_attempts:
                    time.sleep(attempt)
        raise StructuredCallError(
            f"Codex subscription structured request failed after "
            f"{max_attempts} attempts: {last_error}"
        )

    def _call_once(
        self,
        *,
        prompt: str,
        parameters_schema: dict[str, Any],
    ) -> tuple[dict[str, Any], bytes, dict[str, Any]]:
        with tempfile.TemporaryDirectory(prefix="public-mtts-v3-codex-") as raw_tmp:
            root = Path(raw_tmp)
            codex_home = root / "codex-home"
            codex_home.mkdir()
            (codex_home / "auth.json").symlink_to(self.auth_file.resolve())
            schema_path = root / "output_schema.json"
            result_path = root / "result.json"
            schema_path.write_text(
                json.dumps(
                    _codex_output_schema(parameters_schema),
                    ensure_ascii=False,
                    allow_nan=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                + "\n",
                encoding="utf-8",
            )
            command = [
                str(self.cli_path),
                "exec",
                "--ephemeral",
                "--ignore-user-config",
                "--ignore-rules",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--model",
                self.model,
                "-c",
                f'model_reasoning_effort="{self.reasoning_effort}"',
            ]
            for feature in _DISABLED_FEATURES:
                command.extend(("--disable", feature))
            command.extend(
                (
                    "--output-schema",
                    str(schema_path),
                    "--output-last-message",
                    str(result_path),
                    "--json",
                    "-C",
                    str(root),
                    "-",
                )
            )
            environment = _sanitized_environment(codex_home)
            completed = subprocess.run(
                command,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=self.timeout_seconds,
                check=False,
                env=environment,
            )
            events = _parse_events(completed.stdout)
            if completed.returncode != 0:
                detail = _failure_detail(events, completed.stderr)
                raise ValueError(f"codex_exec_exit_{completed.returncode}: {detail}")
            response_text = (
                result_path.read_text(encoding="utf-8")
                if result_path.is_file()
                else _agent_message(events)
            )
            arguments = json.loads(
                response_text,
                parse_constant=_reject_json_constant,
            )
            if not isinstance(arguments, dict):
                raise ValueError("Codex final response must be a JSON object")
            arguments = _strip_optional_nulls(arguments, parameters_schema)
            usage = _usage(events)
            return arguments, response_text.encode("utf-8"), usage


def _codex_output_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Adapt the canonical tool schema to Codex strict structured output.

    Codex requires every declared object property to be required. Canonical v3
    schemas retain genuinely optional IR fields, so this transport adapter makes
    only those fields nullable and removes their null placeholders on return.
    """

    def convert(value: Any) -> Any:
        if not isinstance(value, dict):
            return deepcopy(value)
        if not value:
            return {
                "type": "string",
                "description": (
                    "JSON-encoded value. Return valid compact JSON text for the "
                    "intended scalar, array, object, or null."
                ),
            }
        result = {key: convert(item) for key, item in value.items()}
        if result.get("type") == "array" and "items" not in result:
            result["items"] = {}
        properties = result.get("properties")
        if result.get("type") == "object" and isinstance(properties, dict):
            originally_required = set(result.get("required", []))
            for key in properties:
                if key not in originally_required:
                    properties[key] = _nullable_schema(properties[key])
            result["required"] = list(properties)
        return result

    converted = convert(schema)
    if not isinstance(converted, dict):
        raise TypeError("output schema must be an object")
    return converted


def _nullable_schema(schema: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(schema)
    schema_type = result.get("type")
    if isinstance(schema_type, str):
        result["type"] = [schema_type, "null"]
    elif isinstance(schema_type, list):
        if "null" not in schema_type:
            result["type"] = [*schema_type, "null"]
    else:
        result = {"anyOf": [result, {"type": "null"}]}
    return result


def _strip_optional_nulls(value: Any, schema: dict[str, Any]) -> Any:
    if not schema and isinstance(value, str):
        return json.loads(value, parse_constant=_reject_json_constant)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = set(schema.get("required", []))
        result: dict[str, Any] = {}
        for key, item in value.items():
            child_schema = properties.get(key, {}) if isinstance(properties, dict) else {}
            if item is None and key not in required:
                continue
            result[key] = _strip_optional_nulls(item, child_schema)
        return result
    if isinstance(value, list):
        item_schema = schema.get("items", {})
        return [_strip_optional_nulls(item, item_schema) for item in value]
    return value


def _resolve_cli_path(cli_path: Path | None) -> Path:
    if cli_path is not None:
        resolved = Path(cli_path).expanduser().resolve()
    elif os.environ.get("PUBLIC_MTTS_CODEX_CLI"):
        resolved = Path(os.environ["PUBLIC_MTTS_CODEX_CLI"]).expanduser().resolve()
    elif _APP_CODEX_CLI.is_file():
        resolved = _APP_CODEX_CLI.resolve()
    else:
        discovered = shutil.which("codex")
        if discovered is None:
            raise StructuredCallError("Codex CLI is not installed")
        resolved = Path(discovered).resolve()
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise StructuredCallError(f"Codex CLI is not executable: {resolved}")
    return resolved


def _cli_version(cli_path: Path) -> str:
    completed = subprocess.run(
        [str(cli_path), "--version"],
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    text = completed.stdout + "\n" + completed.stderr
    match = re.search(r"codex-cli\s+([0-9]+(?:\.[0-9]+)+)", text)
    if completed.returncode != 0 or match is None:
        raise StructuredCallError("unable to resolve Codex CLI version")
    return match.group(1)


def _render_prompt(
    messages: list[dict[str, str]],
    *,
    function_name: str,
    function_description: str,
    max_tokens: int,
) -> str:
    sections = [
        "You are a structured generation worker. Do not inspect files or use tools.",
        (
            f"The attached output schema is the direct argument object for "
            f"`{function_name}` ({function_description}). Return that object directly, "
            "without a tool-call wrapper, Markdown, or prose."
        ),
        f"Keep the final JSON within approximately {max_tokens} tokens.",
        (
            "If an output-schema field is described as a JSON-encoded value, encode that "
            "field as valid JSON text even when a message shows the native value."
        ),
    ]
    for index, message in enumerate(messages):
        role = str(message.get("role", "unknown")).upper()
        content = str(message.get("content", ""))
        sections.append(f"MESSAGE {index + 1} [{role}]\n{content}")
    return "\n\n".join(sections)


def _sanitized_environment(codex_home: Path) -> dict[str, str]:
    environment = dict(os.environ)
    for name in list(environment):
        upper = name.upper()
        if any(marker in upper for marker in ("API_KEY", "TOKEN", "SECRET", "PASSWORD")):
            environment.pop(name, None)
    environment["CODEX_HOME"] = str(codex_home)
    return environment


def _parse_events(stdout: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        try:
            value = json.loads(line, parse_constant=_reject_json_constant)
        except ValueError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _agent_message(events: list[dict[str, Any]]) -> str:
    for event in reversed(events):
        item = event.get("item")
        if (
            event.get("type") == "item.completed"
            and isinstance(item, dict)
            and item.get("type") == "agent_message"
            and isinstance(item.get("text"), str)
        ):
            return item["text"]
    raise ValueError("Codex exec completed without an agent JSON message")


def _usage(events: list[dict[str, Any]]) -> dict[str, Any]:
    for event in reversed(events):
        if event.get("type") == "turn.completed" and isinstance(
            event.get("usage"), dict
        ):
            return dict(event["usage"])
    return {}


def _failure_detail(events: list[dict[str, Any]], stderr: str) -> str:
    for event in reversed(events):
        if event.get("type") in {"turn.failed", "error"}:
            return str(event.get("error", event.get("message", "unknown")))[:1000]
    return stderr.strip()[-1000:] or "no Codex error detail"


def _sha256_json(value: Any) -> str:
    payload = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


__all__ = [
    "CODEX_SUBSCRIPTION_POLICY_VERSION",
    "CodexSubscriptionStructuredClient",
    "DEFAULT_CODEX_MAX_ATTEMPTS",
    "DEFAULT_CODEX_MODEL",
    "DEFAULT_CODEX_REASONING_EFFORT",
]
