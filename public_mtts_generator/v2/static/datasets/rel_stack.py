from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from hybrid_benchmark.experiment_manifest import sha256_file
from public_mtts_generator.v2.static.contracts import MaterializedBundle


REL_STACK_ARCHIVE_NAME = "db.zip"
REL_STACK_ARCHIVE_SHA256 = (
    "5a97bf65a926529143e96f6413b2b0550ca55c01247f85156bfb999ee903e94e"
)
REL_STACK_RAW_SHA256 = {
    "badges.parquet": (
        "80c640b6f1a4620ef8da32800d22d6b50b3b39b7ccb0d16e20dc339fff28e2a1"
    ),
    "comments.parquet": (
        "3c739844b877483090895133ffbc5b3f1a1810b04e96fbea287b299f758cbaf3"
    ),
    "postHistory.parquet": (
        "0f80d82dbe3ed01ac6734b99cc98e3d7722029a67cd959ba37b2499d152ee098"
    ),
    "postLinks.parquet": (
        "dd83fcdd277838ea789262994dea18899c01027539687ecbadcd22fc7bbd60af"
    ),
    "posts.parquet": (
        "0bd8fbb7ae6c81b87e78de7c7458e27d51ed83d149c211703fd985b5d950e46c"
    ),
    "users.parquet": (
        "4291061ceb88d8dfd82c48fc0c805abdec553ebf7a8c3c168e6e47b4c6e9f3a1"
    ),
    "votes.parquet": (
        "3805aa3eaa0330ec2a164a9ecfe139d51b999023f7dad3111fead6df8d9f3b18"
    ),
}

SOURCE_FILES = {
    "badges": "badges.parquet",
    "comments": "comments.parquet",
    "postHistory": "postHistory.parquet",
    "postLinks": "postLinks.parquet",
    "posts": "posts.parquet",
    "users": "users.parquet",
    "votes": "votes.parquet",
}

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

LIFECYCLE_TABLE_ROLES = ("posts", "postHistory", "comments")
COMPETING_TABLE_ROLES = (*LIFECYCLE_TABLE_ROLES, "votes")

REL_STACK_LIFECYCLE_CONTEXTS = (
    {"start": "2014-01-01", "end": "2016-01-01"},
    {"start": "2016-01-01", "end": "2018-01-01"},
    {"start": "2018-01-01", "end": "2020-01-01"},
    {"start": "2020-01-01", "end": "2022-01-01"},
    {"start": "2022-01-01", "end": "2023-08-04"},
)
REL_STACK_COMPETING_CONTEXTS = tuple(
    {
        "year": year,
        "start": f"{year}-01-01",
        "end": f"{year + 1}-01-01",
    }
    for year in (2014, 2016, 2017, 2018, 2021)
)


class RelStackAdapter:
    dataset = "rel_stack"

    def __init__(
        self,
        source_root: Path,
        *,
        source_manifest_path: Path | None = None,
    ) -> None:
        self.source_root = Path(source_root)
        if source_manifest_path is not None:
            self.source_manifest_path: Path | None = Path(source_manifest_path)
        else:
            candidates = (
                self.source_root / "source_manifest.json",
                self.source_root.parent / "source_manifest.json",
            )
            self.source_manifest_path = next(
                (path for path in candidates if path.is_file()), None
            )
        self._validated_source_hashes: dict[str, str] | None = None
        self._projected_frames: dict[str, pd.DataFrame] = {}

    def source_hashes(self) -> dict[str, str]:
        if self._validated_source_hashes is not None:
            return dict(self._validated_source_hashes)
        result: dict[str, str] = {}
        for filename, expected in REL_STACK_RAW_SHA256.items():
            path = self.source_root / filename
            if not path.is_file():
                raise FileNotFoundError(f"rel-stack source missing {filename}")
            actual = sha256_file(path)
            if actual != expected:
                raise ValueError(f"rel-stack source hash mismatch: {filename}")
            result[filename] = actual
        archive_path = self.source_root.parent / REL_STACK_ARCHIVE_NAME
        if not archive_path.is_file():
            raise FileNotFoundError(
                f"rel-stack source missing {REL_STACK_ARCHIVE_NAME}"
            )
        archive_hash = sha256_file(archive_path)
        if archive_hash != REL_STACK_ARCHIVE_SHA256:
            raise ValueError(
                f"rel-stack source hash mismatch: {REL_STACK_ARCHIVE_NAME}"
            )
        result[REL_STACK_ARCHIVE_NAME] = archive_hash
        self._validated_source_hashes = result
        return dict(result)

    def contexts(self, operator_family: str) -> list[dict[str, Any]]:
        from public_mtts_generator.v2.static.operators.rel_stack import (
            REL_STACK_COMPETING_OUTCOME,
            REL_STACK_ORDERED_LIFECYCLE,
        )

        if operator_family == REL_STACK_ORDERED_LIFECYCLE:
            return deepcopy(list(REL_STACK_LIFECYCLE_CONTEXTS))
        if operator_family == REL_STACK_COMPETING_OUTCOME:
            return deepcopy(list(REL_STACK_COMPETING_CONTEXTS))
        raise ValueError(f"unknown rel-stack operator family: {operator_family}")

    def _manifest_diagnostics(self) -> dict[str, Any]:
        if self.source_manifest_path is None:
            return {}
        try:
            payload = json.loads(self.source_manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(payload, dict):
            return {}
        retrieved_at = payload.get("retrieved_at_utc")
        return {
            "source_retrieved_at_utc": (
                retrieved_at if isinstance(retrieved_at, str) else None
            )
        }

    def _read_projected_source(self, role: str) -> pd.DataFrame:
        cached = self._projected_frames.get(role)
        if cached is not None:
            return cached
        self.source_hashes()
        path = self.source_root / SOURCE_FILES[role]
        required_schema = PROJECTED_SCHEMAS[role]
        source_schema = pq.read_schema(path)
        missing = [
            name for name in required_schema.names if name not in source_schema.names
        ]
        if missing:
            raise ValueError(f"rel-stack {role} missing columns: {', '.join(missing)}")
        for field in required_schema:
            actual_type = source_schema.field(field.name).type
            if actual_type != field.type:
                raise ValueError(
                    f"rel-stack {role}.{field.name} must have type {field.type}"
                )
        frame = pd.read_parquet(path, columns=required_schema.names)
        required_non_null = [
            name for name in required_schema.names if name != "ParentId"
        ]
        if role == "votes":
            required_non_null.remove("PostId")
        null_columns = [name for name in required_non_null if frame[name].isna().any()]
        if null_columns:
            raise ValueError(
                f"rel-stack {role} has null required columns: "
                + ", ".join(null_columns)
            )
        if frame["Id"].duplicated().any():
            raise ValueError(f"rel-stack {role}.Id must be unique")
        self._projected_frames[role] = frame
        return frame

    @staticmethod
    def _write_projected_frame(
        frame: pd.DataFrame,
        *,
        role: str,
        output_path: Path,
    ) -> None:
        schema = PROJECTED_SCHEMAS[role]
        table = pa.Table.from_pandas(
            frame.loc[:, schema.names],
            schema=schema,
            preserve_index=False,
            safe=True,
        )
        pq.write_table(table, output_path)

    def materialize(
        self,
        operator_family: str,
        context: dict[str, Any],
        output_dir: Path,
    ) -> MaterializedBundle:
        from public_mtts_generator.v2.static.operators.rel_stack import (
            REL_STACK_COMPETING_OUTCOME,
            REL_STACK_ORDERED_LIFECYCLE,
        )

        declared = self.contexts(operator_family)
        if context not in declared:
            raise ValueError("rel-stack context is not predeclared")
        context = deepcopy(context)
        if operator_family == REL_STACK_ORDERED_LIFECYCLE:
            table_roles = LIFECYCLE_TABLE_ROLES
        elif operator_family == REL_STACK_COMPETING_OUTCOME:
            table_roles = COMPETING_TABLE_ROLES
        else:  # contexts() already rejects this branch.
            raise ValueError(f"unknown rel-stack operator family: {operator_family}")

        frames = {role: self._read_projected_source(role) for role in table_roles}
        start = pd.Timestamp(context["start"])
        end = pd.Timestamp(context["end"])
        posts = frames["posts"]
        question_mask = (
            posts["PostTypeId"].eq(1)
            & posts["CreationDate"].ge(start)
            & posts["CreationDate"].lt(end)
        )
        questions = posts.loc[question_mask].copy()
        question_ids = set(questions["Id"].tolist())
        linked_posts = posts.loc[posts["ParentId"].isin(question_ids)].copy()
        scoped_posts = pd.concat([questions, linked_posts], ignore_index=True)
        scoped_posts = scoped_posts.sort_values(
            ["CreationDate", "Id"], kind="mergesort"
        ).reset_index(drop=True)
        scoped_post_ids = set(scoped_posts["Id"].tolist())

        scopes: dict[str, pd.DataFrame] = {"posts": scoped_posts}
        for role in ("postHistory", "comments"):
            scopes[role] = (
                frames[role]
                .loc[frames[role]["PostId"].isin(scoped_post_ids)]
                .sort_values(["CreationDate", "Id"], kind="mergesort")
                .reset_index(drop=True)
            )

        null_post_vote_distractor_count = 0
        observation_end = end + pd.Timedelta(days=30)
        if operator_family == REL_STACK_COMPETING_OUTCOME:
            votes = frames["votes"]
            null_distractor_mask = (
                votes["PostId"].isna()
                & votes["CreationDate"].ge(start)
                & votes["CreationDate"].lt(observation_end)
            )
            vote_mask = votes["PostId"].isin(scoped_post_ids) | null_distractor_mask
            scopes["votes"] = (
                votes.loc[vote_mask]
                .sort_values(["CreationDate", "Id"], kind="mergesort")
                .reset_index(drop=True)
            )
            null_post_vote_distractor_count = int(null_distractor_mask.sum())

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=False)
        materialized: dict[str, str] = {}
        for role in table_roles:
            filename = SOURCE_FILES[role]
            self._write_projected_frame(
                scopes[role],
                role=role,
                output_path=output_dir / filename,
            )
            materialized[role] = filename

        diagnostics: dict[str, Any] = {
            "source_package": "rel-stack",
            "source_snapshot_date": "2023-09-12",
            "question_context_start": context["start"],
            "question_context_end_exclusive": context["end"],
            "question_count": int(len(questions)),
            "linked_post_count": int(len(linked_posts)),
            "entity_first_scope": True,
            "temporal_validity_prefiltered": False,
            "event_type_prefiltered": False,
            "row_counts": {role: int(len(scopes[role])) for role in table_roles},
            **self._manifest_diagnostics(),
        }
        if operator_family == REL_STACK_COMPETING_OUTCOME:
            diagnostics.update(
                {
                    "event_observation_end_exclusive": (
                        observation_end.date().isoformat()
                    ),
                    "null_post_vote_distractor_count": (
                        null_post_vote_distractor_count
                    ),
                }
            )
        return MaterializedBundle(
            context=context,
            table_roles=materialized,
            diagnostics=diagnostics,
            bundle_dir=output_dir,
        )
