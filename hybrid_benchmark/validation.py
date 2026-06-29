from __future__ import annotations

from os import fspath
from pathlib import Path
from typing import Any

from .models import ANSWER_CONTRACTS, REQUIRED_TASK_FIELDS, TRACKS


def validate_task(task: dict[str, Any], base_dir: Path | None = None) -> list[str]:
    errors: list[str] = []
    missing = sorted(REQUIRED_TASK_FIELDS - set(task))
    if missing:
        errors.append(f"missing required fields: {', '.join(missing)}")
        return errors

    for field_name in ("task_id", "source", "source_item_id", "split", "question"):
        if not isinstance(task[field_name], str):
            errors.append(f"{field_name} must be a string")
    if not isinstance(task["input_context"], dict):
        errors.append("input_context must be an object")
    if not isinstance(task["gold_evidence"], list):
        errors.append("gold_evidence must be a list")

    track = task["track"]
    if not isinstance(track, str):
        errors.append("track must be a string")
    elif track not in TRACKS:
        errors.append(f"track must be one of {sorted(TRACKS)}, got {track!r}")

    answer_contract = task["answer_contract"]
    if not isinstance(answer_contract, str):
        errors.append("answer_contract must be a string")
    elif answer_contract not in ANSWER_CONTRACTS:
        errors.append(
            f"answer_contract must be one of {sorted(ANSWER_CONTRACTS)}, "
            f"got {answer_contract!r}"
        )
    if not isinstance(task["input_files"], list):
        errors.append("input_files must be a list")
    else:
        for raw_path in task["input_files"]:
            try:
                path_value = fspath(raw_path)
            except TypeError:
                errors.append(f"input file path must be a string or Path: {raw_path!r}")
                continue
            if not isinstance(path_value, str):
                errors.append(f"input file path must be a string or Path: {raw_path!r}")
                continue
            candidate = Path(path_value)
            if not candidate.is_absolute() and base_dir is not None:
                candidate = base_dir / candidate
            if not candidate.exists():
                errors.append(f"input file does not exist: {raw_path}")
    if not isinstance(task["skill_tags"], list):
        errors.append("skill_tags must be a list")
    if not isinstance(task["failure_modes"], list):
        errors.append("failure_modes must be a list")
    if not isinstance(task["metrics"], list):
        errors.append("metrics must be a list")
    if not isinstance(task["validation"], dict):
        errors.append("validation must be an object")
    if not isinstance(task["provenance"], dict):
        errors.append("provenance must be an object")
    return errors


def validate_tasks(tasks: list[dict[str, Any]], base_dir: Path | None = None) -> dict[str, list[str]]:
    failures: dict[str, list[str]] = {}
    for index, task in enumerate(tasks, start=1):
        task_id = str(task.get("task_id", f"row-{index}"))
        errors = validate_task(task, base_dir=base_dir)
        if errors:
            failures[task_id] = errors
    return failures


def merge_tasks(task_groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in task_groups:
        for task in group:
            task_id = task["task_id"]
            if task_id in seen:
                raise ValueError(f"duplicate task_id: {task_id}")
            seen.add(task_id)
            merged.append(task)
    return merged
