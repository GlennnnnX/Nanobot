from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping

import duckdb
import numpy as np
import pandas as pd

from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.bdg2 import BDG2_RECOVERY_METADATA


_BASELINE_OFFSETS = (14, 21, 28, 35)
_RESIDUAL_FIELDS = tuple(f"residual_{index}" for index in range(1, 9))
_RELATION_FIELDS = {
    "shock_date",
    "primaryspaceusage",
    "building_id",
    "group_meter_count",
    "group_sqm_share",
    "impacted_count",
    "group_impact_score",
    *_RESIDUAL_FIELDS,
    "acute_ratio",
    "recovery_threshold",
    "recovery_lag_days",
    "recovery_burden",
}
_RELATION_NUMERIC_FIELDS = {
    "group_sqm_share",
    "group_impact_score",
    *_RESIDUAL_FIELDS,
    "acute_ratio",
    "recovery_threshold",
}


def _fixed12(value: Any, *, field: str) -> str:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be finite")
    fixed = f"{numeric:.12f}"
    return "0.000000000000" if fixed == "-0.000000000000" else fixed


def recovery_relation_ndjson_fixed12_v1(
    rows: Iterable[Mapping[str, Any]],
) -> tuple[bytes, str]:
    """Serialize the identity-sorted BDG2 recovery full relation."""

    normalized: list[dict[str, Any]] = []
    identities: set[tuple[str, str, str]] = set()
    for source in rows:
        if set(source) != _RELATION_FIELDS:
            raise ValueError("BDG2 recovery relation rows require exact fields")
        for field in ("shock_date", "primaryspaceusage", "building_id"):
            if not isinstance(source[field], str) or not source[field]:
                raise ValueError(f"{field} must be a non-empty string")
        identity = (
            source["shock_date"],
            source["primaryspaceusage"],
            source["building_id"],
        )
        if identity in identities:
            raise ValueError("BDG2 recovery relation identity must be unique")
        identities.add(identity)

        normalized_row: dict[str, Any] = {
            field: _fixed12(source[field], field=field)
            for field in _RELATION_NUMERIC_FIELDS
        }
        for field in ("group_meter_count", "impacted_count"):
            value = source[field]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, np.integer))
                or int(value) < 0
            ):
                raise ValueError(f"{field} must be a non-negative integer")
            normalized_row[field] = int(value)

        lag = source["recovery_lag_days"]
        burden = source["recovery_burden"]
        if lag is None:
            if burden is not None:
                raise ValueError("recovery_burden requires recovery_lag_days")
            normalized_row["recovery_lag_days"] = None
            normalized_row["recovery_burden"] = None
        else:
            if (
                isinstance(lag, bool)
                or not isinstance(lag, (int, np.integer))
                or int(lag) not in range(3, 8)
            ):
                raise ValueError("recovery_lag_days must be an integer from 3 to 7")
            if burden is None:
                raise ValueError("recovery_lag_days requires recovery_burden")
            normalized_row["recovery_lag_days"] = int(lag)
            normalized_row["recovery_burden"] = _fixed12(
                burden, field="recovery_burden"
            )

        normalized_row.update(
            {
                "shock_date": identity[0],
                "primaryspaceusage": identity[1],
                "building_id": identity[2],
            }
        )
        normalized.append(normalized_row)

    normalized.sort(
        key=lambda row: (
            row["shock_date"],
            row["primaryspaceusage"],
            row["building_id"],
        )
    )
    payload = "\n".join(
        json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for row in normalized
    ).encode("utf-8")
    return payload, hashlib.sha256(payload).hexdigest()


def _duckdb_round12(value: Any, *, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be finite")
    rounded = float(f"{numeric:.12f}")
    return 0.0 if rounded == 0 else rounded


def _duckdb_bundle_paths(bundle: MaterializedBundle) -> dict[str, Path]:
    required = {"electricity", "metadata", "weather"}
    if set(bundle.table_roles) != required:
        raise ValueError("BDG2 bundle requires electricity, metadata, and weather")
    paths = {
        role: bundle.bundle_dir / bundle.table_roles[role]
        for role in sorted(required)
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError("BDG2 bundle missing roles: " + ", ".join(missing))
    return paths


def _duckdb_dict_rows(cursor: Any) -> list[dict[str, Any]]:
    fields = [column[0] for column in cursor.description]
    return [dict(zip(fields, values, strict=True)) for values in cursor.fetchall()]


def _install_duckdb_numeric_contract(connection: Any) -> None:
    connection.execute(
        """
        CREATE TEMP MACRO recovery_fixed12(value) AS
            CAST(printf('%.12f', CAST(value AS DOUBLE)) AS DOUBLE)
        """
    )


def execute_bdg2_recovery_duckdb(bundle: MaterializedBundle) -> OracleRun:
    """Execute the recovery cascade independently over raw CSV relations."""

    paths = _duckdb_bundle_paths(bundle)
    site_id = bundle.context.get("site_id")
    start = bundle.context.get("start")
    end = bundle.context.get("end")
    if not isinstance(site_id, str) or not site_id:
        raise ValueError("BDG2 recovery context requires site_id")
    if not isinstance(start, str) or not isinstance(end, str):
        raise ValueError("BDG2 recovery context requires start and end")

    connection = duckdb.connect()
    try:
        _install_duckdb_numeric_contract(connection)
        connection.execute(
            """
            CREATE TEMP TABLE recovery_electricity_raw AS
            SELECT *
            FROM read_csv_auto(?, header = true, all_varchar = true)
            """,
            [str(paths["electricity"])],
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_metadata_raw AS
            SELECT *
            FROM read_csv_auto(?, header = true, all_varchar = true)
            """,
            [str(paths["metadata"])],
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_weather_raw AS
            SELECT *
            FROM read_csv_auto(?, header = true)
            """,
            [str(paths["weather"])],
        )
        timestamp_count, valid_timestamp_count, unique_timestamp_count = (
            connection.execute(
                """
                SELECT
                    COUNT(*),
                    COUNT(TRY_CAST(timestamp AS TIMESTAMP)),
                    COUNT(DISTINCT TRY_CAST(timestamp AS TIMESTAMP))
                FROM recovery_electricity_raw
                """
            ).fetchone()
        )
        if (
            valid_timestamp_count != timestamp_count
            or unique_timestamp_count != timestamp_count
        ):
            raise ValueError(
                "BDG2 recovery electricity timestamps must be valid and unique"
            )
        grid_mismatch_count = int(
            connection.execute(
                """
                WITH expected AS (
                    SELECT expected_timestamp
                    FROM generate_series(
                        CAST(? AS TIMESTAMP),
                        CAST(? AS TIMESTAMP) - INTERVAL 1 HOUR,
                        INTERVAL 1 HOUR
                    ) AS generated(expected_timestamp)
                ), actual AS (
                    SELECT CAST(timestamp AS TIMESTAMP) AS actual_timestamp
                    FROM recovery_electricity_raw
                )
                SELECT COUNT(*)
                FROM (
                    (SELECT expected_timestamp FROM expected
                     EXCEPT
                     SELECT actual_timestamp FROM actual)
                    UNION ALL
                    (SELECT actual_timestamp FROM actual
                     EXCEPT
                     SELECT expected_timestamp FROM expected)
                )
                """,
                [start, end],
            ).fetchone()[0]
        )
        if timestamp_count != 2016 or grid_mismatch_count:
            raise ValueError(
                "BDG2 recovery requires exactly 2016 ordered hourly timestamps"
            )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_electricity_long AS
            SELECT
                CAST(timestamp AS TIMESTAMP) AS timestamp,
                CAST(building_id AS VARCHAR) AS building_id,
                TRY_CAST(load AS DOUBLE) AS load
            FROM recovery_electricity_raw
            UNPIVOT INCLUDE NULLS (
                load FOR building_id IN (COLUMNS(* EXCLUDE timestamp))
            )
            WHERE CAST(timestamp AS TIMESTAMP) >= CAST(? AS TIMESTAMP)
              AND CAST(timestamp AS TIMESTAMP) < CAST(? AS TIMESTAMP)
            """,
            [start, end],
        )

        raw_meter_count = int(
            connection.execute(
                "SELECT COUNT(DISTINCT building_id) FROM recovery_electricity_long"
            ).fetchone()[0]
        )
        if raw_meter_count == 0:
            raise ValueError("BDG2 electricity contains no raw meters")

        duplicate_or_null_metadata = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM (
                    SELECT building_id
                    FROM recovery_metadata_raw
                    GROUP BY building_id
                    HAVING building_id IS NULL OR COUNT(*) != 1
                )
                """
            ).fetchone()[0]
        )
        if duplicate_or_null_metadata:
            raise ValueError("BDG2 metadata building_id must be unique and non-null")

        metadata_mismatch = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM (
                    (SELECT DISTINCT building_id
                     FROM recovery_electricity_long
                     EXCEPT
                     SELECT CAST(building_id AS VARCHAR)
                     FROM recovery_metadata_raw
                     WHERE CAST(electricity AS VARCHAR) = 'Yes')
                    UNION ALL
                    (SELECT CAST(building_id AS VARCHAR)
                     FROM recovery_metadata_raw
                     WHERE CAST(electricity AS VARCHAR) = 'Yes'
                     EXCEPT
                     SELECT DISTINCT building_id
                     FROM recovery_electricity_long)
                )
                """
            ).fetchone()[0]
        )
        if metadata_mismatch:
            raise ValueError(
                "BDG2 raw meters and electricity metadata require exact bijection"
            )
        invalid_sqm_count = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM recovery_metadata_raw
                WHERE CAST(electricity AS VARCHAR) = 'Yes'
                  AND (
                        TRY_CAST(sqm AS DOUBLE) IS NULL
                     OR NOT isfinite(TRY_CAST(sqm AS DOUBLE))
                     OR TRY_CAST(sqm AS DOUBLE) <= 0
                  )
                """
            ).fetchone()[0]
        )
        if invalid_sqm_count:
            raise ValueError("BDG2 recovery raw meters require finite positive sqm")

        connection.execute(
            """
            CREATE TEMP TABLE recovery_meter_quality AS
            WITH previous_values AS (
                SELECT
                    building_id,
                    timestamp,
                    load,
                    LAG(load) OVER (
                        PARTITION BY building_id ORDER BY timestamp
                    ) AS previous_load
                FROM recovery_electricity_long
            ), boundaries AS (
                SELECT
                    *,
                    CASE
                        WHEN isfinite(load)
                         AND COALESCE(isfinite(previous_load), FALSE)
                         AND load = previous_load
                        THEN 0 ELSE 1
                    END AS starts_run
                FROM previous_values
            ), segmented AS (
                SELECT
                    *,
                    SUM(starts_run) OVER (
                        PARTITION BY building_id
                        ORDER BY timestamp
                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                    ) AS run_id
                FROM boundaries
            ), finite_runs AS (
                SELECT building_id, run_id, COUNT(*) AS run_length
                FROM segmented
                WHERE isfinite(load)
                GROUP BY building_id, run_id
            ), run_summary AS (
                SELECT building_id, MAX(run_length) AS longest_run
                FROM finite_runs
                GROUP BY building_id
            ), value_summary AS (
                SELECT
                    building_id,
                    SUM(CASE WHEN isfinite(load) THEN 1 ELSE 0 END) AS finite_count,
                    SUM(
                        CASE WHEN isfinite(load) AND load = 0 THEN 1 ELSE 0 END
                    ) AS zero_count
                FROM recovery_electricity_long
                GROUP BY building_id
            )
            SELECT
                values.building_id,
                values.finite_count,
                values.zero_count,
                COALESCE(runs.longest_run, 0) AS longest_run,
                REGEXP_REPLACE(
                    CAST(metadata.primaryspaceusage AS VARCHAR),
                    '^[[:space:]]+|[[:space:]]+$',
                    '',
                    'g'
                ) AS primaryspaceusage,
                CAST(metadata.sqm AS DOUBLE) AS sqm
            FROM value_summary AS values
            JOIN recovery_metadata_raw AS metadata
              ON CAST(metadata.building_id AS VARCHAR) = values.building_id
             AND CAST(metadata.electricity AS VARCHAR) = 'Yes'
            LEFT JOIN run_summary AS runs
              ON runs.building_id = values.building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_cohort AS
            SELECT building_id, primaryspaceusage, sqm
            FROM recovery_meter_quality
            WHERE finite_count >= 1996
              AND CASE
                      WHEN finite_count = 0 THEN FALSE
                      ELSE zero_count::DOUBLE / finite_count <= 0.01
                  END
              AND longest_run < 168
              AND primaryspaceusage IS NOT NULL
              AND TRIM(primaryspaceusage) != ''
              AND isfinite(sqm)
              AND sqm > 0
            """
        )

        exclusion_values = connection.execute(
            """
            SELECT
                SUM(CASE WHEN finite_count < 1996 THEN 1 ELSE 0 END),
                SUM(CASE
                        WHEN finite_count = 0
                          OR zero_count::DOUBLE / finite_count > 0.01
                        THEN 1 ELSE 0
                    END),
                SUM(CASE WHEN longest_run >= 168 THEN 1 ELSE 0 END),
                SUM(CASE
                        WHEN primaryspaceusage IS NULL
                          OR TRIM(primaryspaceusage) = ''
                        THEN 1 ELSE 0
                    END)
            FROM recovery_meter_quality
            """
        ).fetchone()
        cohort_exclusion_counts = {
            name: int(value)
            for name, value in zip(
                (
                    "finite_count",
                    "zero_share",
                    "identical_run",
                    "primaryspaceusage",
                ),
                exclusion_values,
                strict=True,
            )
        }
        cohort_size, cohort_sqm, raw_sqm = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM recovery_cohort),
                (SELECT SUM(sqm) FROM recovery_cohort),
                (SELECT SUM(CAST(sqm AS DOUBLE))
                 FROM recovery_metadata_raw
                 WHERE CAST(electricity AS VARCHAR) = 'Yes')
            """
        ).fetchone()
        cohort_size = int(cohort_size)
        if cohort_size < 30:
            raise ValueError("BDG2 recovery requires at least 30 cohort meters")
        meter_retention_raw = cohort_size / raw_meter_count
        sqm_retention_raw = float(cohort_sqm) / float(raw_sqm)
        if meter_retention_raw < 0.9 or sqm_retention_raw < 0.9:
            raise ValueError("BDG2 recovery cohort retention below 0.9")

        connection.execute(
            """
            CREATE TEMP TABLE recovery_weather_daily AS
            SELECT
                CAST(CAST(timestamp AS TIMESTAMP) AS DATE) AS weather_date,
                recovery_fixed12(FAVG(CAST(airTemperature AS DOUBLE)))
                    AS daily_mean
            FROM recovery_weather_raw
            WHERE CAST(site_id AS VARCHAR) = ?
              AND CAST(timestamp AS TIMESTAMP) >= CAST(? AS TIMESTAMP)
              AND CAST(timestamp AS TIMESTAMP) < CAST(? AS TIMESTAMP)
            GROUP BY weather_date
            HAVING COUNT(*) = 24
               AND COUNT(DISTINCT CAST(timestamp AS TIMESTAMP)) = 24
               AND SUM(CASE
                           WHEN CAST(timestamp AS TIMESTAMP)
                                = DATE_TRUNC(
                                    'hour', CAST(timestamp AS TIMESTAMP)
                                  )
                           THEN 1 ELSE 0
                       END) = 24
               AND SUM(CASE
                           WHEN isfinite(CAST(airTemperature AS DOUBLE))
                           THEN 1 ELSE 0
                       END) = 24
            """,
            [site_id, start, end],
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_weather_candidates AS
            WITH dates AS (
                SELECT CAST(candidate_date AS DATE) AS shock_date
                FROM generate_series(
                    CAST(? AS DATE) + INTERVAL 35 DAY,
                    CAST(? AS DATE) - INTERVAL 9 DAY,
                    INTERVAL 1 DAY
                ) AS generated(candidate_date)
            ), candidate_components AS (
                SELECT
                    dates.shock_date,
                    shock.daily_mean AS shock_daily_mean,
                    recovery_fixed12(MEDIAN(prior.daily_mean)) AS prior_median,
                    COUNT(prior.weather_date) AS prior_day_count
                FROM dates
                JOIN recovery_weather_daily AS shock
                  ON shock.weather_date = dates.shock_date
                CROSS JOIN range(1, 8) AS offsets(day_offset)
                LEFT JOIN recovery_weather_daily AS prior
                  ON prior.weather_date = dates.shock_date
                                         - offsets.day_offset * INTERVAL 1 DAY
                GROUP BY dates.shock_date, shock.daily_mean
            )
            SELECT
                shock_date,
                shock_daily_mean,
                prior_median,
                recovery_fixed12(ABS(shock_daily_mean - prior_median))
                    AS shock_score
            FROM candidate_components
            WHERE prior_day_count = 7
            """,
            [start, end],
        )
        weather_candidate_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM recovery_weather_candidates"
            ).fetchone()[0]
        )
        if weather_candidate_count == 0:
            raise ValueError("BDG2 recovery has no complete weather candidates")
        connection.execute(
            """
            CREATE TEMP TABLE recovery_shock AS
            SELECT *
            FROM recovery_weather_candidates
            ORDER BY shock_score DESC, shock_date ASC
            LIMIT 1
            """
        )
        shock_date, shock_score = connection.execute(
            "SELECT shock_date, shock_score FROM recovery_shock"
        ).fetchone()
        shock_tie_count = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM recovery_weather_candidates AS candidates
                CROSS JOIN recovery_shock AS shock
                WHERE candidates.shock_score = shock.shock_score
                """
            ).fetchone()[0]
        )

        connection.execute(
            """
            CREATE TEMP TABLE recovery_building_daily AS
            SELECT
                loads.building_id,
                CAST(loads.timestamp AS DATE) AS load_date,
                COUNT(*) AS row_count,
                COUNT(DISTINCT loads.timestamp) AS timestamp_count,
                SUM(CASE WHEN isfinite(loads.load) THEN 1 ELSE 0 END) AS finite_count,
                SUM(CASE
                        WHEN isfinite(loads.load) AND loads.load > 0
                        THEN 1 ELSE 0
                    END) AS positive_count,
                recovery_fixed12(
                    FAVG(loads.load) FILTER (WHERE isfinite(loads.load))
                )
                    AS daily_mean
            FROM recovery_electricity_long AS loads
            JOIN recovery_cohort AS cohort USING (building_id)
            GROUP BY loads.building_id, load_date
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_reference AS
            SELECT
                building_id,
                recovery_fixed12(MEDIAN(daily_mean)) AS reference_median
            FROM recovery_building_daily
            WHERE row_count = 24
              AND timestamp_count = 24
              AND finite_count = 24
              AND daily_mean > 0
            GROUP BY building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_day_grid AS
            SELECT
                cohort.building_id,
                cohort.primaryspaceusage,
                cohort.sqm,
                days.day_index,
                CAST(shock.shock_date + days.day_index * INTERVAL 1 DAY AS DATE)
                    AS response_date
            FROM recovery_cohort AS cohort
            CROSS JOIN range(1, 9) AS days(day_index)
            CROSS JOIN recovery_shock AS shock
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_day_metrics AS
            WITH components AS (
                SELECT
                    grid.building_id,
                    grid.primaryspaceusage,
                    grid.sqm,
                    grid.day_index,
                    response.row_count AS response_row_count,
                    response.timestamp_count AS response_timestamp_count,
                    response.finite_count AS response_finite_count,
                    response.positive_count AS response_positive_count,
                    response.daily_mean AS response_mean,
                    reference.reference_median,
                    SUM(CASE
                            WHEN baseline.row_count = 24
                             AND baseline.timestamp_count = 24
                             AND baseline.finite_count = 24
                            THEN 1 ELSE 0
                        END) AS complete_baseline_count,
                    SUM(COALESCE(baseline.positive_count, 0))
                        AS baseline_positive_count,
                    MIN(baseline.daily_mean) AS minimum_baseline_mean,
                    FAVG(baseline.daily_mean) AS raw_baseline_mean,
                    STDDEV_POP(baseline.daily_mean) AS baseline_stddev
                FROM recovery_day_grid AS grid
                LEFT JOIN recovery_building_daily AS response
                  ON response.building_id = grid.building_id
                 AND response.load_date = grid.response_date
                LEFT JOIN recovery_reference AS reference
                  ON reference.building_id = grid.building_id
                CROSS JOIN (VALUES (14), (21), (28), (35)) AS offsets(day_offset)
                LEFT JOIN recovery_building_daily AS baseline
                  ON baseline.building_id = grid.building_id
                 AND baseline.load_date = grid.response_date
                                          - offsets.day_offset * INTERVAL 1 DAY
                GROUP BY
                    grid.building_id,
                    grid.primaryspaceusage,
                    grid.sqm,
                    grid.day_index,
                    response.row_count,
                    response.timestamp_count,
                    response.finite_count,
                    response.positive_count,
                    response.daily_mean,
                    reference.reference_median
            ), rounded_baseline AS (
                SELECT
                    *,
                    recovery_fixed12(raw_baseline_mean) AS baseline_mean
                FROM components
            ), numeric_metrics AS (
                SELECT
                    *,
                    recovery_fixed12(
                        baseline_stddev / NULLIF(baseline_mean, 0)
                    ) AS baseline_cv
                FROM rounded_baseline
            ), gates AS (
                SELECT
                    *,
                    COALESCE(
                        response_row_count = 24
                        AND response_timestamp_count = 24
                        AND response_finite_count = 24,
                        FALSE
                    ) AS response_complete,
                    COALESCE(response_positive_count >= 23, FALSE)
                        AS response_positive,
                    complete_baseline_count = 4 AS baseline_complete,
                    baseline_positive_count >= 92 AS baseline_positive,
                    COALESCE(
                        minimum_baseline_mean
                            >= recovery_fixed12(0.5 * reference_median),
                        FALSE
                    ) AS baseline_above_floor,
                    COALESCE(baseline_cv <= 0.25, FALSE) AS baseline_stable
                FROM numeric_metrics
            )
            SELECT
                *,
                CASE
                    WHEN reference_median IS NOT NULL
                     AND response_complete
                     AND response_positive
                     AND baseline_complete
                     AND baseline_positive
                     AND baseline_above_floor
                     AND baseline_stable
                    THEN recovery_fixed12(response_mean / baseline_mean - 1)
                    ELSE NULL
                END AS residual
            FROM gates
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_trajectory_status AS
            WITH classified_days AS (
                SELECT
                    *,
                    CASE
                        WHEN NOT response_complete
                            THEN 'response_completeness'
                        WHEN NOT response_positive
                            THEN 'response_positivity'
                        WHEN NOT baseline_complete
                            THEN 'baseline_completeness'
                        WHEN NOT baseline_positive
                            THEN 'baseline_positivity'
                        WHEN NOT baseline_above_floor
                            THEN 'baseline_median_floor'
                        WHEN NOT baseline_stable
                            THEN 'baseline_cv'
                        ELSE NULL
                    END AS day_exclusion_reason
                FROM recovery_day_metrics
            ), trajectory_values AS (
                SELECT
                    building_id,
                    primaryspaceusage,
                    sqm,
                    MAX(reference_median) AS reference_median,
                    MAX(residual) FILTER (WHERE day_index = 1) AS residual_1,
                    MAX(residual) FILTER (WHERE day_index = 2) AS residual_2,
                    MAX(residual) FILTER (WHERE day_index = 3) AS residual_3,
                    MAX(residual) FILTER (WHERE day_index = 4) AS residual_4,
                    MAX(residual) FILTER (WHERE day_index = 5) AS residual_5,
                    MAX(residual) FILTER (WHERE day_index = 6) AS residual_6,
                    MAX(residual) FILTER (WHERE day_index = 7) AS residual_7,
                    MAX(residual) FILTER (WHERE day_index = 8) AS residual_8
                FROM classified_days
                GROUP BY building_id, primaryspaceusage, sqm
            ), first_failures AS (
                SELECT building_id, day_exclusion_reason
                FROM classified_days
                WHERE day_exclusion_reason IS NOT NULL
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY building_id ORDER BY day_index
                ) = 1
            )
            SELECT
                values.*,
                CASE
                    WHEN values.reference_median IS NULL
                        THEN 'baseline_median_floor'
                    ELSE failures.day_exclusion_reason
                END AS exclusion_reason
            FROM trajectory_values AS values
            LEFT JOIN first_failures AS failures USING (building_id)
            """
        )
        trajectory_count_rows = dict(
            connection.execute(
                """
                SELECT exclusion_reason, COUNT(*)
                FROM recovery_trajectory_status
                WHERE exclusion_reason IS NOT NULL
                GROUP BY exclusion_reason
                """
            ).fetchall()
        )
        trajectory_exclusion_counts = {
            name: int(trajectory_count_rows.get(name, 0))
            for name in (
                "response_completeness",
                "response_positivity",
                "baseline_completeness",
                "baseline_positivity",
                "baseline_median_floor",
                "baseline_cv",
            )
        }
        valid_trajectory_count = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM recovery_trajectory_status
                WHERE exclusion_reason IS NULL
                """
            ).fetchone()[0]
        )

        connection.execute(
            """
            CREATE TEMP TABLE recovery_group_support AS
            WITH raw_support AS (
                SELECT
                    primaryspaceusage,
                    COUNT(*) AS group_meter_count,
                    SUM(sqm) AS group_sqm,
                    recovery_fixed12(
                        SUM(sqm) / (SELECT SUM(sqm) FROM recovery_cohort)
                    ) AS group_sqm_share
                FROM recovery_cohort
                GROUP BY primaryspaceusage
            )
            SELECT *
            FROM raw_support
            WHERE group_meter_count >= 3
              AND group_sqm_share >= 0.05
            """
        )
        supported_group_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM recovery_group_support"
            ).fetchone()[0]
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_scored_trajectories AS
            SELECT
                trajectories.building_id,
                trajectories.primaryspaceusage,
                trajectories.residual_1,
                trajectories.residual_2,
                trajectories.residual_3,
                trajectories.residual_4,
                trajectories.residual_5,
                trajectories.residual_6,
                trajectories.residual_7,
                trajectories.residual_8,
                recovery_fixed12(
                    GREATEST(
                        ABS(trajectories.residual_1),
                        ABS(trajectories.residual_2)
                    )
                ) AS acute_ratio,
                support.group_meter_count,
                support.group_sqm_share
            FROM recovery_trajectory_status AS trajectories
            JOIN recovery_group_support AS support USING (primaryspaceusage)
            WHERE trajectories.exclusion_reason IS NULL
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_impact_groups AS
            WITH group_scores AS (
                SELECT
                    support.primaryspaceusage,
                    support.group_meter_count,
                    support.group_sqm_share,
                    SUM(CASE
                            WHEN trajectories.acute_ratio >= 0.05
                            THEN 1 ELSE 0
                        END) AS impacted_count,
                    recovery_fixed12(
                        MEDIAN(trajectories.acute_ratio)
                            FILTER (WHERE trajectories.acute_ratio >= 0.05)
                    ) AS group_impact_score
                FROM recovery_group_support AS support
                LEFT JOIN recovery_scored_trajectories AS trajectories
                  USING (primaryspaceusage)
                GROUP BY
                    support.primaryspaceusage,
                    support.group_meter_count,
                    support.group_sqm_share
            )
            SELECT *
            FROM group_scores
            WHERE impacted_count >= GREATEST(
                    3,
                    CAST(CEIL(0.25 * group_meter_count) AS BIGINT)
                  )
            """
        )
        impact_group_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM recovery_impact_groups"
            ).fetchone()[0]
        )
        if impact_group_count < 2:
            raise ValueError("BDG2 recovery requires at least two impact groups")
        stage1_rows = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT *
                FROM recovery_impact_groups
                ORDER BY
                    group_impact_score DESC,
                    impacted_count DESC,
                    primaryspaceusage ASC
                LIMIT 2
                """
            )
        )
        stage1_winner, stage1_runner = stage1_rows
        stage1_margin = _duckdb_round12(
            stage1_winner["group_impact_score"]
            - stage1_runner["group_impact_score"],
            field="stage1_margin",
        )
        if stage1_margin < 0.005:
            raise ValueError("BDG2 recovery Stage-1 margin below 0.005")
        connection.execute(
            """
            CREATE TEMP TABLE recovery_stage1_winner AS
            SELECT *
            FROM recovery_impact_groups
            ORDER BY
                group_impact_score DESC,
                impacted_count DESC,
                primaryspaceusage ASC
            LIMIT 1
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_relation_with_lag AS
            WITH relation_base AS (
                SELECT
                    shock.shock_date,
                    trajectories.primaryspaceusage,
                    trajectories.building_id,
                    groups.group_meter_count,
                    groups.group_sqm_share,
                    groups.impacted_count,
                    groups.group_impact_score,
                    trajectories.residual_1,
                    trajectories.residual_2,
                    trajectories.residual_3,
                    trajectories.residual_4,
                    trajectories.residual_5,
                    trajectories.residual_6,
                    trajectories.residual_7,
                    trajectories.residual_8,
                    trajectories.acute_ratio,
                    recovery_fixed12(0.5 * trajectories.acute_ratio)
                        AS recovery_threshold,
                    trajectories.primaryspaceusage = winner.primaryspaceusage
                        AND trajectories.acute_ratio >= 0.05
                        AS recovery_eligible
                FROM recovery_scored_trajectories AS trajectories
                JOIN recovery_impact_groups AS groups USING (primaryspaceusage)
                CROSS JOIN recovery_stage1_winner AS winner
                CROSS JOIN recovery_shock AS shock
            )
            SELECT
                *,
                CASE
                    WHEN recovery_eligible
                     AND ABS(residual_3) <= recovery_threshold
                     AND ABS(residual_4) <= recovery_threshold THEN 3
                    WHEN recovery_eligible
                     AND ABS(residual_4) <= recovery_threshold
                     AND ABS(residual_5) <= recovery_threshold THEN 4
                    WHEN recovery_eligible
                     AND ABS(residual_5) <= recovery_threshold
                     AND ABS(residual_6) <= recovery_threshold THEN 5
                    WHEN recovery_eligible
                     AND ABS(residual_6) <= recovery_threshold
                     AND ABS(residual_7) <= recovery_threshold THEN 6
                    WHEN recovery_eligible
                     AND ABS(residual_7) <= recovery_threshold
                     AND ABS(residual_8) <= recovery_threshold THEN 7
                    ELSE NULL
                END AS recovery_lag_days
            FROM relation_base
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE recovery_full_relation AS
            SELECT
                * EXCLUDE (recovery_eligible),
                CASE recovery_lag_days
                    WHEN 3 THEN recovery_fixed12(
                        ABS(residual_1) + ABS(residual_2) + ABS(residual_3)
                    )
                    WHEN 4 THEN recovery_fixed12(
                        ABS(residual_1) + ABS(residual_2) + ABS(residual_3)
                        + ABS(residual_4)
                    )
                    WHEN 5 THEN recovery_fixed12(
                        ABS(residual_1) + ABS(residual_2) + ABS(residual_3)
                        + ABS(residual_4) + ABS(residual_5)
                    )
                    WHEN 6 THEN recovery_fixed12(
                        ABS(residual_1) + ABS(residual_2) + ABS(residual_3)
                        + ABS(residual_4) + ABS(residual_5) + ABS(residual_6)
                    )
                    WHEN 7 THEN recovery_fixed12(
                        ABS(residual_1) + ABS(residual_2) + ABS(residual_3)
                        + ABS(residual_4) + ABS(residual_5) + ABS(residual_6)
                        + ABS(residual_7)
                    )
                    ELSE NULL
                END AS recovery_burden
            FROM recovery_relation_with_lag
            """
        )

        candidate_count = int(
            connection.execute(
                "SELECT COUNT(*) FROM recovery_full_relation"
            ).fetchone()[0]
        )
        minimum_candidate_count = (
            BDG2_RECOVERY_METADATA.difficulty_policy.minimum_candidate_count
        )
        if candidate_count < minimum_candidate_count:
            raise ValueError(
                "BDG2 recovery requires at least "
                f"{minimum_candidate_count} full-relation rows"
            )
        selected_group_recovery_count = int(
            connection.execute(
                """
                SELECT COUNT(*)
                FROM recovery_full_relation
                WHERE recovery_lag_days IS NOT NULL
                """
            ).fetchone()[0]
        )
        if selected_group_recovery_count < 2:
            raise ValueError("BDG2 recovery requires at least two recovered buildings")
        recovery_exclusion_row = connection.execute(
            """
            SELECT
                SUM(CASE
                        WHEN relation.primaryspaceusage != winner.primaryspaceusage
                        THEN 1 ELSE 0
                    END),
                SUM(CASE
                        WHEN relation.primaryspaceusage = winner.primaryspaceusage
                         AND relation.acute_ratio < 0.05
                        THEN 1 ELSE 0
                    END),
                SUM(CASE
                        WHEN relation.primaryspaceusage = winner.primaryspaceusage
                         AND relation.acute_ratio >= 0.05
                         AND relation.recovery_lag_days IS NULL
                        THEN 1 ELSE 0
                    END)
            FROM recovery_full_relation AS relation
            CROSS JOIN recovery_stage1_winner AS winner
            """
        ).fetchone()
        recovery_exclusion_counts = {
            name: int(value)
            for name, value in zip(
                ("not_selected_group", "not_impacted", "no_sustained_recovery"),
                recovery_exclusion_row,
                strict=True,
            )
        }
        ranked_recovery = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT *
                FROM recovery_full_relation
                WHERE recovery_lag_days IS NOT NULL
                ORDER BY
                    recovery_lag_days DESC,
                    recovery_burden DESC,
                    acute_ratio DESC,
                    building_id ASC
                LIMIT 2
                """
            )
        )
        winner, runner = ranked_recovery
        if winner["recovery_lag_days"] == runner["recovery_lag_days"]:
            winner_margin = _duckdb_round12(
                winner["recovery_burden"] - runner["recovery_burden"],
                field="winner_margin",
            )
            if winner_margin < 0.02:
                raise ValueError("BDG2 recovery burden margin below 0.02")
        else:
            winner_margin = float(
                winner["recovery_lag_days"] - runner["recovery_lag_days"]
            )

        relation_rows = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT
                    shock_date,
                    primaryspaceusage,
                    building_id,
                    group_meter_count,
                    group_sqm_share,
                    impacted_count,
                    group_impact_score,
                    residual_1,
                    residual_2,
                    residual_3,
                    residual_4,
                    residual_5,
                    residual_6,
                    residual_7,
                    residual_8,
                    acute_ratio,
                    recovery_threshold,
                    recovery_lag_days,
                    recovery_burden
                FROM recovery_full_relation
                """
            )
        )
        serializer_rows: list[dict[str, Any]] = []
        for row in relation_rows:
            serializer_rows.append(
                {
                    **row,
                    "shock_date": row["shock_date"].isoformat(),
                    "group_meter_count": int(row["group_meter_count"]),
                    "impacted_count": int(row["impacted_count"]),
                    "recovery_lag_days": (
                        None
                        if row["recovery_lag_days"] is None
                        else int(row["recovery_lag_days"])
                    ),
                }
            )
        _, relation_hash = recovery_relation_ndjson_fixed12_v1(serializer_rows)

        winner_residuals = {
            field: _duckdb_round12(winner[field], field=field)
            for field in _RESIDUAL_FIELDS
        }
        full_answer = {
            "shock_date": shock_date.isoformat(),
            "primaryspaceusage": str(winner["primaryspaceusage"]),
            "building_id": str(winner["building_id"]),
            "recovery_lag_days": int(winner["recovery_lag_days"]),
            "recovery_burden": _duckdb_round12(
                winner["recovery_burden"], field="recovery_burden"
            ),
            "raw_meter_count": raw_meter_count,
            "cohort_size": cohort_size,
            "meter_retention": _duckdb_round12(
                meter_retention_raw, field="meter_retention"
            ),
            "sqm_retention": _duckdb_round12(
                sqm_retention_raw, field="sqm_retention"
            ),
            "cohort_exclusion_counts": cohort_exclusion_counts,
            "weather_candidate_count": weather_candidate_count,
            "shock_score": _duckdb_round12(shock_score, field="shock_score"),
            "shock_tie_count": shock_tie_count,
            "valid_trajectory_count": valid_trajectory_count,
            "trajectory_exclusion_counts": trajectory_exclusion_counts,
            "supported_group_count": supported_group_count,
            "impact_group_count": impact_group_count,
            "stage1_winner_key": str(stage1_winner["primaryspaceusage"]),
            "stage1_runner_up_key": str(stage1_runner["primaryspaceusage"]),
            "stage1_margin": stage1_margin,
            "selected_group_recovery_count": selected_group_recovery_count,
            "recovery_exclusion_counts": recovery_exclusion_counts,
            "winner_residuals": winner_residuals,
            "candidate_count": candidate_count,
            "winner_margin": winner_margin,
            "candidate_relation_sha256": relation_hash,
        }
        return OracleRun(
            full_answer=full_answer,
            candidate_count=candidate_count,
            winner_key=(
                str(winner["primaryspaceusage"]),
                str(winner["building_id"]),
            ),
            runner_up_key=(
                str(runner["primaryspaceusage"]),
                str(runner["building_id"]),
            ),
            winner_margin=winner_margin,
            candidate_relation_sha256=relation_hash,
        )
    finally:
        connection.close()


def _round12(value: Any, *, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be finite")
    rounded = float(f"{numeric:.12f}")
    return 0.0 if rounded == 0 else rounded


def _bundle_paths(bundle: MaterializedBundle) -> dict[str, Path]:
    required = {"electricity", "metadata", "weather"}
    if set(bundle.table_roles) != required:
        raise ValueError(
            "BDG2 recovery bundle requires electricity, metadata, and weather"
        )
    paths = {
        role: bundle.bundle_dir / bundle.table_roles[role]
        for role in sorted(required)
    }
    missing = [role for role, path in paths.items() if not path.is_file()]
    if missing:
        raise ValueError("BDG2 recovery bundle missing roles: " + ", ".join(missing))
    return paths


def _longest_identical_finite_run(values: np.ndarray) -> int:
    longest = 0
    current = 0
    previous: float | None = None
    for raw in values:
        value = float(raw)
        if not math.isfinite(value):
            previous = None
            current = 0
        elif previous is not None and value == previous:
            current += 1
            longest = max(longest, current)
        else:
            previous = value
            current = 1
            longest = max(longest, current)
    return longest


def _quality_cohort(
    electricity: pd.DataFrame,
    metadata: pd.DataFrame,
) -> tuple[
    list[str],
    pd.DataFrame,
    pd.Series,
    pd.Series,
    dict[str, Any],
]:
    raw_meters = [column for column in electricity.columns if column != "timestamp"]
    if not raw_meters:
        raise ValueError("BDG2 recovery electricity contains no raw meters")
    required_metadata = {
        "building_id",
        "electricity",
        "primaryspaceusage",
        "sqm",
    }
    if not required_metadata.issubset(metadata.columns):
        raise ValueError("BDG2 recovery metadata is missing cohort columns")
    if (
        metadata["building_id"].isna().any()
        or metadata["building_id"].duplicated().any()
    ):
        raise ValueError(
            "BDG2 recovery metadata building_id must be unique and non-null"
        )

    electric_metadata = metadata.loc[
        metadata["electricity"].astype(str).eq("Yes")
    ].copy()
    electric_metadata["building_id"] = electric_metadata["building_id"].astype(str)
    metadata_meters = electric_metadata["building_id"].tolist()
    if set(metadata_meters) != set(raw_meters) or len(metadata_meters) != len(
        raw_meters
    ):
        raise ValueError(
            "BDG2 recovery raw meters and electric metadata require exact bijection"
        )
    electric_metadata = electric_metadata.set_index("building_id").loc[raw_meters]
    sqm_by_meter = pd.to_numeric(
        electric_metadata["sqm"], errors="coerce"
    ).astype(float)
    if (
        not np.isfinite(sqm_by_meter.to_numpy(float)).all()
        or sqm_by_meter.le(0).any()
    ):
        raise ValueError("BDG2 recovery raw meters require finite positive sqm")
    usage_by_meter = (
        electric_metadata["primaryspaceusage"].fillna("").astype(str).str.strip()
    )
    numeric = electricity[raw_meters].apply(pd.to_numeric, errors="coerce")

    exclusion_counts = {
        "finite_count": 0,
        "zero_share": 0,
        "identical_run": 0,
        "primaryspaceusage": 0,
    }
    cohort: list[str] = []
    for meter in raw_meters:
        values = numeric[meter].to_numpy(float)
        finite = np.isfinite(values)
        finite_count = int(finite.sum())
        finite_failure = finite_count < 1996
        zero_failure = (
            finite_count == 0
            or int(np.count_nonzero(values[finite] == 0.0)) / finite_count > 0.01
        )
        run_failure = _longest_identical_finite_run(values) >= 168
        usage_failure = not bool(usage_by_meter.loc[meter])
        exclusion_counts["finite_count"] += int(finite_failure)
        exclusion_counts["zero_share"] += int(zero_failure)
        exclusion_counts["identical_run"] += int(run_failure)
        exclusion_counts["primaryspaceusage"] += int(usage_failure)
        if not (finite_failure or zero_failure or run_failure or usage_failure):
            cohort.append(meter)

    raw_sqm = math.fsum(float(value) for value in sqm_by_meter)
    cohort_sqm = math.fsum(float(sqm_by_meter.loc[meter]) for meter in cohort)
    meter_retention = len(cohort) / len(raw_meters)
    sqm_retention = cohort_sqm / raw_sqm
    if len(cohort) < 30:
        raise ValueError("BDG2 recovery quality cohort requires at least 30 meters")
    if meter_retention < 0.9 or sqm_retention < 0.9:
        raise ValueError("BDG2 recovery quality cohort retention below 0.9")
    diagnostics = {
        "raw_meter_count": len(raw_meters),
        "cohort_size": len(cohort),
        "meter_retention": _round12(
            meter_retention, field="meter_retention"
        ),
        "sqm_retention": _round12(sqm_retention, field="sqm_retention"),
        "cohort_exclusion_counts": exclusion_counts,
    }
    return (
        cohort,
        numeric,
        sqm_by_meter.loc[cohort],
        usage_by_meter.loc[cohort],
        diagnostics,
    )


def _select_weather_shock(
    weather: pd.DataFrame,
    *,
    site_id: str,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> tuple[pd.Timestamp, int, float, int]:
    required = {"timestamp", "site_id", "airTemperature"}
    if not required.issubset(weather.columns):
        raise ValueError("BDG2 recovery weather is missing required columns")
    frame = weather.loc[weather["site_id"].astype(str).eq(site_id)].copy()
    frame["timestamp"] = pd.to_datetime(
        frame["timestamp"], errors="coerce", format="mixed"
    )
    frame["temperature"] = pd.to_numeric(
        frame["airTemperature"], errors="coerce"
    )
    if frame["timestamp"].isna().any():
        raise ValueError("BDG2 recovery weather contains invalid timestamps")
    frame["date"] = frame["timestamp"].dt.normalize()

    daily_means: dict[pd.Timestamp, float] = {}
    for date, day in frame.groupby("date", sort=True):
        date = pd.Timestamp(date)
        ordered = day.sort_values("timestamp", kind="mergesort")
        expected = pd.date_range(date, periods=24, freq="h")
        temperatures = ordered["temperature"].to_numpy(float)
        if (
            len(ordered) == 24
            and not ordered["timestamp"].duplicated().any()
            and pd.DatetimeIndex(ordered["timestamp"]).equals(expected)
            and np.isfinite(temperatures).all()
        ):
            daily_means[date] = _round12(
                math.fsum(float(value) for value in temperatures) / 24,
                field="weather_daily_mean",
            )

    candidates: list[tuple[pd.Timestamp, float]] = []
    for date in pd.date_range(
        start + pd.Timedelta(days=35),
        end - pd.Timedelta(days=9),
        freq="D",
    ):
        prior_dates = [date - pd.Timedelta(days=offset) for offset in range(1, 8)]
        if date not in daily_means or any(
            prior_date not in daily_means for prior_date in prior_dates
        ):
            continue
        prior_values = sorted(daily_means[prior_date] for prior_date in prior_dates)
        prior_median = _round12(prior_values[3], field="prior_median")
        shock_score = _round12(
            abs(daily_means[date] - prior_median), field="shock_score"
        )
        candidates.append((date, shock_score))
    if not candidates:
        raise ValueError("BDG2 recovery has no complete weather shock candidate")
    candidates.sort(key=lambda item: (-item[1], item[0]))
    winner_date, winner_score = candidates[0]
    tie_count = sum(score == winner_score for _, score in candidates)
    return winner_date, len(candidates), winner_score, tie_count


def _daily_indices(timestamps: pd.Series) -> dict[pd.Timestamp, np.ndarray]:
    dates = timestamps.dt.normalize()
    return {
        pd.Timestamp(date): np.asarray(list(indices), dtype=int)
        for date, indices in dates.groupby(dates).groups.items()
    }


def _day_values(
    values: np.ndarray,
    indices_by_date: Mapping[pd.Timestamp, np.ndarray],
    date: pd.Timestamp,
) -> np.ndarray:
    indices = indices_by_date.get(date)
    if indices is None:
        return np.asarray([], dtype=float)
    return values[indices]


def _reference_median(
    values: np.ndarray,
    indices_by_date: Mapping[pd.Timestamp, np.ndarray],
) -> float | None:
    complete_positive_means: list[float] = []
    for indices in indices_by_date.values():
        day_values = values[indices]
        if len(day_values) != 24 or not np.isfinite(day_values).all():
            continue
        daily_mean = _round12(
            math.fsum(float(value) for value in day_values) / 24,
            field="reference_daily_mean",
        )
        if daily_mean > 0:
            complete_positive_means.append(daily_mean)
    if not complete_positive_means:
        return None
    return _round12(
        float(np.median(complete_positive_means)), field="reference_median"
    )


def _trajectory(
    values: np.ndarray,
    indices_by_date: Mapping[pd.Timestamp, np.ndarray],
    *,
    shock_date: pd.Timestamp,
) -> tuple[list[float] | None, str | None]:
    reference_median = _reference_median(values, indices_by_date)
    if reference_median is None:
        return None, "baseline_median_floor"
    reference_floor = _round12(
        0.5 * reference_median, field="reference_floor"
    )
    residuals: list[float] = []
    for day_offset in range(1, 9):
        response_date = shock_date + pd.Timedelta(days=day_offset)
        response_values = _day_values(values, indices_by_date, response_date)
        if len(response_values) != 24 or not np.isfinite(response_values).all():
            return None, "response_completeness"
        if int(np.count_nonzero(response_values > 0)) < 23:
            return None, "response_positivity"

        baseline_values = [
            _day_values(
                values,
                indices_by_date,
                response_date - pd.Timedelta(days=offset),
            )
            for offset in _BASELINE_OFFSETS
        ]
        if any(len(day) != 24 for day in baseline_values):
            return None, "baseline_completeness"
        baseline_flat = np.concatenate(baseline_values)
        if not np.isfinite(baseline_flat).all():
            return None, "baseline_completeness"
        if int(np.count_nonzero(baseline_flat > 0)) < 92:
            return None, "baseline_positivity"

        baseline_daily_means = [
            _round12(
                math.fsum(float(value) for value in day) / 24,
                field="baseline_daily_mean",
            )
            for day in baseline_values
        ]
        if any(mean < reference_floor for mean in baseline_daily_means):
            return None, "baseline_median_floor"
        raw_baseline_mean = math.fsum(baseline_daily_means) / 4
        baseline_mean = _round12(
            raw_baseline_mean,
            field="baseline_mean",
        )
        baseline_stddev = math.sqrt(
            math.fsum(
                (daily_mean - raw_baseline_mean) ** 2
                for daily_mean in baseline_daily_means
            )
            / 4
        )
        baseline_cv = _round12(
            baseline_stddev / baseline_mean, field="baseline_cv"
        )
        if baseline_cv > 0.25:
            return None, "baseline_cv"
        response_mean = _round12(
            math.fsum(float(value) for value in response_values) / 24,
            field="response_mean",
        )
        residuals.append(
            _round12(
                response_mean / baseline_mean - 1.0,
                field=f"residual_{day_offset}",
            )
        )
    return residuals, None


def execute_bdg2_recovery_pandas(bundle: MaterializedBundle) -> OracleRun:
    paths = _bundle_paths(bundle)
    electricity = pd.read_csv(paths["electricity"])
    metadata = pd.read_csv(paths["metadata"])
    weather = pd.read_csv(paths["weather"])
    if "timestamp" not in electricity.columns:
        raise ValueError("BDG2 recovery electricity is missing timestamp")
    timestamps = pd.to_datetime(
        electricity["timestamp"], errors="coerce", format="mixed"
    )
    if timestamps.isna().any() or timestamps.duplicated().any():
        raise ValueError(
            "BDG2 recovery electricity timestamps must be valid and unique"
        )
    order = np.argsort(timestamps.to_numpy())
    electricity = electricity.iloc[order].reset_index(drop=True)
    timestamps = timestamps.iloc[order].reset_index(drop=True)
    start = pd.Timestamp(bundle.context["start"])
    end = pd.Timestamp(bundle.context["end"])
    expected = pd.date_range(start, end, inclusive="left", freq="h")
    if len(timestamps) != 2016 or not pd.DatetimeIndex(timestamps).equals(expected):
        raise ValueError(
            "BDG2 recovery requires exactly 2016 ordered hourly timestamps"
        )

    cohort, numeric, sqm_by_meter, usage_by_meter, diagnostics = _quality_cohort(
        electricity, metadata
    )
    shock_date, weather_candidate_count, shock_score, shock_tie_count = (
        _select_weather_shock(
            weather,
            site_id=str(bundle.context["site_id"]),
            start=start,
            end=end,
        )
    )
    indices_by_date = _daily_indices(timestamps)
    trajectory_exclusion_counts = {
        "response_completeness": 0,
        "response_positivity": 0,
        "baseline_completeness": 0,
        "baseline_positivity": 0,
        "baseline_median_floor": 0,
        "baseline_cv": 0,
    }
    trajectories: list[dict[str, Any]] = []
    for meter in cohort:
        residuals, exclusion = _trajectory(
            numeric[meter].to_numpy(float),
            indices_by_date,
            shock_date=shock_date,
        )
        if exclusion is not None:
            trajectory_exclusion_counts[exclusion] += 1
            continue
        assert residuals is not None
        acute_ratio = _round12(
            max(abs(residuals[0]), abs(residuals[1])), field="acute_ratio"
        )
        trajectories.append(
            {
                "building_id": meter,
                "primaryspaceusage": str(usage_by_meter.loc[meter]),
                "residuals": residuals,
                "acute_ratio": acute_ratio,
            }
        )

    cohort_sqm = math.fsum(float(value) for value in sqm_by_meter)
    group_members: dict[str, list[str]] = {}
    for meter in cohort:
        group_members.setdefault(str(usage_by_meter.loc[meter]), []).append(meter)
    supported_groups: dict[str, dict[str, Any]] = {}
    for usage, members in sorted(group_members.items()):
        sqm_share = _round12(
            math.fsum(float(sqm_by_meter.loc[meter]) for meter in members)
            / cohort_sqm,
            field="group_sqm_share",
        )
        if len(members) >= 3 and sqm_share >= 0.05:
            supported_groups[usage] = {
                "group_meter_count": len(members),
                "group_sqm_share": sqm_share,
            }

    trajectories_by_usage: dict[str, list[dict[str, Any]]] = {}
    for row in trajectories:
        trajectories_by_usage.setdefault(row["primaryspaceusage"], []).append(row)
    impact_groups: list[dict[str, Any]] = []
    for usage, support in supported_groups.items():
        group_trajectories = trajectories_by_usage.get(usage, [])
        impacted = [row for row in group_trajectories if row["acute_ratio"] >= 0.05]
        minimum_impacted = max(
            3, math.ceil(0.25 * support["group_meter_count"])
        )
        if len(impacted) < minimum_impacted:
            continue
        impact_score = _round12(
            float(np.median([row["acute_ratio"] for row in impacted])),
            field="group_impact_score",
        )
        impact_groups.append(
            {
                "primaryspaceusage": usage,
                "group_meter_count": support["group_meter_count"],
                "group_sqm_share": support["group_sqm_share"],
                "impacted_count": len(impacted),
                "group_impact_score": impact_score,
                "trajectories": group_trajectories,
            }
        )
    if len(impact_groups) < 2:
        raise ValueError("BDG2 recovery requires at least two impact groups")
    impact_groups.sort(
        key=lambda row: (
            -row["group_impact_score"],
            -row["impacted_count"],
            row["primaryspaceusage"],
        )
    )
    stage1_winner, stage1_runner = impact_groups[:2]
    stage1_margin = _round12(
        stage1_winner["group_impact_score"]
        - stage1_runner["group_impact_score"],
        field="stage1_margin",
    )
    if stage1_margin < 0.005:
        raise ValueError("BDG2 recovery Stage-1 margin below 0.005")

    relation_rows: list[dict[str, Any]] = []
    recovered_rows: list[dict[str, Any]] = []
    recovery_exclusion_counts = {
        "not_selected_group": 0,
        "not_impacted": 0,
        "no_sustained_recovery": 0,
    }
    selected_usage = stage1_winner["primaryspaceusage"]
    for group in impact_groups:
        for trajectory in group["trajectories"]:
            residuals = trajectory["residuals"]
            acute_ratio = trajectory["acute_ratio"]
            threshold = _round12(
                0.5 * acute_ratio, field="recovery_threshold"
            )
            recovery_lag: int | None = None
            recovery_burden: float | None = None
            if group["primaryspaceusage"] != selected_usage:
                recovery_exclusion_counts["not_selected_group"] += 1
            elif acute_ratio < 0.05:
                recovery_exclusion_counts["not_impacted"] += 1
            else:
                for lag in range(3, 8):
                    if (
                        abs(residuals[lag - 1]) <= threshold
                        and abs(residuals[lag]) <= threshold
                    ):
                        recovery_lag = lag
                        recovery_burden = _round12(
                            math.fsum(abs(value) for value in residuals[:lag]),
                            field="recovery_burden",
                        )
                        break
                if recovery_lag is None:
                    recovery_exclusion_counts["no_sustained_recovery"] += 1

            relation_row = {
                "shock_date": shock_date.date().isoformat(),
                "primaryspaceusage": group["primaryspaceusage"],
                "building_id": trajectory["building_id"],
                "group_meter_count": group["group_meter_count"],
                "group_sqm_share": group["group_sqm_share"],
                "impacted_count": group["impacted_count"],
                "group_impact_score": group["group_impact_score"],
                **{
                    field: residuals[index]
                    for index, field in enumerate(_RESIDUAL_FIELDS)
                },
                "acute_ratio": acute_ratio,
                "recovery_threshold": threshold,
                "recovery_lag_days": recovery_lag,
                "recovery_burden": recovery_burden,
            }
            relation_rows.append(relation_row)
            if recovery_lag is not None:
                recovered_rows.append(relation_row)

    if len(relation_rows) < 20:
        raise ValueError("BDG2 recovery requires at least 20 full-relation rows")
    if len(recovered_rows) < 2:
        raise ValueError("BDG2 recovery requires at least two recovered buildings")
    recovered_rows.sort(
        key=lambda row: (
            -row["recovery_lag_days"],
            -row["recovery_burden"],
            -row["acute_ratio"],
            row["building_id"],
        )
    )
    winner, runner = recovered_rows[:2]
    if winner["recovery_lag_days"] == runner["recovery_lag_days"]:
        winner_margin = _round12(
            winner["recovery_burden"] - runner["recovery_burden"],
            field="winner_margin",
        )
        if winner_margin < 0.02:
            raise ValueError("BDG2 recovery burden margin below 0.02")
    else:
        winner_margin = _round12(
            winner["recovery_lag_days"] - runner["recovery_lag_days"],
            field="winner_margin",
        )

    _, relation_hash = recovery_relation_ndjson_fixed12_v1(relation_rows)
    winner_residuals = {
        field: winner[field] for field in _RESIDUAL_FIELDS
    }
    full_answer = {
        "shock_date": winner["shock_date"],
        "primaryspaceusage": winner["primaryspaceusage"],
        "building_id": winner["building_id"],
        "recovery_lag_days": winner["recovery_lag_days"],
        "recovery_burden": winner["recovery_burden"],
        **diagnostics,
        "weather_candidate_count": weather_candidate_count,
        "shock_score": shock_score,
        "shock_tie_count": shock_tie_count,
        "valid_trajectory_count": len(trajectories),
        "trajectory_exclusion_counts": trajectory_exclusion_counts,
        "supported_group_count": len(supported_groups),
        "impact_group_count": len(impact_groups),
        "stage1_winner_key": stage1_winner["primaryspaceusage"],
        "stage1_runner_up_key": stage1_runner["primaryspaceusage"],
        "stage1_margin": stage1_margin,
        "selected_group_recovery_count": len(recovered_rows),
        "recovery_exclusion_counts": recovery_exclusion_counts,
        "winner_residuals": winner_residuals,
        "candidate_count": len(relation_rows),
        "winner_margin": winner_margin,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(relation_rows),
        winner_key=(winner["primaryspaceusage"], winner["building_id"]),
        runner_up_key=(runner["primaryspaceusage"], runner["building_id"]),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )
