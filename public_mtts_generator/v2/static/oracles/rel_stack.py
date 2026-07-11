from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping

import duckdb
import pandas as pd

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_COMPETING_OUTCOME,
    REL_STACK_COMPETING_OUTCOME_POLICY,
    REL_STACK_ORDERED_LIFECYCLE,
    CompetingOutcomePolicy,
)


_LIFECYCLE_RELATION_FIELDS = {
    "question_id",
    "question_post_type_id",
    "question_created_at",
    "first_edit_history_id",
    "first_edit_history_type_id",
    "first_edit_at",
    "first_question_comment_id",
    "first_question_comment_type",
    "first_question_comment_at",
    "first_answer_id",
    "first_answer_post_type_id",
    "first_answer_at",
    "first_close_history_id",
    "first_close_history_type_id",
    "first_close_at",
    "first_reopen_history_id",
    "first_reopen_history_type_id",
    "reopened_at",
    "elapsed_hours",
}
_TIMESTAMP_FIELDS = (
    "question_created_at",
    "first_edit_at",
    "first_question_comment_at",
    "first_answer_at",
    "first_close_at",
    "reopened_at",
)
_INTEGER_FIELDS = (
    "question_id",
    "question_post_type_id",
    "first_edit_history_id",
    "first_edit_history_type_id",
    "first_question_comment_id",
    "first_answer_id",
    "first_answer_post_type_id",
    "first_close_history_id",
    "first_close_history_type_id",
    "first_reopen_history_id",
    "first_reopen_history_type_id",
)

_COMPETING_STAGE1_FIELDS = {
    "stage",
    "earlier_month",
    "selected_month",
    "earlier_resolved_count",
    "selected_resolved_count",
    "earlier_answer_before_close_count",
    "selected_answer_before_close_count",
    "earlier_answer_share",
    "selected_answer_share",
    "share_delta",
    "abs_share_delta",
}
_COMPETING_STAGE2_FIELDS = {
    "stage",
    "selected_month",
    "question_id",
    "question_post_type_id",
    "question_created_at",
    "outcome",
    "outcome_event_source",
    "outcome_event_id",
    "outcome_event_type_id",
    "outcome_at",
    "hours_to_outcome",
    "qualifying_question_comment_count",
    "first_qualifying_question_comment_id",
    "first_qualifying_question_comment_type",
    "first_qualifying_question_comment_at",
    "qualifying_two_calendar_day_vote_count",
    "first_qualifying_vote_id",
    "first_qualifying_vote_type_id",
    "first_qualifying_vote_date",
}


def _canonical_timestamp(value: Any) -> str:
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise ValueError("rel-stack checkpoint timestamp must be valid")
    if timestamp.tzinfo is not None:
        raise ValueError("rel-stack checkpoint timestamp must be timezone-naive")
    return timestamp.isoformat(timespec="milliseconds")


def _round12(value: Any) -> float:
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("rel-stack derived numeric must be finite")
    rounded = float(f"{numeric:.12f}")
    return 0.0 if rounded == 0 else rounded


def _hours_from_ns(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("rel-stack duration nanoseconds must be an integer")
    nanoseconds = int(value)
    return _round12(nanoseconds / 3_600_000_000_000)


def lifecycle_relation_sha256(rows: list[Mapping[str, Any]]) -> str:
    """Hash the frozen ordered-lifecycle relation on a fixed-12 grid."""

    normalized: list[dict[str, Any]] = []
    for source in rows:
        if set(source) != _LIFECYCLE_RELATION_FIELDS:
            raise ValueError("ordered lifecycle relation row has unexpected fields")
        row = {field: int(source[field]) for field in _INTEGER_FIELDS}
        row.update(
            {field: _canonical_timestamp(source[field]) for field in _TIMESTAMP_FIELDS}
        )
        if source["first_question_comment_type"] != "comment":
            raise ValueError(
                "ordered lifecycle question comment type must be 'comment'"
            )
        row["first_question_comment_type"] = "comment"
        row["elapsed_hours"] = f"{float(source['elapsed_hours']):.12f}"
        normalized.append(row)
    normalized.sort(key=lambda row: row["question_id"])
    return canonical_sha256(normalized)


def competing_relation_hashes(
    stage1_rows: list[Mapping[str, Any]],
    stage2_by_stage1: list[Mapping[str, Any]],
) -> tuple[str, str, str]:
    """Canonicalize and hash the complete two-stage competing relation."""

    normalized_stage1: list[dict[str, Any]] = []
    for source in stage1_rows:
        if set(source) != _COMPETING_STAGE1_FIELDS or source["stage"] != "stage1":
            raise ValueError("competing Stage-1 row has unexpected fields")
        normalized_stage1.append(
            {
                "stage": "stage1",
                "earlier_month": str(source["earlier_month"]),
                "selected_month": str(source["selected_month"]),
                "earlier_resolved_count": int(source["earlier_resolved_count"]),
                "selected_resolved_count": int(source["selected_resolved_count"]),
                "earlier_answer_before_close_count": int(
                    source["earlier_answer_before_close_count"]
                ),
                "selected_answer_before_close_count": int(
                    source["selected_answer_before_close_count"]
                ),
                "earlier_answer_share": (
                    f"{_round12(source['earlier_answer_share']):.12f}"
                ),
                "selected_answer_share": (
                    f"{_round12(source['selected_answer_share']):.12f}"
                ),
                "share_delta": f"{_round12(source['share_delta']):.12f}",
                "abs_share_delta": f"{_round12(source['abs_share_delta']):.12f}",
            }
        )
    normalized_stage1.sort(
        key=lambda row: (row["earlier_month"], row["selected_month"])
    )

    groups_by_key: dict[str, list[dict[str, Any]]] = {}
    for group in stage2_by_stage1:
        if set(group) != {"stage1_key", "rows"}:
            raise ValueError("competing Stage-2 group has unexpected fields")
        key = str(group["stage1_key"])
        if key in groups_by_key or not isinstance(group["rows"], list):
            raise ValueError("competing Stage-2 group key must be unique")
        rows: list[dict[str, Any]] = []
        for source in group["rows"]:
            if (
                set(source) != _COMPETING_STAGE2_FIELDS
                or source["stage"] != "stage2"
                or str(source["selected_month"]) != key
            ):
                raise ValueError("competing Stage-2 row has unexpected fields")
            outcome = str(source["outcome"])
            event_source = str(source["outcome_event_source"])
            event_type = int(source["outcome_event_type_id"])
            if (outcome, event_source, event_type) not in {
                ("answer", "posts", 2),
                ("close", "postHistory", 10),
            }:
                raise ValueError("competing Stage-2 outcome evidence is inconsistent")
            if source["first_qualifying_question_comment_type"] != "comment":
                raise ValueError("competing question comment type must be 'comment'")
            vote_date = pd.Timestamp(source["first_qualifying_vote_date"])
            if pd.isna(vote_date):
                raise ValueError("competing vote date must be valid")
            rows.append(
                {
                    "stage": "stage2",
                    "selected_month": key,
                    "question_id": int(source["question_id"]),
                    "question_post_type_id": int(source["question_post_type_id"]),
                    "question_created_at": _canonical_timestamp(
                        source["question_created_at"]
                    ),
                    "outcome": outcome,
                    "outcome_event_source": event_source,
                    "outcome_event_id": int(source["outcome_event_id"]),
                    "outcome_event_type_id": event_type,
                    "outcome_at": _canonical_timestamp(source["outcome_at"]),
                    "hours_to_outcome": (
                        f"{_round12(source['hours_to_outcome']):.12f}"
                    ),
                    "qualifying_question_comment_count": int(
                        source["qualifying_question_comment_count"]
                    ),
                    "first_qualifying_question_comment_id": int(
                        source["first_qualifying_question_comment_id"]
                    ),
                    "first_qualifying_question_comment_type": "comment",
                    "first_qualifying_question_comment_at": _canonical_timestamp(
                        source["first_qualifying_question_comment_at"]
                    ),
                    "qualifying_two_calendar_day_vote_count": int(
                        source["qualifying_two_calendar_day_vote_count"]
                    ),
                    "first_qualifying_vote_id": int(source["first_qualifying_vote_id"]),
                    "first_qualifying_vote_type_id": int(
                        source["first_qualifying_vote_type_id"]
                    ),
                    "first_qualifying_vote_date": vote_date.date().isoformat(),
                }
            )
        rows.sort(key=lambda row: row["question_id"])
        groups_by_key[key] = rows

    expected_keys = [row["selected_month"] for row in normalized_stage1]
    if set(groups_by_key) != set(expected_keys) or len(expected_keys) != len(
        groups_by_key
    ):
        raise ValueError("competing Stage-2 groups must cover every Stage-1 row")
    normalized_groups = [
        {"stage1_key": key, "rows": groups_by_key[key]} for key in expected_keys
    ]
    payload = {
        "stage1": normalized_stage1,
        "stage2_by_stage1": normalized_groups,
    }
    return (
        canonical_sha256(normalized_stage1),
        canonical_sha256(normalized_groups),
        canonical_sha256(payload),
    )


def _pandas_lifecycle(bundle: MaterializedBundle) -> OracleRun:
    required = {"posts", "postHistory", "comments"}
    if set(bundle.table_roles) != required:
        raise ValueError(
            "rel-stack lifecycle bundle requires posts, postHistory, comments"
        )
    paths = {
        role: Path(bundle.bundle_dir) / bundle.table_roles[role] for role in required
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            "rel-stack lifecycle bundle missing roles: " + ", ".join(missing)
        )

    posts = pd.read_parquet(
        paths["posts"],
        columns=["Id", "PostTypeId", "ParentId", "CreationDate"],
    )
    history = pd.read_parquet(
        paths["postHistory"],
        columns=["Id", "PostId", "PostHistoryTypeId", "CreationDate"],
    )
    comments = pd.read_parquet(
        paths["comments"],
        columns=["Id", "PostId", "CreationDate"],
    )
    for frame in (posts, history, comments):
        frame["CreationDate"] = pd.to_datetime(frame["CreationDate"], errors="raise")
        if frame["CreationDate"].isna().any():
            raise ValueError("rel-stack lifecycle contains null timestamps")

    start = pd.Timestamp(bundle.context["start"])
    end = pd.Timestamp(bundle.context["end"])
    questions = posts.loc[
        posts["PostTypeId"].eq(1)
        & posts["CreationDate"].ge(start)
        & posts["CreationDate"].lt(end),
        ["Id", "PostTypeId", "CreationDate"],
    ].rename(
        columns={
            "Id": "question_id",
            "PostTypeId": "question_post_type_id",
            "CreationDate": "question_created_at",
        }
    )
    questions = questions.sort_values("question_id", kind="mergesort")

    answers = posts.loc[
        posts["PostTypeId"].eq(2) & posts["ParentId"].notna(),
        ["Id", "PostTypeId", "ParentId", "CreationDate"],
    ].rename(
        columns={
            "Id": "first_answer_id",
            "PostTypeId": "first_answer_post_type_id",
            "ParentId": "question_id",
            "CreationDate": "first_answer_at",
        }
    )
    answers["question_id"] = answers["question_id"].astype("int64")
    answers = answers.merge(
        questions[["question_id", "question_created_at"]],
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    invalid_answers = answers["first_answer_at"].le(answers["question_created_at"])
    first_answers = (
        answers.loc[~invalid_answers]
        .sort_values(
            ["question_id", "first_answer_at", "first_answer_id"],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")
        .drop(columns="question_created_at")
    )

    history_events = history.loc[
        history["PostHistoryTypeId"].isin((4, 5, 6, 10, 11)),
        ["Id", "PostId", "PostHistoryTypeId", "CreationDate"],
    ].rename(columns={"PostId": "question_id"})
    history_events = history_events.merge(
        questions[["question_id", "question_created_at"]],
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    history_events["event_kind"] = ""
    history_events.loc[
        history_events["PostHistoryTypeId"].isin((4, 5, 6)), "event_kind"
    ] = "edit"
    history_events.loc[history_events["PostHistoryTypeId"].eq(10), "event_kind"] = (
        "close"
    )
    history_events.loc[history_events["PostHistoryTypeId"].eq(11), "event_kind"] = (
        "reopen"
    )
    invalid_history = history_events["CreationDate"].le(
        history_events["question_created_at"]
    )
    history_after = history_events.loc[~invalid_history]

    def first_history_kind(kind: str) -> pd.DataFrame:
        prefix = "reopen" if kind == "reopen" else kind
        timestamp_name = "reopened_at" if kind == "reopen" else f"first_{kind}_at"
        return (
            history_after.loc[history_after["event_kind"].eq(kind)]
            .sort_values(["question_id", "CreationDate", "Id"], kind="mergesort")
            .drop_duplicates("question_id", keep="first")
            .rename(
                columns={
                    "Id": f"first_{prefix}_history_id",
                    "PostHistoryTypeId": f"first_{prefix}_history_type_id",
                    "CreationDate": timestamp_name,
                }
            )[
                [
                    "question_id",
                    f"first_{prefix}_history_id",
                    f"first_{prefix}_history_type_id",
                    timestamp_name,
                ]
            ]
        )

    first_edits = first_history_kind("edit")
    first_closes = first_history_kind("close")
    first_reopens = first_history_kind("reopen")
    comment_events = comments.rename(
        columns={
            "Id": "first_question_comment_id",
            "PostId": "question_id",
            "CreationDate": "first_question_comment_at",
        }
    ).merge(
        first_edits[["question_id", "first_edit_at"]],
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    first_comments = (
        comment_events.loc[
            comment_events["first_question_comment_at"].gt(
                comment_events["first_edit_at"]
            )
        ]
        .sort_values(
            [
                "question_id",
                "first_question_comment_at",
                "first_question_comment_id",
            ],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")[
            ["question_id", "first_question_comment_id", "first_question_comment_at"]
        ]
    )
    first_comments["first_question_comment_type"] = "comment"

    selected = questions
    for checkpoint in (
        first_edits,
        first_comments,
        first_answers,
        first_closes,
        first_reopens,
    ):
        selected = selected.merge(
            checkpoint,
            on="question_id",
            how="left",
            validate="one_to_one",
        )
    selected["chain_status"] = "valid"
    checkpoint_times = (
        "first_edit_at",
        "first_question_comment_at",
        "first_answer_at",
        "first_close_at",
        "reopened_at",
    )
    missing_checkpoint = selected[list(checkpoint_times)].isna().any(axis=1)
    selected.loc[missing_checkpoint, "chain_status"] = "missing_checkpoint"
    active = selected["chain_status"].eq("valid")
    edit_comment_answer = selected["first_edit_at"].lt(
        selected["first_question_comment_at"]
    ) & selected["first_question_comment_at"].lt(selected["first_answer_at"])
    selected.loc[active & ~edit_comment_answer, "chain_status"] = (
        "edit_comment_answer_order"
    )
    active = selected["chain_status"].eq("valid")
    selected.loc[
        active & ~selected["first_answer_at"].lt(selected["first_close_at"]),
        "chain_status",
    ] = "answer_close_order"
    active = selected["chain_status"].eq("valid")
    selected.loc[
        active & ~selected["first_close_at"].lt(selected["reopened_at"]),
        "chain_status",
    ] = "close_reopen_order"
    active = selected["chain_status"].eq("valid")
    selected.loc[
        active
        & ~selected["reopened_at"].lt(
            selected["question_created_at"] + pd.Timedelta(days=30)
        ),
        "chain_status",
    ] = "reopen_cutoff"
    selected["elapsed_hours"] = (
        selected["reopened_at"] - selected["question_created_at"]
    ).dt.total_seconds() / 3600

    strictly_after_exclusion_counts = {
        "answer": int(invalid_answers.sum()),
        "edit": int((invalid_history & history_events["event_kind"].eq("edit")).sum()),
        "close": int(
            (invalid_history & history_events["event_kind"].eq("close")).sum()
        ),
        "reopen": int(
            (invalid_history & history_events["event_kind"].eq("reopen")).sum()
        ),
    }
    chain_exclusion_counts = {
        status: int(selected["chain_status"].eq(status).sum())
        for status in (
            "missing_checkpoint",
            "edit_comment_answer_order",
            "answer_close_order",
            "close_reopen_order",
            "reopen_cutoff",
        )
    }
    candidates = []
    for row in selected.loc[selected["chain_status"].eq("valid")].to_dict("records"):
        candidates.append(
            {
                field: _round12(row[field])
                if field == "elapsed_hours"
                else (int(row[field]) if field in _INTEGER_FIELDS else row[field])
                for field in _LIFECYCLE_RELATION_FIELDS
            }
        )

    candidates.sort(key=lambda row: (-row["elapsed_hours"], row["question_id"]))
    candidate_count = len(candidates)
    if candidate_count < 10:
        raise ValueError("rel-stack ordered lifecycle requires at least 10 candidates")
    winner, runner = candidates[:2]
    winner_margin = _round12(winner["elapsed_hours"] - runner["elapsed_hours"])
    if winner_margin < 10:
        raise ValueError("rel-stack ordered lifecycle winner margin below 10 hours")
    relation_hash = lifecycle_relation_sha256(candidates)
    winner_checkpoints = {
        "question": {
            "id": winner["question_id"],
            "type": winner["question_post_type_id"],
            "timestamp": _canonical_timestamp(winner["question_created_at"]),
        },
        "edit": {
            "id": winner["first_edit_history_id"],
            "type": winner["first_edit_history_type_id"],
            "timestamp": _canonical_timestamp(winner["first_edit_at"]),
        },
        "question_comment": {
            "id": winner["first_question_comment_id"],
            "type": "comment",
            "timestamp": _canonical_timestamp(winner["first_question_comment_at"]),
        },
        "answer": {
            "id": winner["first_answer_id"],
            "type": winner["first_answer_post_type_id"],
            "timestamp": _canonical_timestamp(winner["first_answer_at"]),
        },
        "close": {
            "id": winner["first_close_history_id"],
            "type": winner["first_close_history_type_id"],
            "timestamp": _canonical_timestamp(winner["first_close_at"]),
        },
        "reopen": {
            "id": winner["first_reopen_history_id"],
            "type": winner["first_reopen_history_type_id"],
            "timestamp": _canonical_timestamp(winner["reopened_at"]),
        },
    }
    full_answer = {
        "question_id": winner["question_id"],
        "first_answer_at": _canonical_timestamp(winner["first_answer_at"]),
        "reopened_at": _canonical_timestamp(winner["reopened_at"]),
        "elapsed_hours": winner["elapsed_hours"],
        "source_question_count": int(len(questions)),
        "strictly_after_exclusion_counts": strictly_after_exclusion_counts,
        "chain_exclusion_counts": chain_exclusion_counts,
        "candidate_count": candidate_count,
        "winner_key": [winner["question_id"]],
        "runner_up_key": [runner["question_id"]],
        "winner_margin": winner_margin,
        "winner_checkpoints": winner_checkpoints,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=candidate_count,
        winner_key=(winner["question_id"],),
        runner_up_key=(runner["question_id"],),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )


def _pandas_competing(
    bundle: MaterializedBundle,
    policy: CompetingOutcomePolicy,
) -> OracleRun:
    required = {"posts", "postHistory", "comments", "votes"}
    if set(bundle.table_roles) != required:
        raise ValueError(
            "rel-stack competing bundle requires posts, postHistory, comments, votes"
        )
    paths = {
        role: Path(bundle.bundle_dir) / bundle.table_roles[role] for role in required
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            "rel-stack competing bundle missing roles: " + ", ".join(missing)
        )
    posts = pd.read_parquet(
        paths["posts"],
        columns=["Id", "PostTypeId", "ParentId", "CreationDate"],
    )
    history = pd.read_parquet(
        paths["postHistory"],
        columns=["Id", "PostId", "PostHistoryTypeId", "CreationDate"],
    )
    comments = pd.read_parquet(
        paths["comments"],
        columns=["Id", "PostId", "CreationDate"],
    )
    votes = pd.read_parquet(
        paths["votes"],
        columns=["Id", "PostId", "VoteTypeId", "CreationDate"],
    )
    for frame in (posts, history, comments, votes):
        frame["CreationDate"] = pd.to_datetime(frame["CreationDate"], errors="raise")
        if frame["CreationDate"].isna().any():
            raise ValueError("rel-stack competing contains null timestamps")

    start = pd.Timestamp(bundle.context["start"])
    end = pd.Timestamp(bundle.context["end"])
    questions = posts.loc[
        posts["PostTypeId"].eq(1)
        & posts["CreationDate"].ge(start)
        & posts["CreationDate"].lt(end),
        ["Id", "PostTypeId", "CreationDate"],
    ].rename(
        columns={
            "Id": "question_id",
            "PostTypeId": "question_post_type_id",
            "CreationDate": "question_created_at",
        }
    )
    source_question_count = int(len(questions))
    snapshot_end = pd.Timestamp(
        bundle.diagnostics.get("source_snapshot_date", "2023-09-12")
    ) + pd.Timedelta(days=1)
    questions = questions.loc[
        questions["question_created_at"].add(pd.Timedelta(days=30)).le(snapshot_end)
    ].copy()
    incomplete_horizon_questions = source_question_count - int(len(questions))
    questions["question_month"] = (
        questions["question_created_at"].dt.to_period("M").astype(str)
    )
    question_times = questions[["question_id", "question_created_at"]]

    answer_events = posts.loc[
        posts["PostTypeId"].eq(2) & posts["ParentId"].notna(),
        ["Id", "PostTypeId", "ParentId", "CreationDate"],
    ].rename(
        columns={
            "Id": "first_answer_id",
            "PostTypeId": "first_answer_post_type_id",
            "ParentId": "question_id",
            "CreationDate": "first_answer_at",
        }
    )
    answer_events["question_id"] = answer_events["question_id"].astype("int64")
    answer_events = answer_events.merge(
        question_times,
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    answer_after_creation = answer_events["first_answer_at"].gt(
        answer_events["question_created_at"]
    )
    answer_at_or_after_30d = answer_events["first_answer_at"].ge(
        answer_events["question_created_at"] + pd.Timedelta(days=30)
    )
    answer_in_window = answer_after_creation & answer_events["first_answer_at"].lt(
        answer_events["question_created_at"] + pd.Timedelta(days=30)
    )
    first_answers = (
        answer_events.loc[answer_in_window]
        .sort_values(
            ["question_id", "first_answer_at", "first_answer_id"],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")
        .drop(columns="question_created_at")
    )
    raw_answer_after = set(
        answer_events.loc[answer_after_creation, "question_id"].astype(int)
    )

    close_events = history.loc[
        history["PostHistoryTypeId"].eq(10),
        ["Id", "PostId", "PostHistoryTypeId", "CreationDate"],
    ].rename(
        columns={
            "Id": "first_close_history_id",
            "PostId": "question_id",
            "PostHistoryTypeId": "first_close_history_type_id",
            "CreationDate": "first_close_at",
        }
    )
    close_events = close_events.merge(
        question_times,
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    close_after_creation = close_events["first_close_at"].gt(
        close_events["question_created_at"]
    )
    close_at_or_after_30d = close_events["first_close_at"].ge(
        close_events["question_created_at"] + pd.Timedelta(days=30)
    )
    close_in_window = close_after_creation & close_events["first_close_at"].lt(
        close_events["question_created_at"] + pd.Timedelta(days=30)
    )
    first_closes = (
        close_events.loc[close_in_window]
        .sort_values(
            ["question_id", "first_close_at", "first_close_history_id"],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")
        .drop(columns="question_created_at")
    )
    raw_close_after = set(
        close_events.loc[close_after_creation, "question_id"].astype(int)
    )
    temporal_exclusion_counts = {
        "incomplete_horizon_questions": incomplete_horizon_questions,
        "answer_strictly_pre_creation": int(
            answer_events["first_answer_at"]
            .lt(answer_events["question_created_at"])
            .sum()
        ),
        "answer_equal_creation": int(
            answer_events["first_answer_at"]
            .eq(answer_events["question_created_at"])
            .sum()
        ),
        "answer_at_or_after_30d": int(answer_at_or_after_30d.sum()),
        "close_strictly_pre_creation": int(
            close_events["first_close_at"].lt(close_events["question_created_at"]).sum()
        ),
        "close_equal_creation": int(
            close_events["first_close_at"].eq(close_events["question_created_at"]).sum()
        ),
        "close_at_or_after_30d": int(close_at_or_after_30d.sum()),
    }

    selected = questions.merge(
        first_answers,
        on="question_id",
        how="left",
        validate="one_to_one",
    ).merge(
        first_closes,
        on="question_id",
        how="left",
        validate="one_to_one",
    )
    has_answer = selected["first_answer_at"].notna()
    has_close = selected["first_close_at"].notna()
    tie = (
        has_answer
        & has_close
        & selected["first_answer_at"].eq(selected["first_close_at"])
    )
    no_valid_outcome = ~has_answer & ~has_close
    raw_after = selected["question_id"].isin(raw_answer_after | raw_close_after)
    outcome_exclusion_counts = {
        "tie": int(tie.sum()),
        "neither": int((no_valid_outcome & ~raw_after).sum()),
        "outside_30_day_only": int((no_valid_outcome & raw_after).sum()),
    }
    answer_wins = has_answer & (
        ~has_close | selected["first_answer_at"].lt(selected["first_close_at"])
    )
    close_wins = has_close & (
        ~has_answer | selected["first_close_at"].lt(selected["first_answer_at"])
    )
    resolved = selected.loc[(answer_wins | close_wins) & ~tie].copy()
    resolved["outcome"] = "close"
    resolved.loc[answer_wins.loc[resolved.index], "outcome"] = "answer"
    resolved["outcome_event_source"] = "postHistory"
    resolved.loc[resolved["outcome"].eq("answer"), "outcome_event_source"] = "posts"
    resolved["outcome_event_id"] = resolved["first_close_history_id"]
    resolved.loc[resolved["outcome"].eq("answer"), "outcome_event_id"] = resolved[
        "first_answer_id"
    ]
    resolved["outcome_event_type_id"] = 10
    resolved.loc[resolved["outcome"].eq("answer"), "outcome_event_type_id"] = 2
    resolved["outcome_at"] = resolved["first_close_at"]
    resolved.loc[resolved["outcome"].eq("answer"), "outcome_at"] = resolved[
        "first_answer_at"
    ]
    elapsed_nanoseconds = resolved["outcome_at"].astype("int64") - resolved[
        "question_created_at"
    ].astype("int64")
    resolved["hours_to_outcome"] = elapsed_nanoseconds.map(_hours_from_ns)

    resolved_month_support: dict[str, dict[str, Any]] = {}
    for month, group in resolved.groupby("question_month", sort=True):
        resolved_count = int(len(group))
        answer_count = int(group["outcome"].eq("answer").sum())
        resolved_month_support[str(month)] = {
            "resolved_count": resolved_count,
            "answer_before_close_count": answer_count,
            "answer_share": _round12(answer_count / resolved_count),
        }
    stage1_rows: list[dict[str, Any]] = []
    context_months = [
        str(month)
        for month in pd.period_range(
            start=start, end=end - pd.Timedelta(days=1), freq="M"
        )
    ]
    for earlier_month, selected_month in zip(
        context_months,
        context_months[1:],
    ):
        earlier = resolved_month_support.get(earlier_month)
        selected_month_support = resolved_month_support.get(selected_month)
        if (
            earlier is None
            or selected_month_support is None
            or earlier["resolved_count"] < policy.minimum_resolved_per_month
            or selected_month_support["resolved_count"]
            < policy.minimum_resolved_per_month
        ):
            continue
        share_delta = _round12(
            selected_month_support["answer_share"] - earlier["answer_share"]
        )
        stage1_rows.append(
            {
                "stage": "stage1",
                "earlier_month": earlier_month,
                "selected_month": selected_month,
                "earlier_resolved_count": earlier["resolved_count"],
                "selected_resolved_count": selected_month_support["resolved_count"],
                "earlier_answer_before_close_count": earlier[
                    "answer_before_close_count"
                ],
                "selected_answer_before_close_count": selected_month_support[
                    "answer_before_close_count"
                ],
                "earlier_answer_share": earlier["answer_share"],
                "selected_answer_share": selected_month_support["answer_share"],
                "share_delta": share_delta,
                "abs_share_delta": _round12(abs(share_delta)),
            }
        )
    if len(stage1_rows) < 2:
        raise ValueError("rel-stack competing requires at least two Stage-1 candidates")
    stage1_ranked = sorted(
        stage1_rows,
        key=lambda row: (-row["abs_share_delta"], row["selected_month"]),
    )
    stage1_winner, stage1_runner = stage1_ranked[:2]
    if stage1_winner["abs_share_delta"] < policy.minimum_winner_abs_share_delta:
        raise ValueError("rel-stack competing winner abs_share_delta below gate")
    stage1_winner_margin = _round12(
        stage1_winner["abs_share_delta"] - stage1_runner["abs_share_delta"]
    )
    if stage1_winner_margin < policy.minimum_stage1_winner_margin:
        raise ValueError("rel-stack competing Stage-1 winner margin below gate")

    stage1_identity = sorted(
        stage1_rows,
        key=lambda row: (row["earlier_month"], row["selected_month"]),
    )
    stage2_months = {row["selected_month"] for row in stage1_identity}
    stage2_scope = resolved.loc[resolved["question_month"].isin(stage2_months)].copy()
    comment_events = comments.rename(
        columns={
            "Id": "first_qualifying_question_comment_id",
            "PostId": "question_id",
            "CreationDate": "first_qualifying_question_comment_at",
        }
    ).merge(
        stage2_scope[["question_id", "question_created_at"]],
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    qualifying_comments = comment_events.loc[
        comment_events["first_qualifying_question_comment_at"].ge(
            comment_events["question_created_at"]
        )
        & comment_events["first_qualifying_question_comment_at"].lt(
            comment_events["question_created_at"] + pd.Timedelta(hours=48)
        )
    ].copy()
    comment_counts = (
        qualifying_comments.groupby("question_id", as_index=False)
        .size()
        .rename(columns={"size": "qualifying_question_comment_count"})
    )
    first_comments = (
        qualifying_comments.sort_values(
            [
                "question_id",
                "first_qualifying_question_comment_at",
                "first_qualifying_question_comment_id",
            ],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")[
            [
                "question_id",
                "first_qualifying_question_comment_id",
                "first_qualifying_question_comment_at",
            ]
        ]
        .merge(comment_counts, on="question_id", how="left", validate="one_to_one")
    )

    vote_events = votes.loc[
        votes["PostId"].notna() & votes["VoteTypeId"].isin((2, 3)),
        ["Id", "PostId", "VoteTypeId", "CreationDate"],
    ].rename(
        columns={
            "Id": "first_qualifying_vote_id",
            "PostId": "question_id",
            "VoteTypeId": "first_qualifying_vote_type_id",
            "CreationDate": "first_qualifying_vote_date",
        }
    )
    vote_events["question_id"] = vote_events["question_id"].astype("int64")
    vote_events = vote_events.merge(
        stage2_scope[["question_id", "question_created_at"]],
        on="question_id",
        how="inner",
        validate="many_to_one",
    )
    vote_events["first_qualifying_vote_date"] = vote_events[
        "first_qualifying_vote_date"
    ].dt.normalize()
    question_dates = vote_events["question_created_at"].dt.normalize()
    qualifying_votes = vote_events.loc[
        vote_events["first_qualifying_vote_date"].eq(question_dates)
        | vote_events["first_qualifying_vote_date"].eq(
            question_dates + pd.Timedelta(days=1)
        )
    ].copy()
    vote_counts = (
        qualifying_votes.groupby("question_id", as_index=False)
        .size()
        .rename(columns={"size": "qualifying_two_calendar_day_vote_count"})
    )
    first_votes = (
        qualifying_votes.sort_values(
            [
                "question_id",
                "first_qualifying_vote_date",
                "first_qualifying_vote_id",
            ],
            kind="mergesort",
        )
        .drop_duplicates("question_id", keep="first")[
            [
                "question_id",
                "first_qualifying_vote_id",
                "first_qualifying_vote_type_id",
                "first_qualifying_vote_date",
            ]
        ]
        .merge(vote_counts, on="question_id", how="left", validate="one_to_one")
    )
    engagement = stage2_scope.merge(
        first_comments,
        on="question_id",
        how="left",
        validate="one_to_one",
    ).merge(
        first_votes,
        on="question_id",
        how="left",
        validate="one_to_one",
    )
    has_comment = engagement["first_qualifying_question_comment_id"].notna()
    has_vote = engagement["first_qualifying_vote_id"].notna()
    engagement_exclusion_counts = {
        "missing_question_comment": int((~has_comment & has_vote).sum()),
        "missing_two_calendar_day_vote": int((has_comment & ~has_vote).sum()),
        "missing_both": int((~has_comment & ~has_vote).sum()),
    }
    engaged = engagement.loc[has_comment & has_vote].copy()

    stage2_by_stage1: list[dict[str, Any]] = []
    for stage1_row in stage1_identity:
        selected_month = stage1_row["selected_month"]
        group_rows: list[dict[str, Any]] = []
        for row in engaged.loc[engaged["question_month"].eq(selected_month)].to_dict(
            "records"
        ):
            group_rows.append(
                {
                    "stage": "stage2",
                    "selected_month": selected_month,
                    "question_id": int(row["question_id"]),
                    "question_post_type_id": int(row["question_post_type_id"]),
                    "question_created_at": row["question_created_at"],
                    "outcome": row["outcome"],
                    "outcome_event_source": row["outcome_event_source"],
                    "outcome_event_id": int(row["outcome_event_id"]),
                    "outcome_event_type_id": int(row["outcome_event_type_id"]),
                    "outcome_at": row["outcome_at"],
                    "hours_to_outcome": _round12(row["hours_to_outcome"]),
                    "qualifying_question_comment_count": int(
                        row["qualifying_question_comment_count"]
                    ),
                    "first_qualifying_question_comment_id": int(
                        row["first_qualifying_question_comment_id"]
                    ),
                    "first_qualifying_question_comment_type": "comment",
                    "first_qualifying_question_comment_at": row[
                        "first_qualifying_question_comment_at"
                    ],
                    "qualifying_two_calendar_day_vote_count": int(
                        row["qualifying_two_calendar_day_vote_count"]
                    ),
                    "first_qualifying_vote_id": int(row["first_qualifying_vote_id"]),
                    "first_qualifying_vote_type_id": int(
                        row["first_qualifying_vote_type_id"]
                    ),
                    "first_qualifying_vote_date": row["first_qualifying_vote_date"],
                }
            )
        group_rows.sort(key=lambda row: row["question_id"])
        stage2_by_stage1.append({"stage1_key": selected_month, "rows": group_rows})

    selected_month = stage1_winner["selected_month"]
    selected_stage2 = next(
        group["rows"]
        for group in stage2_by_stage1
        if group["stage1_key"] == selected_month
    )
    if len(selected_stage2) < policy.minimum_selected_stage2_candidates:
        raise ValueError("rel-stack competing selected Stage-2 support below gate")
    stage2_ranked = sorted(
        selected_stage2,
        key=lambda row: (-row["hours_to_outcome"], row["question_id"]),
    )
    stage2_winner, stage2_runner = stage2_ranked[:2]
    stage2_winner_margin = _round12(
        stage2_winner["hours_to_outcome"] - stage2_runner["hours_to_outcome"]
    )
    if stage2_winner_margin < policy.minimum_stage2_winner_margin_hours:
        raise ValueError("rel-stack competing Stage-2 winner margin below gate")
    stage1_hash, stage2_hash, combined_hash = competing_relation_hashes(
        stage1_identity,
        stage2_by_stage1,
    )
    stage2_candidate_counts = {
        group["stage1_key"]: len(group["rows"]) for group in stage2_by_stage1
    }
    full_answer = {
        "selected_month": selected_month,
        "question_id": stage2_winner["question_id"],
        "outcome": stage2_winner["outcome"],
        "hours_to_outcome": stage2_winner["hours_to_outcome"],
        "source_question_count": source_question_count,
        "temporal_exclusion_counts": temporal_exclusion_counts,
        "resolved_question_count": int(len(resolved)),
        "outcome_exclusion_counts": outcome_exclusion_counts,
        "resolved_month_support": resolved_month_support,
        "stage1_candidate_count": len(stage1_identity),
        "stage1_winner_key": [
            stage1_winner["earlier_month"],
            stage1_winner["selected_month"],
        ],
        "stage1_runner_up_key": [
            stage1_runner["earlier_month"],
            stage1_runner["selected_month"],
        ],
        "stage1_winner_margin": stage1_winner_margin,
        "stage1_winner_abs_share_delta": stage1_winner["abs_share_delta"],
        "stage2_candidate_counts": stage2_candidate_counts,
        "selected_stage2_candidate_count": len(selected_stage2),
        "stage2_winner_key": [selected_month, stage2_winner["question_id"]],
        "stage2_runner_up_key": [selected_month, stage2_runner["question_id"]],
        "stage2_winner_margin": stage2_winner_margin,
        "engagement_exclusion_counts": engagement_exclusion_counts,
        "stage1_relation_sha256": stage1_hash,
        "stage2_relation_sha256": stage2_hash,
        "candidate_relation_sha256": combined_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(stage1_identity),
        winner_key=(
            stage1_winner["earlier_month"],
            stage1_winner["selected_month"],
        ),
        runner_up_key=(
            stage1_runner["earlier_month"],
            stage1_runner["selected_month"],
        ),
        winner_margin=stage1_winner_margin,
        candidate_relation_sha256=combined_hash,
    )


def execute_rel_stack_pandas(
    operator_family: str,
    bundle: MaterializedBundle,
    *,
    competing_policy: CompetingOutcomePolicy | None = None,
) -> OracleRun:
    if operator_family == REL_STACK_ORDERED_LIFECYCLE:
        if competing_policy is not None:
            raise ValueError("competing policy is not valid for ordered lifecycle")
        return _pandas_lifecycle(bundle)
    if operator_family == REL_STACK_COMPETING_OUTCOME:
        return _pandas_competing(
            bundle,
            competing_policy or REL_STACK_COMPETING_OUTCOME_POLICY,
        )
    raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")


def execute_rel_stack_duckdb(
    operator_family: str,
    bundle: MaterializedBundle,
    *,
    competing_policy: CompetingOutcomePolicy | None = None,
) -> OracleRun:
    if operator_family == REL_STACK_COMPETING_OUTCOME:
        return _duckdb_competing(
            bundle,
            competing_policy or REL_STACK_COMPETING_OUTCOME_POLICY,
        )
    if operator_family != REL_STACK_ORDERED_LIFECYCLE:
        raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")
    if competing_policy is not None:
        raise ValueError("competing policy is not valid for ordered lifecycle")
    required = {"posts", "postHistory", "comments"}
    if set(bundle.table_roles) != required:
        raise ValueError(
            "rel-stack lifecycle bundle requires posts, postHistory, comments"
        )
    paths = {
        role: Path(bundle.bundle_dir) / bundle.table_roles[role] for role in required
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            "rel-stack lifecycle bundle missing roles: " + ", ".join(missing)
        )

    con = duckdb.connect()
    try:
        con.execute(
            "CREATE TEMP TABLE posts AS SELECT Id,PostTypeId,ParentId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["posts"])],
        )
        con.execute(
            "CREATE TEMP TABLE history AS SELECT Id,PostId,PostHistoryTypeId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["postHistory"])],
        )
        con.execute(
            "CREATE TEMP TABLE comments AS SELECT Id,PostId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["comments"])],
        )
        if (
            con.execute(
                "SELECT COUNT(*) FROM posts WHERE CreationDate IS NULL"
            ).fetchone()[0]
            or con.execute(
                "SELECT COUNT(*) FROM history WHERE CreationDate IS NULL"
            ).fetchone()[0]
            or con.execute(
                "SELECT COUNT(*) FROM comments WHERE CreationDate IS NULL"
            ).fetchone()[0]
        ):
            raise ValueError("rel-stack lifecycle contains null timestamps")

        con.execute(
            """
            CREATE TEMP TABLE questions AS
            SELECT CAST(Id AS BIGINT) AS question_id,
                   CAST(PostTypeId AS BIGINT) AS question_post_type_id,
                   CreationDate AS question_created_at
            FROM posts
            WHERE PostTypeId=1
              AND CreationDate>=CAST(? AS TIMESTAMP)
              AND CreationDate<CAST(? AS TIMESTAMP)
            """,
            [bundle.context["start"], bundle.context["end"]],
        )
        con.execute(
            """
            CREATE TEMP TABLE first_answers AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_answer_id,
                   CAST(PostTypeId AS BIGINT) AS first_answer_post_type_id,
                   CreationDate AS first_answer_at
            FROM (
                SELECT q.question_id,p.Id,p.PostTypeId,p.CreationDate,
                       ROW_NUMBER() OVER (
                           PARTITION BY q.question_id
                           ORDER BY p.CreationDate,p.Id
                       ) AS event_rank
                FROM questions q
                JOIN posts p ON p.ParentId=q.question_id
                            AND p.PostTypeId=2
                            AND p.CreationDate>q.question_created_at
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE first_history AS
            WITH typed AS (
                SELECT q.question_id,h.Id,h.PostHistoryTypeId,h.CreationDate,
                       CASE
                           WHEN h.PostHistoryTypeId IN (4,5,6) THEN 'edit'
                           WHEN h.PostHistoryTypeId=10 THEN 'close'
                           WHEN h.PostHistoryTypeId=11 THEN 'reopen'
                       END AS event_kind
                FROM questions q
                JOIN history h ON h.PostId=q.question_id
                              AND h.CreationDate>q.question_created_at
                              AND h.PostHistoryTypeId IN (4,5,6,10,11)
            ), ranked AS (
                SELECT *,ROW_NUMBER() OVER (
                    PARTITION BY question_id,event_kind
                    ORDER BY CreationDate,Id
                ) AS event_rank
                FROM typed
            )
            SELECT question_id,
                   MAX(Id) FILTER (WHERE event_kind='edit' AND event_rank=1)
                       AS first_edit_history_id,
                   MAX(PostHistoryTypeId) FILTER (
                       WHERE event_kind='edit' AND event_rank=1
                   ) AS first_edit_history_type_id,
                   MAX(CreationDate) FILTER (
                       WHERE event_kind='edit' AND event_rank=1
                   ) AS first_edit_at,
                   MAX(Id) FILTER (WHERE event_kind='close' AND event_rank=1)
                       AS first_close_history_id,
                   MAX(PostHistoryTypeId) FILTER (
                       WHERE event_kind='close' AND event_rank=1
                   ) AS first_close_history_type_id,
                   MAX(CreationDate) FILTER (
                       WHERE event_kind='close' AND event_rank=1
                   ) AS first_close_at,
                   MAX(Id) FILTER (WHERE event_kind='reopen' AND event_rank=1)
                       AS first_reopen_history_id,
                   MAX(PostHistoryTypeId) FILTER (
                       WHERE event_kind='reopen' AND event_rank=1
                   ) AS first_reopen_history_type_id,
                   MAX(CreationDate) FILTER (
                       WHERE event_kind='reopen' AND event_rank=1
                   ) AS reopened_at
            FROM ranked
            GROUP BY question_id
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE first_comments AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_question_comment_id,
                   CreationDate AS first_question_comment_at
            FROM (
                SELECT q.question_id,c.Id,c.CreationDate,
                       ROW_NUMBER() OVER (
                           PARTITION BY q.question_id
                           ORDER BY c.CreationDate,c.Id
                       ) AS event_rank
                FROM questions q
                JOIN first_history h USING(question_id)
                JOIN comments c ON c.PostId=q.question_id
                               AND c.CreationDate>h.first_edit_at
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE lifecycle_classified AS
            SELECT q.question_id,q.question_post_type_id,q.question_created_at,
                   h.first_edit_history_id,h.first_edit_history_type_id,
                   h.first_edit_at,
                   c.first_question_comment_id,c.first_question_comment_at,
                   a.first_answer_id,a.first_answer_post_type_id,a.first_answer_at,
                   h.first_close_history_id,h.first_close_history_type_id,
                   h.first_close_at,
                   h.first_reopen_history_id,h.first_reopen_history_type_id,
                   h.reopened_at,
                   ROUND(EXTRACT(EPOCH FROM (h.reopened_at-q.question_created_at))
                         / 3600.0,12) AS elapsed_hours,
                   CASE
                       WHEN h.first_edit_at IS NULL
                         OR c.first_question_comment_at IS NULL
                         OR a.first_answer_at IS NULL
                         OR h.first_close_at IS NULL
                         OR h.reopened_at IS NULL
                           THEN 'missing_checkpoint'
                       WHEN NOT (
                           h.first_edit_at<c.first_question_comment_at
                           AND c.first_question_comment_at<a.first_answer_at
                       ) THEN 'edit_comment_answer_order'
                       WHEN NOT (a.first_answer_at<h.first_close_at)
                           THEN 'answer_close_order'
                       WHEN NOT (h.first_close_at<h.reopened_at)
                           THEN 'close_reopen_order'
                       WHEN NOT (
                           h.reopened_at<q.question_created_at+INTERVAL 30 DAY
                       ) THEN 'reopen_cutoff'
                       ELSE 'valid'
                   END AS chain_status
            FROM questions q
            LEFT JOIN first_history h USING(question_id)
            LEFT JOIN first_comments c USING(question_id)
            LEFT JOIN first_answers a USING(question_id)
            """
        )

        source_question_count = int(
            con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        )
        anomaly_row = con.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM questions q JOIN posts p
                 ON p.ParentId=q.question_id AND p.PostTypeId=2
                AND p.CreationDate<=q.question_created_at) AS answer_count,
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId IN (4,5,6)
                AND h.CreationDate<=q.question_created_at) AS edit_count,
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId=10
                AND h.CreationDate<=q.question_created_at) AS close_count,
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId=11
                AND h.CreationDate<=q.question_created_at) AS reopen_count
            """
        ).fetchone()
        strictly_after_exclusion_counts = {
            "answer": int(anomaly_row[0]),
            "edit": int(anomaly_row[1]),
            "close": int(anomaly_row[2]),
            "reopen": int(anomaly_row[3]),
        }
        chain_exclusion_counts = {
            "missing_checkpoint": 0,
            "edit_comment_answer_order": 0,
            "answer_close_order": 0,
            "close_reopen_order": 0,
            "reopen_cutoff": 0,
        }
        for status, count in con.execute(
            "SELECT chain_status,COUNT(*) FROM lifecycle_classified "
            "WHERE chain_status<>'valid' GROUP BY chain_status"
        ).fetchall():
            chain_exclusion_counts[str(status)] = int(count)

        cursor = con.execute(
            """
            SELECT question_id,question_post_type_id,question_created_at,
                   first_edit_history_id,first_edit_history_type_id,first_edit_at,
                   first_question_comment_id,
                   'comment' AS first_question_comment_type,
                   first_question_comment_at,
                   first_answer_id,first_answer_post_type_id,first_answer_at,
                   first_close_history_id,first_close_history_type_id,first_close_at,
                   first_reopen_history_id,first_reopen_history_type_id,reopened_at,
                   elapsed_hours
            FROM lifecycle_classified
            WHERE chain_status='valid'
            ORDER BY elapsed_hours DESC,question_id ASC
            """
        )
        names = [description[0] for description in cursor.description]
        candidates = [
            dict(zip(names, values, strict=True)) for values in cursor.fetchall()
        ]
    finally:
        con.close()

    candidate_count = len(candidates)
    if candidate_count < 10:
        raise ValueError("rel-stack ordered lifecycle requires at least 10 candidates")
    winner, runner = candidates[:2]
    winner_margin = _round12(winner["elapsed_hours"] - runner["elapsed_hours"])
    if winner_margin < 10:
        raise ValueError("rel-stack ordered lifecycle winner margin below 10 hours")
    relation_hash = lifecycle_relation_sha256(candidates)
    winner_checkpoints = {
        "question": {
            "id": int(winner["question_id"]),
            "type": int(winner["question_post_type_id"]),
            "timestamp": _canonical_timestamp(winner["question_created_at"]),
        },
        "edit": {
            "id": int(winner["first_edit_history_id"]),
            "type": int(winner["first_edit_history_type_id"]),
            "timestamp": _canonical_timestamp(winner["first_edit_at"]),
        },
        "question_comment": {
            "id": int(winner["first_question_comment_id"]),
            "type": "comment",
            "timestamp": _canonical_timestamp(winner["first_question_comment_at"]),
        },
        "answer": {
            "id": int(winner["first_answer_id"]),
            "type": int(winner["first_answer_post_type_id"]),
            "timestamp": _canonical_timestamp(winner["first_answer_at"]),
        },
        "close": {
            "id": int(winner["first_close_history_id"]),
            "type": int(winner["first_close_history_type_id"]),
            "timestamp": _canonical_timestamp(winner["first_close_at"]),
        },
        "reopen": {
            "id": int(winner["first_reopen_history_id"]),
            "type": int(winner["first_reopen_history_type_id"]),
            "timestamp": _canonical_timestamp(winner["reopened_at"]),
        },
    }
    full_answer = {
        "question_id": int(winner["question_id"]),
        "first_answer_at": _canonical_timestamp(winner["first_answer_at"]),
        "reopened_at": _canonical_timestamp(winner["reopened_at"]),
        "elapsed_hours": _round12(winner["elapsed_hours"]),
        "source_question_count": source_question_count,
        "strictly_after_exclusion_counts": strictly_after_exclusion_counts,
        "chain_exclusion_counts": chain_exclusion_counts,
        "candidate_count": candidate_count,
        "winner_key": [int(winner["question_id"])],
        "runner_up_key": [int(runner["question_id"])],
        "winner_margin": winner_margin,
        "winner_checkpoints": winner_checkpoints,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=candidate_count,
        winner_key=(int(winner["question_id"]),),
        runner_up_key=(int(runner["question_id"]),),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )


def _duckdb_competing(
    bundle: MaterializedBundle,
    policy: CompetingOutcomePolicy,
) -> OracleRun:
    required = {"posts", "postHistory", "comments", "votes"}
    if set(bundle.table_roles) != required:
        raise ValueError(
            "rel-stack competing bundle requires posts, postHistory, comments, votes"
        )
    paths = {
        role: Path(bundle.bundle_dir) / bundle.table_roles[role] for role in required
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError(
            "rel-stack competing bundle missing roles: " + ", ".join(missing)
        )
    snapshot_end = pd.Timestamp(
        bundle.diagnostics.get("source_snapshot_date", "2023-09-12")
    ) + pd.Timedelta(days=1)
    con = duckdb.connect()
    try:
        con.execute(
            "CREATE TEMP TABLE posts AS SELECT Id,PostTypeId,ParentId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["posts"])],
        )
        con.execute(
            "CREATE TEMP TABLE history AS SELECT Id,PostId,PostHistoryTypeId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["postHistory"])],
        )
        con.execute(
            "CREATE TEMP TABLE comments AS SELECT Id,PostId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["comments"])],
        )
        con.execute(
            "CREATE TEMP TABLE votes AS SELECT Id,PostId,VoteTypeId,CreationDate "
            "FROM read_parquet(?)",
            [str(paths["votes"])],
        )
        for table in ("posts", "history", "comments", "votes"):
            if con.execute(
                f"SELECT COUNT(*) FROM {table} WHERE CreationDate IS NULL"
            ).fetchone()[0]:
                raise ValueError("rel-stack competing contains null timestamps")
        con.execute(
            """
            CREATE TEMP TABLE context_questions AS
            SELECT CAST(Id AS BIGINT) AS question_id,
                   CAST(PostTypeId AS BIGINT) AS question_post_type_id,
                   CreationDate AS question_created_at,
                   STRFTIME(CreationDate,'%Y-%m') AS question_month
            FROM posts
            WHERE PostTypeId=1
              AND CreationDate>=CAST(? AS TIMESTAMP)
              AND CreationDate<CAST(? AS TIMESTAMP)
            """,
            [bundle.context["start"], bundle.context["end"]],
        )
        source_question_count = int(
            con.execute("SELECT COUNT(*) FROM context_questions").fetchone()[0]
        )
        con.execute(
            """
            CREATE TEMP TABLE questions AS
            SELECT * FROM context_questions
            WHERE question_created_at+INTERVAL 30 DAY<=CAST(? AS TIMESTAMP)
            """,
            [snapshot_end.isoformat()],
        )
        eligible_question_count = int(
            con.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        )
        temporal_row = con.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM questions q JOIN posts p
                 ON p.ParentId=q.question_id AND p.PostTypeId=2
                WHERE p.CreationDate<q.question_created_at),
              (SELECT COUNT(*) FROM questions q JOIN posts p
                 ON p.ParentId=q.question_id AND p.PostTypeId=2
                WHERE p.CreationDate=q.question_created_at),
              (SELECT COUNT(*) FROM questions q JOIN posts p
                 ON p.ParentId=q.question_id AND p.PostTypeId=2
                WHERE p.CreationDate>=q.question_created_at+INTERVAL 30 DAY),
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId=10
                WHERE h.CreationDate<q.question_created_at),
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId=10
                WHERE h.CreationDate=q.question_created_at),
              (SELECT COUNT(*) FROM questions q JOIN history h
                 ON h.PostId=q.question_id AND h.PostHistoryTypeId=10
                WHERE h.CreationDate>=q.question_created_at+INTERVAL 30 DAY)
            """
        ).fetchone()
        temporal_exclusion_counts = {
            "incomplete_horizon_questions": (
                source_question_count - eligible_question_count
            ),
            "answer_strictly_pre_creation": int(temporal_row[0]),
            "answer_equal_creation": int(temporal_row[1]),
            "answer_at_or_after_30d": int(temporal_row[2]),
            "close_strictly_pre_creation": int(temporal_row[3]),
            "close_equal_creation": int(temporal_row[4]),
            "close_at_or_after_30d": int(temporal_row[5]),
        }
        con.execute(
            """
            CREATE TEMP TABLE first_answers AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_answer_id,
                   CAST(PostTypeId AS BIGINT) AS first_answer_post_type_id,
                   CreationDate AS first_answer_at
            FROM (
                SELECT q.question_id,p.Id,p.PostTypeId,p.CreationDate,
                       ROW_NUMBER() OVER (
                           PARTITION BY q.question_id
                           ORDER BY p.CreationDate,p.Id
                       ) AS event_rank
                FROM questions q
                JOIN posts p ON p.ParentId=q.question_id
                            AND p.PostTypeId=2
                            AND p.CreationDate>q.question_created_at
                            AND p.CreationDate<q.question_created_at+INTERVAL 30 DAY
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE first_closes AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_close_history_id,
                   CAST(PostHistoryTypeId AS BIGINT) AS first_close_history_type_id,
                   CreationDate AS first_close_at
            FROM (
                SELECT q.question_id,h.Id,h.PostHistoryTypeId,h.CreationDate,
                       ROW_NUMBER() OVER (
                           PARTITION BY q.question_id
                           ORDER BY h.CreationDate,h.Id
                       ) AS event_rank
                FROM questions q
                JOIN history h ON h.PostId=q.question_id
                              AND h.PostHistoryTypeId=10
                              AND h.CreationDate>q.question_created_at
                              AND h.CreationDate<q.question_created_at+INTERVAL 30 DAY
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE raw_after_flags AS
            SELECT q.question_id,
                   COUNT(p.Id) FILTER (
                       WHERE p.PostTypeId=2
                         AND p.CreationDate>q.question_created_at
                   )>0 AS has_raw_answer_after,
                   COUNT(h.Id) FILTER (
                       WHERE h.PostHistoryTypeId=10
                         AND h.CreationDate>q.question_created_at
                   )>0 AS has_raw_close_after
            FROM questions q
            LEFT JOIN posts p ON p.ParentId=q.question_id
            LEFT JOIN history h ON h.PostId=q.question_id
            GROUP BY q.question_id
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE outcomes AS
            WITH selected AS (
                SELECT q.*,a.first_answer_id,a.first_answer_post_type_id,
                       a.first_answer_at,c.first_close_history_id,
                       c.first_close_history_type_id,c.first_close_at,
                       f.has_raw_answer_after,f.has_raw_close_after
                FROM questions q
                LEFT JOIN first_answers a USING(question_id)
                LEFT JOIN first_closes c USING(question_id)
                JOIN raw_after_flags f USING(question_id)
            ), classified AS (
                SELECT *,
                    CASE
                      WHEN first_answer_at IS NOT NULL
                       AND first_close_at IS NOT NULL
                       AND first_answer_at=first_close_at THEN 'tie'
                      WHEN first_answer_at IS NULL AND first_close_at IS NULL
                       AND (has_raw_answer_after OR has_raw_close_after)
                           THEN 'outside_30_day_only'
                      WHEN first_answer_at IS NULL AND first_close_at IS NULL
                           THEN 'neither'
                      ELSE 'resolved'
                    END AS outcome_status,
                    CASE
                      WHEN first_answer_at IS NOT NULL
                       AND (first_close_at IS NULL OR first_answer_at<first_close_at)
                           THEN 'answer'
                      WHEN first_close_at IS NOT NULL
                       AND (first_answer_at IS NULL OR first_close_at<first_answer_at)
                           THEN 'close'
                    END AS outcome
                FROM selected
            )
            SELECT *,
                CASE WHEN outcome='answer' THEN 'posts' ELSE 'postHistory' END
                    AS outcome_event_source,
                CASE WHEN outcome='answer' THEN first_answer_id
                     ELSE first_close_history_id END AS outcome_event_id,
                CASE WHEN outcome='answer' THEN 2 ELSE 10 END
                    AS outcome_event_type_id,
                CASE WHEN outcome='answer' THEN first_answer_at
                     ELSE first_close_at END AS outcome_at,
                EPOCH_NS(
                    CASE WHEN outcome='answer' THEN first_answer_at
                         ELSE first_close_at END
                )-EPOCH_NS(question_created_at) AS outcome_elapsed_nanoseconds
            FROM classified
            """
        )
        exclusion_rows = dict(
            con.execute(
                "SELECT outcome_status,COUNT(*) FROM outcomes "
                "WHERE outcome_status<>'resolved' GROUP BY outcome_status"
            ).fetchall()
        )
        outcome_exclusion_counts = {
            "tie": int(exclusion_rows.get("tie", 0)),
            "neither": int(exclusion_rows.get("neither", 0)),
            "outside_30_day_only": int(exclusion_rows.get("outside_30_day_only", 0)),
        }
        con.execute(
            """
            CREATE TEMP TABLE monthly_support AS
            SELECT question_month,
                   COUNT(*)::BIGINT AS resolved_count,
                   COUNT(*) FILTER (WHERE outcome='answer')::BIGINT
                       AS answer_before_close_count,
                   ROUND(
                       COUNT(*) FILTER (WHERE outcome='answer')::DOUBLE/COUNT(*),
                       12
                   ) AS answer_share
            FROM outcomes
            WHERE outcome_status='resolved'
            GROUP BY question_month
            """
        )
        support_cursor = con.execute(
            "SELECT question_month,resolved_count,answer_before_close_count,"
            "answer_share FROM monthly_support ORDER BY question_month"
        )
        resolved_month_support = {
            str(month): {
                "resolved_count": int(resolved_count),
                "answer_before_close_count": int(answer_count),
                "answer_share": _round12(answer_share),
            }
            for month, resolved_count, answer_count, answer_share in support_cursor.fetchall()
        }
        con.execute(
            """
            CREATE TEMP TABLE stage1 AS
            SELECT 'stage1' AS stage,
                   e.question_month AS earlier_month,
                   s.question_month AS selected_month,
                   e.resolved_count AS earlier_resolved_count,
                   s.resolved_count AS selected_resolved_count,
                   e.answer_before_close_count
                       AS earlier_answer_before_close_count,
                   s.answer_before_close_count
                       AS selected_answer_before_close_count,
                   e.answer_share AS earlier_answer_share,
                   s.answer_share AS selected_answer_share,
                   ROUND(s.answer_share-e.answer_share,12) AS share_delta,
                   ROUND(ABS(ROUND(s.answer_share-e.answer_share,12)),12)
                       AS abs_share_delta
            FROM monthly_support e
            JOIN monthly_support s
              ON STRPTIME(s.question_month||'-01','%Y-%m-%d')
               =STRPTIME(e.question_month||'-01','%Y-%m-%d')+INTERVAL 1 MONTH
            WHERE e.resolved_count>=? AND s.resolved_count>=?
            """,
            [policy.minimum_resolved_per_month, policy.minimum_resolved_per_month],
        )
        stage1_cursor = con.execute(
            "SELECT * FROM stage1 ORDER BY earlier_month,selected_month"
        )
        stage1_names = [column[0] for column in stage1_cursor.description]
        stage1_identity = [
            dict(zip(stage1_names, values, strict=True))
            for values in stage1_cursor.fetchall()
        ]
        if len(stage1_identity) < 2:
            raise ValueError(
                "rel-stack competing requires at least two Stage-1 candidates"
            )
        stage1_ranked = sorted(
            stage1_identity,
            key=lambda row: (-row["abs_share_delta"], row["selected_month"]),
        )
        stage1_winner, stage1_runner = stage1_ranked[:2]
        if stage1_winner["abs_share_delta"] < policy.minimum_winner_abs_share_delta:
            raise ValueError("rel-stack competing winner abs_share_delta below gate")
        stage1_winner_margin = _round12(
            stage1_winner["abs_share_delta"] - stage1_runner["abs_share_delta"]
        )
        if stage1_winner_margin < policy.minimum_stage1_winner_margin:
            raise ValueError("rel-stack competing Stage-1 winner margin below gate")

        con.execute(
            """
            CREATE TEMP TABLE first_qualifying_comments AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_qualifying_question_comment_id,
                   CreationDate AS first_qualifying_question_comment_at,
                   qualifying_question_comment_count
            FROM (
                SELECT o.question_id,c.Id,c.CreationDate,
                       COUNT(*) OVER (PARTITION BY o.question_id)
                           AS qualifying_question_comment_count,
                       ROW_NUMBER() OVER (
                           PARTITION BY o.question_id
                           ORDER BY c.CreationDate,c.Id
                       ) AS event_rank
                FROM outcomes o
                JOIN (SELECT DISTINCT selected_month FROM stage1) m
                  ON m.selected_month=o.question_month
                JOIN comments c ON c.PostId=o.question_id
                               AND c.CreationDate>=o.question_created_at
                               AND c.CreationDate<o.question_created_at
                                                  +INTERVAL 48 HOUR
                WHERE o.outcome_status='resolved'
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE first_qualifying_votes AS
            SELECT question_id,
                   CAST(Id AS BIGINT) AS first_qualifying_vote_id,
                   CAST(VoteTypeId AS BIGINT) AS first_qualifying_vote_type_id,
                   CAST(CreationDate AS DATE) AS first_qualifying_vote_date,
                   qualifying_two_calendar_day_vote_count
            FROM (
                SELECT o.question_id,v.Id,v.VoteTypeId,v.CreationDate,
                       COUNT(*) OVER (PARTITION BY o.question_id)
                           AS qualifying_two_calendar_day_vote_count,
                       ROW_NUMBER() OVER (
                           PARTITION BY o.question_id
                           ORDER BY v.CreationDate,v.Id
                       ) AS event_rank
                FROM outcomes o
                JOIN (SELECT DISTINCT selected_month FROM stage1) m
                  ON m.selected_month=o.question_month
                JOIN votes v ON v.PostId=o.question_id
                            AND v.VoteTypeId IN (2,3)
                            AND CAST(v.CreationDate AS DATE) IN (
                                CAST(o.question_created_at AS DATE),
                                CAST(o.question_created_at AS DATE)+INTERVAL 1 DAY
                            )
                WHERE o.outcome_status='resolved'
            ) ranked
            WHERE event_rank=1
            """
        )
        con.execute(
            """
            CREATE TEMP TABLE engagement AS
            SELECT o.*,c.first_qualifying_question_comment_id,
                   c.first_qualifying_question_comment_at,
                   c.qualifying_question_comment_count,
                   v.first_qualifying_vote_id,v.first_qualifying_vote_type_id,
                   v.first_qualifying_vote_date,
                   v.qualifying_two_calendar_day_vote_count
            FROM outcomes o
            JOIN (SELECT DISTINCT selected_month FROM stage1) m
              ON m.selected_month=o.question_month
            LEFT JOIN first_qualifying_comments c USING(question_id)
            LEFT JOIN first_qualifying_votes v USING(question_id)
            WHERE o.outcome_status='resolved'
            """
        )
        engagement_counts = con.execute(
            """
            SELECT
              COUNT(*) FILTER (
                WHERE first_qualifying_question_comment_id IS NULL
                  AND first_qualifying_vote_id IS NOT NULL
              ),
              COUNT(*) FILTER (
                WHERE first_qualifying_question_comment_id IS NOT NULL
                  AND first_qualifying_vote_id IS NULL
              ),
              COUNT(*) FILTER (
                WHERE first_qualifying_question_comment_id IS NULL
                  AND first_qualifying_vote_id IS NULL
              )
            FROM engagement
            """
        ).fetchone()
        engagement_exclusion_counts = {
            "missing_question_comment": int(engagement_counts[0]),
            "missing_two_calendar_day_vote": int(engagement_counts[1]),
            "missing_both": int(engagement_counts[2]),
        }
        stage2_cursor = con.execute(
            """
            SELECT 'stage2' AS stage,question_month AS selected_month,
                   question_id,question_post_type_id,question_created_at,
                   outcome,outcome_event_source,outcome_event_id,
                   outcome_event_type_id,outcome_at,outcome_elapsed_nanoseconds,
                   qualifying_question_comment_count,
                   first_qualifying_question_comment_id,
                   'comment' AS first_qualifying_question_comment_type,
                   first_qualifying_question_comment_at,
                   qualifying_two_calendar_day_vote_count,
                   first_qualifying_vote_id,first_qualifying_vote_type_id,
                   first_qualifying_vote_date
            FROM engagement
            WHERE first_qualifying_question_comment_id IS NOT NULL
              AND first_qualifying_vote_id IS NOT NULL
            ORDER BY question_month,question_id
            """
        )
        stage2_names = [column[0] for column in stage2_cursor.description]
        stage2_rows = [
            dict(zip(stage2_names, values, strict=True))
            for values in stage2_cursor.fetchall()
        ]
        for row in stage2_rows:
            row["hours_to_outcome"] = _hours_from_ns(
                row.pop("outcome_elapsed_nanoseconds")
            )
        resolved_question_count = int(
            con.execute(
                "SELECT COUNT(*) FROM outcomes WHERE outcome_status='resolved'"
            ).fetchone()[0]
        )
    finally:
        con.close()

    rows_by_month: dict[str, list[dict[str, Any]]] = {}
    for row in stage2_rows:
        rows_by_month.setdefault(str(row["selected_month"]), []).append(row)
    stage2_by_stage1 = [
        {
            "stage1_key": str(stage1_row["selected_month"]),
            "rows": sorted(
                rows_by_month.get(str(stage1_row["selected_month"]), []),
                key=lambda row: row["question_id"],
            ),
        }
        for stage1_row in stage1_identity
    ]
    selected_month = str(stage1_winner["selected_month"])
    selected_stage2 = next(
        group["rows"]
        for group in stage2_by_stage1
        if group["stage1_key"] == selected_month
    )
    if len(selected_stage2) < policy.minimum_selected_stage2_candidates:
        raise ValueError("rel-stack competing selected Stage-2 support below gate")
    stage2_ranked = sorted(
        selected_stage2,
        key=lambda row: (-row["hours_to_outcome"], row["question_id"]),
    )
    stage2_winner, stage2_runner = stage2_ranked[:2]
    stage2_winner_margin = _round12(
        stage2_winner["hours_to_outcome"] - stage2_runner["hours_to_outcome"]
    )
    if stage2_winner_margin < policy.minimum_stage2_winner_margin_hours:
        raise ValueError("rel-stack competing Stage-2 winner margin below gate")
    stage1_hash, stage2_hash, combined_hash = competing_relation_hashes(
        stage1_identity,
        stage2_by_stage1,
    )
    stage2_candidate_counts = {
        group["stage1_key"]: len(group["rows"]) for group in stage2_by_stage1
    }
    full_answer = {
        "selected_month": selected_month,
        "question_id": int(stage2_winner["question_id"]),
        "outcome": str(stage2_winner["outcome"]),
        "hours_to_outcome": _round12(stage2_winner["hours_to_outcome"]),
        "source_question_count": source_question_count,
        "temporal_exclusion_counts": temporal_exclusion_counts,
        "resolved_question_count": resolved_question_count,
        "outcome_exclusion_counts": outcome_exclusion_counts,
        "resolved_month_support": resolved_month_support,
        "stage1_candidate_count": len(stage1_identity),
        "stage1_winner_key": [
            str(stage1_winner["earlier_month"]),
            selected_month,
        ],
        "stage1_runner_up_key": [
            str(stage1_runner["earlier_month"]),
            str(stage1_runner["selected_month"]),
        ],
        "stage1_winner_margin": stage1_winner_margin,
        "stage1_winner_abs_share_delta": _round12(stage1_winner["abs_share_delta"]),
        "stage2_candidate_counts": stage2_candidate_counts,
        "selected_stage2_candidate_count": len(selected_stage2),
        "stage2_winner_key": [selected_month, int(stage2_winner["question_id"])],
        "stage2_runner_up_key": [
            selected_month,
            int(stage2_runner["question_id"]),
        ],
        "stage2_winner_margin": stage2_winner_margin,
        "engagement_exclusion_counts": engagement_exclusion_counts,
        "stage1_relation_sha256": stage1_hash,
        "stage2_relation_sha256": stage2_hash,
        "candidate_relation_sha256": combined_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(stage1_identity),
        winner_key=(str(stage1_winner["earlier_month"]), selected_month),
        runner_up_key=(
            str(stage1_runner["earlier_month"]),
            str(stage1_runner["selected_month"]),
        ),
        winner_margin=stage1_winner_margin,
        candidate_relation_sha256=combined_hash,
    )
