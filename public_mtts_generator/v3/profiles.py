from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping

import pandas as pd


RECRUIT_SOURCE_MANIFEST_SHA256 = (
    "dabda123e7155f1098a6181a40fafa36f197c3951cdd193fbba87a9190e2ebb8"
)
RECRUIT_OUTER_ARCHIVE_SHA256 = (
    "b09e98051208a8edfeeb1d42e7e6f7d8a9a50f87009463b1a941445d18cc3c59"
)
RECRUIT_PROFILE_START = "2016-04-01"
RECRUIT_PROFILE_END = "2017-04-01"
RECRUIT_PROFILE_SEED = 20260715
RECRUIT_EXAMPLE_POLICY = "synthetic_schema_examples_v1"

RECRUIT_REQUIRED_RAW_FILES = (
    "air_visit_data.csv",
    "air_reserve.csv",
    "hpg_reserve.csv",
    "air_store_info.csv",
    "hpg_store_info.csv",
    "store_id_relation.csv",
    "date_info.csv",
)

_RECRUIT_WINDOWS = (
    ("2016-04-01", "2016-06-01"),
    ("2016-06-01", "2016-08-01"),
    ("2016-08-01", "2016-10-01"),
    ("2016-10-01", "2016-12-01"),
    ("2016-12-01", "2017-02-01"),
    ("2017-02-01", "2017-04-01"),
)
_RECRUIT_GENRES = (
    "Dining bar",
    "Italian/French",
    "Izakaya",
    "Western food",
)

_TABLE_SPECS: dict[str, dict[str, Any]] = {
    "air_visit_data.csv": {
        "role": "visits",
        "grain": ["air_store_id", "visit_date"],
        "columns": {
            "air_store_id": "string",
            "visit_date": "date",
            "visitors": "integer",
        },
        "candidate_keys": (("air_store_id", "visit_date"),),
        "partition_time_column": "visit_date",
    },
    "air_reserve.csv": {
        "role": "air_reservations",
        "grain": ["reservation_record"],
        "columns": {
            "air_store_id": "string",
            "visit_datetime": "timestamp",
            "reserve_datetime": "timestamp",
            "reserve_visitors": "integer",
        },
        "candidate_keys": (),
        "partition_time_column": "visit_datetime",
    },
    "hpg_reserve.csv": {
        "role": "hpg_reservations",
        "grain": ["reservation_record"],
        "columns": {
            "hpg_store_id": "string",
            "visit_datetime": "timestamp",
            "reserve_datetime": "timestamp",
            "reserve_visitors": "integer",
        },
        "candidate_keys": (),
        "partition_time_column": "visit_datetime",
    },
    "air_store_info.csv": {
        "role": "air_store_metadata",
        "grain": ["air_store_id"],
        "columns": {
            "air_store_id": "string",
            "air_genre_name": "string",
            "air_area_name": "string",
            "latitude": "number",
            "longitude": "number",
        },
        "candidate_keys": (("air_store_id",),),
        "partition_time_column": None,
    },
    "hpg_store_info.csv": {
        "role": "hpg_store_metadata",
        "grain": ["hpg_store_id"],
        "columns": {
            "hpg_store_id": "string",
            "hpg_genre_name": "string",
            "hpg_area_name": "string",
            "latitude": "number",
            "longitude": "number",
        },
        "candidate_keys": (("hpg_store_id",),),
        "partition_time_column": None,
    },
    "store_id_relation.csv": {
        "role": "cross_platform_store_relation",
        "grain": ["air_store_id", "hpg_store_id"],
        "columns": {
            "air_store_id": "string",
            "hpg_store_id": "string",
        },
        "candidate_keys": (
            ("air_store_id",),
            ("hpg_store_id",),
            ("air_store_id", "hpg_store_id"),
        ),
        "partition_time_column": None,
    },
    "date_info.csv": {
        "role": "calendar",
        "grain": ["calendar_date"],
        "columns": {
            "calendar_date": "date",
            "day_of_week": "string",
            "holiday_flg": "integer",
        },
        "candidate_keys": (("calendar_date",),),
        "partition_time_column": "calendar_date",
    },
}

_JOIN_SPECS = (
    {
        "join_id": "visits_to_air_store",
        "left_table": "air_visit_data.csv",
        "left_columns": ("air_store_id",),
        "right_table": "air_store_info.csv",
        "right_columns": ("air_store_id",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "air_reserve_to_air_store",
        "left_table": "air_reserve.csv",
        "left_columns": ("air_store_id",),
        "right_table": "air_store_info.csv",
        "right_columns": ("air_store_id",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "hpg_reserve_to_hpg_store",
        "left_table": "hpg_reserve.csv",
        "left_columns": ("hpg_store_id",),
        "right_table": "hpg_store_info.csv",
        "right_columns": ("hpg_store_id",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "store_relation_to_air_store",
        "left_table": "store_id_relation.csv",
        "left_columns": ("air_store_id",),
        "right_table": "air_store_info.csv",
        "right_columns": ("air_store_id",),
        "relationship": "one_to_one",
    },
    {
        "join_id": "store_relation_to_hpg_store",
        "left_table": "store_id_relation.csv",
        "left_columns": ("hpg_store_id",),
        "right_table": "hpg_store_info.csv",
        "right_columns": ("hpg_store_id",),
        "relationship": "one_to_one",
    },
    {
        "join_id": "air_reserve_to_store_relation",
        "left_table": "air_reserve.csv",
        "left_columns": ("air_store_id",),
        "right_table": "store_id_relation.csv",
        "right_columns": ("air_store_id",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "hpg_reserve_to_store_relation",
        "left_table": "hpg_reserve.csv",
        "left_columns": ("hpg_store_id",),
        "right_table": "store_id_relation.csv",
        "right_columns": ("hpg_store_id",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "visits_to_calendar",
        "left_table": "air_visit_data.csv",
        "left_columns": ("visit_date",),
        "right_table": "date_info.csv",
        "right_columns": ("calendar_date",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "air_reserve_visit_date_to_calendar",
        "left_table": "air_reserve.csv",
        "left_columns": ("__visit_date",),
        "left_display_columns": ("DATE(visit_datetime)",),
        "right_table": "date_info.csv",
        "right_columns": ("calendar_date",),
        "relationship": "many_to_one",
    },
    {
        "join_id": "hpg_reserve_visit_date_to_calendar",
        "left_table": "hpg_reserve.csv",
        "left_columns": ("__visit_date",),
        "left_display_columns": ("DATE(visit_datetime)",),
        "right_table": "date_info.csv",
        "right_columns": ("calendar_date",),
        "relationship": "many_to_one",
    },
)

_SYNTHETIC_EXAMPLES: dict[str, list[dict[str, Any]]] = {
    "air_visit_data.csv": [
        {
            "air_store_id": "air_SYNTHETIC_V3_0001",
            "visit_date": "2099-01-01",
            "visitors": 12,
        }
    ],
    "air_reserve.csv": [
        {
            "air_store_id": "air_SYNTHETIC_V3_0001",
            "visit_datetime": "2099-01-01 19:00:00",
            "reserve_datetime": "2098-12-29 12:00:00",
            "reserve_visitors": 4,
        }
    ],
    "hpg_reserve.csv": [
        {
            "hpg_store_id": "hpg_SYNTHETIC_V3_0001",
            "visit_datetime": "2099-01-01 19:00:00",
            "reserve_datetime": "2098-12-28 12:00:00",
            "reserve_visitors": 5,
        }
    ],
    "air_store_info.csv": [
        {
            "air_store_id": "air_SYNTHETIC_V3_0001",
            "air_genre_name": "Synthetic genre",
            "air_area_name": "Synthetic area",
            "latitude": 35.0,
            "longitude": 139.0,
        }
    ],
    "hpg_store_info.csv": [
        {
            "hpg_store_id": "hpg_SYNTHETIC_V3_0001",
            "hpg_genre_name": "Synthetic genre",
            "hpg_area_name": "Synthetic area",
            "latitude": 35.0,
            "longitude": 139.0,
        }
    ],
    "store_id_relation.csv": [
        {
            "air_store_id": "air_SYNTHETIC_V3_0001",
            "hpg_store_id": "hpg_SYNTHETIC_V3_0001",
        }
    ],
    "date_info.csv": [
        {
            "calendar_date": "2099-01-01",
            "day_of_week": "Thursday",
            "holiday_flg": 0,
        }
    ],
}

_LOGICAL_SOURCE_SPECS: dict[str, dict[str, Any]] = {
    "visits": {
        "schema": {
            "air_store_id": "string",
            "event_date": "date",
            "visitors": "integer",
        },
        "grain": ["air_store_id", "event_date"],
        "entity_keys": ["air_store_id"],
        "temporal_axis": {
            "column": "event_date",
            "grain": "day",
            "timezone": "naive",
        },
        "candidate_keys": (("air_store_id", "event_date"),),
        "partitioned": True,
    },
    "stores": {
        "schema": {
            "air_store_id": "string",
            "genre": "string",
            "area_name": "string",
            "latitude": "number",
            "longitude": "number",
        },
        "grain": ["air_store_id"],
        "entity_keys": ["air_store_id"],
        "temporal_axis": None,
        "candidate_keys": (("air_store_id",),),
        "partitioned": False,
    },
    "calendar": {
        "schema": {
            "event_date": "date",
            "day_of_week": "string",
            "holiday_flg": "integer",
        },
        "grain": ["event_date"],
        "entity_keys": ["event_date"],
        "temporal_axis": {
            "column": "event_date",
            "grain": "day",
            "timezone": "naive",
        },
        "candidate_keys": (("event_date",),),
        "partitioned": True,
    },
    "air_reservations": {
        "schema": {
            "air_store_id": "string",
            "event_date": "date",
            "air_reserved_visitors": "number",
            "air_reservation_count": "integer",
            "air_mean_lead_days": "number",
        },
        "grain": ["air_store_id", "event_date"],
        "entity_keys": ["air_store_id"],
        "temporal_axis": {
            "column": "event_date",
            "grain": "day",
            "timezone": "naive",
        },
        "candidate_keys": (("air_store_id", "event_date"),),
        "partitioned": True,
    },
    "hpg_reservations": {
        "schema": {
            "hpg_store_id": "string",
            "event_date": "date",
            "hpg_reserved_visitors": "number",
            "hpg_reservation_count": "integer",
            "hpg_mean_lead_days": "number",
        },
        "grain": ["hpg_store_id", "event_date"],
        "entity_keys": ["hpg_store_id"],
        "temporal_axis": {
            "column": "event_date",
            "grain": "day",
            "timezone": "naive",
        },
        "candidate_keys": (("hpg_store_id", "event_date"),),
        "partitioned": True,
    },
    "id_map": {
        "schema": {
            "air_store_id": "string",
            "hpg_store_id": "string",
        },
        "grain": ["air_store_id", "hpg_store_id"],
        "entity_keys": ["air_store_id", "hpg_store_id"],
        "temporal_axis": None,
        "candidate_keys": (
            ("air_store_id",),
            ("hpg_store_id",),
            ("air_store_id", "hpg_store_id"),
        ),
        "partitioned": False,
    },
}

_LOGICAL_PROVENANCE = {
    "visits": {
        "upstream_raw_files": ["air_visit_data.csv"],
        "transform_id": "cast_and_rename_daily_visits_v1",
    },
    "stores": {
        "upstream_raw_files": ["air_store_info.csv"],
        "transform_id": "cast_and_rename_air_store_metadata_v1",
    },
    "calendar": {
        "upstream_raw_files": ["date_info.csv"],
        "transform_id": "cast_and_rename_calendar_v1",
    },
    "air_reservations": {
        "upstream_raw_files": ["air_reserve.csv"],
        "transform_id": "daily_air_reservation_aggregate_v1",
    },
    "hpg_reservations": {
        "upstream_raw_files": ["hpg_reserve.csv", "store_id_relation.csv"],
        "transform_id": "mapped_daily_hpg_reservation_aggregate_v1",
    },
    "id_map": {
        "upstream_raw_files": ["store_id_relation.csv"],
        "transform_id": "cast_cross_platform_id_map_v1",
    },
}

_LOGICAL_JOIN_SPECS = (
    ("visits_to_stores", "visits", "air_store_id", "stores", "air_store_id"),
    (
        "air_reservations_to_stores",
        "air_reservations",
        "air_store_id",
        "stores",
        "air_store_id",
    ),
    (
        "hpg_reservations_to_id_map",
        "hpg_reservations",
        "hpg_store_id",
        "id_map",
        "hpg_store_id",
    ),
    ("id_map_to_stores", "id_map", "air_store_id", "stores", "air_store_id"),
    ("visits_to_calendar", "visits", "event_date", "calendar", "event_date"),
    (
        "air_reservations_to_calendar",
        "air_reservations",
        "event_date",
        "calendar",
        "event_date",
    ),
    (
        "hpg_reservations_to_calendar",
        "hpg_reservations",
        "event_date",
        "calendar",
        "event_date",
    ),
)

_SYNTHETIC_LOGICAL_ROWS: dict[str, list[dict[str, Any]]] = {
    "visits": [
        {
            "air_store_id": "air_SYNTHETIC_LOGICAL_0001",
            "event_date": "2099-01-01",
            "visitors": 12,
        }
    ],
    "stores": [
        {
            "air_store_id": "air_SYNTHETIC_LOGICAL_0001",
            "genre": "Synthetic genre",
            "area_name": "Synthetic area",
            "latitude": 35.0,
            "longitude": 139.0,
        }
    ],
    "calendar": [
        {
            "event_date": "2099-01-01",
            "day_of_week": "Thursday",
            "holiday_flg": 0,
        }
    ],
    "air_reservations": [
        {
            "air_store_id": "air_SYNTHETIC_LOGICAL_0001",
            "event_date": "2099-01-01",
            "air_reserved_visitors": 8.0,
            "air_reservation_count": 2,
            "air_mean_lead_days": 3.5,
        }
    ],
    "hpg_reservations": [
        {
            "hpg_store_id": "hpg_SYNTHETIC_LOGICAL_0001",
            "event_date": "2099-01-01",
            "hpg_reserved_visitors": 9.0,
            "hpg_reservation_count": 3,
            "hpg_mean_lead_days": 4.0,
        }
    ],
    "id_map": [
        {
            "air_store_id": "air_SYNTHETIC_LOGICAL_0001",
            "hpg_store_id": "hpg_SYNTHETIC_LOGICAL_0001",
        }
    ],
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"invalid JSON numeric constant: {value}")


def recruit_smoke_contexts() -> list[dict[str, Any]]:
    contexts: list[dict[str, Any]] = []
    for window_start, window_end in _RECRUIT_WINDOWS:
        for air_genre_name in _RECRUIT_GENRES:
            canonical = {
                "air_genre_name": air_genre_name,
                "dataset": "recruit",
                "window_end": window_end,
                "window_semantics": "half_open",
                "window_start": window_start,
            }
            context_sha256 = _canonical_sha256(canonical)
            contexts.append(
                {
                    **canonical,
                    "context_id": f"recruit_ctx_{context_sha256[:24]}",
                    "context_sha256": context_sha256,
                }
            )
    return contexts


def _resolve_source_paths(
    source_root: Path,
    source_manifest_path: Path | None,
) -> tuple[Path, Path, Path]:
    source_root = Path(source_root)
    if source_manifest_path is None:
        manifest_candidates = (
            source_root / "source_manifest.json",
            source_root.parent / "source_manifest.json",
        )
        manifest_path = next(
            (path for path in manifest_candidates if path.is_file()), None
        )
        if manifest_path is None:
            raise FileNotFoundError("Recruit source_manifest.json is missing")
    else:
        manifest_path = Path(source_manifest_path)
    dataset_root = manifest_path.parent
    raw_root = dataset_root / "raw"
    if not raw_root.is_dir():
        raw_root = source_root
    return dataset_root, raw_root, manifest_path


def _validate_source_binding(
    source_root: Path,
    source_manifest_path: Path | None,
) -> tuple[Path, dict[str, Any]]:
    dataset_root, raw_root, manifest_path = _resolve_source_paths(
        source_root,
        source_manifest_path,
    )
    if not manifest_path.is_file():
        raise FileNotFoundError("Recruit source_manifest.json is missing")
    actual_manifest_sha256 = _sha256_file(manifest_path)
    if actual_manifest_sha256 != RECRUIT_SOURCE_MANIFEST_SHA256:
        raise ValueError("Recruit source manifest SHA256 mismatch")

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8"),
        parse_constant=_reject_json_constant,
    )
    if manifest.get("source_ref") != "recruit-restaurant-visitor-forecasting":
        raise ValueError("Recruit source manifest has unexpected source_ref")
    if manifest.get("task_table_policy") != "exclude_sample_submission":
        raise ValueError("Recruit source manifest has unexpected task_table_policy")

    outer = manifest.get("outer_archive")
    if not isinstance(outer, dict):
        raise ValueError("Recruit source manifest missing outer_archive")
    outer_relative_path = outer.get("path")
    if not isinstance(outer_relative_path, str) or not outer_relative_path:
        raise ValueError("Recruit source manifest missing outer archive path")
    declared_outer_sha256 = outer.get("sha256")
    if declared_outer_sha256 != RECRUIT_OUTER_ARCHIVE_SHA256:
        raise ValueError("Recruit outer archive manifest SHA256 mismatch")
    outer_path = dataset_root / outer_relative_path
    if not outer_path.is_file():
        raise FileNotFoundError("Recruit outer archive is missing")
    actual_outer_sha256 = _sha256_file(outer_path)
    if actual_outer_sha256 != RECRUIT_OUTER_ARCHIVE_SHA256:
        raise ValueError("Recruit outer archive SHA256 mismatch")
    declared_bytes = outer.get("bytes")
    if (
        not isinstance(declared_bytes, int)
        or outer_path.stat().st_size != declared_bytes
    ):
        raise ValueError("Recruit outer archive byte size mismatch")

    raw_files = manifest.get("raw_files")
    if not isinstance(raw_files, dict):
        raise ValueError("Recruit source manifest missing raw_files")
    validated_raw_hashes: dict[str, str] = {}
    for filename in RECRUIT_REQUIRED_RAW_FILES:
        expected = raw_files.get(filename)
        if not isinstance(expected, str):
            raise ValueError(f"Recruit source manifest missing hash: {filename}")
        path = raw_root / filename
        if not path.is_file():
            raise FileNotFoundError(f"Recruit raw file is missing: {filename}")
        actual = _sha256_file(path)
        if actual != expected:
            raise ValueError(f"Recruit raw file hash mismatch: {filename}")
        validated_raw_hashes[filename] = actual

    source_binding = {
        "source_ref": manifest["source_ref"],
        "source_manifest_sha256": actual_manifest_sha256,
        "outer_archive_path": outer_relative_path,
        "outer_archive_bytes": declared_bytes,
        "outer_archive_sha256": actual_outer_sha256,
        "raw_file_sha256": validated_raw_hashes,
        "excluded_task_files": ["sample_submission.csv"],
    }
    return raw_root, source_binding


def _parse_temporal_column(
    values: pd.Series,
    *,
    table: str,
    column: str,
) -> pd.Series:
    parsed = pd.to_datetime(values, errors="coerce")
    invalid = values.notna() & parsed.isna()
    if invalid.any():
        raise ValueError(f"Recruit invalid temporal values: {table}.{column}")
    return parsed


def _read_partitioned_tables(raw_root: Path) -> dict[str, pd.DataFrame]:
    start = pd.Timestamp(RECRUIT_PROFILE_START)
    end = pd.Timestamp(RECRUIT_PROFILE_END)
    frames: dict[str, pd.DataFrame] = {}
    for filename, spec in _TABLE_SPECS.items():
        if filename == "hpg_reserve.csv":
            continue
        frame = pd.read_csv(raw_root / filename, low_memory=False)
        expected_columns = list(spec["columns"])
        if list(frame.columns) != expected_columns:
            raise ValueError(f"Recruit schema mismatch: {filename}")
        partition_time_column = spec["partition_time_column"]
        if partition_time_column is not None:
            parsed = _parse_temporal_column(
                frame[partition_time_column],
                table=filename,
                column=partition_time_column,
            )
            mask = parsed.ge(start) & parsed.lt(end)
            frame = frame.loc[mask].reset_index(drop=True)
        frames[filename] = frame

    for filename in ("air_reserve.csv",):
        visit = _parse_temporal_column(
            frames[filename]["visit_datetime"],
            table=filename,
            column="visit_datetime",
        )
        frames[filename]["__visit_date"] = visit.dt.strftime("%Y-%m-%d")
    return frames


def _profile_hpg_reserve_streaming(
    path: Path,
    frames: dict[str, pd.DataFrame],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    filename = "hpg_reserve.csv"
    spec = _TABLE_SPECS[filename]
    expected_columns = list(spec["columns"])
    start = pd.Timestamp(RECRUIT_PROFILE_START)
    end = pd.Timestamp(RECRUIT_PROFILE_END)
    row_count = 0
    null_counts = {column: 0 for column in expected_columns}
    # Timestamp cardinality is summarized at calendar-day grain. This is the
    # temporal grain exposed to the proposer and avoids retaining millions of
    # raw timestamp literals in memory.
    distinct_values: dict[str, set[Any]] = {
        column: set() for column in expected_columns
    }
    temporal_min: dict[str, pd.Timestamp | None] = {
        "visit_datetime": None,
        "reserve_datetime": None,
    }
    temporal_max: dict[str, pd.Timestamp | None] = {
        "visit_datetime": None,
        "reserve_datetime": None,
    }
    numeric_count = 0
    numeric_sum = 0.0
    numeric_min: float | None = None
    numeric_max: float | None = None

    right_key_sets = {
        "hpg_reserve_to_hpg_store": set(
            frames["hpg_store_info.csv"]["hpg_store_id"].dropna().astype(str)
        ),
        "hpg_reserve_to_store_relation": set(
            frames["store_id_relation.csv"]["hpg_store_id"].dropna().astype(str)
        ),
        "hpg_reserve_visit_date_to_calendar": set(
            frames["date_info.csv"]["calendar_date"].dropna().astype(str)
        ),
    }
    matched_rows = {join_id: 0 for join_id in right_key_sets}
    left_distinct = {join_id: set() for join_id in right_key_sets}

    for chunk in pd.read_csv(path, chunksize=100_000, low_memory=False):
        if list(chunk.columns) != expected_columns:
            raise ValueError(f"Recruit schema mismatch: {filename}")
        visit = _parse_temporal_column(
            chunk["visit_datetime"],
            table=filename,
            column="visit_datetime",
        )
        chunk = chunk.loc[visit.ge(start) & visit.lt(end)].copy()
        if chunk.empty:
            continue
        visit = _parse_temporal_column(
            chunk["visit_datetime"],
            table=filename,
            column="visit_datetime",
        )
        reserve = _parse_temporal_column(
            chunk["reserve_datetime"],
            table=filename,
            column="reserve_datetime",
        )
        row_count += int(len(chunk))

        for column in expected_columns:
            null_counts[column] += int(chunk[column].isna().sum())
        identifiers = chunk["hpg_store_id"].dropna().astype(str)
        if identifiers.eq("hpg_SYNTHETIC_V3_0001").any():
            raise ValueError(
                "Recruit synthetic example identifier collides with source data"
            )
        distinct_values["hpg_store_id"].update(identifiers.unique().tolist())
        distinct_values["visit_datetime"].update(
            visit.dropna().dt.strftime("%Y-%m-%d").unique().tolist()
        )
        distinct_values["reserve_datetime"].update(
            reserve.dropna().dt.strftime("%Y-%m-%d").unique().tolist()
        )

        numeric = pd.to_numeric(chunk["reserve_visitors"], errors="coerce")
        invalid = chunk["reserve_visitors"].notna() & numeric.isna()
        if invalid.any():
            raise ValueError(
                "Recruit invalid numeric values: hpg_reserve.csv.reserve_visitors"
            )
        numeric = numeric.dropna()
        distinct_values["reserve_visitors"].update(numeric.unique().tolist())
        if not numeric.empty:
            chunk_min = float(numeric.min())
            chunk_max = float(numeric.max())
            numeric_min = (
                chunk_min if numeric_min is None else min(numeric_min, chunk_min)
            )
            numeric_max = (
                chunk_max if numeric_max is None else max(numeric_max, chunk_max)
            )
            numeric_sum += float(numeric.sum())
            numeric_count += int(numeric.count())

        for column, parsed in (
            ("visit_datetime", visit),
            ("reserve_datetime", reserve),
        ):
            parsed = parsed.dropna()
            if parsed.empty:
                continue
            chunk_min = parsed.min()
            chunk_max = parsed.max()
            current_min = temporal_min[column]
            current_max = temporal_max[column]
            temporal_min[column] = (
                chunk_min if current_min is None else min(current_min, chunk_min)
            )
            temporal_max[column] = (
                chunk_max if current_max is None else max(current_max, chunk_max)
            )

        visit_dates = visit.dt.strftime("%Y-%m-%d")
        join_values = {
            "hpg_reserve_to_hpg_store": identifiers,
            "hpg_reserve_to_store_relation": identifiers,
            "hpg_reserve_visit_date_to_calendar": visit_dates.dropna(),
        }
        for join_id, values in join_values.items():
            values = values.astype(str)
            matched_rows[join_id] += int(values.isin(right_key_sets[join_id]).sum())
            left_distinct[join_id].update(values.unique().tolist())

    columns: dict[str, dict[str, Any]] = {}
    for column, logical_type in spec["columns"].items():
        column_summary = {
            "logical_type": logical_type,
            "null_count": null_counts[column],
            "null_rate": _round_number(null_counts[column] / row_count)
            if row_count
            else 0.0,
            "distinct_count": len(distinct_values[column]),
        }
        if logical_type == "timestamp":
            column_summary["distinct_count_semantics"] = "normalized_calendar_date"
        columns[column] = column_summary

    date_ranges = {
        column: {
            "min": temporal_min[column].strftime("%Y-%m-%dT%H:%M:%S")
            if temporal_min[column] is not None
            else None,
            "max": temporal_max[column].strftime("%Y-%m-%dT%H:%M:%S")
            if temporal_max[column] is not None
            else None,
        }
        for column in ("visit_datetime", "reserve_datetime")
    }
    numeric_summaries = {
        "reserve_visitors": {
            "min": _round_number(numeric_min) if numeric_min is not None else None,
            "max": _round_number(numeric_max) if numeric_max is not None else None,
            "mean": _round_number(numeric_sum / numeric_count)
            if numeric_count
            else None,
            "sum": _round_number(numeric_sum),
        }
    }
    table_profile = {
        "role": spec["role"],
        "grain": list(spec["grain"]),
        "row_count": row_count,
        "partition_applied": True,
        "columns": columns,
        "candidate_keys": [],
        "date_ranges": date_ranges,
        "numeric_summaries": numeric_summaries,
    }

    join_by_id = {join_spec["join_id"]: join_spec for join_spec in _JOIN_SPECS}
    join_summaries: dict[str, dict[str, Any]] = {}
    for join_id in right_key_sets:
        join_spec = join_by_id[join_id]
        right_table = frames[join_spec["right_table"]]
        right_columns = list(join_spec["right_columns"])
        right_non_null = right_table.loc[:, right_columns].dropna()
        matched = matched_rows[join_id]
        join_summaries[join_id] = {
            "join_id": join_id,
            "left_table": filename,
            "left_columns": list(
                join_spec.get("left_display_columns", join_spec["left_columns"])
            ),
            "right_table": join_spec["right_table"],
            "right_columns": right_columns,
            "relationship": join_spec["relationship"],
            "left_rows": row_count,
            "right_rows": int(len(right_table)),
            "left_distinct_keys": len(left_distinct[join_id]),
            "right_distinct_keys": int(right_non_null.drop_duplicates().shape[0]),
            "matched_left_rows": matched,
            "unmatched_left_rows": row_count - matched,
            "left_match_rate": _round_number(matched / row_count) if row_count else 0.0,
        }
    return table_profile, join_summaries


def _round_number(value: float) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Recruit profile contains a non-finite numeric summary")
    return round(value, 12)


def _date_range(
    values: pd.Series,
    *,
    logical_type: str,
    table: str,
    column: str,
) -> dict[str, str | None]:
    parsed = _parse_temporal_column(values, table=table, column=column).dropna()
    if parsed.empty:
        return {"min": None, "max": None}
    minimum = parsed.min()
    maximum = parsed.max()
    if logical_type == "date":
        return {
            "min": minimum.date().isoformat(),
            "max": maximum.date().isoformat(),
        }
    return {
        "min": minimum.strftime("%Y-%m-%dT%H:%M:%S"),
        "max": maximum.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _key_summary(frame: pd.DataFrame, columns: tuple[str, ...]) -> dict[str, Any]:
    key_frame = frame.loc[:, list(columns)]
    null_rows = int(key_frame.isna().any(axis=1).sum())
    non_null = key_frame.dropna()
    duplicate_rows = int(non_null.duplicated(keep=False).sum())
    distinct_keys = int(non_null.drop_duplicates().shape[0])
    return {
        "columns": list(columns),
        "distinct_key_count": distinct_keys,
        "null_row_count": null_rows,
        "duplicate_row_count": duplicate_rows,
        "is_unique": null_rows == 0 and duplicate_rows == 0,
    }


def _table_profile(filename: str, frame: pd.DataFrame) -> dict[str, Any]:
    spec = _TABLE_SPECS[filename]
    row_count = int(len(frame))
    columns: dict[str, dict[str, Any]] = {}
    date_ranges: dict[str, dict[str, str | None]] = {}
    numeric_summaries: dict[str, dict[str, float | int | None]] = {}
    for column, logical_type in spec["columns"].items():
        values = frame[column]
        null_count = int(values.isna().sum())
        columns[column] = {
            "logical_type": logical_type,
            "null_count": null_count,
            "null_rate": _round_number(null_count / row_count) if row_count else 0.0,
            "distinct_count": int(values.nunique(dropna=True)),
        }
        if logical_type in {"date", "timestamp"}:
            date_ranges[column] = _date_range(
                values,
                logical_type=logical_type,
                table=filename,
                column=column,
            )
        if logical_type in {"integer", "number"}:
            numeric = pd.to_numeric(values, errors="coerce")
            invalid = values.notna() & numeric.isna()
            if invalid.any():
                raise ValueError(f"Recruit invalid numeric values: {filename}.{column}")
            numeric = numeric.dropna()
            if numeric.empty:
                numeric_summaries[column] = {
                    "min": None,
                    "max": None,
                    "mean": None,
                    "sum": 0,
                }
            else:
                numeric_summaries[column] = {
                    "min": _round_number(numeric.min()),
                    "max": _round_number(numeric.max()),
                    "mean": _round_number(numeric.mean()),
                    "sum": _round_number(numeric.sum()),
                }
    return {
        "role": spec["role"],
        "grain": list(spec["grain"]),
        "row_count": row_count,
        "partition_applied": spec["partition_time_column"] is not None,
        "columns": columns,
        "candidate_keys": [_key_summary(frame, key) for key in spec["candidate_keys"]],
        "date_ranges": date_ranges,
        "numeric_summaries": numeric_summaries,
    }


def _join_summary(
    frames: dict[str, pd.DataFrame],
    spec: dict[str, Any],
) -> dict[str, Any]:
    left_columns = list(spec["left_columns"])
    right_columns = list(spec["right_columns"])
    if len(left_columns) != 1 or len(right_columns) != 1:
        raise ValueError("Recruit profile join summaries require one-column keys")
    left = frames[spec["left_table"]][left_columns[0]]
    right = frames[spec["right_table"]][right_columns[0]]
    right_keys = set(right.dropna().tolist())
    matched_left_rows = int((left.notna() & left.isin(right_keys)).sum())
    left_rows = int(len(left))
    left_distinct = int(left.nunique(dropna=True))
    right_distinct = int(right.nunique(dropna=True))
    return {
        "join_id": spec["join_id"],
        "left_table": spec["left_table"],
        "left_columns": list(spec.get("left_display_columns", spec["left_columns"])),
        "right_table": spec["right_table"],
        "right_columns": list(spec["right_columns"]),
        "relationship": spec["relationship"],
        "left_rows": left_rows,
        "right_rows": int(len(right)),
        "left_distinct_keys": left_distinct,
        "right_distinct_keys": right_distinct,
        "matched_left_rows": matched_left_rows,
        "unmatched_left_rows": left_rows - matched_left_rows,
        "left_match_rate": _round_number(matched_left_rows / left_rows)
        if left_rows
        else 0.0,
    }


def _assert_synthetic_examples_are_not_source_rows(
    frames: dict[str, pd.DataFrame],
) -> None:
    air_ids: set[str] = set()
    hpg_ids: set[str] = set()
    for filename, column in (
        ("air_visit_data.csv", "air_store_id"),
        ("air_reserve.csv", "air_store_id"),
        ("air_store_info.csv", "air_store_id"),
        ("store_id_relation.csv", "air_store_id"),
    ):
        air_ids.update(frames[filename][column].dropna().astype(str))
    for filename, column in (
        ("hpg_store_info.csv", "hpg_store_id"),
        ("store_id_relation.csv", "hpg_store_id"),
    ):
        hpg_ids.update(frames[filename][column].dropna().astype(str))
    if "air_SYNTHETIC_V3_0001" in air_ids or "hpg_SYNTHETIC_V3_0001" in hpg_ids:
        raise ValueError(
            "Recruit synthetic example identifier collides with source data"
        )


def build_recruit_dataset_profile(
    source_root: Path,
    *,
    source_manifest_path: Path | None = None,
) -> dict[str, Any]:
    raw_root, source_binding = _validate_source_binding(
        Path(source_root),
        source_manifest_path,
    )
    frames = _read_partitioned_tables(raw_root)
    _assert_synthetic_examples_are_not_source_rows(frames)
    hpg_profile, hpg_join_summaries = _profile_hpg_reserve_streaming(
        raw_root / "hpg_reserve.csv",
        frames,
    )
    table_profiles = {
        filename: (
            hpg_profile
            if filename == "hpg_reserve.csv"
            else _table_profile(filename, frames[filename])
        )
        for filename in RECRUIT_REQUIRED_RAW_FILES
    }
    join_graph = []
    for join_spec in _JOIN_SPECS:
        join_id = join_spec["join_id"]
        if join_id in hpg_join_summaries:
            join_graph.append(hpg_join_summaries[join_id])
        else:
            join_graph.append(_join_summary(frames, join_spec))
    profile: dict[str, Any] = {
        "protocol_namespace": "generator_v3_experimental_v1",
        "dataset": "recruit",
        "source_binding": source_binding,
        "profile_partition": {
            "event_date_start": RECRUIT_PROFILE_START,
            "event_date_end": RECRUIT_PROFILE_END,
            "semantics": "half_open",
        },
        "profile_seed": RECRUIT_PROFILE_SEED,
        "example_policy": RECRUIT_EXAMPLE_POLICY,
        "tables": table_profiles,
        "join_graph": join_graph,
        "synthetic_examples": json.loads(json.dumps(_SYNTHETIC_EXAMPLES)),
        "contexts": recruit_smoke_contexts(),
    }
    profile["profile_sha256"] = _canonical_sha256(profile)
    return profile


def _logical_source_profile(role: str, frame: pd.DataFrame) -> dict[str, Any]:
    spec = _LOGICAL_SOURCE_SPECS[role]
    expected_columns = list(spec["schema"])
    if list(frame.columns) != expected_columns:
        raise ValueError(f"Recruit logical view schema mismatch: {role}")
    if spec["partitioned"]:
        parsed = _parse_temporal_column(
            frame["event_date"],
            table=role,
            column="event_date",
        )
        mask = parsed.ge(pd.Timestamp(RECRUIT_PROFILE_START)) & parsed.lt(
            pd.Timestamp(RECRUIT_PROFILE_END)
        )
        frame = frame.loc[mask].reset_index(drop=True)

    row_count = int(len(frame))
    column_statistics: dict[str, dict[str, Any]] = {}
    date_ranges: dict[str, dict[str, str | None]] = {}
    numeric_summaries: dict[str, dict[str, float | None]] = {}
    for column, logical_type in spec["schema"].items():
        values = frame[column]
        null_count = int(values.isna().sum())
        column_statistics[column] = {
            "null_rate": _round_number(null_count / row_count) if row_count else 0.0,
            "distinct_count": int(values.nunique(dropna=True)),
        }
        if logical_type == "date":
            date_ranges[column] = _date_range(
                values,
                logical_type="date",
                table=role,
                column=column,
            )
        if logical_type in {"integer", "number"}:
            numeric = pd.to_numeric(values, errors="coerce")
            invalid = values.notna() & numeric.isna()
            if invalid.any():
                raise ValueError(
                    f"Recruit logical view invalid numeric values: {role}.{column}"
                )
            numeric = numeric.dropna()
            numeric_summaries[column] = {
                "min": _round_number(numeric.min()) if not numeric.empty else None,
                "max": _round_number(numeric.max()) if not numeric.empty else None,
                "mean": _round_number(numeric.mean()) if not numeric.empty else None,
            }

    source_role = {
        "role": role,
        "required_columns": expected_columns,
        "entity_keys": list(spec["entity_keys"]),
    }
    if spec["temporal_axis"] is not None:
        source_role["temporal_axis"] = dict(spec["temporal_axis"])
    return {
        "schema": dict(spec["schema"]),
        "grain": list(spec["grain"]),
        "source_role_contract": source_role,
        "row_count": row_count,
        "column_statistics": column_statistics,
        "date_ranges": date_ranges,
        "numeric_summaries": numeric_summaries,
        "candidate_keys": [_key_summary(frame, key) for key in spec["candidate_keys"]],
    }


def _logical_join_summary(
    frames: Mapping[str, pd.DataFrame],
    join_spec: tuple[str, str, str, str, str],
) -> dict[str, Any]:
    join_id, left_role, left_column, right_role, right_column = join_spec
    left = frames[left_role][left_column]
    right = frames[right_role][right_column]
    right_values = set(right.dropna().tolist())
    matched = int((left.notna() & left.isin(right_values)).sum())
    return {
        "join_id": join_id,
        "left_role": left_role,
        "left_columns": [left_column],
        "right_role": right_role,
        "right_columns": [right_column],
        "relationship": "many_to_one",
        "left_rows": int(len(left)),
        "left_distinct_keys": int(left.nunique(dropna=True)),
        "right_distinct_keys": int(right.nunique(dropna=True)),
        "matched_left_rows": matched,
        "left_match_rate": _round_number(matched / len(left)) if len(left) else 0.0,
    }


def _logical_contexts(dataset_profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    contexts = dataset_profile.get("contexts")
    if not isinstance(contexts, list) or len(contexts) != 24:
        raise ValueError("Recruit dataset profile must contain 24 frozen contexts")
    result = [
        {
            "context_id": item["context_id"],
            "window_start": item["window_start"],
            "window_end": item["window_end"],
            "window_semantics": "half_open",
            "genre": item["air_genre_name"],
        }
        for item in contexts
    ]
    expected = [
        {
            "context_id": item["context_id"],
            "window_start": item["window_start"],
            "window_end": item["window_end"],
            "window_semantics": "half_open",
            "genre": item["air_genre_name"],
        }
        for item in recruit_smoke_contexts()
    ]
    if result != expected:
        raise ValueError("Recruit dataset profile context domain drift")
    return result


def build_recruit_llm_profile(
    dataset_profile: Mapping[str, Any],
    logical_source_paths: Mapping[str, Path],
    *,
    view_manifest: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the sole Recruit data payload approved for all v3 LLM roles."""

    if dataset_profile.get("dataset") != "recruit":
        raise ValueError("Recruit LLM profile requires the Recruit dataset profile")
    expected_roles = set(_LOGICAL_SOURCE_SPECS)
    if set(logical_source_paths) != expected_roles:
        raise ValueError("Recruit logical source roles mismatch")
    view_files = view_manifest.get("view_files")
    view_sha256 = view_manifest.get("view_sha256")
    raw_sha256 = view_manifest.get("raw_sha256")
    if not all(
        isinstance(item, Mapping) for item in (view_files, view_sha256, raw_sha256)
    ):
        raise ValueError("Recruit logical view manifest is incomplete")
    if set(view_files) != expected_roles or set(view_sha256) != expected_roles:
        raise ValueError("Recruit logical view manifest role mismatch")

    bound_raw_hashes = dataset_profile.get("source_binding", {}).get(
        "raw_file_sha256", {}
    )
    if not isinstance(bound_raw_hashes, Mapping):
        raise ValueError("Recruit dataset profile is missing bound raw hashes")
    for filename, digest in raw_sha256.items():
        if bound_raw_hashes.get(filename) != digest:
            raise ValueError(
                f"Recruit logical view raw provenance mismatch: {filename}"
            )

    frames: dict[str, pd.DataFrame] = {}
    logical_sources: dict[str, dict[str, Any]] = {}
    provenance: dict[str, dict[str, Any]] = {}
    for role in _LOGICAL_SOURCE_SPECS:
        path = Path(logical_source_paths[role])
        if not path.is_file():
            raise FileNotFoundError(f"Recruit logical source is missing: {role}")
        if path.name != view_files[role]:
            raise ValueError(f"Recruit logical view filename mismatch: {role}")
        actual_sha256 = _sha256_file(path)
        if actual_sha256 != view_sha256[role]:
            raise ValueError(f"Recruit logical view SHA256 mismatch: {role}")
        frame = pd.read_csv(path, low_memory=False)
        spec = _LOGICAL_SOURCE_SPECS[role]
        if list(frame.columns) != list(spec["schema"]):
            raise ValueError(f"Recruit logical view schema mismatch: {role}")
        if spec["partitioned"]:
            parsed = _parse_temporal_column(
                frame["event_date"], table=role, column="event_date"
            )
            frame = frame.loc[
                parsed.ge(pd.Timestamp(RECRUIT_PROFILE_START))
                & parsed.lt(pd.Timestamp(RECRUIT_PROFILE_END))
            ].reset_index(drop=True)
        frames[role] = frame
        logical_sources[role] = _logical_source_profile(role, frame)
        provenance[role] = {
            **_LOGICAL_PROVENANCE[role],
            "logical_view_sha256": actual_sha256,
        }

    serialized_frames = json.dumps(
        {role: _SYNTHETIC_LOGICAL_ROWS[role] for role in _LOGICAL_SOURCE_SPECS},
        sort_keys=True,
    )
    for real_frame in frames.values():
        for synthetic_id in (
            "air_SYNTHETIC_LOGICAL_0001",
            "hpg_SYNTHETIC_LOGICAL_0001",
        ):
            if real_frame.astype(str).eq(synthetic_id).any().any():
                raise ValueError(
                    "Recruit synthetic logical identifier collides with source data"
                )
    if not serialized_frames:
        raise AssertionError("synthetic logical rows must not be empty")

    profile: dict[str, Any] = {
        "profile_kind": "recruit_logical_views_v1",
        "protocol_namespace": "generator_v3_experimental_v1",
        "dataset": "recruit",
        "dataset_profile_sha256": dataset_profile["profile_sha256"],
        "view_manifest_sha256": _canonical_sha256(view_manifest),
        "profile_partition": {
            "event_date_start": RECRUIT_PROFILE_START,
            "event_date_end": RECRUIT_PROFILE_END,
            "semantics": "half_open",
        },
        "logical_sources": logical_sources,
        "logical_join_graph": [
            _logical_join_summary(frames, join_spec)
            for join_spec in _LOGICAL_JOIN_SPECS
        ],
        "synthetic_logical_rows": json.loads(json.dumps(_SYNTHETIC_LOGICAL_ROWS)),
        "contexts": _logical_contexts(dataset_profile),
        "raw_to_logical_provenance": provenance,
        "visibility_policy": {
            "approved": [
                "logical_role_schemas",
                "aggregate_statistics",
                "logical_join_rates",
                "synthetic_logical_rows",
                "raw_to_logical_provenance",
                "frozen_context_domain",
            ],
            "excluded": [
                "real_rows",
                "gold",
                "agent_trajectories",
                "secrets",
                "raw_kaggle_schema",
            ],
        },
    }
    profile["llm_profile_sha256"] = _canonical_sha256(profile)
    validate_recruit_llm_profile(profile)
    return profile


def validate_recruit_llm_profile(profile: Mapping[str, Any]) -> None:
    expected_keys = {
        "profile_kind",
        "protocol_namespace",
        "dataset",
        "dataset_profile_sha256",
        "view_manifest_sha256",
        "profile_partition",
        "logical_sources",
        "logical_join_graph",
        "synthetic_logical_rows",
        "contexts",
        "raw_to_logical_provenance",
        "visibility_policy",
        "llm_profile_sha256",
    }
    if set(profile) != expected_keys:
        raise ValueError("Recruit LLM profile is not closed-schema")
    if profile.get("profile_kind") != "recruit_logical_views_v1":
        raise ValueError("Recruit LLM profile kind mismatch")
    logical_sources = profile.get("logical_sources")
    if not isinstance(logical_sources, Mapping) or set(logical_sources) != set(
        _LOGICAL_SOURCE_SPECS
    ):
        raise ValueError("Recruit LLM profile logical source mismatch")
    for role, spec in _LOGICAL_SOURCE_SPECS.items():
        if logical_sources[role].get("schema") != spec["schema"]:
            raise ValueError(f"Recruit LLM profile schema drift: {role}")
    if profile.get("contexts") != _logical_contexts(
        {"contexts": recruit_smoke_contexts()}
    ):
        raise ValueError("Recruit LLM profile frozen contexts drift")
    if profile.get("synthetic_logical_rows") != _SYNTHETIC_LOGICAL_ROWS:
        raise ValueError("Recruit LLM profile synthetic examples drift")

    serialized = json.dumps(profile, ensure_ascii=False, sort_keys=True)
    for raw_column in (
        "visit_datetime",
        "reserve_datetime",
        "reserve_visitors",
        "air_genre_name",
        "air_area_name",
        "hpg_genre_name",
        "hpg_area_name",
        "calendar_date",
    ):
        if raw_column in serialized:
            raise ValueError(
                f"Recruit raw schema leaked into LLM profile: {raw_column}"
            )
    payload_without_hash = dict(profile)
    observed_hash = payload_without_hash.pop("llm_profile_sha256")
    if observed_hash != _canonical_sha256(payload_without_hash):
        raise ValueError("Recruit LLM profile SHA256 mismatch")


__all__ = [
    "RECRUIT_EXAMPLE_POLICY",
    "RECRUIT_OUTER_ARCHIVE_SHA256",
    "RECRUIT_PROFILE_END",
    "RECRUIT_PROFILE_SEED",
    "RECRUIT_PROFILE_START",
    "RECRUIT_REQUIRED_RAW_FILES",
    "RECRUIT_SOURCE_MANIFEST_SHA256",
    "build_recruit_dataset_profile",
    "build_recruit_llm_profile",
    "recruit_smoke_contexts",
    "validate_recruit_llm_profile",
]
