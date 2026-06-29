#!/usr/bin/env python3
"""Validate Nanobot probe outputs against a JSON Schema subset."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def parse_json(text: str) -> Any | None:
    try:
        return json.loads(text)
    except Exception:
        return None


def fenced_json_candidates(text: str) -> list[str]:
    return re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.I | re.S)


def balanced_json_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    starts = [i for i, ch in enumerate(text) if ch == "{"]
    for start in starts:
        depth = 0
        in_string = False
        escaped = False
        for pos in range(start, len(text)):
            ch = text[pos]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : pos + 1])
                    break
    # Prefer later, larger objects because Nanobot often prints setup chatter first.
    return sorted(set(candidates), key=lambda item: (text.rfind(item), len(item)), reverse=True)


def type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    if value is None:
        return "null"
    return type(value).__name__


def validate_schema(value: Any, schema: dict[str, Any], path: str = "$") -> list[str]:
    errors: list[str] = []
    expected_type = schema.get("type")
    if expected_type and type_name(value) != expected_type:
        return [f"{path}: expected {expected_type}, got {type_name(value)}"]

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: expected one of {schema['enum']}, got {value!r}")

    if type_name(value) == "number":
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above maximum {schema['maximum']}")

    if type_name(value) == "object":
        required = schema.get("required", [])
        for key in required:
            if key not in value:
                errors.append(f"{path}: missing required key {key}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = sorted(set(value) - set(properties))
            for key in extra:
                errors.append(f"{path}: unexpected key {key}")
        for key, child_schema in properties.items():
            if key in value:
                errors.extend(validate_schema(value[key], child_schema, f"{path}.{key}"))

    if type_name(value) == "array" and "items" in schema:
        for i, item in enumerate(value):
            errors.extend(validate_schema(item, schema["items"], f"{path}[{i}]"))

    return errors


def classify_stdout(stdout: str, schema: dict[str, Any]) -> dict[str, Any]:
    stripped = stdout.strip()
    raw_value = parse_json(stripped)
    raw_errors = validate_schema(raw_value, schema) if raw_value is not None else ["raw stdout is not JSON"]

    candidate_texts = []
    candidate_texts.extend(fenced_json_candidates(stdout))
    candidate_texts.extend(balanced_json_candidates(stdout))

    parsed_candidates = []
    for candidate in candidate_texts:
        value = parse_json(candidate.strip())
        if value is not None:
            errors = validate_schema(value, schema)
            parsed_candidates.append((value, errors, candidate))

    valid_candidates = [item for item in parsed_candidates if not item[1]]
    best_errors = parsed_candidates[0][1] if parsed_candidates else ["no parseable JSON object found"]
    best_value = parsed_candidates[0][0] if parsed_candidates else None
    return {
        "raw_json": raw_value is not None,
        "raw_schema_valid": raw_value is not None and not raw_errors,
        "has_markdown_fence": "```" in stdout,
        "parseable_candidates": len(parsed_candidates),
        "extracted_schema_valid": bool(valid_candidates),
        "best_errors": [] if valid_candidates else best_errors[:5],
        "best_task_id": best_value.get("task_id") if isinstance(best_value, dict) else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    rows = load_jsonl(args.results)
    schema = json.loads(args.schema.read_text(encoding="utf-8"))

    classified = []
    for row in rows:
        cls = classify_stdout(row.get("stdout", ""), schema)
        classified.append((row, cls))

    total = len(classified)
    raw_valid = sum(1 for _, cls in classified if cls["raw_schema_valid"])
    extracted_valid = sum(1 for _, cls in classified if cls["extracted_schema_valid"])
    markdown_fence = sum(1 for _, cls in classified if cls["has_markdown_fence"])

    lines = [
        "# Schema Contract Validation",
        "",
        f"- results: `{args.results}`",
        f"- schema: `{args.schema}`",
        f"- cases: {total}",
        f"- raw stdout schema-valid JSON: {raw_valid}/{total}",
        f"- extracted schema-valid JSON: {extracted_valid}/{total}",
        f"- outputs containing markdown fences: {markdown_fence}/{total}",
        "",
        "## Case Notes",
        "",
    ]
    for row, cls in classified:
        status = "schema_pass" if cls["extracted_schema_valid"] else "schema_fail"
        raw = "raw_pass" if cls["raw_schema_valid"] else "raw_fail"
        lines.append(
            f"- `{row['id']}` {status} {raw} "
            f"candidates={cls['parseable_candidates']} fence={cls['has_markdown_fence']} "
            f"errors={'; '.join(cls['best_errors']) if cls['best_errors'] else 'none'}"
        )

    report = "\n".join(lines) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
