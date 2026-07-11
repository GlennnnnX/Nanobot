from __future__ import annotations

import hashlib
import json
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
