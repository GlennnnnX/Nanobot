from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest


PROJECTED_SCHEMAS = {
    "posts": pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("PostTypeId", pa.int64()),
            pa.field("ParentId", pa.int64()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    ),
    "postHistory": pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("PostId", pa.int64()),
            pa.field("PostHistoryTypeId", pa.int64()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    ),
    "comments": pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("PostId", pa.int64()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    ),
    "votes": pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("PostId", pa.int64()),
            pa.field("VoteTypeId", pa.int64()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    ),
}


def _table(rows: list[dict[str, object]], schema: pa.Schema) -> pa.Table:
    columns = {
        field.name: pa.array(
            [row.get(field.name) for row in rows],
            type=field.type,
        )
        for field in schema
    }
    return pa.Table.from_pydict(columns, schema=schema)


def _write_rel_stack_fixture(root: Path) -> Path:
    source = root / "db"
    source.mkdir(parents=True)
    posts_schema = pa.schema(
        [
            *PROJECTED_SCHEMAS["posts"],
            pa.field("OwnerUserId", pa.int64()),
            pa.field("Score", pa.int64()),
            pa.field("AnswerCount", pa.int64()),
            pa.field("AcceptedAnswerId", pa.int64()),
            pa.field("ClosedDate", pa.timestamp("ns")),
            pa.field("Title", pa.string()),
            pa.field("Tags", pa.string()),
            pa.field("Body", pa.string()),
        ]
    )
    posts = [
        {
            "Id": 100,
            "PostTypeId": 1,
            "ParentId": None,
            "CreationDate": pd.Timestamp("2014-06-01 12:00:00"),
            "OwnerUserId": 1,
            "Score": 999,
            "AnswerCount": 4,
            "AcceptedAnswerId": 103,
            "ClosedDate": pd.Timestamp("2014-06-20"),
            "Title": "future-leak distractor",
            "Tags": "<python>",
            "Body": "not materialized",
        },
        # Linked rows are retained regardless of event time or PostTypeId.
        {
            "Id": 101,
            "PostTypeId": 2,
            "ParentId": 100,
            "CreationDate": pd.Timestamp("2014-05-31 23:00:00"),
        },
        {
            "Id": 102,
            "PostTypeId": 2,
            "ParentId": 100,
            "CreationDate": pd.Timestamp("2014-06-01 12:00:00"),
        },
        {
            "Id": 103,
            "PostTypeId": 2,
            "ParentId": 100,
            "CreationDate": pd.Timestamp("2014-06-02 12:00:00"),
        },
        {
            "Id": 104,
            "PostTypeId": 2,
            "ParentId": 100,
            "CreationDate": pd.Timestamp("2016-07-01 00:00:00"),
        },
        {
            "Id": 105,
            "PostTypeId": 3,
            "ParentId": 100,
            "CreationDate": pd.Timestamp("2014-06-03 00:00:00"),
        },
        {
            "Id": 200,
            "PostTypeId": 1,
            "ParentId": None,
            "CreationDate": pd.Timestamp("2013-12-31 23:59:59"),
        },
        {
            "Id": 201,
            "PostTypeId": 2,
            "ParentId": 200,
            "CreationDate": pd.Timestamp("2014-06-02 00:00:00"),
        },
        {
            "Id": 300,
            "PostTypeId": 1,
            "ParentId": None,
            "CreationDate": pd.Timestamp("2016-01-01 00:00:00"),
        },
    ]
    pq.write_table(_table(posts, posts_schema), source / "posts.parquet")

    history_schema = pa.schema(
        [
            *PROJECTED_SCHEMAS["postHistory"],
            pa.field("UserId", pa.int64()),
            pa.field("Text", pa.string()),
            pa.field("Comment", pa.string()),
        ]
    )
    history = [
        {
            "Id": 1000,
            "PostId": 100,
            "PostHistoryTypeId": 4,
            "CreationDate": pd.Timestamp("2014-05-31 23:30"),
        },
        {
            "Id": 1001,
            "PostId": 100,
            "PostHistoryTypeId": 4,
            "CreationDate": pd.Timestamp("2014-06-01 12:00"),
        },
        {
            "Id": 1002,
            "PostId": 100,
            "PostHistoryTypeId": 99,
            "CreationDate": pd.Timestamp("2014-06-01 12:30"),
        },
        {
            "Id": 1003,
            "PostId": 100,
            "PostHistoryTypeId": 4,
            "CreationDate": pd.Timestamp("2014-06-01 13:00"),
        },
        {
            "Id": 1004,
            "PostId": 100,
            "PostHistoryTypeId": 10,
            "CreationDate": pd.Timestamp("2014-06-03 12:00"),
        },
        {
            "Id": 1005,
            "PostId": 100,
            "PostHistoryTypeId": 11,
            "CreationDate": pd.Timestamp("2014-06-04 12:00"),
        },
        {
            "Id": 1006,
            "PostId": 100,
            "PostHistoryTypeId": 11,
            "CreationDate": pd.Timestamp("2015-08-01"),
        },
        {
            "Id": 1010,
            "PostId": 103,
            "PostHistoryTypeId": 5,
            "CreationDate": pd.Timestamp("2014-06-02 12:00"),
        },
        {
            "Id": 1050,
            "PostId": 105,
            "PostHistoryTypeId": 12,
            "CreationDate": pd.Timestamp("2014-06-03 01:00"),
        },
        {
            "Id": 2000,
            "PostId": 200,
            "PostHistoryTypeId": 4,
            "CreationDate": pd.Timestamp("2014-06-01"),
        },
    ]
    pq.write_table(_table(history, history_schema), source / "postHistory.parquet")

    comments_schema = pa.schema(
        [
            *PROJECTED_SCHEMAS["comments"],
            pa.field("UserId", pa.int64()),
            pa.field("Text", pa.string()),
        ]
    )
    comments = [
        {"Id": 2000, "PostId": 100, "CreationDate": pd.Timestamp("2014-05-31 23:00")},
        {"Id": 2001, "PostId": 100, "CreationDate": pd.Timestamp("2014-06-01 12:00")},
        {"Id": 2002, "PostId": 100, "CreationDate": pd.Timestamp("2014-06-01 14:00")},
        {"Id": 2003, "PostId": 100, "CreationDate": pd.Timestamp("2015-09-01")},
        {"Id": 2010, "PostId": 103, "CreationDate": pd.Timestamp("2014-06-02 13:00")},
        {"Id": 2050, "PostId": 105, "CreationDate": pd.Timestamp("2014-06-03 02:00")},
        {"Id": 2200, "PostId": 200, "CreationDate": pd.Timestamp("2014-06-01")},
    ]
    pq.write_table(_table(comments, comments_schema), source / "comments.parquet")

    votes_schema = pa.schema(
        [
            *PROJECTED_SCHEMAS["votes"],
            pa.field("UserId", pa.int64()),
        ]
    )
    votes = [
        # Date-precision vote earlier than the question timestamp is retained.
        {
            "Id": 3000,
            "PostId": 100,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2014-06-01"),
        },
        {
            "Id": 3001,
            "PostId": 100,
            "VoteTypeId": 3,
            "CreationDate": pd.Timestamp("2014-06-02"),
        },
        {
            "Id": 3002,
            "PostId": 100,
            "VoteTypeId": 1,
            "CreationDate": pd.Timestamp("2014-06-02"),
        },
        {
            "Id": 3003,
            "PostId": 100,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2016-10-01"),
        },
        {
            "Id": 3010,
            "PostId": 103,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2014-06-02"),
        },
        {
            "Id": 3050,
            "PostId": 105,
            "VoteTypeId": 99,
            "CreationDate": pd.Timestamp("2014-06-03"),
        },
        {
            "Id": 3090,
            "PostId": None,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2014-06-15"),
        },
        {
            "Id": 3091,
            "PostId": None,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2013-12-31"),
        },
        {
            "Id": 3092,
            "PostId": None,
            "VoteTypeId": 3,
            "CreationDate": pd.Timestamp("2015-01-30"),
        },
        {
            "Id": 3093,
            "PostId": None,
            "VoteTypeId": 3,
            "CreationDate": pd.Timestamp("2015-01-31"),
        },
        {
            "Id": 3200,
            "PostId": 200,
            "VoteTypeId": 2,
            "CreationDate": pd.Timestamp("2014-06-01"),
        },
    ]
    pq.write_table(_table(votes, votes_schema), source / "votes.parquet")

    badges_schema = pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("UserId", pa.int64()),
            pa.field("Class", pa.int64()),
            pa.field("Name", pa.string()),
            pa.field("TagBased", pa.bool_()),
            pa.field("Date", pa.timestamp("ns")),
        ]
    )
    pq.write_table(
        _table(
            [
                {
                    "Id": 1,
                    "UserId": 1,
                    "Class": 1,
                    "Name": "x",
                    "TagBased": False,
                    "Date": pd.Timestamp("2014-01-01"),
                }
            ],
            badges_schema,
        ),
        source / "badges.parquet",
    )
    links_schema = pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("RelatedPostId", pa.int64()),
            pa.field("PostId", pa.int64()),
            pa.field("LinkTypeId", pa.int64()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    )
    pq.write_table(
        _table(
            [
                {
                    "Id": 1,
                    "RelatedPostId": 200,
                    "PostId": 100,
                    "LinkTypeId": 1,
                    "CreationDate": pd.Timestamp("2014-06-01"),
                }
            ],
            links_schema,
        ),
        source / "postLinks.parquet",
    )
    users_schema = pa.schema(
        [
            pa.field("Id", pa.int64()),
            pa.field("AccountId", pa.float64()),
            pa.field("DisplayName", pa.string()),
            pa.field("CreationDate", pa.timestamp("ns")),
        ]
    )
    pq.write_table(
        _table(
            [
                {
                    "Id": 1,
                    "AccountId": 1.0,
                    "DisplayName": "user",
                    "CreationDate": pd.Timestamp("2013-01-01"),
                }
            ],
            users_schema,
        ),
        source / "users.parquet",
    )
    (root / "db.zip").write_bytes(b"fixture rel-stack archive")
    (root / "source_manifest.json").write_text(
        json.dumps(
            {
                "source_ref": "rel-stack",
                "raw_snapshot_date": "1900-01-01",
                "retrieved_at_utc": "2026-07-11T09:21:08Z",
                "archive": {"sha256": "manifest-is-not-the-trust-root"},
                "files": {
                    path.name: "manifest-is-not-the-trust-root"
                    for path in source.glob("*.parquet")
                },
            }
        ),
        encoding="utf-8",
    )
    return source


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _trust_fixture(monkeypatch: pytest.MonkeyPatch, source: Path) -> None:
    import public_mtts_generator.v2.static.datasets.rel_stack as module

    monkeypatch.setattr(
        module,
        "REL_STACK_RAW_SHA256",
        {
            filename: _sha256(source / filename)
            for filename in module.REL_STACK_RAW_SHA256
        },
    )
    monkeypatch.setattr(
        module,
        "REL_STACK_ARCHIVE_SHA256",
        _sha256(source.parent / module.REL_STACK_ARCHIVE_NAME),
    )


@pytest.fixture()
def rel_stack_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = _write_rel_stack_fixture(tmp_path / "rel-stack")
    _trust_fixture(monkeypatch, source)
    return source


def _read_bundle_table(bundle, role: str) -> pd.DataFrame:
    return pd.read_parquet(bundle.bundle_dir / bundle.table_roles[role])


def _assert_projected_schema(bundle, role: str) -> None:
    actual = pq.read_schema(bundle.bundle_dir / bundle.table_roles[role])
    assert actual.equals(PROJECTED_SCHEMAS[role], check_metadata=False)


def _write_lifecycle_oracle_bundle(root: Path):
    from public_mtts_generator.v2.static.contracts import MaterializedBundle

    root.mkdir(parents=True)
    base = pd.Timestamp("2020-01-01")
    valid_reopen_hours = (719, 707, 680, 650, 620, 590, 560, 530, 500, 470)
    creation_by_question = {question_id: base for question_id in range(100, 110)}
    creation_by_question.update({question_id: base for question_id in range(200, 204)})

    posts: list[dict[str, object]] = []
    history: list[dict[str, object]] = []
    comments: list[dict[str, object]] = []
    for question_id, creation in creation_by_question.items():
        posts.append(
            {
                "Id": question_id,
                "PostTypeId": 1,
                "ParentId": None,
                "CreationDate": creation,
            }
        )

    def add_answer(answer_id: int, question_id: int, hours: float) -> None:
        posts.append(
            {
                "Id": answer_id,
                "PostTypeId": 2,
                "ParentId": question_id,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    def add_history(
        event_id: int, question_id: int, event_type: int, hours: float
    ) -> None:
        history.append(
            {
                "Id": event_id,
                "PostId": question_id,
                "PostHistoryTypeId": event_type,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    def add_comment(comment_id: int, post_id: int, hours: float) -> None:
        question_id = 100 if post_id == 8100 else post_id
        comments.append(
            {
                "Id": comment_id,
                "PostId": post_id,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    # q100 freezes pre/equal anomalies plus all same-time Id tie-breaks.
    add_answer(8100, 100, -1)
    add_answer(8101, 100, 0)
    add_answer(10100, 100, 72)
    add_answer(19100, 100, 72)
    add_history(18100, 100, 4, 0)
    add_history(18101, 100, 10, -1)
    add_history(18102, 100, 11, 0)
    add_history(20100, 100, 4, 24)
    add_history(29100, 100, 5, 24)
    add_history(30100, 100, 10, 96)
    add_history(39100, 100, 10, 96)
    add_history(40100, 100, 11, 719)
    add_history(49100, 100, 11, 719)
    add_comment(48100, 100, 24)  # Equal to edit: not strictly after it.
    add_comment(48101, 8100, 36)  # Answer comment: never a question checkpoint.
    add_comment(50100, 100, 48)
    add_comment(59100, 100, 48)

    for offset, question_id in enumerate(range(101, 110), start=1):
        add_answer(10000 + question_id, question_id, 72)
        add_history(20000 + question_id, question_id, 4, 24)
        add_history(30000 + question_id, question_id, 10, 96)
        add_history(
            40000 + question_id,
            question_id,
            11,
            valid_reopen_hours[offset],
        )
        add_comment(50000 + question_id, question_id, 48)

    # These four rows must remain rejected after selecting global-first events.
    # A later event may not repair an already selected out-of-order checkpoint.
    add_answer(10200, 200, 36)
    add_answer(19200, 200, 72)
    add_history(20200, 200, 4, 24)
    add_history(30200, 200, 10, 96)
    add_history(40200, 200, 11, 120)
    add_comment(50200, 200, 48)

    add_answer(10201, 201, 72)
    add_history(20201, 201, 4, 24)
    add_history(30201, 201, 10, 60)
    add_history(39201, 201, 10, 96)
    add_history(40201, 201, 11, 120)
    add_comment(50201, 201, 48)

    add_answer(10202, 202, 72)
    add_history(20202, 202, 4, 24)
    add_history(30202, 202, 10, 96)
    add_history(40202, 202, 11, 80)
    add_history(49202, 202, 11, 120)
    add_comment(50202, 202, 48)

    add_answer(10203, 203, 72)
    add_history(20203, 203, 4, 24)
    add_history(30203, 203, 10, 96)
    add_history(40203, 203, 11, 720)
    add_comment(50203, 203, 48)

    assert len(posts) == 32
    assert len(history) == 50
    assert len(comments) == 17
    tables = {
        "posts": posts,
        "postHistory": history,
        "comments": comments,
    }
    filenames: dict[str, str] = {}
    for role, rows in tables.items():
        filename = f"{role}.parquet"
        pq.write_table(_table(rows, PROJECTED_SCHEMAS[role]), root / filename)
        filenames[role] = filename
    return MaterializedBundle(
        context={"start": "2020-01-01", "end": "2022-01-01"},
        table_roles=filenames,
        diagnostics={},
        bundle_dir=root,
    )


def _write_competing_oracle_bundle(root: Path):
    from public_mtts_generator.v2.static.contracts import MaterializedBundle
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME_POLICY,
    )

    root.mkdir(parents=True)
    question_ids = (
        101,
        102,
        103,
        104,
        105,
        106,
        107,
        201,
        202,
        203,
        204,
        301,
        302,
        303,
        304,
        401,
        402,
        403,
        404,
        705,
    )
    creation_by_question = {
        question_id: pd.Timestamp(
            f"2021-{question_id // 100:02d}-{question_id % 100:02d} 12:00"
        )
        for question_id in question_ids
    }
    creation_by_question.update(
        {
            402: pd.Timestamp("2021-04-02 23:30"),
            403: pd.Timestamp("2021-04-03 00:30"),
            705: pd.Timestamp("2021-07-15 12:00"),
        }
    )
    posts = [
        {
            "Id": question_id,
            "PostTypeId": 1,
            "ParentId": None,
            "CreationDate": creation,
        }
        for question_id, creation in creation_by_question.items()
    ]
    history: list[dict[str, object]] = []
    comments: list[dict[str, object]] = []
    votes: list[dict[str, object]] = []

    def add_answer(
        question_id: int,
        hours: float,
        *,
        answer_id: int | None = None,
    ) -> None:
        posts.append(
            {
                "Id": answer_id if answer_id is not None else 10000 + question_id,
                "PostTypeId": 2,
                "ParentId": question_id,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    def add_close(
        question_id: int,
        hours: float,
        *,
        history_id: int | None = None,
    ) -> None:
        history.append(
            {
                "Id": history_id if history_id is not None else 30000 + question_id,
                "PostId": question_id,
                "PostHistoryTypeId": 10,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    outcome_hours = {
        101: (100, 200),
        102: (200, 100),
        103: (210, 110),
        104: (220, 120),
        201: (120, 220),
        202: (130, 230),
        203: (240, 140),
        204: (250, 150),
        301: (160, 260),
        302: (170, 270),
        303: (280, 180),
        304: (290, 190),
        401: (500, 600),
        402: (480 + 1801 / 3600, 600),
        403: (300, 500),
        404: (20, 200),
    }
    for question_id, (answer_hours, close_hours) in outcome_hours.items():
        add_answer(question_id, answer_hours)
        add_close(question_id, close_hours)
    add_answer(105, 100)
    add_close(105, 100)
    add_answer(107, 720)
    add_close(107, 721)
    add_answer(401, -1, answer_id=8401)
    add_answer(401, 0, answer_id=8402)
    add_answer(401, 500, answer_id=19401)
    add_close(203, -1, history_id=18203)
    add_close(203, 0, history_id=18204)
    add_close(203, 140, history_id=39203)

    def add_comment(
        comment_id: int,
        post_id: int,
        question_id: int,
        hours: float,
    ) -> None:
        comments.append(
            {
                "Id": comment_id,
                "PostId": post_id,
                "CreationDate": creation_by_question[question_id]
                + pd.Timedelta(hours=hours),
            }
        )

    for question_id, hours in (
        (201, 0),
        (202, 48),
        (203, 1),
        (204, 1),
        (301, 1),
        (303, 48),
        (304, 1),
        (401, 0),
        (402, 47 + 59 / 60),
        (403, 1),
    ):
        add_comment(50000 + question_id, question_id, question_id, hours)
    add_comment(50404, 10404, 404, 21)
    add_comment(59404, 404, 404, 48)

    def add_vote(
        vote_id: int,
        question_id: int,
        vote_type: int,
        vote_date: str,
    ) -> None:
        votes.append(
            {
                "Id": vote_id,
                "PostId": question_id,
                "VoteTypeId": vote_type,
                "CreationDate": pd.Timestamp(vote_date),
            }
        )

    add_vote(60201, 201, 2, "2021-02-01")
    add_vote(60202, 202, 2, "2021-02-02")
    add_vote(60203, 203, 3, "2021-02-04")
    add_vote(60204, 204, 1, "2021-02-04")
    add_vote(69204, 204, 2, "2021-02-06")
    add_vote(60302, 302, 2, "2021-03-02")
    add_vote(60303, 303, 2, "2021-03-03")
    add_vote(60304, 304, 2, "2021-03-06")
    add_vote(60401, 401, 2, "2021-04-01")
    add_vote(60402, 402, 3, "2021-04-03")
    add_vote(60403, 403, 2, "2021-04-04")
    add_vote(60404, 404, 2, "2021-04-04")

    tables = {
        "posts": posts,
        "postHistory": history,
        "comments": comments,
        "votes": votes,
    }
    filenames: dict[str, str] = {}
    for role, rows in tables.items():
        filename = f"{role}.parquet"
        pq.write_table(_table(rows, PROJECTED_SCHEMAS[role]), root / filename)
        filenames[role] = filename
    bundle = MaterializedBundle(
        context={"year": 2021, "start": "2021-01-01", "end": "2022-01-01"},
        table_roles=filenames,
        diagnostics={"source_snapshot_date": "2021-07-31"},
        bundle_dir=root,
    )
    policy = replace(
        REL_STACK_COMPETING_OUTCOME_POLICY,
        minimum_resolved_per_month=4,
        minimum_winner_abs_share_delta=0.30,
        minimum_selected_stage2_candidates=3,
    )
    return bundle, policy


def test_rel_stack_competing_pandas_preserves_full_stage1_and_nested_stage2(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_pandas,
    )

    bundle, policy = _write_competing_oracle_bundle(tmp_path / "competing-oracle")
    primary = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )

    assert primary.candidate_count == 3
    assert primary.winner_key == ("2021-03", "2021-04")
    assert primary.runner_up_key == ("2021-01", "2021-02")
    assert primary.winner_margin == 0.25
    assert primary.full_answer["selected_month"] == "2021-04"
    assert primary.full_answer["question_id"] == 401
    assert primary.full_answer["outcome"] == "answer"
    assert primary.full_answer["hours_to_outcome"] == 500.0
    assert primary.full_answer["source_question_count"] == 20
    assert primary.full_answer["resolved_question_count"] == 16
    assert primary.full_answer["temporal_exclusion_counts"] == {
        "incomplete_horizon_questions": 1,
        "answer_strictly_pre_creation": 1,
        "answer_equal_creation": 1,
        "answer_at_or_after_30d": 1,
        "close_strictly_pre_creation": 1,
        "close_equal_creation": 1,
        "close_at_or_after_30d": 1,
    }
    assert primary.full_answer["outcome_exclusion_counts"] == {
        "tie": 1,
        "neither": 1,
        "outside_30_day_only": 1,
    }
    assert primary.full_answer["resolved_month_support"] == {
        "2021-01": {
            "resolved_count": 4,
            "answer_before_close_count": 1,
            "answer_share": 0.25,
        },
        "2021-02": {
            "resolved_count": 4,
            "answer_before_close_count": 2,
            "answer_share": 0.5,
        },
        "2021-03": {
            "resolved_count": 4,
            "answer_before_close_count": 2,
            "answer_share": 0.5,
        },
        "2021-04": {
            "resolved_count": 4,
            "answer_before_close_count": 4,
            "answer_share": 1.0,
        },
    }
    assert primary.full_answer["stage1_candidate_count"] == 3
    assert primary.full_answer["stage1_winner_abs_share_delta"] == 0.5
    assert primary.full_answer["stage2_candidate_counts"] == {
        "2021-02": 2,
        "2021-03": 0,
        "2021-04": 3,
    }
    assert primary.full_answer["selected_stage2_candidate_count"] == 3
    assert primary.full_answer["stage2_winner_key"] == ["2021-04", 401]
    assert primary.full_answer["stage2_runner_up_key"] == ["2021-04", 402]
    assert primary.full_answer["stage2_winner_margin"] == 19.499722222222
    assert primary.full_answer["engagement_exclusion_counts"] == {
        "missing_question_comment": 4,
        "missing_two_calendar_day_vote": 3,
        "missing_both": 0,
    }
    assert primary.full_answer["stage1_relation_sha256"] == (
        "511c8366fb2b04f2314a9b60e1ba0c256cda6d5be92fc434342d8074d102c7b3"
    )
    assert primary.full_answer["stage2_relation_sha256"] == (
        "54de1eb4726a7fb6f2ac9a2b4f6f91389bd3fb8940a8f31ca603089eed94a320"
    )
    assert primary.candidate_relation_sha256 == (
        "5c8d95e3b6838c36f3ab3f185634b24f78e002e57b9f8d0bd5f6c55b2a10173a"
    )
    posts = pd.read_parquet(bundle.bundle_dir / bundle.table_roles["posts"])
    votes = pd.read_parquet(bundle.bundle_dir / bundle.table_roles["votes"])
    question_clock = posts.loc[posts["Id"].eq(401), "CreationDate"].item()
    same_day_vote = votes.loc[votes["Id"].eq(60401), "CreationDate"].item()
    assert same_day_vote < question_clock


def test_rel_stack_competing_dual_oracles_agree_on_nested_relation(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
        REL_STACK_COMPETING_OUTCOME_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle, policy = _write_competing_oracle_bundle(tmp_path / "competing-dual")
    primary = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    oracle = execute_rel_stack_duckdb(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    assert_oracle_runs_match(primary, oracle)
    assert all(
        checkpoint in primary.full_answer
        for checkpoint in REL_STACK_COMPETING_OUTCOME_METADATA.checkpoint_names
    )


def test_rel_stack_competing_serializer_rejects_missing_or_duplicate_groups() -> None:
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        competing_relation_hashes,
    )

    stage1 = [
        {
            "stage": "stage1",
            "earlier_month": "2021-01",
            "selected_month": "2021-02",
            "earlier_resolved_count": 4,
            "selected_resolved_count": 4,
            "earlier_answer_before_close_count": 1,
            "selected_answer_before_close_count": 2,
            "earlier_answer_share": 0.25,
            "selected_answer_share": 0.5,
            "share_delta": 0.25,
            "abs_share_delta": 0.25,
        }
    ]
    with pytest.raises(ValueError, match="cover every Stage-1 row"):
        competing_relation_hashes(stage1, [])
    duplicate = [
        {"stage1_key": "2021-02", "rows": []},
        {"stage1_key": "2021-02", "rows": []},
    ]
    with pytest.raises(ValueError, match="group key must be unique"):
        competing_relation_hashes(stage1, duplicate)


def test_rel_stack_competing_duckdb_does_not_read_pandas_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
    )

    bundle, policy = _write_competing_oracle_bundle(tmp_path / "competing-duckdb")

    def fail_read(*_args, **_kwargs):
        raise AssertionError("DuckDB competing oracle must read raw Parquet itself")

    monkeypatch.setattr(pd, "read_parquet", fail_read)
    oracle = execute_rel_stack_duckdb(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    assert oracle.winner_key == ("2021-03", "2021-04")


def test_rel_stack_competing_hash_is_shuffle_loser_and_empty_group_sensitive(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle, policy = _write_competing_oracle_bundle(tmp_path / "competing-hash")
    original = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    for seed, role in enumerate(bundle.table_roles, start=71):
        path = bundle.bundle_dir / bundle.table_roles[role]
        frame = pd.read_parquet(path).sample(frac=1, random_state=seed)
        pq.write_table(
            pa.Table.from_pandas(
                frame.loc[:, PROJECTED_SCHEMAS[role].names],
                schema=PROJECTED_SCHEMAS[role],
                preserve_index=False,
            ),
            path,
        )
    shuffled_primary = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    shuffled_oracle = execute_rel_stack_duckdb(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    assert_oracle_runs_match(shuffled_primary, shuffled_oracle)
    assert shuffled_primary == original

    comments_path = bundle.bundle_dir / bundle.table_roles["comments"]
    comments = pd.read_parquet(comments_path)
    comments.loc[comments["Id"].eq(50203), "Id"] = 59203
    pq.write_table(
        pa.Table.from_pandas(
            comments.loc[:, PROJECTED_SCHEMAS["comments"].names],
            schema=PROJECTED_SCHEMAS["comments"],
            preserve_index=False,
        ),
        comments_path,
    )
    changed_loser = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    changed_loser_duckdb = execute_rel_stack_duckdb(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    assert_oracle_runs_match(changed_loser, changed_loser_duckdb)
    assert changed_loser.winner_key == original.winner_key
    assert changed_loser.candidate_relation_sha256 != (
        original.candidate_relation_sha256
    )

    votes_path = bundle.bundle_dir / bundle.table_roles["votes"]
    votes = pd.read_parquet(votes_path)
    votes = pd.concat(
        [
            votes,
            pd.DataFrame(
                [
                    {
                        "Id": 69301,
                        "PostId": 301,
                        "VoteTypeId": 2,
                        "CreationDate": pd.Timestamp("2021-03-01"),
                    }
                ]
            ),
        ],
        ignore_index=True,
    )
    pq.write_table(
        pa.Table.from_pandas(
            votes.loc[:, PROJECTED_SCHEMAS["votes"].names],
            schema=PROJECTED_SCHEMAS["votes"],
            preserve_index=False,
        ),
        votes_path,
    )
    changed_empty = execute_rel_stack_pandas(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    changed_empty_duckdb = execute_rel_stack_duckdb(
        REL_STACK_COMPETING_OUTCOME,
        bundle,
        competing_policy=policy,
    )
    assert_oracle_runs_match(changed_empty, changed_empty_duckdb)
    assert changed_empty.winner_key == original.winner_key
    assert changed_empty.full_answer["stage2_candidate_counts"]["2021-03"] == 1
    assert changed_empty.candidate_relation_sha256 != (
        changed_loser.candidate_relation_sha256
    )


@pytest.mark.parametrize(
    ("policy_changes", "message"),
    [
        ({"minimum_resolved_per_month": 5}, "at least two Stage-1 candidates"),
        ({"minimum_winner_abs_share_delta": 0.51}, "abs_share_delta below gate"),
        ({"minimum_stage1_winner_margin": 0.26}, "Stage-1 winner margin"),
        ({"minimum_selected_stage2_candidates": 4}, "Stage-2 support"),
        ({"minimum_stage2_winner_margin_hours": 21.0}, "Stage-2 winner margin"),
    ],
)
def test_rel_stack_competing_enforces_all_admission_gates(
    tmp_path: Path,
    policy_changes: dict[str, object],
    message: str,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )

    bundle, fixture_policy = _write_competing_oracle_bundle(
        tmp_path / "competing-admission"
    )
    policy = replace(fixture_policy, **policy_changes)
    for execute in (execute_rel_stack_pandas, execute_rel_stack_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(
                REL_STACK_COMPETING_OUTCOME,
                bundle,
                competing_policy=policy,
            )


def test_rel_stack_ordered_lifecycle_pandas_selects_global_first_chain(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_pandas,
    )

    bundle = _write_lifecycle_oracle_bundle(tmp_path / "lifecycle-oracle")
    primary = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)

    assert primary.candidate_count == 10
    assert primary.winner_key == (100,)
    assert primary.runner_up_key == (101,)
    assert primary.winner_margin == 12.0
    assert primary.full_answer["question_id"] == 100
    assert primary.full_answer["first_answer_at"] == "2020-01-04T00:00:00.000"
    assert primary.full_answer["reopened_at"] == "2020-01-30T23:00:00.000"
    assert primary.full_answer["elapsed_hours"] == 719.0
    assert primary.full_answer["strictly_after_exclusion_counts"] == {
        "answer": 2,
        "edit": 1,
        "close": 1,
        "reopen": 1,
    }
    assert primary.full_answer["chain_exclusion_counts"] == {
        "missing_checkpoint": 0,
        "edit_comment_answer_order": 1,
        "answer_close_order": 1,
        "close_reopen_order": 1,
        "reopen_cutoff": 1,
    }
    assert primary.full_answer["winner_checkpoints"] == {
        "question": {
            "id": 100,
            "type": 1,
            "timestamp": "2020-01-01T00:00:00.000",
        },
        "edit": {
            "id": 20100,
            "type": 4,
            "timestamp": "2020-01-02T00:00:00.000",
        },
        "question_comment": {
            "id": 50100,
            "type": "comment",
            "timestamp": "2020-01-03T00:00:00.000",
        },
        "answer": {
            "id": 10100,
            "type": 2,
            "timestamp": "2020-01-04T00:00:00.000",
        },
        "close": {
            "id": 30100,
            "type": 10,
            "timestamp": "2020-01-05T00:00:00.000",
        },
        "reopen": {
            "id": 40100,
            "type": 11,
            "timestamp": "2020-01-30T23:00:00.000",
        },
    }
    assert primary.candidate_relation_sha256 == (
        "ee018a0a83fac7d632cf3b4a0ca8a4a249846ad9d9b6b1d4bd46ee51d2579feb"
    )


def test_rel_stack_ordered_lifecycle_dual_oracles_agree(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
        REL_STACK_ORDERED_LIFECYCLE_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _write_lifecycle_oracle_bundle(tmp_path / "lifecycle-dual")
    primary = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)
    oracle = execute_rel_stack_duckdb(REL_STACK_ORDERED_LIFECYCLE, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert all(
        checkpoint in primary.full_answer
        for checkpoint in REL_STACK_ORDERED_LIFECYCLE_METADATA.checkpoint_names
    )


def test_rel_stack_ordered_lifecycle_duckdb_does_not_read_pandas_frames(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
    )

    bundle = _write_lifecycle_oracle_bundle(tmp_path / "lifecycle-duckdb")

    def fail_read(*_args, **_kwargs):
        raise AssertionError("DuckDB oracle must not read a Pandas source frame")

    monkeypatch.setattr(pd, "read_parquet", fail_read)
    oracle = execute_rel_stack_duckdb(REL_STACK_ORDERED_LIFECYCLE, bundle)
    assert oracle.winner_key == (100,)


def test_rel_stack_ordered_lifecycle_relation_hash_is_shuffle_invariant_and_loser_sensitive(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _write_lifecycle_oracle_bundle(tmp_path / "lifecycle-hash")
    original = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)

    for seed, role in enumerate(bundle.table_roles, start=41):
        path = bundle.bundle_dir / bundle.table_roles[role]
        frame = pd.read_parquet(path).sample(frac=1, random_state=seed)
        pq.write_table(
            pa.Table.from_pandas(
                frame.loc[:, PROJECTED_SCHEMAS[role].names],
                schema=PROJECTED_SCHEMAS[role],
                preserve_index=False,
            ),
            path,
        )
    shuffled_primary = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)
    shuffled_oracle = execute_rel_stack_duckdb(REL_STACK_ORDERED_LIFECYCLE, bundle)
    assert_oracle_runs_match(shuffled_primary, shuffled_oracle)
    assert shuffled_primary == original

    comments_path = bundle.bundle_dir / bundle.table_roles["comments"]
    comments = pd.read_parquet(comments_path)
    comments.loc[comments["Id"].eq(50109), "Id"] = 60109
    pq.write_table(
        pa.Table.from_pandas(
            comments.loc[:, PROJECTED_SCHEMAS["comments"].names],
            schema=PROJECTED_SCHEMAS["comments"],
            preserve_index=False,
        ),
        comments_path,
    )
    changed_primary = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)
    changed_oracle = execute_rel_stack_duckdb(REL_STACK_ORDERED_LIFECYCLE, bundle)
    assert_oracle_runs_match(changed_primary, changed_oracle)
    assert changed_primary.winner_key == original.winner_key
    assert changed_primary.candidate_relation_sha256 != (
        original.candidate_relation_sha256
    )


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("support", "requires at least 10 candidates"),
        ("margin", "winner margin below 10 hours"),
    ],
)
def test_rel_stack_ordered_lifecycle_enforces_admission_gates(
    tmp_path: Path,
    mutation: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )

    bundle = _write_lifecycle_oracle_bundle(tmp_path / f"lifecycle-{mutation}")
    if mutation == "support":
        posts_path = bundle.bundle_dir / bundle.table_roles["posts"]
        posts = pd.read_parquet(posts_path)
        posts = posts.loc[~posts["Id"].eq(109) & ~posts["ParentId"].eq(109)]
        pq.write_table(
            pa.Table.from_pandas(
                posts.loc[:, PROJECTED_SCHEMAS["posts"].names],
                schema=PROJECTED_SCHEMAS["posts"],
                preserve_index=False,
            ),
            posts_path,
        )
    else:
        history_path = bundle.bundle_dir / bundle.table_roles["postHistory"]
        history = pd.read_parquet(history_path)
        creation = pd.Timestamp("2020-01-01")
        history.loc[history["Id"].eq(40101), "CreationDate"] = creation + pd.Timedelta(
            hours=711
        )
        pq.write_table(
            pa.Table.from_pandas(
                history.loc[:, PROJECTED_SCHEMAS["postHistory"].names],
                schema=PROJECTED_SCHEMAS["postHistory"],
                preserve_index=False,
            ),
            history_path,
        )

    for execute in (execute_rel_stack_pandas, execute_rel_stack_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(REL_STACK_ORDERED_LIFECYCLE, bundle)


def test_rel_stack_ordered_lifecycle_metadata_question_and_safe_registration(
    rel_stack_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
        REL_STACK_COMPETING_OUTCOME_METADATA,
        REL_STACK_ORDERED_LIFECYCLE,
        REL_STACK_ORDERED_LIFECYCLE_METADATA,
        register_rel_stack,
        rel_stack_question,
    )
    from public_mtts_generator.v2.static.registry import (
        DATASET_REGISTRY,
        OPERATOR_REGISTRY,
    )

    metadata = REL_STACK_ORDERED_LIFECYCLE_METADATA
    assert metadata.family == REL_STACK_ORDERED_LIFECYCLE
    assert metadata.required_table_roles == ("posts", "postHistory", "comments")
    assert metadata.difficulty_policy.minimum_candidate_count == 10
    assert metadata.difficulty_policy.minimum_winner_margin == 10.0
    assert metadata.output_schema == {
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
    }
    context = RelStackAdapter(rel_stack_source).contexts(REL_STACK_ORDERED_LIFECYCLE)[0]
    question = rel_stack_question(REL_STACK_ORDERED_LIFECYCLE, context)
    assert "global first" in question
    assert "strictly after question creation" in question
    assert "first question comment strictly after" in question
    assert "cannot skip" in question
    assert "creation + 30 days" in question
    assert "YYYY-MM-DDTHH:MM:SS.sss" in question
    assert "elapsed_hours to 12 decimals" in question
    assert "Return only one JSON object" in question

    saved_datasets = DATASET_REGISTRY.copy()
    saved_operators = OPERATOR_REGISTRY.copy()
    try:
        DATASET_REGISTRY.clear()
        OPERATOR_REGISTRY.clear()
        adapter = RelStackAdapter(rel_stack_source)
        register_rel_stack(adapter)
        assert DATASET_REGISTRY == {"rel_stack": adapter}
        assert OPERATOR_REGISTRY == {
            REL_STACK_ORDERED_LIFECYCLE: REL_STACK_ORDERED_LIFECYCLE_METADATA,
            REL_STACK_COMPETING_OUTCOME: REL_STACK_COMPETING_OUTCOME_METADATA,
        }
    finally:
        DATASET_REGISTRY.clear()
        DATASET_REGISTRY.update(saved_datasets)
        OPERATOR_REGISTRY.clear()
        OPERATOR_REGISTRY.update(saved_operators)


def test_rel_stack_competing_policy_metadata_and_question_contract(
    rel_stack_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
        REL_STACK_COMPETING_OUTCOME_METADATA,
        REL_STACK_COMPETING_OUTCOME_POLICY,
        CompetingOutcomePolicy,
        rel_stack_question,
    )

    assert REL_STACK_COMPETING_OUTCOME_POLICY == CompetingOutcomePolicy(
        200,
        0.01,
        0.0025,
        250,
        8.0,
    )
    fixture_policy = replace(
        REL_STACK_COMPETING_OUTCOME_POLICY,
        minimum_resolved_per_month=4,
        minimum_selected_stage2_candidates=3,
        minimum_winner_abs_share_delta=0.30,
    )
    assert fixture_policy == CompetingOutcomePolicy(4, 0.30, 0.0025, 3, 8.0)
    metadata = REL_STACK_COMPETING_OUTCOME_METADATA
    assert metadata.family == REL_STACK_COMPETING_OUTCOME
    assert metadata.date_shift_days == 1461
    assert "temporal_exclusion_counts" in metadata.checkpoint_names
    assert metadata.required_table_roles == (
        "posts",
        "postHistory",
        "comments",
        "votes",
    )
    assert metadata.output_schema == {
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
    }
    context = RelStackAdapter(rel_stack_source).contexts(REL_STACK_COMPETING_OUTCOME)[0]
    question = rel_stack_question(REL_STACK_COMPETING_OUTCOME, context)
    assert "strictly inside (creation, creation + 30 days)" in question
    assert "full support-valid Stage-1 relation" in question
    assert "winner-only abs_share_delta" in question
    assert "at least 200 resolved questions" in question
    assert "abs_share_delta >= 0.01" in question
    assert "top-two abs_share_delta margin >= 0.0025" in question
    assert "left-closed [creation, creation + 48 hours)" in question
    assert "creation date or the next calendar date" in question
    assert "do not require vote timestamp" in question
    assert "at least 250 candidates" in question
    assert "winner margin >= 8 hours" in question
    assert "round every derived numeric to 12 decimals" in question
    assert "Return only one JSON object" in question


def test_rel_stack_contexts_are_frozen_half_open_ranges(
    rel_stack_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
        REL_STACK_ORDERED_LIFECYCLE,
    )

    adapter = RelStackAdapter(rel_stack_source)
    assert adapter.contexts(REL_STACK_ORDERED_LIFECYCLE) == [
        {"start": "2014-01-01", "end": "2016-01-01"},
        {"start": "2016-01-01", "end": "2018-01-01"},
        {"start": "2018-01-01", "end": "2020-01-01"},
        {"start": "2020-01-01", "end": "2022-01-01"},
        {"start": "2022-01-01", "end": "2023-08-04"},
    ]
    assert adapter.contexts(REL_STACK_COMPETING_OUTCOME) == [
        {"year": year, "start": f"{year}-01-01", "end": f"{year + 1}-01-01"}
        for year in (2014, 2016, 2017, 2018, 2021)
    ]


def test_rel_stack_lifecycle_materializes_entity_first_source_shaped_bundle(
    rel_stack_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )

    adapter = RelStackAdapter(rel_stack_source)
    context = adapter.contexts(REL_STACK_ORDERED_LIFECYCLE)[0]
    bundle = adapter.materialize(
        REL_STACK_ORDERED_LIFECYCLE,
        context,
        tmp_path / "lifecycle-bundle",
    )

    assert tuple(bundle.table_roles) == ("posts", "postHistory", "comments")
    for role in bundle.table_roles:
        _assert_projected_schema(bundle, role)
    posts = _read_bundle_table(bundle, "posts")
    assert set(posts["Id"]) == {100, 101, 102, 103, 104, 105}
    assert list(posts.columns) == ["Id", "PostTypeId", "ParentId", "CreationDate"]
    assert {101, 102, 104, 105}.issubset(set(posts["Id"]))
    assert 200 not in set(posts["Id"])
    assert 300 not in set(posts["Id"])

    scoped_post_ids = set(posts["Id"])
    history = _read_bundle_table(bundle, "postHistory")
    comments = _read_bundle_table(bundle, "comments")
    assert set(history["Id"]) == {1000, 1001, 1002, 1003, 1004, 1005, 1006, 1010, 1050}
    assert set(comments["Id"]) == {2000, 2001, 2002, 2003, 2010, 2050}
    assert set(history["PostId"]).issubset(scoped_post_ids)
    assert set(comments["PostId"]).issubset(scoped_post_ids)
    assert set(history["PostHistoryTypeId"]) >= {4, 5, 10, 11, 12, 99}
    assert list(history.sort_values(["CreationDate", "Id"])["Id"]) == list(
        history["Id"]
    )
    assert list(comments.sort_values(["CreationDate", "Id"])["Id"]) == list(
        comments["Id"]
    )
    assert bundle.diagnostics["source_snapshot_date"] == "2023-09-12"
    assert bundle.diagnostics["source_retrieved_at_utc"] == "2026-07-11T09:21:08Z"
    assert bundle.diagnostics["question_count"] == 1
    assert bundle.diagnostics["linked_post_count"] == 5
    assert bundle.diagnostics["temporal_validity_prefiltered"] is False
    assert bundle.diagnostics["event_type_prefiltered"] is False


def test_rel_stack_competing_retains_date_votes_and_null_distractors(
    rel_stack_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )

    adapter = RelStackAdapter(rel_stack_source)
    context = adapter.contexts(REL_STACK_COMPETING_OUTCOME)[0]
    bundle = adapter.materialize(
        REL_STACK_COMPETING_OUTCOME,
        context,
        tmp_path / "competing-bundle",
    )

    assert tuple(bundle.table_roles) == (
        "posts",
        "postHistory",
        "comments",
        "votes",
    )
    for role in bundle.table_roles:
        _assert_projected_schema(bundle, role)
    scoped_post_ids = set(_read_bundle_table(bundle, "posts")["Id"])
    votes = _read_bundle_table(bundle, "votes")
    assert set(votes["Id"]) == {
        3000,
        3001,
        3002,
        3003,
        3010,
        3050,
        3090,
        3092,
    }
    assert votes.loc[votes["Id"].eq(3000), "CreationDate"].item() == pd.Timestamp(
        "2014-06-01"
    )
    assert set(votes.loc[votes["PostId"].isna(), "Id"]) == {3090, 3092}
    assert set(votes["PostId"].dropna()).issubset(scoped_post_ids)
    assert {1, 2, 3, 99}.issubset(set(votes["VoteTypeId"]))
    assert list(votes.sort_values(["CreationDate", "Id"])["Id"]) == list(votes["Id"])
    assert bundle.diagnostics["event_observation_end_exclusive"] == "2015-01-31"
    assert bundle.diagnostics["null_post_vote_distractor_count"] == 2


def test_rel_stack_adapter_projects_and_caches_each_source_role_once(
    rel_stack_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.datasets.rel_stack as module
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
        REL_STACK_ORDERED_LIFECYCLE,
    )

    calls: list[str] = []
    original = module.pd.read_parquet

    def counting_read(path, *args, **kwargs):
        calls.append(Path(path).name)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(module.pd, "read_parquet", counting_read)
    adapter = module.RelStackAdapter(rel_stack_source)
    adapter.materialize(
        REL_STACK_ORDERED_LIFECYCLE,
        adapter.contexts(REL_STACK_ORDERED_LIFECYCLE)[0],
        tmp_path / "first",
    )
    adapter.materialize(
        REL_STACK_ORDERED_LIFECYCLE,
        adapter.contexts(REL_STACK_ORDERED_LIFECYCLE)[1],
        tmp_path / "second",
    )
    adapter.materialize(
        REL_STACK_COMPETING_OUTCOME,
        adapter.contexts(REL_STACK_COMPETING_OUTCOME)[0],
        tmp_path / "third",
    )
    assert calls == [
        "posts.parquet",
        "postHistory.parquet",
        "comments.parquet",
        "votes.parquet",
    ]


def test_rel_stack_hash_trust_is_frozen_cached_and_manifest_independent(
    rel_stack_source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter

    adapter = RelStackAdapter(rel_stack_source)
    first = adapter.source_hashes()
    assert first == adapter.source_hashes()
    path = rel_stack_source / "users.parquet"
    path.write_bytes(path.read_bytes() + b"tampered")
    assert adapter.source_hashes() == first

    manifest_path = rel_stack_source.parent / "source_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["users.parquet"] = _sha256(path)
    manifest["archive"]["sha256"] = first["db.zip"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="source hash mismatch: users.parquet"):
        RelStackAdapter(rel_stack_source).source_hashes()


def test_rel_stack_official_source_hash_constants_are_frozen() -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import (
        REL_STACK_ARCHIVE_SHA256,
        REL_STACK_RAW_SHA256,
    )

    assert REL_STACK_ARCHIVE_SHA256 == (
        "5a97bf65a926529143e96f6413b2b0550ca55c01247f85156bfb999ee903e94e"
    )
    assert REL_STACK_RAW_SHA256 == {
        "badges.parquet": "80c640b6f1a4620ef8da32800d22d6b50b3b39b7ccb0d16e20dc339fff28e2a1",
        "comments.parquet": "3c739844b877483090895133ffbc5b3f1a1810b04e96fbea287b299f758cbaf3",
        "postHistory.parquet": "0f80d82dbe3ed01ac6734b99cc98e3d7722029a67cd959ba37b2499d152ee098",
        "postLinks.parquet": "dd83fcdd277838ea789262994dea18899c01027539687ecbadcd22fc7bbd60af",
        "posts.parquet": "0bd8fbb7ae6c81b87e78de7c7458e27d51ed83d149c211703fd985b5d950e46c",
        "users.parquet": "4291061ceb88d8dfd82c48fc0c805abdec553ebf7a8c3c168e6e47b4c6e9f3a1",
        "votes.parquet": "3805aa3eaa0330ec2a164a9ecfe139d51b999023f7dad3111fead6df8d9f3b18",
    }


@pytest.mark.parametrize(
    ("role", "mutator", "message"),
    [
        ("posts", "drop_parent", "missing columns: ParentId"),
        ("postHistory", "string_type", "PostHistoryTypeId must have type int64"),
        ("comments", "duplicate_id", "Id must be unique"),
    ],
)
def test_rel_stack_adapter_rejects_invalid_projected_source_schema_and_keys(
    rel_stack_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    mutator: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )

    path = rel_stack_source / f"{role}.parquet"
    table = pq.read_table(path)
    if mutator == "drop_parent":
        table = table.drop(["ParentId"])
    elif mutator == "string_type":
        index = table.schema.get_field_index("PostHistoryTypeId")
        table = table.set_column(
            index,
            "PostHistoryTypeId",
            pa.array([str(value.as_py()) for value in table.column(index)]),
        )
    elif mutator == "duplicate_id":
        table = pa.concat_tables([table, table.slice(0, 1)])
    else:  # pragma: no cover
        raise AssertionError(mutator)
    pq.write_table(table, path)
    _trust_fixture(monkeypatch, rel_stack_source)

    adapter = RelStackAdapter(rel_stack_source)
    context = adapter.contexts(REL_STACK_ORDERED_LIFECYCLE)[0]
    with pytest.raises(ValueError, match=message):
        adapter.materialize(
            REL_STACK_ORDERED_LIFECYCLE,
            context,
            tmp_path / f"invalid-{role}",
        )


def test_rel_stack_adapter_rejects_unknown_or_modified_context(
    rel_stack_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )

    adapter = RelStackAdapter(rel_stack_source)
    context = {
        **adapter.contexts(REL_STACK_COMPETING_OUTCOME)[0],
        "end": "2015-01-02",
    }
    with pytest.raises(ValueError, match="context is not predeclared"):
        adapter.materialize(
            REL_STACK_COMPETING_OUTCOME,
            context,
            tmp_path / "invalid-context",
        )


@pytest.mark.skipif(
    not os.environ.get("REL_STACK_REAL_DATA_ROOT"),
    reason="set REL_STACK_REAL_DATA_ROOT for frozen lifecycle golden regressions",
)
def test_rel_stack_real_ordered_lifecycle_golden_anchors(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_ORDERED_LIFECYCLE,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    expected = [
        {
            "context": {"start": "2014-01-01", "end": "2016-01-01"},
            "candidate_count": 18,
            "winner_key": (86634,),
            "runner_up_key": (78382,),
            "winner_margin": 18.834590833333,
            "first_answer_at": "2014-09-26T12:33:02.150",
            "reopened_at": "2014-10-01T15:10:59.067",
            "elapsed_hours": 188.385976111111,
            "candidate_relation_sha256": (
                "a2291c6ab300bdffcfd443d1bdf64f088f328fc0105c7742776c847c969a28b2"
            ),
        },
        {
            "context": {"start": "2016-01-01", "end": "2018-01-01"},
            "candidate_count": 19,
            "winner_key": (144091,),
            "runner_up_key": (155835,),
            "winner_margin": 37.194346388889,
            "first_answer_at": "2016-04-17T15:50:57.723",
            "reopened_at": "2016-04-27T23:04:56.640",
            "elapsed_hours": 248.358188055556,
            "candidate_relation_sha256": (
                "78d6c383879c2ea875f92bc42a5cc66ec960c64ae0675bc2d1862e8c7f56f36b"
            ),
        },
        {
            "context": {"start": "2018-01-01", "end": "2020-01-01"},
            "candidate_count": 23,
            "winner_key": (233727,),
            "runner_up_key": (220114,),
            "winner_margin": 11.105548888889,
            "first_answer_at": "2018-06-06T20:17:50.607",
            "reopened_at": "2018-07-03T13:49:54.133",
            "elapsed_hours": 642.554688888889,
            "candidate_relation_sha256": (
                "b785c63a819ec6c9525d27fb38da0087652c3ad4954f711f4d84bc4994f522bb"
            ),
        },
        {
            "context": {"start": "2020-01-01", "end": "2022-01-01"},
            "candidate_count": 16,
            "winner_key": (306746,),
            "runner_up_key": (343638,),
            "winner_margin": 340.4669025,
            "first_answer_at": "2020-04-26T21:06:53.363",
            "reopened_at": "2020-05-24T16:35:59.540",
            "elapsed_hours": 686.566039722222,
            "candidate_relation_sha256": (
                "f19de37b5a33ff64d4fd3e0787c8c0e690993243471b013817b1795f4a9f577b"
            ),
        },
        {
            "context": {"start": "2022-01-01", "end": "2023-08-04"},
            "candidate_count": 12,
            "winner_key": (410381,),
            "runner_up_key": (398699,),
            "winner_margin": 298.105412222222,
            "first_answer_at": "2023-06-15T12:52:27.030",
            "reopened_at": "2023-06-29T12:02:35.517",
            "elapsed_hours": 338.1693575,
            "candidate_relation_sha256": (
                "bb275ab82125d101ba0a6b4c3a1fd42bae514e78c85753da9f632cc61f2aa948"
            ),
        },
    ]
    adapter = RelStackAdapter(Path(os.environ["REL_STACK_REAL_DATA_ROOT"]))
    assert adapter.contexts(REL_STACK_ORDERED_LIFECYCLE) == [
        row["context"] for row in expected
    ]
    for index, row in enumerate(expected):
        bundle = adapter.materialize(
            REL_STACK_ORDERED_LIFECYCLE,
            row["context"],
            tmp_path / f"real-lifecycle-{index}",
        )
        primary = execute_rel_stack_pandas(REL_STACK_ORDERED_LIFECYCLE, bundle)
        oracle = execute_rel_stack_duckdb(REL_STACK_ORDERED_LIFECYCLE, bundle)
        assert_oracle_runs_match(primary, oracle)
        assert primary.candidate_count == row["candidate_count"]
        assert primary.winner_key == row["winner_key"]
        assert primary.runner_up_key == row["runner_up_key"]
        assert primary.winner_margin == row["winner_margin"]
        assert primary.full_answer["first_answer_at"] == row["first_answer_at"]
        assert primary.full_answer["reopened_at"] == row["reopened_at"]
        assert primary.full_answer["elapsed_hours"] == row["elapsed_hours"]
        assert primary.candidate_relation_sha256 == row["candidate_relation_sha256"]


@pytest.mark.skipif(
    not os.environ.get("REL_STACK_REAL_DATA_ROOT"),
    reason="set REL_STACK_REAL_DATA_ROOT for frozen competing golden regressions",
)
def test_rel_stack_real_competing_outcome_golden_anchors(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.operators.rel_stack import (
        REL_STACK_COMPETING_OUTCOME,
    )
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    expected = [
        {
            "context": {"year": 2014, "start": "2014-01-01", "end": "2015-01-01"},
            "winner_key": ("2014-11", "2014-12"),
            "runner_up_key": ("2014-04", "2014-05"),
            "stage1_margin": 0.003023351118,
            "selected_month": "2014-12",
            "stage2_count": 381,
            "question_id": 94328,
            "outcome": "answer",
            "hours": 578.594843611111,
            "stage2_runner": ["2014-12", 93671],
            "stage2_margin": 62.070214722222,
            "stage1_hash": "68d72a535f7e1f2c52398dce35acdb61551c4ba82edb491a8cb9c43884e0415b",
            "stage2_hash": "5a2dcd8401511c279c6c828fc731b777852b83b9fd19e4c15e4f3c5be1a5098e",
            "combined_hash": "1b52dc2a5826ac232cb027c73e07ee24f059b64019d8de1ecb6cb53399422dd7",
        },
        {
            "context": {"year": 2016, "start": "2016-01-01", "end": "2017-01-01"},
            "winner_key": ("2016-09", "2016-10"),
            "runner_up_key": ("2016-02", "2016-03"),
            "stage1_margin": 0.007389832478,
            "selected_month": "2016-10",
            "stage2_count": 439,
            "question_id": 162946,
            "outcome": "answer",
            "hours": 665.253920277778,
            "stage2_runner": ["2016-10", 164096],
            "stage2_margin": 8.438832222222,
            "stage1_hash": "012340b6ba5de9ba13ebb69d34fa15c5b2637627f5b4ccfe64e6dc0f601083b5",
            "stage2_hash": "9289ecd42360003d118c6cb716def87c4b9ec9a22ca3e177adf6e5107242a183",
            "combined_hash": "df15cb2e6254ef3e15e9fd44dc9aa50ea37fb151a0c17649f365e1480ac35031",
        },
        {
            "context": {"year": 2017, "start": "2017-01-01", "end": "2018-01-01"},
            "winner_key": ("2017-09", "2017-10"),
            "runner_up_key": ("2017-07", "2017-08"),
            "stage1_margin": 0.002853211801,
            "selected_month": "2017-10",
            "stage2_count": 360,
            "question_id": 208741,
            "outcome": "answer",
            "hours": 621.868440833333,
            "stage2_runner": ["2017-10", 206490],
            "stage2_margin": 60.445651944444,
            "stage1_hash": "c0e4a043864976db4df96a01e27f79a85b9e138afc3637944a05feb327fe7ec4",
            "stage2_hash": "600bef067949d663b367a368e532193921d4122aa14544f3b97a72b4a3803d45",
            "combined_hash": "044ce923a21f5f9139c5f841120ba1b08241e9f613e980971b422627e4b00c94",
        },
        {
            "context": {"year": 2018, "start": "2018-01-01", "end": "2019-01-01"},
            "winner_key": ("2018-10", "2018-11"),
            "runner_up_key": ("2018-11", "2018-12"),
            "stage1_margin": 0.007871380039,
            "selected_month": "2018-11",
            "stage2_count": 346,
            "question_id": 249482,
            "outcome": "close",
            "hours": 635.357528611111,
            "stage2_runner": ["2018-11", 250709],
            "stage2_margin": 37.156203611111,
            "stage1_hash": "a70fd2dd984a62ddb4465985058123e0b0073e60fe34170a8ac468d310abb424",
            "stage2_hash": "0cc3d42dace02ba032c11c23c398af59bb8642649fb993bd9206231ceb2db530",
            "combined_hash": "ff89db014e58a8f6078a13e73daa56d7a05134b8a6185401d19a36eda101f38c",
        },
        {
            "context": {"year": 2021, "start": "2021-01-01", "end": "2022-01-01"},
            "winner_key": ("2021-11", "2021-12"),
            "runner_up_key": ("2021-10", "2021-11"),
            "stage1_margin": 0.01031238996,
            "selected_month": "2021-12",
            "stage2_count": 276,
            "question_id": 364231,
            "outcome": "answer",
            "hours": 350.074703888889,
            "stage2_runner": ["2021-12", 364919],
            "stage2_margin": 101.404675,
            "stage1_hash": "89d5b8f3ddea024eabebcee0f36e696149c2886a639aaffefa1e537df57fb6ad",
            "stage2_hash": "693e71c401c4025e34975373da22ebc9776795386efec701eaff3256f2f103fb",
            "combined_hash": "f267858d92c80e99de6870e4ca86adf4102296400853a22076621b42c5656475",
        },
    ]
    adapter = RelStackAdapter(Path(os.environ["REL_STACK_REAL_DATA_ROOT"]))
    assert adapter.contexts(REL_STACK_COMPETING_OUTCOME) == [
        row["context"] for row in expected
    ]
    for index, row in enumerate(expected):
        bundle = adapter.materialize(
            REL_STACK_COMPETING_OUTCOME,
            row["context"],
            tmp_path / f"real-competing-{index}",
        )
        primary = execute_rel_stack_pandas(REL_STACK_COMPETING_OUTCOME, bundle)
        oracle = execute_rel_stack_duckdb(REL_STACK_COMPETING_OUTCOME, bundle)
        assert_oracle_runs_match(primary, oracle)
        assert primary.candidate_count == 11
        assert primary.winner_key == row["winner_key"]
        assert primary.runner_up_key == row["runner_up_key"]
        assert primary.winner_margin == row["stage1_margin"]
        assert primary.full_answer["selected_month"] == row["selected_month"]
        assert (
            primary.full_answer["selected_stage2_candidate_count"]
            == row["stage2_count"]
        )
        assert primary.full_answer["question_id"] == row["question_id"]
        assert primary.full_answer["outcome"] == row["outcome"]
        assert primary.full_answer["hours_to_outcome"] == row["hours"]
        assert primary.full_answer["stage2_runner_up_key"] == row["stage2_runner"]
        assert primary.full_answer["stage2_winner_margin"] == row["stage2_margin"]
        assert primary.full_answer["stage1_relation_sha256"] == row["stage1_hash"]
        assert primary.full_answer["stage2_relation_sha256"] == row["stage2_hash"]
        assert primary.candidate_relation_sha256 == row["combined_hash"]

        posts = pd.read_parquet(bundle.bundle_dir / bundle.table_roles["posts"])
        votes = pd.read_parquet(bundle.bundle_dir / bundle.table_roles["votes"])
        question_clock = posts.loc[
            posts["Id"].eq(row["question_id"]), "CreationDate"
        ].item()
        same_day_votes = votes.loc[
            votes["PostId"].eq(row["question_id"])
            & votes["VoteTypeId"].isin((2, 3))
            & votes["CreationDate"]
            .dt.normalize()
            .eq(pd.Timestamp(question_clock).normalize())
        ]
        assert not same_day_votes.empty
        assert same_day_votes["CreationDate"].min() < question_clock
        assert same_day_votes["CreationDate"].min().hour == 0
