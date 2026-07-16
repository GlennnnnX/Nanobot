from __future__ import annotations

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


DEFAULT_MAX_ATTEMPTS = 5
OPENAI_COMPATIBLE_POLICY_VERSION = "openai_compatible_tool_auto_retry_v2"


@dataclass(frozen=True)
class StructuredCall:
    arguments: dict[str, Any]
    request_sha256: str
    response_sha256: str
    model: str
    usage: dict[str, Any]
    attempts: int
    duration_seconds: float


class StructuredCallError(RuntimeError):
    pass


class OpenAICompatibleStructuredClient:
    def __init__(self, *, provider: str = "volcengine", timeout_seconds: int = 180) -> None:
        if provider == "volcengine":
            self.base_url = os.environ["VOLCENGINE_API_URL"].rstrip("/")
            self.api_key = os.environ["VOLCENGINE_API_KEY"]
            self.model = os.environ["VOLCENGINE_MODEL"]
            self.request_controls = {"thinking": {"type": "disabled"}}
        elif provider == "dashscope":
            self.base_url = os.environ["OPENAI_BASE_URL"].rstrip("/")
            self.api_key = os.environ["OPENAI_API_KEY"]
            self.model = os.environ["OPENAI_MODEL"]
            self.request_controls = {"enable_thinking": False}
        else:
            raise ValueError(f"unsupported structured provider: {provider}")
        self.provider = provider
        self.timeout_seconds = timeout_seconds
        self.max_attempts = DEFAULT_MAX_ATTEMPTS

    def manifest_metadata(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "provider_endpoint_sha256": hashlib.sha256(
                self.base_url.encode("utf-8")
            ).hexdigest(),
            "model": self.model,
            "structured_client_policy_version": OPENAI_COMPATIBLE_POLICY_VERSION,
            "request_controls_sha256": hashlib.sha256(
                _canonical_bytes(self.request_controls)
            ).hexdigest(),
            "llm_max_attempts": self.max_attempts,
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
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> StructuredCall:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": function_name,
                        "description": function_description,
                        "parameters": parameters_schema,
                    },
                }
            ],
            # Volcengine Coding Plan accepts tools but rejects named/required
            # tool_choice objects. With exactly one tool, `auto` plus the prompt
            # remains deterministic enough; local closed-schema validation is
            # still authoritative.
            "tool_choice": "auto",
            **self.request_controls,
        }
        request_bytes = _canonical_bytes(payload)
        request_hash = hashlib.sha256(request_bytes).hexdigest()
        started = time.monotonic()
        last_error: Exception | None = None
        last_error_detail = ""
        for attempt in range(1, max_attempts + 1):
            request = urllib.request.Request(
                self.base_url + "/chat/completions",
                data=request_bytes,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    response_bytes = response.read()
                parsed = json.loads(
                    response_bytes.decode("utf-8"),
                    parse_constant=_reject_json_constant,
                )
                arguments = _extract_arguments(parsed, function_name)
                return StructuredCall(
                    arguments=arguments,
                    request_sha256=request_hash,
                    response_sha256=hashlib.sha256(response_bytes).hexdigest(),
                    model=str(parsed.get("model", self.model)),
                    usage=dict(parsed.get("usage") or {}),
                    attempts=attempt,
                    duration_seconds=round(time.monotonic() - started, 6),
                )
            except urllib.error.HTTPError as exc:
                last_error = exc
                status = exc.code
                last_error_detail = _http_error_detail(exc)
                if attempt == max_attempts or status not in {408, 409, 429, 500, 502, 503, 504}:
                    break
                time.sleep((2 ** attempt) + random.Random(request_hash + str(attempt)).random())
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = exc
                last_error_detail = str(getattr(exc, "reason", exc))[:300]
                if attempt == max_attempts:
                    break
                time.sleep((2 ** attempt) + random.Random(request_hash + str(attempt)).random())
            except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
                last_error = exc
                last_error_detail = f"invalid structured response: {str(exc)[:300]}"
                if attempt == max_attempts:
                    break
                time.sleep((2 ** attempt) + random.Random(request_hash + str(attempt)).random())
        raise StructuredCallError(
            f"structured request failed after {max_attempts} attempts: "
            f"{type(last_error).__name__}: {last_error_detail or 'no detail'}"
        ) from last_error


def _extract_arguments(response: dict[str, Any], function_name: str) -> dict[str, Any]:
    message = response["choices"][0]["message"]
    for tool_call in message.get("tool_calls") or []:
        function = tool_call.get("function") or {}
        if function.get("name") != function_name:
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            arguments = json.loads(arguments, parse_constant=_reject_json_constant)
        if not isinstance(arguments, dict):
            raise TypeError("function arguments must be an object")
        return arguments
    content = message.get("content")
    if isinstance(content, str):
        stripped = content.strip()
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            stripped = "\n".join(lines[1:-1])
        parsed = json.loads(stripped, parse_constant=_reject_json_constant)
        if isinstance(parsed, dict):
            return parsed
    raise KeyError(f"missing required tool call: {function_name}")


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _http_error_detail(error: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(error.read().decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
        return f"HTTP {error.code}"
    if not isinstance(payload, dict):
        return f"HTTP {error.code}"
    body = payload.get("error", payload)
    if isinstance(body, dict):
        code = str(body.get("code", ""))[:120]
        message = str(body.get("message", ""))[:300]
        return f"HTTP {error.code} code={code} message={message}".strip()
    return f"HTTP {error.code}"


__all__ = [
    "DEFAULT_MAX_ATTEMPTS",
    "OPENAI_COMPATIBLE_POLICY_VERSION",
    "OpenAICompatibleStructuredClient",
    "StructuredCall",
    "StructuredCallError",
]
