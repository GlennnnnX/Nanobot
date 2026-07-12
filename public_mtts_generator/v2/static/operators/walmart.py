from __future__ import annotations

from typing import Any, Mapping

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    OperatorMetadata,
    TemporalAxis,
)
from public_mtts_generator.v2.static.datasets.walmart import (
    TABLE_ROLES,
    WalmartAdapter,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)


WALMART_MARKDOWN_DELAYED_REBOUND = "walmart_markdown_delayed_rebound_cascade"

WALMART_MARKDOWN_DELAYED_REBOUND_METADATA = OperatorMetadata(
    family=WALMART_MARKDOWN_DELAYED_REBOUND,
    dataset="walmart",
    version="2.1.0",
    required_table_roles=TABLE_ROLES,
    join_edges=(
        JoinEdge("features", "stores", ("Store",)),
        JoinEdge("train", "features", ("Store", "Date")),
    ),
    temporal_axes=(
        TemporalAxis("train", "Date", "week", "date_only"),
        TemporalAxis("features", "Date", "week", "date_only"),
    ),
    operator_dag=(
        "read_source_shaped_tables_as_exact_text",
        "join_features_to_store_size",
        "self_join_features_at_t_minus_28_days",
        "construct_complete_stage1_candidate_relation",
        "apply_stage1_support_and_margin_gates",
        "freeze_stage1_store_date_winner",
        "join_train_sales_on_store_and_date",
        "construct_four_week_department_relation_for_every_stage1_key",
        "apply_selected_stage1_department_support_gate",
        "rank_delayed_mean_rebound",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "stage1_candidate_count",
        "stage1_store_count",
        "stage1_date_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_winner_inputs",
        "stage1_winner_markdown_intensity_delta",
        "stage1_winner_margin",
        "stage2_complete_department_count",
        "stage2_winner_key",
        "stage2_runner_up_key",
        "stage2_winner_inputs",
        "stage2_winner_margin",
        "stage_relations_sha256",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": ["event_date", "store", "dept", "delayed_rebound"],
        "properties": {
            "event_date": {"type": "string"},
            "store": {"type": "integer"},
            "dept": {"type": "integer"},
            "delayed_rebound": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(30, 10.0, 10, 8),
    date_shift_days=364,
)


def walmart_question(
    operator_family: str,
    context: Mapping[str, Any],
) -> str:
    if operator_family != WALMART_MARKDOWN_DELAYED_REBOUND:
        raise ValueError(f"unknown Walmart operator family: {operator_family}")
    return f"""Use exactly the three source-shaped CSV tables train.csv, features.csv, and stores.csv and no pre-joined cache. Read money fields as exact source text. You may convert valid values to integer cents for exact arithmetic, but internal cents or mills must not change the displayed units: the Stage-1 score and its 10.0 margin use the displayed derived-intensity scale, while the Stage-2 formula, its 500.0 margin, and the returned delayed_rebound use original source currency units. Search only the half-open event window [{context["window_start"]}, {context["window_end"]}). For each Store,Date, make an exact t-28d feature self-join and join stores to obtain Size. Require all ten current/prior MarkDown1..5 cells to be finite, non-null, and non-negative; do not zero-fill missing markdowns. Define markdown_total(t) as the sum of MarkDown1..5 and markdown_intensity_delta = 1000 * (markdown_total(t) - markdown_total(t-28d)) / Size. Use half-even rounding to 12 decimals for the Stage-1 rank. Construct the complete Stage-1 candidate relation before ranking. Require at least 30 store-weeks, 10 distinct stores, and 8 distinct dates. Rank Stage 1 by markdown_intensity_delta DESC, Date ASC, Store ASC. The Stage-1 winner must be positive and its top-two margin must be at least 10.0. Freeze the Stage-1 Store,Date winner before selecting any department. For every department at that frozen key, require sales at exactly t, t+7d, t+14d, and t+21d and require at least 20 complete departments. Define delayed_rebound = (sales(t+14d) + sales(t+21d) - sales(t) - sales(t+7d)) / 2. You may represent this exact result as integer mills internally, but rank and return the corresponding decimal source-currency value, integer_mills / 1000. Rank Stage 2 by delayed_rebound DESC, Dept ASC. The Stage-2 winner must be positive and its top-two margin must be at least 500.0. Return only one JSON object with exactly these fields: event_date, store, dept, delayed_rebound."""


def register_walmart(adapter: WalmartAdapter) -> None:
    existing_dataset = DATASET_REGISTRY.get("walmart")
    if existing_dataset is None:
        register_dataset("walmart", adapter)
    elif existing_dataset is not adapter:
        raise ValueError("walmart dataset is already registered with another adapter")

    existing_operator = OPERATOR_REGISTRY.get(WALMART_MARKDOWN_DELAYED_REBOUND)
    if existing_operator is None:
        register_operator(WALMART_MARKDOWN_DELAYED_REBOUND_METADATA)
    elif existing_operator is not WALMART_MARKDOWN_DELAYED_REBOUND_METADATA:
        raise ValueError(
            f"{WALMART_MARKDOWN_DELAYED_REBOUND} is already registered with "
            "different metadata"
        )
