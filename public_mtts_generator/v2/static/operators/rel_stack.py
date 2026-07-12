from __future__ import annotations

from dataclasses import dataclass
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


@dataclass(frozen=True)
class CompetingOutcomePolicy:
    minimum_resolved_per_month: int
    minimum_winner_abs_share_delta: float
    minimum_stage1_winner_margin: float
    minimum_selected_stage2_candidates: int
    minimum_stage2_winner_margin_hours: float


REL_STACK_COMPETING_OUTCOME_POLICY = CompetingOutcomePolicy(
    200,
    0.01,
    0.0025,
    250,
    8.0,
)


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


REL_STACK_COMPETING_OUTCOME_METADATA = OperatorMetadata(
    family=REL_STACK_COMPETING_OUTCOME,
    dataset="rel_stack",
    version="2.1.0",
    required_table_roles=("posts", "postHistory", "comments", "votes"),
    join_edges=(
        JoinEdge("posts", "postHistory", ("posts.Id=postHistory.PostId",)),
        JoinEdge("posts", "comments", ("posts.Id=comments.PostId",)),
        JoinEdge("posts", "votes", ("posts.Id=votes.PostId",)),
    ),
    temporal_axes=(
        TemporalAxis("posts", "CreationDate", "event", "UTC-naive"),
        TemporalAxis("postHistory", "CreationDate", "event", "UTC-naive"),
        TemporalAxis("comments", "CreationDate", "event", "UTC-naive"),
        TemporalAxis("votes", "CreationDate", "day", "UTC-naive"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "derive_complete_question_month_cohorts",
        "select_strict_first_answer_and_close",
        "classify_resolved_competing_outcomes",
        "construct_full_support_valid_adjacent_month_relation",
        "rank_absolute_answer_share_change",
        "apply_winner_only_stage1_gate",
        "derive_question_comment_and_vote_engagement",
        "construct_every_stage2_group_including_empty",
        "rank_selected_month_outcome_latency",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "source_question_count",
        "temporal_exclusion_counts",
        "resolved_question_count",
        "outcome_exclusion_counts",
        "resolved_month_support",
        "stage1_candidate_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_winner_margin",
        "stage1_winner_abs_share_delta",
        "stage2_candidate_counts",
        "selected_stage2_candidate_count",
        "stage2_winner_key",
        "stage2_runner_up_key",
        "stage2_winner_margin",
        "engagement_exclusion_counts",
        "stage1_relation_sha256",
        "stage2_relation_sha256",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": [
            "selected_month",
            "question_id",
            "outcome",
            "hours_to_outcome",
        ],
        "properties": {
            "selected_month": {"type": "string"},
            "question_id": {"type": "integer"},
            "outcome": {"type": "string", "enum": ["answer", "close"]},
            "hours_to_outcome": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(2, 0.0025, 250, 3),
    date_shift_days=1461,
)


def rel_stack_question(
    operator_family: str,
    context: Mapping[str, Any],
) -> str:
    if operator_family == REL_STACK_ORDERED_LIFECYCLE:
        return f"""Use the three source-shaped Parquet tables and no pre-joined cache. Search questions created in the half-open context [{context["start"]}, {context["end"]}). For each question, independently filter answer posts (PostTypeId=2), edit history (PostHistoryTypeId in {{4,5,6}}), close history (type 10), and reopen history (type 11) to events strictly after question creation. For each of those four event classes, select the global first event by CreationDate ASC, Id ASC before checking the full chain; you cannot skip an earlier out-of-order answer, edit, close, or reopen in favor of a later event. After selecting the first edit, select the first question comment strictly after that edit by CreationDate ASC, Id ASC; comments on answers do not count. Require question creation < first edit < first question comment < first valid answer < first close < first reopen < creation + 30 days. Rank valid questions by elapsed hours from question creation to first reopen DESC, question Id ASC. Require at least ten candidates and at least ten hours between the top two elapsed values. Format first_answer_at and reopened_at as canonical ISO-8601 milliseconds YYYY-MM-DDTHH:MM:SS.sss, and round elapsed_hours to 12 decimals. Return only one JSON object with exactly these fields: question_id, first_answer_at, reopened_at, elapsed_hours."""
    if operator_family == REL_STACK_COMPETING_OUTCOME:
        return f"""Use the four source-shaped Parquet tables and no pre-joined cache. Search question cohorts created in calendar year {context["year"]} over [{context["start"]}, {context["end"]}) and retain only questions with a complete 30-day observation horizon. Independently select the global first PostTypeId=2 answer and first PostHistoryTypeId=10 close strictly inside (creation, creation + 30 days), ordered by CreationDate ASC, Id ASC. Treat later events as absent; exclude exact answer/close ties and questions with neither outcome, so hours_to_outcome is strictly below 720. For every adjacent calendar-month pair whose two months each have at least 200 resolved questions, construct the full support-valid Stage-1 relation and keep zero or small losing share changes. Define answer_share from resolved questions, share_delta as later minus earlier share, and rank by abs_share_delta DESC, selected_month ASC. Apply the winner-only abs_share_delta >= 0.01 gate only after ranking the full relation, then require top-two abs_share_delta margin >= 0.0025. For every Stage-1 selected_month, including an empty group, construct Stage 2 from resolved questions that have both a question comment in the exact left-closed [creation, creation + 48 hours) interval and a VoteTypeId in {{2,3}} whose date is the question creation date or the next calendar date; do not require vote timestamp to be after the question clock because votes have date precision. In the winning month require at least 250 candidates, rank by hours_to_outcome DESC, question_id ASC, and require winner margin >= 8 hours; round every derived numeric to 12 decimals. Return only one JSON object with exactly these fields: selected_month, question_id, outcome, hours_to_outcome."""
    raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")


def register_rel_stack(adapter: Any) -> None:
    existing_dataset = DATASET_REGISTRY.get("rel_stack")
    if existing_dataset is None:
        register_dataset("rel_stack", adapter)
    elif existing_dataset is not adapter:
        raise ValueError("rel_stack dataset is already registered with another adapter")
    for metadata in (
        REL_STACK_ORDERED_LIFECYCLE_METADATA,
        REL_STACK_COMPETING_OUTCOME_METADATA,
    ):
        existing = OPERATOR_REGISTRY.get(metadata.family)
        if existing is None:
            register_operator(metadata)
        elif existing is not metadata:
            raise ValueError(
                f"{metadata.family} is already registered with different metadata"
            )
