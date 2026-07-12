from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class ExathlonAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="industrial_diagnosis",
            default_answer_contract="interval",
            default_metrics=["boundary_iou"],
            default_failure_modes=["F24_long_horizon_truncation"],
            public_context_keys=(
                "trace_name",
                "trace_type",
                "anomaly_type",
                "anomaly_details",
            ),
        )
