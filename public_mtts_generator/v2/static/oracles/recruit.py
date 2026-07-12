from __future__ import annotations

import math
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from typing import Any, Iterable, Mapping

import duckdb
import pandas as pd

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.datasets.recruit import (
    CROSS_TABLE_ROLES,
    TABLE_ROLES,
)
from public_mtts_generator.v2.static.operators.recruit import (
    RECRUIT_CROSS_PLATFORM,
    RECRUIT_HOLIDAY_LEADTIME,
)


LAGS = (7, 14, 21, 28)
_QUANTUM = Decimal("0.000000000001")


def _rounded(value: Any) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Recruit oracle produced a non-finite numeric value")
    return float(
        Decimal(str(result)).quantize(_QUANTUM, rounding=ROUND_HALF_EVEN)
    )


def _canonical_value(value: Any) -> Any:
    if isinstance(value, (pd.Timestamp,)):
        return value.date().isoformat()
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return format(Decimal(str(_rounded(value))), ".12f")
    if isinstance(value, str):
        return value
    raise TypeError(f"unsupported candidate relation value: {type(value).__name__}")


def _canonical_rows(
    stage: str,
    rows: Iterable[Mapping[str, Any]],
    *,
    identity_fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    normalized = [
        {
            "stage": stage,
            **{key: _canonical_value(value) for key, value in sorted(row.items())},
        }
        for row in rows
    ]
    return sorted(
        normalized,
        key=lambda row: tuple(row[field] for field in identity_fields),
    )


def _cross_relation_sha256(rows: Iterable[Mapping[str, Any]]) -> str:
    relation = _canonical_rows(
        "stage1",
        rows,
        identity_fields=("air_store_id", "event_date"),
    )
    return canonical_sha256({"stage1": relation, "stage2_by_stage1": []})


def _holiday_relation_payload(
    stage1_rows: Iterable[Mapping[str, Any]],
    stage2_rows: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    stage1 = _canonical_rows(
        "stage1",
        stage1_rows,
        identity_fields=("air_genre_name", "holiday_date"),
    )
    stage2 = _canonical_rows(
        "stage2",
        stage2_rows,
        identity_fields=("air_genre_name", "holiday_date", "air_store_id"),
    )
    rows_by_stage1: dict[tuple[str, str], list[dict[str, Any]]] = {
        (row["air_genre_name"], row["holiday_date"]): [] for row in stage1
    }
    for row in stage2:
        key = (row["air_genre_name"], row["holiday_date"])
        if key in rows_by_stage1:
            rows_by_stage1[key].append(row)
    nested = [
        {
            "stage1_key": [row["air_genre_name"], row["holiday_date"]],
            "rows": rows_by_stage1[(row["air_genre_name"], row["holiday_date"])],
        }
        for row in stage1
    ]
    return {"stage1": stage1, "stage2_by_stage1": nested}


def _holiday_relation_sha256(
    stage1_rows: Iterable[Mapping[str, Any]],
    stage2_rows: Iterable[Mapping[str, Any]],
) -> tuple[str, dict[str, str]]:
    payload = _holiday_relation_payload(stage1_rows, stage2_rows)
    stage_hashes = {
        "stage1": canonical_sha256(payload["stage1"]),
        "stage2_by_stage1": canonical_sha256(payload["stage2_by_stage1"]),
    }
    return canonical_sha256(payload), stage_hashes


def _paths(bundle: MaterializedBundle, family: str) -> dict[str, Path]:
    expected = (
        CROSS_TABLE_ROLES if family == RECRUIT_CROSS_PLATFORM else TABLE_ROLES
    )
    if set(bundle.table_roles) != set(expected):
        raise ValueError(f"{family}: unexpected Recruit table roles")
    paths = {
        role: bundle.bundle_dir / bundle.table_roles[role] for role in expected
    }
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Recruit bundle missing: " + ", ".join(missing))
    return paths


def _rank_cross_pandas(
    rows: list[dict[str, Any]], context: Mapping[str, Any]
) -> OracleRun:
    for row in rows:
        for field in ("air_change", "hpg_change", "actual_visit_change", "platform_gap"):
            row[field] = _rounded(row[field])
        for field in tuple(row):
            if field.endswith("_rows") or field.endswith("_lag_count") or field.endswith(
                "_visitors"
            ):
                row[field] = int(row[field])
        row["event_date"] = pd.Timestamp(row["event_date"]).date().isoformat()
        actual_sign = (row["actual_visit_change"] > 0) - (
            row["actual_visit_change"] < 0
        )
        air_sign = (row["air_change"] > 0) - (row["air_change"] < 0)
        hpg_sign = (row["hpg_change"] > 0) - (row["hpg_change"] < 0)
        row["aligned_source"] = (
            "air"
            if actual_sign and actual_sign == air_sign
            else "hpg"
            if actual_sign and actual_sign == hpg_sign
            else "neither"
        )
    rows.sort(
        key=lambda row: (-row["platform_gap"], row["air_store_id"], row["event_date"])
    )
    candidate_count = len(rows)
    store_count = len({row["air_store_id"] for row in rows})
    date_count = len({row["event_date"] for row in rows})
    if candidate_count < 3 or store_count < 3 or date_count < 3:
        raise ValueError(f"{RECRUIT_CROSS_PLATFORM}: insufficient candidate support")
    winner, runner = rows[:2]
    margin = _rounded(winner["platform_gap"] - runner["platform_gap"])
    if margin < 0.5:
        raise ValueError(f"{RECRUIT_CROSS_PLATFORM}: winner margin below 0.5")
    relation_hash = _cross_relation_sha256(rows)
    support_fields = (
        "air_current_rows",
        "hpg_current_rows",
        "air_baseline_lag_count",
        "hpg_baseline_lag_count",
        "air_baseline_visitors",
        "hpg_baseline_visitors",
    )
    full_answer = {
        "air_store_id": winner["air_store_id"],
        "event_date": winner["event_date"],
        "platform_gap": winner["platform_gap"],
        "aligned_source": winner["aligned_source"],
        "air_genre_name": context["air_genre_name"],
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "candidate_count": candidate_count,
        "candidate_store_count": store_count,
        "candidate_date_count": date_count,
        "winner_key": [winner["air_store_id"], winner["event_date"]],
        "runner_up_key": [runner["air_store_id"], runner["event_date"]],
        "winner_margin": margin,
        "air_change": winner["air_change"],
        "hpg_change": winner["hpg_change"],
        "actual_visit_change": winner["actual_visit_change"],
        "winner_support": {field: winner[field] for field in support_fields},
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=candidate_count,
        winner_key=(winner["air_store_id"], winner["event_date"]),
        runner_up_key=(runner["air_store_id"], runner["event_date"]),
        winner_margin=margin,
        candidate_relation_sha256=relation_hash,
    )


def _rank_cross_duckdb(
    rows: list[dict[str, Any]], context: Mapping[str, Any]
) -> OracleRun:
    # Deliberately duplicated from the Pandas path: only numeric canonicalization
    # and relation serialization are shared across the two independent oracles.
    for row in rows:
        for field in ("air_change", "hpg_change", "actual_visit_change", "platform_gap"):
            row[field] = _rounded(row[field])
        for field in tuple(row):
            if field.endswith("_rows") or field.endswith("_lag_count") or field.endswith(
                "_visitors"
            ):
                row[field] = int(row[field])
        row["event_date"] = pd.Timestamp(row["event_date"]).date().isoformat()
        actual_sign = (row["actual_visit_change"] > 0) - (
            row["actual_visit_change"] < 0
        )
        air_sign = (row["air_change"] > 0) - (row["air_change"] < 0)
        hpg_sign = (row["hpg_change"] > 0) - (row["hpg_change"] < 0)
        row["aligned_source"] = (
            "air"
            if actual_sign and actual_sign == air_sign
            else "hpg"
            if actual_sign and actual_sign == hpg_sign
            else "neither"
        )
    rows.sort(
        key=lambda row: (-row["platform_gap"], row["air_store_id"], row["event_date"])
    )
    candidate_count = len(rows)
    store_count = len({row["air_store_id"] for row in rows})
    date_count = len({row["event_date"] for row in rows})
    if candidate_count < 3 or store_count < 3 or date_count < 3:
        raise ValueError(f"{RECRUIT_CROSS_PLATFORM}: insufficient candidate support")
    winner, runner = rows[:2]
    margin = _rounded(winner["platform_gap"] - runner["platform_gap"])
    if margin < 0.5:
        raise ValueError(f"{RECRUIT_CROSS_PLATFORM}: winner margin below 0.5")
    relation_hash = _cross_relation_sha256(rows)
    support_fields = (
        "air_current_rows",
        "hpg_current_rows",
        "air_baseline_lag_count",
        "hpg_baseline_lag_count",
        "air_baseline_visitors",
        "hpg_baseline_visitors",
    )
    full_answer = {
        "air_store_id": winner["air_store_id"],
        "event_date": winner["event_date"],
        "platform_gap": winner["platform_gap"],
        "aligned_source": winner["aligned_source"],
        "air_genre_name": context["air_genre_name"],
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "candidate_count": candidate_count,
        "candidate_store_count": store_count,
        "candidate_date_count": date_count,
        "winner_key": [winner["air_store_id"], winner["event_date"]],
        "runner_up_key": [runner["air_store_id"], runner["event_date"]],
        "winner_margin": margin,
        "air_change": winner["air_change"],
        "hpg_change": winner["hpg_change"],
        "actual_visit_change": winner["actual_visit_change"],
        "winner_support": {field: winner[field] for field in support_fields},
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=candidate_count,
        winner_key=(winner["air_store_id"], winner["event_date"]),
        runner_up_key=(runner["air_store_id"], runner["event_date"]),
        winner_margin=margin,
        candidate_relation_sha256=relation_hash,
    )


def _pandas_cross(bundle: MaterializedBundle, paths: Mapping[str, Path]) -> OracleRun:
    context = bundle.context
    air_store = pd.read_csv(paths["air_store"], dtype={"air_store_id": str})
    relation = pd.read_csv(
        paths["store_relation"], dtype={"air_store_id": str, "hpg_store_id": str}
    )
    air = pd.read_csv(paths["air_reserve"])
    hpg = pd.read_csv(paths["hpg_reserve"])
    visits = pd.read_csv(paths["visits"])

    air["visit_date"] = pd.to_datetime(
        air["visit_datetime"], errors="raise"
    ).dt.normalize()
    air = air.assign(platform="air")
    hpg["visit_date"] = pd.to_datetime(
        hpg["visit_datetime"], errors="raise"
    ).dt.normalize()
    hpg = hpg.merge(relation, on="hpg_store_id", how="inner").assign(platform="hpg")
    bookings = pd.concat(
        [
            air[["air_store_id", "visit_date", "reserve_visitors", "platform"]],
            hpg[["air_store_id", "visit_date", "reserve_visitors", "platform"]],
        ],
        ignore_index=True,
    ).merge(
        air_store[["air_store_id", "air_genre_name"]],
        on="air_store_id",
        how="inner",
    )
    bookings["reserve_visitors"] = pd.to_numeric(
        bookings["reserve_visitors"], errors="raise"
    )
    bookings = bookings[
        bookings["air_genre_name"].eq(context["air_genre_name"])
    ]
    daily = (
        bookings.groupby(
            ["air_store_id", "visit_date", "platform"], as_index=False
        )
        .agg(total=("reserve_visitors", "sum"), rows=("reserve_visitors", "size"))
        .sort_values(["air_store_id", "visit_date", "platform"])
    )
    lookup = {
        (str(row.air_store_id), pd.Timestamp(row.visit_date), str(row.platform)): (
            float(row.total),
            int(row.rows),
        )
        for row in daily.itertuples(index=False)
    }
    visits["visit_date"] = pd.to_datetime(visits["visit_date"], errors="raise")
    visit_lookup = {
        (str(row.air_store_id), pd.Timestamp(row.visit_date)): float(row.visitors)
        for row in visits.itertuples(index=False)
    }
    event_start = pd.Timestamp(context["window_start"])
    event_end = pd.Timestamp(context["window_end"])
    current_keys = sorted(
        {
            (store, date)
            for store, date, _ in lookup
            if event_start <= date <= event_end
        }
    )
    candidates: list[dict[str, Any]] = []
    for store, event_date in current_keys:
        air_current, air_current_rows = lookup.get((store, event_date, "air"), (0.0, 0))
        hpg_current, hpg_current_rows = lookup.get((store, event_date, "hpg"), (0.0, 0))
        if air_current_rows < 2 or hpg_current_rows < 2:
            continue
        platform_baselines: dict[str, tuple[float, int]] = {}
        for platform in ("air", "hpg"):
            values = [
                lookup.get(
                    (store, event_date - pd.Timedelta(days=lag), platform),
                    (0.0, 0),
                )
                for lag in LAGS
            ]
            total = sum(value for value, _ in values)
            lag_count = sum(rows > 0 for _, rows in values)
            platform_baselines[platform] = (total, lag_count)
        air_baseline, air_lags = platform_baselines["air"]
        hpg_baseline, hpg_lags = platform_baselines["hpg"]
        if air_lags < 3 or hpg_lags < 3 or air_baseline < 10 or hpg_baseline < 10:
            continue
        visit_values = [
            visit_lookup.get((store, event_date - pd.Timedelta(days=lag)))
            for lag in (0, *LAGS)
        ]
        if any(value is None for value in visit_values):
            continue
        air_change = _rounded(air_current / (air_baseline / 4.0) - 1.0)
        hpg_change = _rounded(hpg_current / (hpg_baseline / 4.0) - 1.0)
        if air_change * hpg_change >= 0:
            continue
        actual_baseline = sum(float(value) for value in visit_values[1:]) / 4.0
        actual_change = _rounded(float(visit_values[0]) / actual_baseline - 1.0)
        candidates.append(
            {
                "air_store_id": store,
                "event_date": event_date,
                "air_change": air_change,
                "hpg_change": hpg_change,
                "actual_visit_change": actual_change,
                "platform_gap": _rounded(abs(air_change - hpg_change)),
                "air_current_rows": air_current_rows,
                "hpg_current_rows": hpg_current_rows,
                "air_baseline_lag_count": air_lags,
                "hpg_baseline_lag_count": hpg_lags,
                "air_baseline_visitors": int(air_baseline),
                "hpg_baseline_visitors": int(hpg_baseline),
            }
        )
    return _rank_cross_pandas(candidates, context)


def _sql_path(path: Path) -> str:
    return str(path).replace("'", "''")


def _duckdb_cross(bundle: MaterializedBundle, paths: Mapping[str, Path]) -> OracleRun:
    context = bundle.context
    con = duckdb.connect(":memory:")
    try:
        query = f"""
WITH air_bookings AS (
  SELECT CAST(air_store_id AS VARCHAR) air_store_id,
         CAST(visit_datetime AS DATE) visit_date,
         CAST(reserve_visitors AS DOUBLE) reserve_visitors,
         'air' platform
  FROM read_csv_auto('{_sql_path(paths['air_reserve'])}', all_varchar=true)
), hpg_bookings AS (
  SELECT CAST(r.air_store_id AS VARCHAR) air_store_id,
         CAST(h.visit_datetime AS DATE) visit_date,
         CAST(h.reserve_visitors AS DOUBLE) reserve_visitors,
         'hpg' platform
  FROM read_csv_auto('{_sql_path(paths['hpg_reserve'])}', all_varchar=true) h
  JOIN read_csv_auto('{_sql_path(paths['store_relation'])}', all_varchar=true) r
    ON h.hpg_store_id=r.hpg_store_id
), bookings AS (
  SELECT b.*
  FROM (SELECT * FROM air_bookings UNION ALL SELECT * FROM hpg_bookings) b
  JOIN read_csv_auto('{_sql_path(paths['air_store'])}', all_varchar=true) s
    ON b.air_store_id=s.air_store_id
  WHERE s.air_genre_name=?
), daily0 AS (
  SELECT air_store_id, visit_date,
         SUM(reserve_visitors) FILTER (WHERE platform='air') air_total,
         COUNT(*) FILTER (WHERE platform='air') air_rows,
         SUM(reserve_visitors) FILTER (WHERE platform='hpg') hpg_total,
         COUNT(*) FILTER (WHERE platform='hpg') hpg_rows
  FROM bookings GROUP BY 1,2
), daily AS (
  SELECT air_store_id, visit_date,
         COALESCE(air_total,0) air_total, COALESCE(air_rows,0) air_rows,
         COALESCE(hpg_total,0) hpg_total, COALESCE(hpg_rows,0) hpg_rows
  FROM daily0
), visits AS (
  SELECT CAST(air_store_id AS VARCHAR) air_store_id,
         CAST(visit_date AS DATE) visit_date,
         CAST(visitors AS DOUBLE) visitors
  FROM read_csv_auto('{_sql_path(paths['visits'])}', all_varchar=true)
), joined AS (
  SELECT c.air_store_id, c.visit_date event_date,
         c.air_total air_current, c.hpg_total hpg_current,
         c.air_rows air_current_rows, c.hpg_rows hpg_current_rows,
         COALESCE(l7.air_total,0)+COALESCE(l14.air_total,0)+COALESCE(l21.air_total,0)+COALESCE(l28.air_total,0) air_baseline_visitors,
         COALESCE(l7.hpg_total,0)+COALESCE(l14.hpg_total,0)+COALESCE(l21.hpg_total,0)+COALESCE(l28.hpg_total,0) hpg_baseline_visitors,
         (CASE WHEN COALESCE(l7.air_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l14.air_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l21.air_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l28.air_rows,0)>0 THEN 1 ELSE 0 END) air_baseline_lag_count,
         (CASE WHEN COALESCE(l7.hpg_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l14.hpg_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l21.hpg_rows,0)>0 THEN 1 ELSE 0 END+CASE WHEN COALESCE(l28.hpg_rows,0)>0 THEN 1 ELSE 0 END) hpg_baseline_lag_count,
         v0.visitors current_visitors,
         (v7.visitors+v14.visitors+v21.visitors+v28.visitors)/4.0 baseline_visitors
  FROM daily c
  LEFT JOIN daily l7 ON l7.air_store_id=c.air_store_id AND l7.visit_date=c.visit_date-INTERVAL 7 DAY
  LEFT JOIN daily l14 ON l14.air_store_id=c.air_store_id AND l14.visit_date=c.visit_date-INTERVAL 14 DAY
  LEFT JOIN daily l21 ON l21.air_store_id=c.air_store_id AND l21.visit_date=c.visit_date-INTERVAL 21 DAY
  LEFT JOIN daily l28 ON l28.air_store_id=c.air_store_id AND l28.visit_date=c.visit_date-INTERVAL 28 DAY
  JOIN visits v0 ON v0.air_store_id=c.air_store_id AND v0.visit_date=c.visit_date
  JOIN visits v7 ON v7.air_store_id=c.air_store_id AND v7.visit_date=c.visit_date-INTERVAL 7 DAY
  JOIN visits v14 ON v14.air_store_id=c.air_store_id AND v14.visit_date=c.visit_date-INTERVAL 14 DAY
  JOIN visits v21 ON v21.air_store_id=c.air_store_id AND v21.visit_date=c.visit_date-INTERVAL 21 DAY
  JOIN visits v28 ON v28.air_store_id=c.air_store_id AND v28.visit_date=c.visit_date-INTERVAL 28 DAY
  WHERE c.visit_date BETWEEN CAST(? AS DATE) AND CAST(? AS DATE)
), changes AS (
 SELECT *, ROUND(air_current/(air_baseline_visitors/4.0)-1,12) air_change,
           ROUND(hpg_current/(hpg_baseline_visitors/4.0)-1,12) hpg_change,
           ROUND(current_visitors/baseline_visitors-1,12) actual_visit_change
 FROM joined
 WHERE air_current_rows>=2 AND hpg_current_rows>=2
   AND air_baseline_lag_count>=3 AND hpg_baseline_lag_count>=3
   AND air_baseline_visitors>=10 AND hpg_baseline_visitors>=10
)
SELECT air_store_id,event_date,air_change,hpg_change,actual_visit_change,
       ROUND(ABS(air_change-hpg_change),12) platform_gap,
       air_current_rows,hpg_current_rows,air_baseline_lag_count,hpg_baseline_lag_count,
       air_baseline_visitors,hpg_baseline_visitors
FROM changes WHERE air_change*hpg_change<0
"""
        cursor = con.execute(
            query,
            [context["air_genre_name"], context["window_start"], context["window_end"]],
        )
        columns = [item[0] for item in cursor.description]
        rows = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()]
        return _rank_cross_duckdb(rows, context)
    finally:
        con.close()


def _rank_holiday_pandas(
    stage1_rows: list[dict[str, Any]],
    stage2_rows: list[dict[str, Any]],
    context: Mapping[str, Any],
) -> OracleRun:
    for row in stage2_rows:
        row["holiday_date"] = pd.Timestamp(row["holiday_date"]).date().isoformat()
        row["visit_uplift"] = _rounded(row["visit_uplift"])
    stage2_rows.sort(
        key=lambda row: (
            row["air_genre_name"],
            row["holiday_date"],
            -row["visit_uplift"],
            row["air_store_id"],
        )
    )
    by_group: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in stage2_rows:
        by_group.setdefault((row["air_genre_name"], row["holiday_date"]), []).append(row)

    eligible: list[dict[str, Any]] = []
    for row in stage1_rows:
        row["holiday_date"] = pd.Timestamp(row["holiday_date"]).date().isoformat()
        row["lead_time_increase_days"] = _rounded(row["lead_time_increase_days"])
        for key in tuple(row):
            if key.endswith("_rows") or key.endswith("_lag_count"):
                row[key] = int(row[key])
        group = by_group.get((row["air_genre_name"], row["holiday_date"]), [])
        row["stage2_eligible_store_count"] = len(group)
        if len(group) >= 3:
            eligible.append(row)
    eligible.sort(
        key=lambda row: (
            -row["lead_time_increase_days"],
            row["air_genre_name"],
            row["holiday_date"],
        )
    )
    if len(eligible) < 3:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: fewer than three Stage-1 candidates")
    winner, runner = eligible[:2]
    stage1_margin = _rounded(
        winner["lead_time_increase_days"] - runner["lead_time_increase_days"]
    )
    if stage1_margin < 0.5:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: Stage-1 margin below 0.5")
    winning_stage2 = by_group[(winner["air_genre_name"], winner["holiday_date"])]
    stage2_winner, stage2_runner = winning_stage2[:2]
    if stage2_winner["visit_uplift"] <= 0:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: no positive Stage-2 uplift")
    stage2_margin = _rounded(
        stage2_winner["visit_uplift"] - stage2_runner["visit_uplift"]
    )
    if stage2_margin < 0.05:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: Stage-2 margin below 0.05")

    eligible_keys = {
        (row["air_genre_name"], row["holiday_date"]) for row in eligible
    }
    hashed_stage2 = [
        row
        for row in stage2_rows
        if (row["air_genre_name"], row["holiday_date"]) in eligible_keys
    ]
    relation_hash, stage_hashes = _holiday_relation_sha256(
        eligible, hashed_stage2
    )
    support_fields = (
        "current_rows",
        "air_current_rows",
        "hpg_current_rows",
        "baseline_rows",
        "air_baseline_lag_count",
        "hpg_baseline_lag_count",
    )
    full_answer = {
        "air_genre_name": winner["air_genre_name"],
        "holiday_date": winner["holiday_date"],
        "air_store_id": stage2_winner["air_store_id"],
        "lead_time_increase_days": winner["lead_time_increase_days"],
        "visit_uplift": stage2_winner["visit_uplift"],
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "stage1_candidate_count": len(eligible),
        "stage1_winner_key": [winner["air_genre_name"], winner["holiday_date"]],
        "stage1_runner_up_key": [runner["air_genre_name"], runner["holiday_date"]],
        "stage1_winner_margin_days": stage1_margin,
        "stage1_winner_support": {field: winner[field] for field in support_fields},
        "stage2_eligible_store_count": len(winning_stage2),
        "stage2_winner_key": stage2_winner["air_store_id"],
        "stage2_runner_up_key": stage2_runner["air_store_id"],
        "stage2_winner_margin": stage2_margin,
        "stage_relations_sha256": stage_hashes,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(eligible),
        winner_key=(winner["air_genre_name"], winner["holiday_date"]),
        runner_up_key=(runner["air_genre_name"], runner["holiday_date"]),
        winner_margin=stage1_margin,
        candidate_relation_sha256=relation_hash,
    )


def _rank_holiday_duckdb(
    stage1_rows: list[dict[str, Any]],
    stage2_rows: list[dict[str, Any]],
    context: Mapping[str, Any],
) -> OracleRun:
    # Deliberately independent from the Pandas selection path. Shared helpers
    # are limited to fixed-decimal normalization and canonical serialization.
    for row in stage2_rows:
        row["holiday_date"] = pd.Timestamp(row["holiday_date"]).date().isoformat()
        row["visit_uplift"] = _rounded(row["visit_uplift"])
    stage2_rows.sort(
        key=lambda row: (
            row["air_genre_name"],
            row["holiday_date"],
            -row["visit_uplift"],
            row["air_store_id"],
        )
    )
    by_group: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in stage2_rows:
        group_key = (row["air_genre_name"], row["holiday_date"])
        by_group.setdefault(group_key, []).append(row)

    eligible: list[dict[str, Any]] = []
    for row in stage1_rows:
        row["holiday_date"] = pd.Timestamp(row["holiday_date"]).date().isoformat()
        row["lead_time_increase_days"] = _rounded(row["lead_time_increase_days"])
        for key in tuple(row):
            if key.endswith("_rows") or key.endswith("_lag_count"):
                row[key] = int(row[key])
        stage2_group = by_group.get(
            (row["air_genre_name"], row["holiday_date"]), []
        )
        row["stage2_eligible_store_count"] = len(stage2_group)
        if len(stage2_group) >= 3:
            eligible.append(row)
    eligible.sort(
        key=lambda row: (
            -row["lead_time_increase_days"],
            row["air_genre_name"],
            row["holiday_date"],
        )
    )
    if len(eligible) < 3:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: fewer than three Stage-1 candidates")
    winner, runner = eligible[0], eligible[1]
    stage1_margin = _rounded(
        winner["lead_time_increase_days"] - runner["lead_time_increase_days"]
    )
    if stage1_margin < 0.5:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: Stage-1 margin below 0.5")
    winning_stage2 = by_group[(winner["air_genre_name"], winner["holiday_date"])]
    stage2_winner, stage2_runner = winning_stage2[0], winning_stage2[1]
    if stage2_winner["visit_uplift"] <= 0:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: no positive Stage-2 uplift")
    stage2_margin = _rounded(
        stage2_winner["visit_uplift"] - stage2_runner["visit_uplift"]
    )
    if stage2_margin < 0.05:
        raise ValueError(f"{RECRUIT_HOLIDAY_LEADTIME}: Stage-2 margin below 0.05")

    eligible_keys = {
        (row["air_genre_name"], row["holiday_date"]) for row in eligible
    }
    hashed_stage2 = [
        row
        for row in stage2_rows
        if (row["air_genre_name"], row["holiday_date"]) in eligible_keys
    ]
    relation_hash, stage_hashes = _holiday_relation_sha256(
        eligible, hashed_stage2
    )
    support_fields = (
        "current_rows",
        "air_current_rows",
        "hpg_current_rows",
        "baseline_rows",
        "air_baseline_lag_count",
        "hpg_baseline_lag_count",
    )
    full_answer = {
        "air_genre_name": winner["air_genre_name"],
        "holiday_date": winner["holiday_date"],
        "air_store_id": stage2_winner["air_store_id"],
        "lead_time_increase_days": winner["lead_time_increase_days"],
        "visit_uplift": stage2_winner["visit_uplift"],
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "stage1_candidate_count": len(eligible),
        "stage1_winner_key": [winner["air_genre_name"], winner["holiday_date"]],
        "stage1_runner_up_key": [runner["air_genre_name"], runner["holiday_date"]],
        "stage1_winner_margin_days": stage1_margin,
        "stage1_winner_support": {field: winner[field] for field in support_fields},
        "stage2_eligible_store_count": len(winning_stage2),
        "stage2_winner_key": stage2_winner["air_store_id"],
        "stage2_runner_up_key": stage2_runner["air_store_id"],
        "stage2_winner_margin": stage2_margin,
        "stage_relations_sha256": stage_hashes,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(eligible),
        winner_key=(winner["air_genre_name"], winner["holiday_date"]),
        runner_up_key=(runner["air_genre_name"], runner["holiday_date"]),
        winner_margin=stage1_margin,
        candidate_relation_sha256=relation_hash,
    )


def _pandas_holiday(bundle: MaterializedBundle, paths: Mapping[str, Path]) -> OracleRun:
    context = bundle.context
    air_store = pd.read_csv(paths["air_store"])
    relation = pd.read_csv(paths["store_relation"])
    calendar = pd.read_csv(paths["calendar"])
    air = pd.read_csv(paths["air_reserve"])
    hpg = pd.read_csv(paths["hpg_reserve"])
    visits = pd.read_csv(paths["visits"])

    def prepare(frame: pd.DataFrame, platform: str) -> pd.DataFrame:
        frame = frame.copy()
        frame["visit_datetime"] = pd.to_datetime(
            frame["visit_datetime"], errors="raise"
        )
        frame["reserve_datetime"] = pd.to_datetime(
            frame["reserve_datetime"], errors="raise"
        )
        frame["visit_date"] = frame["visit_datetime"].dt.normalize()
        frame["lead_days"] = (
            frame["visit_datetime"] - frame["reserve_datetime"]
        ).dt.total_seconds() / 86400.0
        if frame["lead_days"].lt(0).any():
            raise ValueError("Recruit lead_days must be non-negative")
        frame["platform"] = platform
        return frame

    air = prepare(air, "air").merge(
        relation[["air_store_id"]], on="air_store_id", how="inner"
    )
    hpg = prepare(hpg, "hpg").merge(relation, on="hpg_store_id", how="inner")
    bookings = pd.concat(
        [
            air[["air_store_id", "visit_date", "lead_days", "platform"]],
            hpg[["air_store_id", "visit_date", "lead_days", "platform"]],
        ],
        ignore_index=True,
    ).merge(
        air_store[["air_store_id", "air_genre_name"]],
        on="air_store_id",
        how="inner",
    )
    calendar["calendar_date"] = pd.to_datetime(
        calendar["calendar_date"], errors="raise"
    )
    holidays = calendar[
        calendar["holiday_flg"].eq(1)
        & calendar["calendar_date"].between(
            pd.Timestamp(context["window_start"]), pd.Timestamp(context["window_end"])
        )
    ]["calendar_date"]
    visits["visit_date"] = pd.to_datetime(visits["visit_date"], errors="raise")
    visit_lookup = {
        (str(row.air_store_id), pd.Timestamp(row.visit_date)): float(row.visitors)
        for row in visits.itertuples(index=False)
    }
    booking_groups = bookings.groupby(["air_genre_name", "visit_date"], sort=False)
    stores_by_current: dict[tuple[str, pd.Timestamp], set[str]] = {
        (str(genre), pd.Timestamp(date)): set(group["air_store_id"].astype(str))
        for (genre, date), group in booking_groups
    }
    stage1: list[dict[str, Any]] = []
    stage2: list[dict[str, Any]] = []
    genres = sorted(set(bookings["air_genre_name"].astype(str)))
    for holiday_date in sorted(pd.Timestamp(value) for value in holidays):
        for genre in genres:
            key = (genre, holiday_date)
            if key not in booking_groups.groups:
                continue
            current = booking_groups.get_group(key)
            baselines = bookings[
                bookings["air_genre_name"].eq(genre)
                & bookings["visit_date"].isin(
                    [holiday_date - pd.Timedelta(days=lag) for lag in LAGS]
                )
            ]
            current_platform_rows = current["platform"].value_counts()
            baseline_lags = baselines.groupby("platform")["visit_date"].nunique()
            if (
                len(current) < 20
                or int(current_platform_rows.get("air", 0)) < 3
                or int(current_platform_rows.get("hpg", 0)) < 3
                or len(baselines) < 20
                or int(baseline_lags.get("air", 0)) < 3
                or int(baseline_lags.get("hpg", 0)) < 3
            ):
                continue
            increase = _rounded(
                float(current["lead_days"].median())
                - float(baselines["lead_days"].median())
            )
            if increase <= 0:
                continue
            group_stage2: list[dict[str, Any]] = []
            for store in sorted(stores_by_current[key]):
                values = [
                    visit_lookup.get((store, holiday_date - pd.Timedelta(days=lag)))
                    for lag in (0, *LAGS)
                ]
                if any(value is None for value in values):
                    continue
                uplift = _rounded(
                    float(values[0])
                    / (sum(float(value) for value in values[1:]) / 4.0)
                    - 1.0
                )
                group_stage2.append(
                    {
                        "air_genre_name": genre,
                        "holiday_date": holiday_date,
                        "air_store_id": store,
                        "visit_uplift": uplift,
                    }
                )
            stage2.extend(group_stage2)
            stage1.append(
                {
                    "air_genre_name": genre,
                    "holiday_date": holiday_date,
                    "lead_time_increase_days": increase,
                    "current_rows": len(current),
                    "air_current_rows": int(current_platform_rows.get("air", 0)),
                    "hpg_current_rows": int(current_platform_rows.get("hpg", 0)),
                    "baseline_rows": len(baselines),
                    "air_baseline_lag_count": int(baseline_lags.get("air", 0)),
                    "hpg_baseline_lag_count": int(baseline_lags.get("hpg", 0)),
                }
            )
    return _rank_holiday_pandas(stage1, stage2, context)


def _duckdb_holiday(bundle: MaterializedBundle, paths: Mapping[str, Path]) -> OracleRun:
    context = bundle.context
    con = duckdb.connect(":memory:")
    try:
        common = f"""
CREATE TEMP TABLE air_store AS SELECT * FROM read_csv_auto('{_sql_path(paths['air_store'])}', all_varchar=true);
CREATE TEMP TABLE relation AS SELECT * FROM read_csv_auto('{_sql_path(paths['store_relation'])}', all_varchar=true);
CREATE TEMP TABLE visits AS SELECT CAST(air_store_id AS VARCHAR) air_store_id, CAST(visit_date AS DATE) visit_date, CAST(visitors AS DOUBLE) visitors FROM read_csv_auto('{_sql_path(paths['visits'])}', all_varchar=true);
CREATE TEMP TABLE bookings AS
SELECT CAST(a.air_store_id AS VARCHAR) air_store_id, CAST(a.visit_datetime AS DATE) visit_date,
       DATE_DIFF('second', CAST(a.reserve_datetime AS TIMESTAMP), CAST(a.visit_datetime AS TIMESTAMP))/86400.0 lead_days, 'air' platform
FROM read_csv_auto('{_sql_path(paths['air_reserve'])}', all_varchar=true) a
JOIN relation r ON a.air_store_id=r.air_store_id
UNION ALL
SELECT CAST(r.air_store_id AS VARCHAR), CAST(h.visit_datetime AS DATE),
       DATE_DIFF('second', CAST(h.reserve_datetime AS TIMESTAMP), CAST(h.visit_datetime AS TIMESTAMP))/86400.0, 'hpg'
FROM read_csv_auto('{_sql_path(paths['hpg_reserve'])}', all_varchar=true) h JOIN relation r ON h.hpg_store_id=r.hpg_store_id;
CREATE TEMP TABLE enriched AS SELECT b.*,s.air_genre_name FROM bookings b JOIN air_store s USING(air_store_id);
CREATE TEMP TABLE holiday_groups AS
SELECT DISTINCT e.air_genre_name, CAST(c.calendar_date AS DATE) holiday_date
FROM enriched e JOIN read_csv_auto('{_sql_path(paths['calendar'])}', all_varchar=true) c ON e.visit_date=CAST(c.calendar_date AS DATE)
WHERE CAST(c.holiday_flg AS INTEGER)=1 AND CAST(c.calendar_date AS DATE) BETWEEN CAST('{context['window_start']}' AS DATE) AND CAST('{context['window_end']}' AS DATE);
CREATE TEMP TABLE stage2_all AS
SELECT hg.air_genre_name,hg.holiday_date,s.air_store_id,
       ROUND(v0.visitors/((v7.visitors+v14.visitors+v21.visitors+v28.visitors)/4.0)-1,12) visit_uplift
FROM holiday_groups hg
JOIN (SELECT DISTINCT air_genre_name,visit_date,air_store_id FROM enriched) s ON s.air_genre_name=hg.air_genre_name AND s.visit_date=hg.holiday_date
JOIN visits v0 ON v0.air_store_id=s.air_store_id AND v0.visit_date=hg.holiday_date
JOIN visits v7 ON v7.air_store_id=s.air_store_id AND v7.visit_date=hg.holiday_date-INTERVAL 7 DAY
JOIN visits v14 ON v14.air_store_id=s.air_store_id AND v14.visit_date=hg.holiday_date-INTERVAL 14 DAY
JOIN visits v21 ON v21.air_store_id=s.air_store_id AND v21.visit_date=hg.holiday_date-INTERVAL 21 DAY
JOIN visits v28 ON v28.air_store_id=s.air_store_id AND v28.visit_date=hg.holiday_date-INTERVAL 28 DAY;
"""
        con.execute(common)
        stage1_query = """
WITH current_support AS (
 SELECT hg.air_genre_name,hg.holiday_date,COUNT(*) current_rows,
        COUNT(*) FILTER(WHERE e.platform='air') air_current_rows,
        COUNT(*) FILTER(WHERE e.platform='hpg') hpg_current_rows,
        MEDIAN(e.lead_days) current_median
 FROM holiday_groups hg JOIN enriched e ON e.air_genre_name=hg.air_genre_name AND e.visit_date=hg.holiday_date
 GROUP BY 1,2
), baseline_events AS (
 SELECT hg.air_genre_name,hg.holiday_date,e.visit_date,e.lead_days,e.platform
 FROM holiday_groups hg JOIN enriched e ON e.air_genre_name=hg.air_genre_name AND e.visit_date=hg.holiday_date-INTERVAL 7 DAY
 UNION ALL
 SELECT hg.air_genre_name,hg.holiday_date,e.visit_date,e.lead_days,e.platform
 FROM holiday_groups hg JOIN enriched e ON e.air_genre_name=hg.air_genre_name AND e.visit_date=hg.holiday_date-INTERVAL 14 DAY
 UNION ALL
 SELECT hg.air_genre_name,hg.holiday_date,e.visit_date,e.lead_days,e.platform
 FROM holiday_groups hg JOIN enriched e ON e.air_genre_name=hg.air_genre_name AND e.visit_date=hg.holiday_date-INTERVAL 21 DAY
 UNION ALL
 SELECT hg.air_genre_name,hg.holiday_date,e.visit_date,e.lead_days,e.platform
 FROM holiday_groups hg JOIN enriched e ON e.air_genre_name=hg.air_genre_name AND e.visit_date=hg.holiday_date-INTERVAL 28 DAY
), baseline_support AS (
 SELECT e.air_genre_name,e.holiday_date,COUNT(*) baseline_rows,
        COUNT(DISTINCT e.visit_date) FILTER(WHERE e.platform='air') air_baseline_lag_count,
        COUNT(DISTINCT e.visit_date) FILTER(WHERE e.platform='hpg') hpg_baseline_lag_count,
        MEDIAN(e.lead_days) baseline_median
 FROM baseline_events e
 GROUP BY 1,2
)
SELECT c.air_genre_name,c.holiday_date,
       ROUND(c.current_median-b.baseline_median,12) lead_time_increase_days,
       c.current_rows,c.air_current_rows,c.hpg_current_rows,b.baseline_rows,
       b.air_baseline_lag_count,b.hpg_baseline_lag_count
FROM current_support c JOIN baseline_support b USING(air_genre_name,holiday_date)
WHERE c.current_rows>=20 AND c.air_current_rows>=3 AND c.hpg_current_rows>=3
  AND b.baseline_rows>=20 AND b.air_baseline_lag_count>=3 AND b.hpg_baseline_lag_count>=3
  AND ROUND(c.current_median-b.baseline_median,12)>0
"""
        cursor = con.execute(stage1_query)
        columns = [item[0] for item in cursor.description]
        stage1 = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()]
        cursor = con.execute(
            "SELECT air_genre_name,holiday_date,air_store_id,visit_uplift FROM stage2_all"
        )
        columns = [item[0] for item in cursor.description]
        stage2 = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()]
        return _rank_holiday_duckdb(stage1, stage2, context)
    finally:
        con.close()


def execute_recruit_pandas(
    operator_family: str, bundle: MaterializedBundle
) -> OracleRun:
    paths = _paths(bundle, operator_family)
    if operator_family == RECRUIT_CROSS_PLATFORM:
        return _pandas_cross(bundle, paths)
    if operator_family == RECRUIT_HOLIDAY_LEADTIME:
        return _pandas_holiday(bundle, paths)
    raise ValueError(f"unknown Recruit operator family: {operator_family}")


def execute_recruit_duckdb(
    operator_family: str, bundle: MaterializedBundle
) -> OracleRun:
    paths = _paths(bundle, operator_family)
    if operator_family == RECRUIT_CROSS_PLATFORM:
        return _duckdb_cross(bundle, paths)
    if operator_family == RECRUIT_HOLIDAY_LEADTIME:
        return _duckdb_holiday(bundle, paths)
    raise ValueError(f"unknown Recruit operator family: {operator_family}")
