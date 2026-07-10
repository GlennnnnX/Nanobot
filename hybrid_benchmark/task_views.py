from __future__ import annotations

from copy import deepcopy
import json
from typing import Any


_AGENT_FIELD_ORDER = (
    "task_id",
    "source",
    "source_item_id",
    "split",
    "track",
    "question",
    "input_files",
    "input_context",
    "metrics",
    "answer_contract",
    "expected_output_schema",
    "output_mode",
    "reporting",
)
AGENT_FIELDS = set(_AGENT_FIELD_ORDER)
AGENT_REQUIRED_FIELDS = set(_AGENT_FIELD_ORDER[:10])

_GOLD_FIELD_ORDER = (
    "task_id",
    "gold_answer",
    "gold_evidence",
    "gold_program",
    "validation",
    "provenance",
    "scoring",
)
GOLD_FIELDS = set(_GOLD_FIELD_ORDER)

_FORBIDDEN_AGENT_KEYS = {
    "validation",
    "failure_modes",
    "expected_failure_modes",
    "required_skills",
    "skill_tags",
    "scoring",
    "required_tables",
    "required_columns",
    "task_family",
    "recipe",
    "recipe_family",
    "oracle",
    "original_row",
    "join_graph",
    "task_metadata",
}


def _json_path(parts: tuple[str | int, ...]) -> str:
    path = "$"
    for part in parts:
        if isinstance(part, int):
            path += f"[{part}]"
        elif part.isidentifier():
            path += f".{part}"
        else:
            path += f"[{json.dumps(part, ensure_ascii=False)}]"
    return path


def _forbidden_agent_paths(
    value: Any,
    *,
    path: tuple[str | int, ...] = (),
) -> list[str]:
    forbidden: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = (*path, str(key))
            if str(key).startswith("gold_") or key in _FORBIDDEN_AGENT_KEYS:
                forbidden.append(_json_path(child_path))
            forbidden.extend(_forbidden_agent_paths(child, path=child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            forbidden.extend(_forbidden_agent_paths(child, path=(*path, index)))
    return forbidden


def to_agent_task(authoring_task: dict[str, Any]) -> dict[str, Any]:
    task = {
        field: deepcopy(authoring_task[field])
        for field in _AGENT_FIELD_ORDER
        if field in authoring_task
    }
    assert_agent_safe_task(task)
    return task


def to_gold_key(authoring_task: dict[str, Any]) -> dict[str, Any]:
    if "task_id" not in authoring_task:
        raise ValueError("authoring task missing task_id")
    defaults: dict[str, Any] = {
        "gold_answer": None,
        "gold_evidence": [],
        "gold_program": None,
        "validation": {},
        "provenance": {},
        "scoring": {},
    }
    gold_key = {
        field: deepcopy(authoring_task.get(field, defaults.get(field)))
        for field in _GOLD_FIELD_ORDER
    }
    assert_gold_safe_row(gold_key)
    return gold_key


def assert_agent_safe_task(task: dict[str, Any]) -> None:
    task_id = task.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("agent task task_id must be a non-empty string")
    unsafe_fields = sorted(set(task) - AGENT_FIELDS)
    if unsafe_fields:
        raise ValueError(
            f"unsafe agent task {task_id}: disallowed fields: {', '.join(unsafe_fields)}"
        )
    missing_fields = [
        field for field in _AGENT_FIELD_ORDER if field in AGENT_REQUIRED_FIELDS and field not in task
    ]
    if missing_fields:
        raise ValueError(
            f"unsafe agent task {task_id}: missing required fields: {', '.join(missing_fields)}"
        )
    for field in ("source", "source_item_id", "split", "track", "question", "answer_contract"):
        if not isinstance(task[field], str):
            raise ValueError(f"unsafe agent task {task_id}: {field} must be a string")
    if not isinstance(task["input_files"], list):
        raise ValueError(f"unsafe agent task {task_id}: input_files must be an array")
    if not all(isinstance(path, str) for path in task["input_files"]):
        raise ValueError(f"unsafe agent task {task_id}: input_files items must be strings")
    if not isinstance(task["input_context"], dict):
        raise ValueError(f"unsafe agent task {task_id}: input_context must be an object")
    if not isinstance(task["metrics"], list):
        raise ValueError(f"unsafe agent task {task_id}: metrics must be an array")
    if not all(isinstance(metric, str) for metric in task["metrics"]):
        raise ValueError(f"unsafe agent task {task_id}: metrics items must be strings")
    for field in ("expected_output_schema", "reporting"):
        if field in task and not isinstance(task[field], dict):
            raise ValueError(f"unsafe agent task {task_id}: {field} must be an object")
    if "output_mode" in task and not isinstance(task["output_mode"], str):
        raise ValueError(f"unsafe agent task {task_id}: output_mode must be a string")
    forbidden_paths = sorted(set(_forbidden_agent_paths(task)))
    if forbidden_paths:
        raise ValueError(
            f"unsafe agent task {task_id}: forbidden fields: {', '.join(forbidden_paths)}"
        )


def assert_gold_safe_row(row: dict[str, Any]) -> None:
    task_id = row.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("gold row task_id must be a non-empty string")
    unsafe_fields = sorted(set(row) - GOLD_FIELDS)
    if unsafe_fields:
        raise ValueError(
            f"unsafe gold row {task_id}: disallowed fields: {', '.join(unsafe_fields)}"
        )
    missing_fields = [field for field in _GOLD_FIELD_ORDER if field not in row]
    if missing_fields:
        raise ValueError(
            f"unsafe gold row {task_id}: missing required fields: {', '.join(missing_fields)}"
        )
    if not isinstance(row["gold_evidence"], list):
        raise ValueError(f"unsafe gold row {task_id}: gold_evidence must be an array")
    for field in ("validation", "provenance", "scoring"):
        if not isinstance(row[field], dict):
            raise ValueError(f"unsafe gold row {task_id}: {field} must be an object")


def _index_rows(rows: list[dict[str, Any]], *, side: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"{side} row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        if side == "agent":
            assert_agent_safe_task(row)
        else:
            assert_gold_safe_row(row)
        indexed[task_id] = row
    return indexed


def join_agent_gold(
    agent_tasks: list[dict[str, Any]], gold_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    agents_by_id = _index_rows(agent_tasks, side="agent")
    gold_by_id = _index_rows(gold_rows, side="gold")
    agent_ids = set(agents_by_id)
    gold_ids = set(gold_by_id)
    if agent_ids != gold_ids:
        details: list[str] = []
        missing_gold = sorted(agent_ids - gold_ids)
        unknown_gold = sorted(gold_ids - agent_ids)
        if missing_gold:
            details.append(f"missing gold={','.join(missing_gold)}")
        if unknown_gold:
            details.append(f"unknown gold={','.join(unknown_gold)}")
        raise ValueError(f"agent/gold task_id mismatch: {'; '.join(details)}")
    return [
        {**agent_task, **gold_by_id[task_id]}
        for task_id, agent_task in agents_by_id.items()
    ]
