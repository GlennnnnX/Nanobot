from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class PetShopAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="industrial_diagnosis",
            default_answer_contract="ranked_list",
            default_metrics=["topk_driver_accuracy"],
            default_failure_modes=["F10_causal_overclaim"],
            public_context_keys=("scenario", "split", "issue", "target"),
            public_file_names=("metrics.csv", "graph.csv"),
        )
