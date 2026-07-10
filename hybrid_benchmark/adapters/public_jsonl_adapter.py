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


DEFAULT_EVIDENCE_KEYS = ("root_cause_window", "effect_window", "driver_ranking")


def _project_public_context(
    row: dict[str, Any],
    allowed_keys: tuple[str, ...],
) -> dict[str, Any]:
    raw_context = row.get("input_context", {})
    if not isinstance(raw_context, dict):
        raise ValueError("public input_context must be an object")
    context: dict[str, Any] = {}
    for key in allowed_keys:
        if key in raw_context:
            context[key] = deepcopy(raw_context[key])
        elif key in row:
            context[key] = deepcopy(row[key])
    return context


def _project_public_files(
    row: dict[str, Any],
    allowed_names: tuple[str, ...],
    allowed_suffixes: tuple[str, ...],
) -> list[str]:
    files: list[str] = []
    for raw_path in _as_list(row.get("input_files")):
        path = str(raw_path)
        name = Path(path).name
        if name in allowed_names or any(name.endswith(suffix) for suffix in allowed_suffixes):
            files.append(path)
    return files


class PublicJsonlAdapter:
    def __init__(
        self,
        *,
        track: str,
        default_answer_contract: str,
        default_metrics: list[str],
        default_failure_modes: list[str],
        external_evaluator_pending: bool = False,
        public_context_keys: tuple[str, ...] = (),
        public_file_names: tuple[str, ...] = (),
        public_file_suffixes: tuple[str, ...] = (),
    ) -> None:
        self.track = track
        self.default_answer_contract = default_answer_contract
        self.default_metrics = default_metrics
        self.default_failure_modes = default_failure_modes
        self.external_evaluator_pending = external_evaluator_pending
        self.public_context_keys = public_context_keys
        self.public_file_names = public_file_names
        self.public_file_suffixes = public_file_suffixes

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
        if "id" in row:
            source_item_id = str(row["id"])
        elif "source_item_id" in row:
            source_item_id = str(row["source_item_id"])
        else:
            source_item_id = str(index)
        if "skill_tags" in row:
            skill_tags = _as_list(row["skill_tags"])
        else:
            skill_tags = _as_list(row.get("skills"))
        single_skill = row.get("skill") or row.get("category") or row.get("template")
        if single_skill and single_skill not in skill_tags:
            skill_tags = [*skill_tags, str(single_skill)]
        input_context = _project_public_context(row, self.public_context_keys)
        if "gold_evidence" in row:
            gold_evidence_value = row["gold_evidence"]
        elif "evidence" in row:
            gold_evidence_value = row["evidence"]
        else:
            gold_evidence_value = [
                {"field": key, "value": deepcopy(row[key])}
                for key in DEFAULT_EVIDENCE_KEYS
                if key in row
            ]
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
            "input_files": _project_public_files(
                row,
                self.public_file_names,
                self.public_file_suffixes,
            ),
            "input_context": input_context,
            "gold_answer": deepcopy(row.get("gold_answer", row.get("answer", row.get("gold_sql")))),
            "gold_evidence": deepcopy(_as_list(gold_evidence_value)),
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
