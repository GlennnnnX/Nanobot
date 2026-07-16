from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import duckdb


RECRUIT_VIEW_VERSION = "recruit_agent_views_v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def prepare_recruit_analysis_views(
    raw_root: Path,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Build answer-independent daily views exposed to both Agent and verifiers."""

    raw_root = Path(raw_root)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    source_paths = {
        "visits": output_dir / "visits.csv",
        "stores": output_dir / "stores.csv",
        "calendar": output_dir / "calendar.csv",
        "air_reservations": output_dir / "air_reservations.csv",
        "hpg_reservations": output_dir / "hpg_reservations.csv",
        "id_map": output_dir / "id_map.csv",
    }
    manifest_path = output_dir / "view_manifest.json"
    if not overwrite and manifest_path.is_file() and all(
        path.is_file() for path in source_paths.values()
    ):
        with manifest_path.open(encoding="utf-8") as handle:
            existing = json.load(handle)
        if existing.get("view_version") == RECRUIT_VIEW_VERSION:
            observed = {
                role: sha256_file(path) for role, path in source_paths.items()
            }
            if observed == existing.get("view_sha256"):
                return existing

    required = {
        "air_visit_data.csv",
        "air_store_info.csv",
        "date_info.csv",
        "air_reserve.csv",
        "hpg_reserve.csv",
        "store_id_relation.csv",
    }
    missing = sorted(name for name in required if not (raw_root / name).is_file())
    if missing:
        raise FileNotFoundError(f"Recruit raw files missing: {', '.join(missing)}")

    connection = duckdb.connect()
    try:
        _copy_query(
            connection,
            f"""
            SELECT CAST(air_store_id AS VARCHAR) AS air_store_id,
                   CAST(visit_date AS DATE) AS event_date,
                   CAST(visitors AS BIGINT) AS visitors
            FROM read_csv_auto({_sql_literal(raw_root / 'air_visit_data.csv')})
            ORDER BY air_store_id, event_date
            """,
            source_paths["visits"],
        )
        _copy_query(
            connection,
            f"""
            SELECT CAST(air_store_id AS VARCHAR) AS air_store_id,
                   CAST(air_genre_name AS VARCHAR) AS genre,
                   CAST(air_area_name AS VARCHAR) AS area_name,
                   CAST(latitude AS DOUBLE) AS latitude,
                   CAST(longitude AS DOUBLE) AS longitude
            FROM read_csv_auto({_sql_literal(raw_root / 'air_store_info.csv')})
            ORDER BY air_store_id
            """,
            source_paths["stores"],
        )
        _copy_query(
            connection,
            f"""
            SELECT CAST(calendar_date AS DATE) AS event_date,
                   CAST(day_of_week AS VARCHAR) AS day_of_week,
                   CAST(holiday_flg AS BIGINT) AS holiday_flg
            FROM read_csv_auto({_sql_literal(raw_root / 'date_info.csv')})
            ORDER BY event_date
            """,
            source_paths["calendar"],
        )
        _copy_query(
            connection,
            f"""
            SELECT CAST(air_store_id AS VARCHAR) AS air_store_id,
                   CAST(visit_datetime AS DATE) AS event_date,
                   CAST(SUM(reserve_visitors) AS DOUBLE) AS air_reserved_visitors,
                   CAST(COUNT(*) AS BIGINT) AS air_reservation_count,
                   AVG(date_diff('minute', reserve_datetime, visit_datetime)) / 1440.0
                       AS air_mean_lead_days
            FROM read_csv_auto({_sql_literal(raw_root / 'air_reserve.csv')})
            GROUP BY air_store_id, CAST(visit_datetime AS DATE)
            ORDER BY air_store_id, event_date
            """,
            source_paths["air_reservations"],
        )
        _copy_query(
            connection,
            f"""
            SELECT CAST(air_store_id AS VARCHAR) AS air_store_id,
                   CAST(hpg_store_id AS VARCHAR) AS hpg_store_id
            FROM read_csv_auto({_sql_literal(raw_root / 'store_id_relation.csv')})
            ORDER BY air_store_id, hpg_store_id
            """,
            source_paths["id_map"],
        )
        _copy_query(
            connection,
            f"""
            WITH mapped AS (
                SELECT h.*
                FROM read_csv_auto({_sql_literal(raw_root / 'hpg_reserve.csv')}) h
                INNER JOIN read_csv_auto({_sql_literal(raw_root / 'store_id_relation.csv')}) m
                    USING (hpg_store_id)
            )
            SELECT CAST(hpg_store_id AS VARCHAR) AS hpg_store_id,
                   CAST(visit_datetime AS DATE) AS event_date,
                   CAST(SUM(reserve_visitors) AS DOUBLE) AS hpg_reserved_visitors,
                   CAST(COUNT(*) AS BIGINT) AS hpg_reservation_count,
                   AVG(date_diff('minute', reserve_datetime, visit_datetime)) / 1440.0
                       AS hpg_mean_lead_days
            FROM mapped
            GROUP BY hpg_store_id, CAST(visit_datetime AS DATE)
            ORDER BY hpg_store_id, event_date
            """,
            source_paths["hpg_reservations"],
        )
    finally:
        connection.close()

    manifest = {
        "view_version": RECRUIT_VIEW_VERSION,
        "raw_sha256": {
            name: sha256_file(raw_root / name) for name in sorted(required)
        },
        "view_files": {role: path.name for role, path in source_paths.items()},
        "view_sha256": {
            role: sha256_file(path) for role, path in source_paths.items()
        },
    }
    encoded = json.dumps(
        manifest,
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
        sort_keys=True,
    )
    manifest_path.write_text(encoded + "\n", encoding="utf-8")
    return manifest


def source_paths_from_view_manifest(output_dir: Path) -> dict[str, Path]:
    output_dir = Path(output_dir)
    with (output_dir / "view_manifest.json").open(encoding="utf-8") as handle:
        manifest = json.load(handle)
    return {
        role: output_dir / filename
        for role, filename in manifest["view_files"].items()
    }


def _copy_query(connection: duckdb.DuckDBPyConnection, query: str, target: Path) -> None:
    connection.execute(
        f"COPY ({query}) TO {_sql_literal(target)} "
        "(HEADER, DELIMITER ',', QUOTE '\"', ESCAPE '\"')"
    )


def _sql_literal(value: Path | str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


__all__ = [
    "RECRUIT_VIEW_VERSION",
    "prepare_recruit_analysis_views",
    "sha256_file",
    "source_paths_from_view_manifest",
]
