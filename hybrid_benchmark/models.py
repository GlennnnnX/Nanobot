from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


PRIVATE_TELECOM_WAITING_NOTE = (
    "private_telecom benchmark not available yet; "
    "waiting for telecom_profiler + program-first generator."
)

TRACKS = {
    "controlled_ts_skill",
    "ts_exam",
    "table_protocol",
    "interactive_db",
    "industrial_diagnosis",
    "business_multi_table_ts",
    "private_telecom",
}

ANSWER_CONTRACTS = {
    "free_form",
    "numeric",
    "sql",
    "interval",
    "ranked_list",
    "raw_json",
}

REQUIRED_TASK_FIELDS = {
    "task_id",
    "source",
    "source_item_id",
    "split",
    "track",
    "question",
    "input_files",
    "input_context",
    "gold_answer",
    "gold_evidence",
    "gold_program",
    "skill_tags",
    "failure_modes",
    "metrics",
    "answer_contract",
    "validation",
    "provenance",
}


@dataclass(frozen=True)
class AdapterResult:
    source: str
    tasks: list[dict[str, Any]] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    canonical_path: Path | None = None
