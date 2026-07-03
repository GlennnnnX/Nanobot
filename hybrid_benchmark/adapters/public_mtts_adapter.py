from __future__ import annotations

from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import AdapterResult, REQUIRED_TASK_FIELDS
from hybrid_benchmark.validation import validate_task


PUBLIC_MTTS_WAITING_NOTE = (
    "public_mtts benchmark not available yet; "
    "run public_mtts_generator.generate_tasks after staging M5/Favorita files."
)


class PublicMttsAdapter:
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config.get("raw_path", "")))
        if not raw_path.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=PUBLIC_MTTS_WAITING_NOTE,
            )
        try:
            rows = read_jsonl(raw_path)
        except ValueError:
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=PUBLIC_MTTS_WAITING_NOTE,
            )
        if not rows:
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=PUBLIC_MTTS_WAITING_NOTE,
            )
        tasks = []
        for row in rows:
            if not isinstance(row, dict) or not REQUIRED_TASK_FIELDS.issubset(row):
                return AdapterResult(
                    source=source_name,
                    tasks=[],
                    skipped=True,
                    skip_reason=PUBLIC_MTTS_WAITING_NOTE,
                )
            if validate_task(row, base_dir=root):
                return AdapterResult(
                    source=source_name,
                    tasks=[],
                    skipped=True,
                    skip_reason=PUBLIC_MTTS_WAITING_NOTE,
                )
            tasks.append(row)
        return AdapterResult(source=source_name, tasks=tasks, skipped=False)
