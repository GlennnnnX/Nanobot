from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TsSkillAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="controlled_ts_skill",
            default_answer_contract="free_form",
            default_metrics=["skill_accuracy"],
            default_failure_modes=["F2_temporal_collapse"],
            public_context_keys=("category", "metric", "ts_file"),
            public_file_suffixes=(".h5",),
        )
