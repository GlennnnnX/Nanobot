from __future__ import annotations

from copy import deepcopy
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
    return {
        field: deepcopy(authoring_task.get(field, defaults.get(field)))
        for field in _GOLD_FIELD_ORDER
    }


def assert_agent_safe_task(task: dict[str, Any]) -> None:
    task_id = task.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("agent task missing task_id")
    unsafe_fields = sorted(set(task) - AGENT_FIELDS)
    if unsafe_fields:
        raise ValueError(
            f"unsafe agent task {task_id}: disallowed fields: {', '.join(unsafe_fields)}"
        )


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
            unexpected = sorted(set(row) - GOLD_FIELDS)
            if unexpected:
                raise ValueError(
                    f"unsafe gold row {task_id}: disallowed fields: {', '.join(unexpected)}"
                )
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
