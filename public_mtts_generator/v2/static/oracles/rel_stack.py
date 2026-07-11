from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Mapping

import duckdb
import pandas as pd

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_ORDERED_LIFECYCLE,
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


def execute_rel_stack_pandas(
    operator_family: str,
    bundle: MaterializedBundle,
) -> OracleRun:
    if operator_family == REL_STACK_ORDERED_LIFECYCLE:
        return _pandas_lifecycle(bundle)
    raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")


def execute_rel_stack_duckdb(
    operator_family: str,
    bundle: MaterializedBundle,
) -> OracleRun:
    if operator_family != REL_STACK_ORDERED_LIFECYCLE:
        raise ValueError(f"unknown or unsupported rel-stack family: {operator_family}")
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
