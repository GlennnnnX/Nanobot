from __future__ import annotations

from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import (
    AdapterResult,
    PRIVATE_TELECOM_WAITING_NOTE,
    REQUIRED_TASK_FIELDS,
)


class PrivateTelecomAdapter:
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config["raw_path"]))
        if not raw_path.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=PRIVATE_TELECOM_WAITING_NOTE,
            )
        rows = read_jsonl(raw_path)
        for row in rows:
            if not isinstance(row, dict) or not REQUIRED_TASK_FIELDS.issubset(row):
                return AdapterResult(
                    source=source_name,
                    tasks=[],
                    skipped=True,
                    skip_reason=PRIVATE_TELECOM_WAITING_NOTE,
                )
        return AdapterResult(source=source_name, tasks=rows, skipped=False)
