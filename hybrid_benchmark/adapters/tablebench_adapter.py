from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TableBenchAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="table_protocol",
            default_answer_contract="free_form",
            default_metrics=["exact_match"],
            default_failure_modes=["F1_table_misunderstanding"],
            public_context_keys=("table",),
            public_file_suffixes=(".csv",),
        )
