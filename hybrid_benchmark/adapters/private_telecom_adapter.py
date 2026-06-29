from __future__ import annotations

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
        for row in rows:
            if not isinstance(row, dict) or not REQUIRED_TASK_FIELDS.issubset(row):
                return _skip(source_name)
            if validate_task(row, base_dir=root):
                return _skip(source_name)
        return AdapterResult(source=source_name, tasks=rows, skipped=False)
