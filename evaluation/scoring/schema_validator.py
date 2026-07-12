from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from evaluation.scoring.json_utils import strict_json_loads


@dataclass(frozen=True)
class ParseResult:
    value: Any | None
    parse_error: str | None
    raw_json_fence_violation: bool
    extracted_from: str | None


def _json_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    if value is None:
        return "null"
    return type(value).__name__


def _type_matches(value: Any, expected: str | list[str]) -> bool:
    expected_types = expected if isinstance(expected, list) else [expected]
    actual = _json_type(value)
    for expected_type in expected_types:
        if expected_type == actual:
            return True
        if expected_type == "number" and actual == "integer":
            return True
    return False


def _try_json(text: str) -> Any | None:
    try:
        return strict_json_loads(text)
    except ValueError:
        return None


def _fenced_candidates(text: str) -> list[str]:
    return re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)


def _balanced_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    for opening, closing in (("{", "}"), ("[", "]")):
        for start, char in enumerate(text):
            if char != opening:
                continue
            depth = 0
            in_string = False
            escaped = False
            for pos in range(start, len(text)):
                current = text[pos]
                if in_string:
                    if escaped:
                        escaped = False
                    elif current == "\\":
                        escaped = True
                    elif current == '"':
                        in_string = False
                    continue
                if current == '"':
                    in_string = True
                elif current == opening:
                    depth += 1
                elif current == closing:
                    depth -= 1
                    if depth == 0:
                        candidates.append(text[start : pos + 1])
                        break
    return sorted(set(candidates), key=lambda item: (text.rfind(item), len(item)), reverse=True)


def parse_answer(text: str, output_mode: str = "json") -> ParseResult:
    stripped = (text or "").strip()
    raw_value = _try_json(stripped) if stripped else None
    raw_ok = raw_value is not None
    raw_violation = output_mode == "raw_json" and not raw_ok
    if raw_ok:
        return ParseResult(raw_value, None, False, "raw")

    for candidate in [*_fenced_candidates(text), *_balanced_candidates(text)]:
        value = _try_json(candidate.strip())
        if value is not None:
            return ParseResult(value, None, raw_violation or "```" in text, "extracted")

    return ParseResult(None, "no parseable JSON object found", raw_violation, None)


def _validate(
    value: Any,
    schema: dict[str, Any],
    path: str,
    missing_required: list[str],
    wrong_types: list[str],
    extra_fields: list[str],
    other_errors: list[str],
) -> None:
    expected_type = schema.get("type")
    if expected_type and not _type_matches(value, expected_type):
        wrong_types.append(path.strip("$.") or "$")
        return

    if "enum" in schema and value not in schema["enum"]:
        other_errors.append(f"{path}: expected one of {schema['enum']}, got {value!r}")

    actual_type = _json_type(value)
    if actual_type in {"number", "integer"}:
        if "minimum" in schema and value < schema["minimum"]:
            other_errors.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            other_errors.append(f"{path}: above maximum {schema['maximum']}")

    if actual_type == "object":
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                missing_required.append(f"{path}.{key}".strip("$."))
        if schema.get("additionalProperties") is False:
            for key in sorted(set(value) - set(properties)):
                extra_fields.append(f"{path}.{key}".strip("$."))
        for key, child_schema in properties.items():
            if key in value:
                _validate(
                    value[key],
                    child_schema,
                    f"{path}.{key}",
                    missing_required,
                    wrong_types,
                    extra_fields,
                    other_errors,
                )

    if actual_type == "array" and "items" in schema:
        for index, item in enumerate(value):
            _validate(
                item,
                schema["items"],
                f"{path}[{index}]",
                missing_required,
                wrong_types,
                extra_fields,
                other_errors,
            )


def validate_output_schema(
    text: str,
    schema: dict[str, Any] | None,
    output_mode: str = "json",
) -> dict[str, Any]:
    if not schema:
        return {
            "schema_pass": True,
            "missing_required_keys": [],
            "wrong_type_fields": [],
            "extra_fields": [],
            "parse_error": None,
            "raw_json_fence_violation": False,
            "other_errors": [],
        }

    parsed = parse_answer(text, output_mode=output_mode)
    missing_required: list[str] = []
    wrong_types: list[str] = []
    extra_fields: list[str] = []
    other_errors: list[str] = []
    if parsed.value is not None:
        _validate(parsed.value, schema, "$", missing_required, wrong_types, extra_fields, other_errors)
    schema_pass = (
        parsed.value is not None
        and not parsed.raw_json_fence_violation
        and not missing_required
        and not wrong_types
        and not extra_fields
        and not other_errors
    )
    return {
        "schema_pass": schema_pass,
        "missing_required_keys": missing_required,
        "wrong_type_fields": wrong_types,
        "extra_fields": extra_fields,
        "parse_error": parsed.parse_error,
        "raw_json_fence_violation": parsed.raw_json_fence_violation,
        "other_errors": other_errors,
    }
