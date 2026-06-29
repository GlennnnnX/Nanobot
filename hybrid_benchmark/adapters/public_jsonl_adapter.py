from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import AdapterResult


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    return [value]


def _value_or_default(row: dict[str, Any], key: str, default: Any) -> Any:
    return row[key] if key in row else default


class PublicJsonlAdapter:
    def __init__(
        self,
        *,
        track: str,
        default_answer_contract: str,
        default_metrics: list[str],
        default_failure_modes: list[str],
        external_evaluator_pending: bool = False,
    ) -> None:
        self.track = track
        self.default_answer_contract = default_answer_contract
        self.default_metrics = default_metrics
        self.default_failure_modes = default_failure_modes
        self.external_evaluator_pending = external_evaluator_pending

    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config["raw_path"]))
        if not raw_path.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=f"source path not found: {raw_path}",
            )
        source_file = raw_path if raw_path.is_file() else raw_path / "tasks.jsonl"
        if not source_file.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=f"source path not found: {source_file}",
            )
        rows = read_jsonl(source_file)
        sample_limit = config.get("sample_limit")
        if isinstance(sample_limit, int):
            rows = rows[:sample_limit]
        tasks = [
            self._normalize_row(row, source_name=source_name, config=config, index=index)
            for index, row in enumerate(rows, start=1)
        ]
        return AdapterResult(source=source_name, tasks=tasks, skipped=False)

    def _normalize_row(
        self,
        row: dict[str, Any],
        *,
        source_name: str,
        config: dict[str, Any],
        index: int,
    ) -> dict[str, Any]:
        source_item_id = str(row.get("id") or row.get("source_item_id") or index)
        if "skill_tags" in row:
            skill_tags = _as_list(row["skill_tags"])
        else:
            skill_tags = _as_list(row.get("skills"))
        single_skill = row.get("skill") or row.get("category") or row.get("template")
        if single_skill and single_skill not in skill_tags:
            skill_tags = [*skill_tags, str(single_skill)]
        input_context_value = row.get("input_context")
        if input_context_value is None:
            input_context_value = {"raw": row.get("context", {})}
        validation = deepcopy(dict(row.get("validation") or {}))
        if self.external_evaluator_pending:
            validation["external_evaluator_pending"] = True
        failure_modes_value = _value_or_default(row, "failure_modes", self.default_failure_modes)
        metrics_value = _value_or_default(row, "metrics", self.default_metrics)
        return {
            "task_id": f"{source_name}:{source_item_id}",
            "source": source_name,
            "source_item_id": source_item_id,
            "split": str(config.get("split", row.get("split", "test"))),
            "track": self.track,
            "question": str(row.get("question") or row.get("prompt") or row.get("goal") or ""),
            "input_files": [str(path) for path in _as_list(row.get("input_files"))],
            "input_context": deepcopy(dict(input_context_value)),
            "gold_answer": deepcopy(row.get("gold_answer", row.get("answer", row.get("gold_sql")))),
            "gold_evidence": deepcopy(_as_list(row.get("gold_evidence", row.get("evidence")))),
            "gold_program": deepcopy(row.get("gold_program", row.get("program", row.get("gold_sql")))),
            "skill_tags": [str(tag) for tag in skill_tags],
            "failure_modes": [str(mode) for mode in _as_list(failure_modes_value)],
            "metrics": [str(metric) for metric in _as_list(metrics_value)],
            "answer_contract": str(row.get("answer_contract") or self.default_answer_contract),
            "validation": validation,
            "provenance": {
                "source_path": str(config["raw_path"]),
                "license_note": str(config.get("license_note", "")),
                "original_row": deepcopy(row),
            },
        }
