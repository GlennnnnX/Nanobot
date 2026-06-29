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


def _skip(source_name: str) -> AdapterResult:
    return AdapterResult(
        source=source_name,
        tasks=[],
        skipped=True,
        skip_reason=PRIVATE_TELECOM_WAITING_NOTE,
    )


class PrivateTelecomAdapter:
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config["raw_path"]))
        if not raw_path.exists():
            return _skip(source_name)
        rows = read_jsonl(raw_path)
        if not rows:
            return _skip(source_name)
        for row in rows:
            if not isinstance(row, dict) or not REQUIRED_TASK_FIELDS.issubset(row):
                return _skip(source_name)
            if validate_task(row, base_dir=root):
                return _skip(source_name)
        return AdapterResult(source=source_name, tasks=rows, skipped=False)
