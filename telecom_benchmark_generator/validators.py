from __future__ import annotations

from typing import Any


REQUIRED_ITEM_KEYS = {
    "id",
    "source",
    "track",
    "task_family",
    "question",
    "data_files",
    "required_skills",
    "expected_failure_modes",
    "difficulty",
    "gold_answer",
    "gold_program",
    "gold_evidence",
    "expected_output_schema",
    "scoring",
    "metadata",
}


def validate_gold_answer(gold_answer: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(gold_answer, dict):
        return ["gold_answer must be an object"]
    for key in schema.get("required", []):
        if key not in gold_answer:
            errors.append(f"gold_answer missing required key: {key}")
    return errors


def validate_benchmark_item(item: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    missing = sorted(REQUIRED_ITEM_KEYS - set(item))
    if missing:
        errors.append(f"item missing required keys: {missing}")
        return errors

    if item["source"] != "private_telecom":
        errors.append("source must be private_telecom")
    if item["track"] != "private_telecom":
        errors.append("track must be private_telecom")
    if item["difficulty"] not in {"medium", "hard", "stress"}:
        errors.append("difficulty must be medium, hard, or stress")
    if not item["question"]:
        errors.append("question must be non-empty")
    if not item["data_files"]:
        errors.append("data_files must be non-empty")
    if not item["required_skills"]:
        errors.append("required_skills must be non-empty")
    if not item["expected_failure_modes"]:
        errors.append("expected_failure_modes must be non-empty")
    if "operations" not in item["gold_program"]:
        errors.append("gold_program must include operations")

    evidence = item["gold_evidence"]
    for key in ["tables", "columns", "time_windows"]:
        if not evidence.get(key):
            errors.append(f"gold_evidence.{key} must be non-empty")
    if item["metadata"].get("requires_abstention") and not evidence.get("abstention_reason"):
        errors.append("abstention item must include abstention_reason")
    if not item["expected_output_schema"].get("required"):
        errors.append("expected_output_schema.required must be non-empty")
    errors.extend(validate_gold_answer(item["gold_answer"], item["expected_output_schema"]))
    return errors
