from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TimeSeriesExamAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="ts_exam",
            default_answer_contract="free_form",
            default_metrics=["category_accuracy"],
            default_failure_modes=["F10_causal_overclaim"],
        )
