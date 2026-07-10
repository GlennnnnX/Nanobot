from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class BirdInteractAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="interactive_db",
            default_answer_contract="sql",
            default_metrics=["execution_accuracy"],
            default_failure_modes=["F16_multi_file_join_failure"],
            external_evaluator_pending=True,
            public_context_keys=("selected_database", "runner_contract"),
            public_file_suffixes=(
                "_schema.txt",
                "_kb.jsonl",
                "_column_meaning_base.json",
            ),
        )
