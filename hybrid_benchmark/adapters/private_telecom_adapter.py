from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import (
    AdapterResult,
    PRIVATE_TELECOM_WAITING_NOTE,
    REQUIRED_TASK_FIELDS,
)
from hybrid_benchmark.validation import validate_task


PRIVATE_TELECOM_RAW_PATH = "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"


def _skip(source_name: str) -> AdapterResult:
    return AdapterResult(
        source=source_name,
        tasks=[],
        skipped=True,
        skip_reason=PRIVATE_TELECOM_WAITING_NOTE,
    )


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _is_canonical_task(row: dict[str, Any]) -> bool:
    return REQUIRED_TASK_FIELDS.issubset(row)


def _is_generator_row(row: dict[str, Any]) -> bool:
    required = {
        "id",
        "source",
        "track",
        "task_family",
        "question",
        "data_files",
        "required_skills",
        "expected_failure_modes",
        "gold_answer",
        "gold_program",
        "gold_evidence",
    }
    return required.issubset(row) and row.get("source") == "private_telecom"


def _normalize_generator_row(
    row: dict[str, Any],
    *,
    source_name: str,
    split: str,
    raw_path: str,
    index: int,
) -> dict[str, Any]:
    source_item_id = str(row.get("id") or f"{index:04d}")
    skills = [str(skill) for skill in _as_list(row.get("required_skills"))]
    failure_modes = [str(mode) for mode in _as_list(row.get("expected_failure_modes"))]
    scoring = deepcopy(row.get("scoring") or {})
    metrics = [str(scoring.get("method") or "schema_and_evidence")]
    expected_schema = deepcopy(row.get("expected_output_schema"))
    task = {
        "id": source_item_id,
        "task_id": f"{source_name}:{source_item_id}",
        "source": source_name,
        "source_item_id": source_item_id,
        "split": split,
        "track": str(row.get("track") or "private_telecom"),
        "question": str(row.get("question") or ""),
        "input_files": [str(path) for path in _as_list(row.get("data_files"))],
        "input_context": {
            "source": "telecom_benchmark_generator",
        },
        "gold_answer": deepcopy(row.get("gold_answer")),
        "gold_evidence": _as_list(deepcopy(row.get("gold_evidence"))),
        "gold_program": deepcopy(row.get("gold_program")),
        "skill_tags": skills,
        "failure_modes": failure_modes,
        "metrics": metrics,
        "answer_contract": "raw_json" if expected_schema else "free_form",
        "validation": {"scoring": scoring},
        "provenance": {
            "source_path": raw_path,
            "generator_id": source_item_id,
        },
        "data_files": [str(path) for path in _as_list(row.get("data_files"))],
        "required_skills": skills,
        "expected_failure_modes": failure_modes,
        "expected_output_schema": expected_schema,
        "output_mode": "raw_json" if expected_schema else "json",
        "task_family": row.get("task_family"),
        "difficulty": row.get("difficulty"),
        "metadata": deepcopy(row.get("metadata") or {}),
        "scoring": scoring,
    }
    if expected_schema is None:
        task.pop("expected_output_schema")
    return task


class PrivateTelecomAdapter:
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        configured_path = str(config.get("raw_path", ""))
        if Path(configured_path).as_posix() != PRIVATE_TELECOM_RAW_PATH:
            return _skip(source_name)
        raw_path = resolve_under(root, PRIVATE_TELECOM_RAW_PATH)
        if not raw_path.exists():
            return _skip(source_name)
        try:
            rows = read_jsonl(raw_path)
        except ValueError:
            return _skip(source_name)
        if not rows:
            return _skip(source_name)
        tasks: list[dict[str, Any]] = []
        split = str(config.get("split", "custom"))
        for index, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                return _skip(source_name)
            if _is_canonical_task(row):
                task = deepcopy(row)
                input_context = task.get("input_context")
                if isinstance(input_context, dict):
                    input_context.pop("task_family", None)
            elif _is_generator_row(row):
                task = _normalize_generator_row(
                    row,
                    source_name=source_name,
                    split=split,
                    raw_path=PRIVATE_TELECOM_RAW_PATH,
                    index=index,
                )
            else:
                return _skip(source_name)
            if validate_task(task, base_dir=root):
                return _skip(source_name)
            tasks.append(task)
        return AdapterResult(source=source_name, tasks=tasks, skipped=False)
