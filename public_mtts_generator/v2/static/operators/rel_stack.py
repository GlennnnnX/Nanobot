from __future__ import annotations

from typing import Any, Mapping

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    OperatorMetadata,
    TemporalAxis,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)


REL_STACK_ORDERED_LIFECYCLE = "rel_stack_ordered_lifecycle"
REL_STACK_COMPETING_OUTCOME = "rel_stack_competing_outcome"


REL_STACK_ORDERED_LIFECYCLE_METADATA = OperatorMetadata(
    family=REL_STACK_ORDERED_LIFECYCLE,
    dataset="rel_stack",
    version="2.1.0",
    required_table_roles=("posts", "postHistory", "comments"),
    join_edges=(
        JoinEdge("posts", "postHistory", ("posts.Id=postHistory.PostId",)),
        JoinEdge("posts", "comments", ("posts.Id=comments.PostId",)),
    ),
    temporal_axes=(
        TemporalAxis("posts", "CreationDate", "event", "UTC-naive"),
        TemporalAxis("postHistory", "CreationDate", "event", "UTC-naive"),
        TemporalAxis("comments", "CreationDate", "event", "UTC-naive"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "derive_context_questions",
        "filter_strictly_after_creation_events",
        "select_global_first_typed_events",
        "select_first_question_comment_after_edit",
        "validate_ordered_six_checkpoint_chain",
        "enforce_half_open_thirty_day_horizon",
        "rank_reopen_elapsed_hours",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "source_question_count",
        "strictly_after_exclusion_counts",
        "chain_exclusion_counts",
        "candidate_count",
        "winner_margin",
        "winner_checkpoints",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": [
            "question_id",
            "first_answer_at",
            "reopened_at",
            "elapsed_hours",
        ],
        "properties": {
            "question_id": {"type": "integer"},
            "first_answer_at": {"type": "string"},
            "reopened_at": {"type": "string"},
            "elapsed_hours": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(10, 10.0, 10, 5),
    date_shift_days=364,
)


def rel_stack_question(
    operator_family: str,
    context: Mapping[str, Any],
) -> str:
    if operator_family != REL_STACK_ORDERED_LIFECYCLE:
        raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")
    return f"""Use the three source-shaped Parquet tables and no pre-joined cache. Search questions created in the half-open context [{context["start"]}, {context["end"]}). For each question, independently filter answer posts (PostTypeId=2), edit history (PostHistoryTypeId in {{4,5,6}}), close history (type 10), and reopen history (type 11) to events strictly after question creation. For each of those four event classes, select the global first event by CreationDate ASC, Id ASC before checking the full chain; you cannot skip an earlier out-of-order answer, edit, close, or reopen in favor of a later event. After selecting the first edit, select the first question comment strictly after that edit by CreationDate ASC, Id ASC; comments on answers do not count. Require question creation < first edit < first question comment < first valid answer < first close < first reopen < creation + 30 days. Rank valid questions by elapsed hours from question creation to first reopen DESC, question Id ASC. Require at least ten candidates and at least ten hours between the top two elapsed values. Format first_answer_at and reopened_at as canonical ISO-8601 milliseconds YYYY-MM-DDTHH:MM:SS.sss, and round elapsed_hours to 12 decimals. Return only one JSON object with exactly these fields: question_id, first_answer_at, reopened_at, elapsed_hours."""


def register_rel_stack(adapter: Any) -> None:
    existing_dataset = DATASET_REGISTRY.get("rel_stack")
    if existing_dataset is None:
        register_dataset("rel_stack", adapter)
    elif existing_dataset is not adapter:
        raise ValueError("rel_stack dataset is already registered with another adapter")
    existing = OPERATOR_REGISTRY.get(REL_STACK_ORDERED_LIFECYCLE)
    if existing is None:
        register_operator(REL_STACK_ORDERED_LIFECYCLE_METADATA)
    elif existing is not REL_STACK_ORDERED_LIFECYCLE_METADATA:
        raise ValueError(
            f"{REL_STACK_ORDERED_LIFECYCLE} is already registered with different metadata"
        )
