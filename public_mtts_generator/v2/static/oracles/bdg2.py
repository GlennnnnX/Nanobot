from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import duckdb

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.bdg2 import (
    BDG2_LOAD_SHAPE_DIVERGENCE,
    BDG2_POST_SHOCK_DEVIATION,
    BDG2_WEATHER_SHOCK_RECOVERY,
    ndjson_fixed12_v1,
)
from public_mtts_generator.v2.static.oracles.bdg2_recovery import (
    execute_bdg2_recovery_duckdb,
    execute_bdg2_recovery_pandas,
)


_LAGS = (0, 24, 48)
_BASELINE_DAYS = (7, 14, 21, 28)


def _round12(value: Any) -> float:
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("BDG2 derived numeric must be finite")
    rounded = float(f"{numeric:.12f}")
    return 0.0 if rounded == 0 else rounded


def _answer_numeric(value: Any) -> float:
    """Serialize visible numerics below cross-engine accumulation noise."""

    rounded = float(f"{float(value):.10f}")
    return 0.0 if rounded == 0 else rounded


def _bundle_paths(bundle: MaterializedBundle) -> dict[str, Path]:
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


def _pandas_longest_identical_finite_run(values: np.ndarray) -> int:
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


def _pandas_complete_daily_mean(
    timestamps: pd.Series,
    values: np.ndarray,
) -> dict[pd.Timestamp, float]:
    dates = timestamps.dt.normalize()
    result: dict[pd.Timestamp, float] = {}
    for date, indices in dates.groupby(dates).groups.items():
        day_values = values[np.asarray(list(indices), dtype=int)]
        if len(day_values) == 24 and np.isfinite(day_values).all():
            mean = math.fsum(float(value) for value in day_values) / len(day_values)
            if mean > 0:
                result[pd.Timestamp(date)] = _round12(mean)
    return result


def _pandas_day_values(
    dates: pd.Series,
    values: np.ndarray,
    target: pd.Timestamp,
) -> np.ndarray:
    return values[dates.eq(target).to_numpy()]


def _lag_relation_sha256(rows: list[dict[str, Any]]) -> str:
    """Hash independent-engine rows on a frozen 1e-10 numeric grid.

    Pandas and DuckDB parse and reduce the same decimal CSV values through
    different IEEE-754 accumulation paths. Ranking still uses round-to-12
    values; the relation digest uses two guard digits fewer so sub-ULP engine
    noise observed on the frozen real anchors does not create a false oracle
    mismatch. It is not a universal tolerance guarantee at decimal boundaries.
    """

    normalized: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: (item["building_id"], item["lag_hours"])):
        normalized.append(
            {
                "baseline_cv": f"{row['baseline_cv']:.10f}",
                "baseline_mean": f"{row['baseline_mean']:.10f}",
                "baseline_positive_count": int(row["baseline_positive_count"]),
                "building_id": str(row["building_id"]),
                "lag_hours": int(row["lag_hours"]),
                "load_deviation_ratio": f"{row['load_deviation_ratio']:.10f}",
                "post_positive_count": int(row["post_positive_count"]),
                "post_shock_date": str(row["post_shock_date"]),
                "post_shock_mean": f"{row['post_shock_mean']:.10f}",
                "reference_median": f"{row['reference_median']:.10f}",
            }
        )
    return canonical_sha256(normalized)


def _pandas_quality_cohort(
    electricity: pd.DataFrame,
    metadata: pd.DataFrame,
) -> tuple[list[str], dict[str, Any]]:
    raw_meters = [column for column in electricity.columns if column != "timestamp"]
    if not raw_meters:
        raise ValueError("BDG2 electricity contains no raw meters")
    required_metadata = {
        "building_id",
        "electricity",
        "primaryspaceusage",
        "sqm",
    }
    if not required_metadata.issubset(metadata.columns):
        raise ValueError("BDG2 metadata is missing required cohort columns")
    if metadata["building_id"].isna().any() or metadata["building_id"].duplicated().any():
        raise ValueError("BDG2 metadata building_id must be unique and non-null")
    electric_metadata = metadata.loc[
        metadata["electricity"].astype(str).eq("Yes")
    ].copy()
    electric_metadata["building_id"] = electric_metadata["building_id"].astype(str)
    if set(electric_metadata["building_id"]) != set(raw_meters):
        raise ValueError("BDG2 raw meters and electricity metadata require exact bijection")
    electric_metadata = electric_metadata.set_index("building_id").loc[raw_meters]
    sqm = pd.to_numeric(electric_metadata["sqm"], errors="coerce").to_numpy(float)
    if not np.isfinite(sqm).all() or (sqm <= 0).any():
        raise ValueError("BDG2 raw meters require positive finite sqm")
    usage = (
        electric_metadata["primaryspaceusage"]
        .fillna("")
        .astype(str)
        .str.strip()
    )

    numeric = electricity[raw_meters].apply(pd.to_numeric, errors="coerce")
    reasons = {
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
        run_failure = _pandas_longest_identical_finite_run(values) >= 168
        usage_failure = not bool(usage.loc[meter])
        reasons["finite_count"] += int(finite_failure)
        reasons["zero_share"] += int(zero_failure)
        reasons["identical_run"] += int(run_failure)
        reasons["primaryspaceusage"] += int(usage_failure)
        if not (finite_failure or zero_failure or run_failure or usage_failure):
            cohort.append(meter)

    meter_retention_raw = len(cohort) / len(raw_meters)
    sqm_by_meter = dict(zip(raw_meters, sqm, strict=True))
    raw_sqm = float(np.sum(sqm))
    cohort_sqm = float(sum(sqm_by_meter[meter] for meter in cohort))
    sqm_retention_raw = cohort_sqm / raw_sqm
    if meter_retention_raw < 0.9 or sqm_retention_raw < 0.9:
        raise ValueError("BDG2 quality cohort retention below 0.9")
    if len(cohort) < 30:
        raise ValueError("BDG2 quality cohort requires at least 30 meters")
    return cohort, {
        "raw_meter_count": len(raw_meters),
        "cohort_size": len(cohort),
        "meter_retention": _round12(meter_retention_raw),
        "sqm_retention": _round12(sqm_retention_raw),
        "cohort_exclusion_counts": reasons,
        "numeric": numeric,
    }


def _pandas_select_shock(
    weather: pd.DataFrame,
    *,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> tuple[pd.Timestamp, float, int]:
    required = {"timestamp", "airTemperature"}
    if not required.issubset(weather.columns):
        raise ValueError("BDG2 weather is missing timestamp or airTemperature")
    timestamps = pd.to_datetime(weather["timestamp"], errors="coerce", format="mixed")
    temperatures = pd.to_numeric(weather["airTemperature"], errors="coerce")
    if timestamps.isna().any():
        raise ValueError("BDG2 weather contains invalid timestamps")
    frame = pd.DataFrame({"timestamp": timestamps, "temperature": temperatures})
    frame["date"] = frame["timestamp"].dt.normalize()
    daily: dict[pd.Timestamp, float] = {}
    for date, group in frame.groupby("date", sort=True):
        date = pd.Timestamp(date)
        expected = pd.date_range(date, periods=24, freq="h")
        ordered = group.sort_values("timestamp")
        values = ordered["temperature"].to_numpy(float)
        if (
            len(ordered) == 24
            and not ordered["timestamp"].duplicated().any()
            and pd.DatetimeIndex(ordered["timestamp"]).equals(expected)
            and np.isfinite(values).all()
        ):
            daily[date] = _round12(
                math.fsum(float(value) for value in values) / len(values)
            )

    candidates: list[tuple[pd.Timestamp, float]] = []
    for date in pd.date_range(start + pd.Timedelta(days=27), end - pd.Timedelta(days=4), freq="D"):
        prior_dates = [date - pd.Timedelta(days=offset) for offset in range(1, 8)]
        if date not in daily or any(prior not in daily for prior in prior_dates):
            continue
        prior_mean = _round12(
            math.fsum(daily[prior] for prior in prior_dates) / len(prior_dates)
        )
        score = _round12(abs(daily[date] - prior_mean))
        candidates.append((date, score))
    if not candidates:
        raise ValueError("BDG2 context has no complete weather shock candidate")
    candidates.sort(key=lambda item: (-item[1], item[0]))
    winner_date, winner_score = candidates[0]
    tie_count = sum(score == winner_score for _, score in candidates)
    return winner_date, winner_score, tie_count


def _execute_post_shock_pandas(bundle: MaterializedBundle) -> OracleRun:
    paths = _bundle_paths(bundle)
    electricity = pd.read_csv(paths["electricity"])
    metadata = pd.read_csv(paths["metadata"])
    weather = pd.read_csv(paths["weather"])
    if "timestamp" not in electricity.columns:
        raise ValueError("BDG2 electricity is missing timestamp")
    timestamps = pd.to_datetime(
        electricity["timestamp"], errors="coerce", format="mixed"
    )
    if timestamps.isna().any() or timestamps.duplicated().any():
        raise ValueError("BDG2 electricity timestamps must be valid and unique")
    order = np.argsort(timestamps.to_numpy())
    electricity = electricity.iloc[order].reset_index(drop=True)
    timestamps = timestamps.iloc[order].reset_index(drop=True)
    start = pd.Timestamp(bundle.context["start"])
    end = pd.Timestamp(bundle.context["end"])
    expected = pd.date_range(start, end, inclusive="left", freq="h")
    if len(timestamps) != 2016 or not pd.DatetimeIndex(timestamps).equals(expected):
        raise ValueError("BDG2 oracle requires exactly 2016 ordered hourly timestamps")

    cohort, diagnostics = _pandas_quality_cohort(electricity, metadata)
    shock_date, shock_score, shock_tie_count = _pandas_select_shock(
        weather, start=start, end=end
    )
    numeric = diagnostics.pop("numeric")
    dates = timestamps.dt.normalize()
    candidates: list[dict[str, Any]] = []
    exclusion_counts = {
        "post_completeness": 0,
        "baseline_completeness": 0,
        "baseline_median_floor": 0,
        "baseline_cv": 0,
    }
    for meter in cohort:
        values = numeric[meter].to_numpy(float)
        complete_daily_means = _pandas_complete_daily_mean(timestamps, values)
        if not complete_daily_means:
            raise ValueError(f"BDG2 cohort meter has no complete positive day: {meter}")
        reference_median = _round12(float(np.median(list(complete_daily_means.values()))))
        for lag_hours in _LAGS:
            post_date = shock_date + pd.Timedelta(days=1, hours=lag_hours)
            baseline_dates = [
                post_date - pd.Timedelta(days=offset) for offset in _BASELINE_DAYS
            ]
            post_values = _pandas_day_values(dates, values, post_date)
            post_finite = np.isfinite(post_values)
            post_positive = int(np.count_nonzero(post_values[post_finite] > 0))
            if len(post_values) != 24 or int(post_finite.sum()) != 24 or post_positive < 23:
                exclusion_counts["post_completeness"] += 1
                continue
            baseline_values = [
                _pandas_day_values(dates, values, date) for date in baseline_dates
            ]
            baseline_flat = np.concatenate(baseline_values)
            baseline_finite = np.isfinite(baseline_flat)
            baseline_positive = int(
                np.count_nonzero(baseline_flat[baseline_finite] > 0)
            )
            if (
                any(len(day) != 24 for day in baseline_values)
                or int(baseline_finite.sum()) != 96
                or baseline_positive < 92
            ):
                exclusion_counts["baseline_completeness"] += 1
                continue
            baseline_daily_means = [
                _round12(math.fsum(float(value) for value in day) / len(day))
                for day in baseline_values
            ]
            if any(mean < 0.5 * reference_median for mean in baseline_daily_means):
                exclusion_counts["baseline_median_floor"] += 1
                continue
            baseline_mean = _round12(
                math.fsum(baseline_daily_means) / len(baseline_daily_means)
            )
            if baseline_mean <= 0:
                exclusion_counts["baseline_cv"] += 1
                continue
            baseline_cv = _round12(
                float(np.std(baseline_daily_means, ddof=0)) / baseline_mean
            )
            if baseline_cv > 0.25:
                exclusion_counts["baseline_cv"] += 1
                continue
            post_mean = _round12(
                math.fsum(float(value) for value in post_values) / len(post_values)
            )
            ratio = _round12(post_mean / baseline_mean - 1.0)
            candidates.append(
                {
                    "building_id": meter,
                    "lag_hours": lag_hours,
                    "post_shock_date": post_date.date().isoformat(),
                    "post_shock_mean": post_mean,
                    "post_positive_count": post_positive,
                    "baseline_mean": baseline_mean,
                    "baseline_positive_count": baseline_positive,
                    "baseline_cv": baseline_cv,
                    "reference_median": reference_median,
                    "load_deviation_ratio": ratio,
                }
            )

    lag_support = {
        str(lag): sum(row["lag_hours"] == lag for row in candidates) for lag in _LAGS
    }
    minimum_per_lag = max(10, math.ceil(0.5 * len(cohort)))
    if any(count < minimum_per_lag for count in lag_support.values()):
        raise ValueError("BDG2 post-shock per-lag support gate failed")
    minimum_total = math.ceil(0.6 * 3 * len(cohort))
    if len(candidates) < minimum_total:
        raise ValueError("BDG2 post-shock total support gate failed")
    candidates.sort(
        key=lambda row: (
            -abs(row["load_deviation_ratio"]),
            row["building_id"],
            row["lag_hours"],
        )
    )
    if len(candidates) < 2:
        raise ValueError("BDG2 post-shock relation requires a runner-up")
    winner, runner = candidates[:2]
    winner_margin = _round12(
        abs(winner["load_deviation_ratio"])
        - abs(runner["load_deviation_ratio"])
    )
    if winner_margin < 0.01:
        raise ValueError("BDG2 post-shock winner margin below 0.01")
    relation_hash = _lag_relation_sha256(candidates)
    full_answer = {
        "building_id": winner["building_id"],
        "shock_date": shock_date.date().isoformat(),
        "lag_hours": winner["lag_hours"],
        "load_deviation_ratio": _answer_numeric(winner["load_deviation_ratio"]),
        **diagnostics,
        "shock_score": shock_score,
        "shock_tie_count": shock_tie_count,
        "lag_support": lag_support,
        "candidate_exclusion_counts": exclusion_counts,
        "candidate_count": len(candidates),
        "winner_margin": winner_margin,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(candidates),
        winner_key=(winner["building_id"], winner["lag_hours"]),
        runner_up_key=(runner["building_id"], runner["lag_hours"]),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )


def _execute_load_shape_pandas(bundle: MaterializedBundle) -> OracleRun:
    paths = _bundle_paths(bundle)
    electricity = pd.read_csv(paths["electricity"])
    metadata = pd.read_csv(paths["metadata"])
    weather = pd.read_csv(paths["weather"])
    if "timestamp" not in electricity.columns:
        raise ValueError("BDG2 electricity is missing timestamp")
    timestamps = pd.to_datetime(
        electricity["timestamp"], errors="coerce", format="mixed"
    )
    if timestamps.isna().any() or timestamps.duplicated().any():
        raise ValueError("BDG2 electricity timestamps must be valid and unique")
    order = np.argsort(timestamps.to_numpy())
    electricity = electricity.iloc[order].reset_index(drop=True)
    timestamps = timestamps.iloc[order].reset_index(drop=True)
    start = pd.Timestamp(bundle.context["start"])
    end = pd.Timestamp(bundle.context["end"])
    expected = pd.date_range(start, end, inclusive="left", freq="h")
    if len(timestamps) != 2016 or not pd.DatetimeIndex(timestamps).equals(expected):
        raise ValueError("BDG2 oracle requires exactly 2016 ordered hourly timestamps")

    cohort, diagnostics = _pandas_quality_cohort(electricity, metadata)
    numeric = diagnostics.pop("numeric")
    electric_metadata = metadata.loc[
        metadata["electricity"].astype(str).eq("Yes")
    ].copy()
    electric_metadata["building_id"] = electric_metadata["building_id"].astype(str)
    electric_metadata = electric_metadata.set_index("building_id").loc[cohort]
    sqm_by_meter = pd.to_numeric(
        electric_metadata["sqm"], errors="raise"
    ).astype(float)
    usage_by_meter = (
        electric_metadata["primaryspaceusage"].fillna("").astype(str).str.strip()
    )
    cohort_sqm = float(sqm_by_meter.sum())
    group_members: dict[str, list[str]] = {}
    for meter in cohort:
        group_members.setdefault(str(usage_by_meter.loc[meter]), []).append(meter)
    supported_groups = {
        usage: members
        for usage, members in group_members.items()
        if len(members) >= 3
        and float(sqm_by_meter.loc[members].sum()) / cohort_sqm >= 0.05
    }
    if not supported_groups:
        raise ValueError("BDG2 load-shape context has no supported usage group")

    weather_timestamps = pd.to_datetime(
        weather["timestamp"], errors="coerce", format="mixed"
    )
    weather_temperatures = pd.to_numeric(
        weather["airTemperature"], errors="coerce"
    ).to_numpy(float)
    if weather_timestamps.isna().any():
        raise ValueError("BDG2 weather contains invalid timestamps")
    load_values = numeric[cohort].to_numpy(float)
    week_exclusion_counts = {
        "meter_completeness": 0,
        "nonpositive_weekly_total": 0,
        "weather_completeness": 0,
    }
    valid_weeks: list[dict[str, Any]] = []
    for week_index in range(12):
        week_start = start + pd.Timedelta(days=7 * week_index)
        week_end = week_start + pd.Timedelta(days=7)
        load_mask = timestamps.ge(week_start) & timestamps.lt(week_end)
        week_loads = load_values[load_mask.to_numpy()]
        if week_loads.shape != (168, len(cohort)) or not np.isfinite(week_loads).all():
            week_exclusion_counts["meter_completeness"] += 1
            continue
        weekly_totals = np.sum(week_loads, axis=0)
        if not np.isfinite(weekly_totals).all() or (weekly_totals <= 0).any():
            week_exclusion_counts["nonpositive_weekly_total"] += 1
            continue
        weather_mask = weather_timestamps.ge(week_start) & weather_timestamps.lt(
            week_end
        )
        week_weather_timestamps = weather_timestamps.loc[weather_mask].sort_values()
        week_temperatures = weather_temperatures[weather_mask.to_numpy()]
        expected_weather = pd.date_range(week_start, week_end, inclusive="left", freq="h")
        if (
            len(week_weather_timestamps) != 168
            or week_weather_timestamps.duplicated().any()
            or not pd.DatetimeIndex(week_weather_timestamps).equals(expected_weather)
            or len(week_temperatures) != 168
            or not np.isfinite(week_temperatures).all()
        ):
            week_exclusion_counts["weather_completeness"] += 1
            continue

        site_intensity = np.sum(week_loads, axis=1) / cohort_sqm
        site_profile = site_intensity / float(np.sum(site_intensity))
        group_profiles: dict[str, np.ndarray] = {}
        for usage, members in supported_groups.items():
            member_indices = [cohort.index(meter) for meter in members]
            group_sqm = float(sqm_by_meter.loc[members].sum())
            group_intensity = np.sum(week_loads[:, member_indices], axis=1) / group_sqm
            group_profiles[usage] = group_intensity / float(
                np.sum(group_intensity)
            )
        valid_weeks.append(
            {
                "week_start": week_start,
                "temperature_mean": (
                    math.fsum(float(value) for value in week_temperatures)
                    / len(week_temperatures)
                ),
                "site_profile": site_profile,
                "group_profiles": group_profiles,
            }
        )

    matched_pairs: list[tuple[dict[str, Any], dict[str, Any], float]] = []
    for left_index, week_a in enumerate(valid_weeks):
        for week_b in valid_weeks[left_index + 1 :]:
            temperature_diff = _round12(
                abs(week_a["temperature_mean"] - week_b["temperature_mean"])
            )
            if temperature_diff <= 1.0:
                matched_pairs.append((week_a, week_b, temperature_diff))
    if len(matched_pairs) < 5:
        raise ValueError("BDG2 load-shape requires at least five matched week pairs")

    shape_exclusion_counts = {"site_tv": 0, "group_tv": 0, "excess_tv": 0}
    candidates: list[dict[str, Any]] = []
    for week_a, week_b, temperature_diff in matched_pairs:
        site_tv = _round12(
            0.5
            * math.fsum(
                float(value)
                for value in np.abs(
                    week_a["site_profile"] - week_b["site_profile"]
                )
            )
        )
        for usage, members in sorted(supported_groups.items()):
            group_tv = _round12(
                0.5
                * math.fsum(
                    float(value)
                    for value in np.abs(
                        week_a["group_profiles"][usage]
                        - week_b["group_profiles"][usage]
                    )
                )
            )
            excess_tv = _round12(group_tv - site_tv)
            if site_tv > 0.15:
                shape_exclusion_counts["site_tv"] += 1
                continue
            if group_tv < 0.03:
                shape_exclusion_counts["group_tv"] += 1
                continue
            if excess_tv < 0.015:
                shape_exclusion_counts["excess_tv"] += 1
                continue
            candidates.append(
                {
                    "week_a_start": week_a["week_start"].date().isoformat(),
                    "week_b_start": week_b["week_start"].date().isoformat(),
                    "primaryspaceusage": usage,
                    "temperature_diff": temperature_diff,
                    "site_tv": site_tv,
                    "group_tv": group_tv,
                    "excess_tv": excess_tv,
                    "group_sqm_share": _round12(
                        float(sqm_by_meter.loc[members].sum()) / cohort_sqm
                    ),
                    "group_meter_count": len(members),
                }
            )
    if len(candidates) < 10:
        raise ValueError("BDG2 load-shape requires at least ten final rows")
    candidates.sort(
        key=lambda row: (
            -row["excess_tv"],
            -row["group_tv"],
            row["week_a_start"],
            row["week_b_start"],
            row["primaryspaceusage"],
        )
    )
    winner, runner = candidates[:2]
    winner_margin = _round12(winner["excess_tv"] - runner["excess_tv"])
    if winner_margin < 0.001:
        raise ValueError("BDG2 load-shape winner margin below 0.001")
    relation_inputs = [
        {key: row[key] for key in (
            "week_a_start",
            "week_b_start",
            "primaryspaceusage",
            "temperature_diff",
            "site_tv",
            "group_tv",
            "group_sqm_share",
            "group_meter_count",
        )}
        for row in candidates
    ]
    _, relation_hash = ndjson_fixed12_v1(relation_inputs)
    full_answer = {
        "site_id": str(bundle.context["site_id"]),
        "week_a_start": winner["week_a_start"],
        "week_b_start": winner["week_b_start"],
        "primaryspaceusage": winner["primaryspaceusage"],
        "excess_tv": winner["excess_tv"],
        **diagnostics,
        "valid_week_count": len(valid_weeks),
        "week_exclusion_counts": week_exclusion_counts,
        "supported_group_count": len(supported_groups),
        "temperature_matched_pair_count": len(matched_pairs),
        "shape_exclusion_counts": shape_exclusion_counts,
        "candidate_count": len(candidates),
        "winner_margin": winner_margin,
        "candidate_relation_sha256": relation_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=len(candidates),
        winner_key=(
            winner["week_a_start"],
            winner["week_b_start"],
            winner["primaryspaceusage"],
        ),
        runner_up_key=(
            runner["week_a_start"],
            runner["week_b_start"],
            runner["primaryspaceusage"],
        ),
        winner_margin=winner_margin,
        candidate_relation_sha256=relation_hash,
    )


def _sql_literal(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def _sql_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _execute_post_shock_duckdb(bundle: MaterializedBundle) -> OracleRun:
    paths = _bundle_paths(bundle)
    connection = duckdb.connect(":memory:")
    try:
        electricity_source = (
            f"read_csv_auto({_sql_literal(paths['electricity'])}, header=true)"
        )
        description = connection.execute(
            f"DESCRIBE SELECT * FROM {electricity_source}"
        ).fetchall()
        columns = [str(row[0]) for row in description]
        if not columns or columns[0] != "timestamp":
            raise ValueError("BDG2 electricity is missing timestamp")
        raw_meters = columns[1:]
        if not raw_meters or len(raw_meters) != len(set(raw_meters)):
            raise ValueError("BDG2 electricity raw meter header is invalid")
        quoted_meters = ",".join(_sql_identifier(meter) for meter in raw_meters)
        typed_meter_columns = ",".join(
            f"TRY_CAST({_sql_identifier(meter)} AS DOUBLE) AS {_sql_identifier(meter)}"
            for meter in raw_meters
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE electricity_raw AS
            SELECT CAST(timestamp AS TIMESTAMP) AS timestamp,
                   {typed_meter_columns}
            FROM {electricity_source}
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE electricity_long AS
            SELECT
                CAST(timestamp AS TIMESTAMP) AS timestamp,
                building_id,
                CAST(load AS DOUBLE) AS load
            FROM electricity_raw
            UNPIVOT INCLUDE NULLS (load FOR building_id IN ({quoted_meters}))
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE metadata_raw AS
            SELECT * FROM read_csv_auto(
                {_sql_literal(paths['metadata'])}, header=true, all_varchar=true
            )
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE weather_raw AS
            SELECT
                CAST(timestamp AS TIMESTAMP) AS timestamp,
                CAST(airTemperature AS DOUBLE) AS temperature
            FROM read_csv_auto({_sql_literal(paths['weather'])}, header=true)
            """
        )

        timestamp_rows = connection.execute(
            "SELECT DISTINCT timestamp FROM electricity_raw ORDER BY timestamp"
        ).fetchall()
        timestamps = pd.DatetimeIndex([pd.Timestamp(row[0]) for row in timestamp_rows])
        start = pd.Timestamp(bundle.context["start"])
        end = pd.Timestamp(bundle.context["end"])
        expected = pd.date_range(start, end, inclusive="left", freq="h")
        raw_row_count = int(
            connection.execute("SELECT count(*) FROM electricity_raw").fetchone()[0]
        )
        if raw_row_count != 2016 or not timestamps.equals(expected):
            raise ValueError("BDG2 oracle requires exactly 2016 ordered hourly timestamps")

        metadata_rows = connection.execute(
            """
            SELECT CAST(building_id AS VARCHAR), CAST(sqm AS DOUBLE),
                   coalesce(trim(CAST(primaryspaceusage AS VARCHAR)), '')
            FROM metadata_raw
            WHERE CAST(electricity AS VARCHAR) = 'Yes'
            ORDER BY CAST(building_id AS VARCHAR)
            """
        ).fetchall()
        metadata_ids = [str(row[0]) for row in metadata_rows]
        if len(metadata_ids) != len(set(metadata_ids)) or set(metadata_ids) != set(raw_meters):
            raise ValueError("BDG2 raw meters and electricity metadata require exact bijection")
        metadata_by_meter = {
            str(building_id): (float(sqm), str(usage or ""))
            for building_id, sqm, usage in metadata_rows
        }
        if any(
            not math.isfinite(sqm) or sqm <= 0
            for sqm, _ in metadata_by_meter.values()
        ):
            raise ValueError("BDG2 raw meters require positive finite sqm")

        connection.execute(
            """
            CREATE TEMP TABLE load_marked AS
            WITH previous AS (
                SELECT building_id, timestamp, load,
                       lag(load) OVER (
                           PARTITION BY building_id ORDER BY timestamp
                       ) AS previous_load
                FROM electricity_long
            ), boundaries AS (
                SELECT *,
                       CASE
                           WHEN NOT coalesce(isfinite(load), false) THEN 1
                           WHEN NOT coalesce(isfinite(previous_load), false) THEN 1
                           WHEN load <> previous_load THEN 1
                           ELSE 0
                       END AS new_run
                FROM previous
            )
            SELECT *,
                   sum(new_run) OVER (
                       PARTITION BY building_id ORDER BY timestamp
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                   ) AS run_id
            FROM boundaries
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE meter_quality AS
            WITH aggregates AS (
                SELECT building_id,
                       sum(CASE WHEN coalesce(isfinite(load), false) THEN 1 ELSE 0 END) AS finite_count,
                       sum(CASE WHEN coalesce(isfinite(load), false) AND load = 0 THEN 1 ELSE 0 END) AS zero_count
                FROM electricity_long
                GROUP BY building_id
            ), run_lengths AS (
                SELECT building_id, run_id, count(*) AS run_length
                FROM load_marked
                WHERE coalesce(isfinite(load), false)
                GROUP BY building_id, run_id
            ), longest_runs AS (
                SELECT building_id, max(run_length) AS longest_run
                FROM run_lengths
                GROUP BY building_id
            )
            SELECT a.building_id, a.finite_count, a.zero_count,
                   coalesce(r.longest_run, 0) AS longest_run,
                   CAST(m.sqm AS DOUBLE) AS sqm,
                   coalesce(trim(CAST(m.primaryspaceusage AS VARCHAR)), '') AS usage
            FROM aggregates a
            JOIN metadata_raw m
              ON CAST(m.building_id AS VARCHAR) = a.building_id
             AND CAST(m.electricity AS VARCHAR) = 'Yes'
                LEFT JOIN longest_runs r ON r.building_id = a.building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE cohort AS
            SELECT building_id, sqm, usage
            FROM meter_quality
            WHERE finite_count >= 1996
              AND CAST(zero_count AS DOUBLE) / finite_count <= 0.01
              AND longest_run < 168
              AND usage <> ''
            """
        )
        exclusion_row = connection.execute(
            """
            SELECT
                sum(CASE WHEN finite_count < 1996 THEN 1 ELSE 0 END),
                sum(CASE WHEN finite_count = 0 OR CAST(zero_count AS DOUBLE) / finite_count > 0.01 THEN 1 ELSE 0 END),
                sum(CASE WHEN longest_run >= 168 THEN 1 ELSE 0 END),
                sum(CASE WHEN usage = '' THEN 1 ELSE 0 END)
            FROM meter_quality
            """
        ).fetchone()
        cohort_exclusion_counts = {
            "finite_count": int(exclusion_row[0]),
            "zero_share": int(exclusion_row[1]),
            "identical_run": int(exclusion_row[2]),
            "primaryspaceusage": int(exclusion_row[3]),
        }
        cohort_size, cohort_sqm = connection.execute(
            "SELECT count(*), sum(sqm) FROM cohort"
        ).fetchone()
        raw_sqm = float(sum(sqm for sqm, _ in metadata_by_meter.values()))
        cohort_size = int(cohort_size)
        meter_retention_raw = cohort_size / len(raw_meters)
        sqm_retention_raw = float(cohort_sqm) / raw_sqm
        if meter_retention_raw < 0.9 or sqm_retention_raw < 0.9:
            raise ValueError("BDG2 quality cohort retention below 0.9")
        if cohort_size < 30:
            raise ValueError("BDG2 quality cohort requires at least 30 meters")

        connection.execute(
            """
            CREATE TEMP TABLE weather_daily AS
            SELECT CAST(timestamp AS DATE) AS date,
                   round(fsum(temperature) FILTER (
                       WHERE coalesce(isfinite(temperature), false)
                   ) / 24.0, 12) AS daily_mean
            FROM weather_raw
            GROUP BY CAST(timestamp AS DATE)
            HAVING count(*) = 24
               AND count(DISTINCT timestamp) = 24
               AND count(DISTINCT extract(hour FROM timestamp)) = 24
               AND sum(CASE WHEN coalesce(isfinite(temperature), false) THEN 1 ELSE 0 END) = 24
            """
        )
        shock_rows = connection.execute(
            """
            WITH offsets AS (
                SELECT value AS day_offset FROM range(1, 8) t(value)
            )
            SELECT current.date,
                       round(
                           abs(
                               current.daily_mean
                               - round(fsum(previous.daily_mean) / 7.0, 12)
                           ),
                           12
                       ) AS shock_score
            FROM weather_daily current
            CROSS JOIN offsets
            JOIN weather_daily previous
              ON previous.date = current.date - CAST(day_offset AS INTEGER)
            WHERE current.date BETWEEN CAST(? AS DATE) + 27 AND CAST(? AS DATE) - 4
            GROUP BY current.date, current.daily_mean
            HAVING count(*) = 7
            ORDER BY shock_score DESC, current.date ASC
            """,
            [bundle.context["start"], bundle.context["end"]],
        ).fetchall()
        if not shock_rows:
            raise ValueError("BDG2 context has no complete weather shock candidate")
        shock_date = pd.Timestamp(shock_rows[0][0])
        shock_score = _round12(shock_rows[0][1])
        shock_tie_count = sum(_round12(row[1]) == shock_score for row in shock_rows)

        connection.execute(
            """
            CREATE TEMP TABLE daily_load AS
            SELECT building_id, CAST(timestamp AS DATE) AS date,
                   count(*) AS row_count,
                   sum(CASE WHEN coalesce(isfinite(load), false) THEN 1 ELSE 0 END) AS finite_count,
                   sum(CASE WHEN coalesce(isfinite(load), false) AND load > 0 THEN 1 ELSE 0 END) AS positive_count,
                   round(fsum(load) FILTER (
                       WHERE coalesce(isfinite(load), false)
                   ) / nullif(sum(CASE WHEN coalesce(isfinite(load), false) THEN 1 ELSE 0 END), 0), 12) AS daily_mean
            FROM electricity_long
            GROUP BY building_id, CAST(timestamp AS DATE)
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE reference_medians AS
            SELECT building_id, round(median(daily_mean), 12) AS reference_median
            FROM daily_load
            WHERE row_count = 24 AND finite_count = 24 AND daily_mean > 0
            GROUP BY building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE candidate_audit AS
            WITH lags(lag_hours) AS (VALUES (0), (24), (48)),
            joined AS (
                SELECT c.building_id, l.lag_hours,
                       CAST(? AS DATE) + (1 + CAST(l.lag_hours / 24 AS INTEGER)) AS post_date,
                       p.row_count AS post_rows,
                       p.finite_count AS post_finite,
                       p.positive_count AS post_positive,
                       p.daily_mean AS post_mean,
                       b7.row_count + b14.row_count + b21.row_count + b28.row_count AS baseline_rows,
                       b7.finite_count + b14.finite_count + b21.finite_count + b28.finite_count AS baseline_finite,
                       b7.positive_count + b14.positive_count + b21.positive_count + b28.positive_count AS baseline_positive,
                       b7.daily_mean AS mean7, b14.daily_mean AS mean14,
                       b21.daily_mean AS mean21, b28.daily_mean AS mean28,
                       r.reference_median
                FROM cohort c CROSS JOIN lags l
                LEFT JOIN daily_load p
                  ON p.building_id = c.building_id
                 AND p.date = CAST(? AS DATE) + (1 + CAST(l.lag_hours / 24 AS INTEGER))
                LEFT JOIN daily_load b7
                  ON b7.building_id = c.building_id AND b7.date = p.date - 7
                LEFT JOIN daily_load b14
                  ON b14.building_id = c.building_id AND b14.date = p.date - 14
                LEFT JOIN daily_load b21
                  ON b21.building_id = c.building_id AND b21.date = p.date - 21
                LEFT JOIN daily_load b28
                  ON b28.building_id = c.building_id AND b28.date = p.date - 28
                LEFT JOIN reference_medians r ON r.building_id = c.building_id
            ), means AS (
                SELECT *, round((mean7 + mean14 + mean21 + mean28) / 4.0, 12) AS baseline_mean
                FROM joined
            ), metrics AS (
                SELECT *,
                       round(
                           sqrt(
                               (power(mean7-baseline_mean, 2)
                                + power(mean14-baseline_mean, 2)
                                + power(mean21-baseline_mean, 2)
                                + power(mean28-baseline_mean, 2)) / 4.0
                           ) / baseline_mean,
                           12
                       ) AS baseline_cv,
                       round(post_mean / baseline_mean - 1.0, 12) AS load_deviation_ratio
                FROM means
            )
            SELECT *,
                   CASE
                       WHEN coalesce(post_rows, 0) <> 24
                         OR coalesce(post_finite, 0) <> 24
                         OR coalesce(post_positive, 0) < 23
                           THEN 'post_completeness'
                       WHEN coalesce(baseline_rows, 0) <> 96
                         OR coalesce(baseline_finite, 0) <> 96
                         OR coalesce(baseline_positive, 0) < 92
                           THEN 'baseline_completeness'
                       WHEN least(mean7, mean14, mean21, mean28) < 0.5 * reference_median
                           THEN 'baseline_median_floor'
                       WHEN baseline_mean <= 0 OR baseline_cv > 0.25
                           THEN 'baseline_cv'
                       ELSE 'eligible'
                   END AS status
            FROM metrics
            """,
            [shock_date.date().isoformat(), shock_date.date().isoformat()],
        )
        status_rows = connection.execute(
            "SELECT status, count(*) FROM candidate_audit GROUP BY status"
        ).fetchall()
        status_counts = {str(status): int(count) for status, count in status_rows}
        candidate_exclusion_counts = {
            key: status_counts.get(key, 0)
            for key in (
                "post_completeness",
                "baseline_completeness",
                "baseline_median_floor",
                "baseline_cv",
            )
        }
        relation_frame = connection.execute(
            """
            SELECT building_id, lag_hours, CAST(post_date AS VARCHAR) AS post_shock_date,
                   post_mean AS post_shock_mean, post_positive AS post_positive_count,
                   baseline_mean, baseline_positive AS baseline_positive_count,
                   baseline_cv, reference_median, load_deviation_ratio
            FROM candidate_audit
            WHERE status = 'eligible'
            ORDER BY abs(load_deviation_ratio) DESC, building_id ASC, lag_hours ASC
            """
        ).fetchdf()
        candidates = [
            {
                "building_id": str(row.building_id),
                "lag_hours": int(row.lag_hours),
                "post_shock_date": str(row.post_shock_date),
                "post_shock_mean": _round12(row.post_shock_mean),
                "post_positive_count": int(row.post_positive_count),
                "baseline_mean": _round12(row.baseline_mean),
                "baseline_positive_count": int(row.baseline_positive_count),
                "baseline_cv": _round12(row.baseline_cv),
                "reference_median": _round12(row.reference_median),
                "load_deviation_ratio": _round12(row.load_deviation_ratio),
            }
            for row in relation_frame.itertuples(index=False)
        ]
        lag_support = {
            str(lag): sum(row["lag_hours"] == lag for row in candidates)
            for lag in _LAGS
        }
        minimum_per_lag = max(10, math.ceil(0.5 * cohort_size))
        if any(count < minimum_per_lag for count in lag_support.values()):
            raise ValueError("BDG2 post-shock per-lag support gate failed")
        if len(candidates) < math.ceil(0.6 * 3 * cohort_size):
            raise ValueError("BDG2 post-shock total support gate failed")
        if len(candidates) < 2:
            raise ValueError("BDG2 post-shock relation requires a runner-up")
        winner, runner = candidates[:2]
        winner_margin = _round12(
            abs(winner["load_deviation_ratio"])
            - abs(runner["load_deviation_ratio"])
        )
        if winner_margin < 0.01:
            raise ValueError("BDG2 post-shock winner margin below 0.01")
        relation_hash = _lag_relation_sha256(candidates)
        full_answer = {
            "building_id": winner["building_id"],
            "shock_date": shock_date.date().isoformat(),
            "lag_hours": winner["lag_hours"],
            "load_deviation_ratio": _answer_numeric(winner["load_deviation_ratio"]),
            "raw_meter_count": len(raw_meters),
            "cohort_size": cohort_size,
            "meter_retention": _round12(meter_retention_raw),
            "sqm_retention": _round12(sqm_retention_raw),
            "cohort_exclusion_counts": cohort_exclusion_counts,
            "shock_score": shock_score,
            "shock_tie_count": shock_tie_count,
            "lag_support": lag_support,
            "candidate_exclusion_counts": candidate_exclusion_counts,
            "candidate_count": len(candidates),
            "winner_margin": winner_margin,
            "candidate_relation_sha256": relation_hash,
        }
        return OracleRun(
            full_answer=full_answer,
            candidate_count=len(candidates),
            winner_key=(winner["building_id"], winner["lag_hours"]),
            runner_up_key=(runner["building_id"], runner["lag_hours"]),
            winner_margin=winner_margin,
            candidate_relation_sha256=relation_hash,
        )
    finally:
        connection.close()


def _execute_load_shape_duckdb(bundle: MaterializedBundle) -> OracleRun:
    paths = _bundle_paths(bundle)
    connection = duckdb.connect(":memory:")
    try:
        electricity_source = (
            f"read_csv_auto({_sql_literal(paths['electricity'])}, header=true)"
        )
        description = connection.execute(
            f"DESCRIBE SELECT * FROM {electricity_source}"
        ).fetchall()
        columns = [str(row[0]) for row in description]
        if not columns or columns[0] != "timestamp":
            raise ValueError("BDG2 electricity is missing timestamp")
        raw_meters = columns[1:]
        if not raw_meters or len(raw_meters) != len(set(raw_meters)):
            raise ValueError("BDG2 electricity raw meter header is invalid")
        quoted_meters = ",".join(_sql_identifier(meter) for meter in raw_meters)
        typed_meter_columns = ",".join(
            f"TRY_CAST({_sql_identifier(meter)} AS DOUBLE) AS {_sql_identifier(meter)}"
            for meter in raw_meters
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE electricity_raw AS
            SELECT CAST(timestamp AS TIMESTAMP) AS timestamp,
                   {typed_meter_columns}
            FROM {electricity_source}
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE electricity_long AS
            SELECT timestamp, building_id, CAST(load AS DOUBLE) AS load
            FROM electricity_raw
            UNPIVOT INCLUDE NULLS (load FOR building_id IN ({quoted_meters}))
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE metadata_raw AS
            SELECT *
            FROM read_csv_auto(
                {_sql_literal(paths['metadata'])}, header=true, all_varchar=true
            )
            """
        )
        connection.execute(
            f"""
            CREATE TEMP TABLE weather_raw AS
            SELECT CAST(timestamp AS TIMESTAMP) AS timestamp,
                   TRY_CAST(airTemperature AS DOUBLE) AS temperature
            FROM read_csv_auto({_sql_literal(paths['weather'])}, header=true)
            """
        )

        timestamp_rows = connection.execute(
            "SELECT timestamp FROM electricity_raw ORDER BY timestamp"
        ).fetchall()
        timestamps = pd.DatetimeIndex([pd.Timestamp(row[0]) for row in timestamp_rows])
        start = pd.Timestamp(bundle.context["start"])
        end = pd.Timestamp(bundle.context["end"])
        expected = pd.date_range(start, end, inclusive="left", freq="h")
        if len(timestamps) != 2016 or not timestamps.equals(expected):
            raise ValueError("BDG2 oracle requires exactly 2016 ordered hourly timestamps")

        metadata_rows = connection.execute(
            """
            SELECT CAST(building_id AS VARCHAR), CAST(sqm AS DOUBLE),
                   coalesce(trim(CAST(primaryspaceusage AS VARCHAR)), '')
            FROM metadata_raw
            WHERE CAST(electricity AS VARCHAR) = 'Yes'
            ORDER BY CAST(building_id AS VARCHAR)
            """
        ).fetchall()
        metadata_ids = [str(row[0]) for row in metadata_rows]
        if len(metadata_ids) != len(set(metadata_ids)) or set(metadata_ids) != set(
            raw_meters
        ):
            raise ValueError(
                "BDG2 raw meters and electricity metadata require exact bijection"
            )
        metadata_by_meter = {
            str(building_id): (float(sqm), str(usage or ""))
            for building_id, sqm, usage in metadata_rows
        }
        if any(
            not math.isfinite(sqm) or sqm <= 0
            for sqm, _ in metadata_by_meter.values()
        ):
            raise ValueError("BDG2 raw meters require positive finite sqm")

        connection.execute(
            """
            CREATE TEMP TABLE load_marked_shape AS
            WITH previous AS (
                SELECT building_id, timestamp, load,
                       lag(load) OVER (
                           PARTITION BY building_id ORDER BY timestamp
                       ) AS previous_load
                FROM electricity_long
            ), boundaries AS (
                SELECT *,
                       CASE
                           WHEN NOT coalesce(isfinite(load), false) THEN 1
                           WHEN NOT coalesce(isfinite(previous_load), false) THEN 1
                           WHEN load <> previous_load THEN 1
                           ELSE 0
                       END AS new_run
                FROM previous
            )
            SELECT *,
                   sum(new_run) OVER (
                       PARTITION BY building_id ORDER BY timestamp
                       ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
                   ) AS run_id
            FROM boundaries
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE meter_quality_shape AS
            WITH aggregates AS (
                SELECT building_id,
                       count(*) FILTER (
                           WHERE coalesce(isfinite(load), false)
                       ) AS finite_count,
                       count(*) FILTER (
                           WHERE coalesce(isfinite(load), false) AND load = 0
                       ) AS zero_count
                FROM electricity_long
                GROUP BY building_id
            ), run_lengths AS (
                SELECT building_id, run_id, count(*) AS run_length
                FROM load_marked_shape
                WHERE coalesce(isfinite(load), false)
                GROUP BY building_id, run_id
            ), longest_runs AS (
                SELECT building_id, max(run_length) AS longest_run
                FROM run_lengths
                GROUP BY building_id
            )
            SELECT a.building_id, a.finite_count, a.zero_count,
                   coalesce(r.longest_run, 0) AS longest_run,
                   CAST(m.sqm AS DOUBLE) AS sqm,
                   coalesce(trim(CAST(m.primaryspaceusage AS VARCHAR)), '') AS usage
            FROM aggregates a
            JOIN metadata_raw m
              ON CAST(m.building_id AS VARCHAR) = a.building_id
             AND CAST(m.electricity AS VARCHAR) = 'Yes'
            LEFT JOIN longest_runs r ON r.building_id = a.building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE cohort_shape AS
            SELECT building_id, sqm, usage
            FROM meter_quality_shape
            WHERE finite_count >= 1996
              AND CAST(zero_count AS DOUBLE) / finite_count <= 0.01
              AND longest_run < 168
              AND usage <> ''
            """
        )
        exclusion_row = connection.execute(
            """
            SELECT count(*) FILTER (WHERE finite_count < 1996),
                   count(*) FILTER (
                       WHERE finite_count = 0
                          OR CAST(zero_count AS DOUBLE) / finite_count > 0.01
                   ),
                   count(*) FILTER (WHERE longest_run >= 168),
                   count(*) FILTER (WHERE usage = '')
            FROM meter_quality_shape
            """
        ).fetchone()
        cohort_exclusion_counts = {
            "finite_count": int(exclusion_row[0]),
            "zero_share": int(exclusion_row[1]),
            "identical_run": int(exclusion_row[2]),
            "primaryspaceusage": int(exclusion_row[3]),
        }
        cohort_size, cohort_sqm = connection.execute(
            "SELECT count(*), fsum(sqm) FROM cohort_shape"
        ).fetchone()
        cohort_size = int(cohort_size)
        cohort_sqm = float(cohort_sqm)
        raw_sqm = float(sum(sqm for sqm, _ in metadata_by_meter.values()))
        meter_retention_raw = cohort_size / len(raw_meters)
        sqm_retention_raw = cohort_sqm / raw_sqm
        if meter_retention_raw < 0.9 or sqm_retention_raw < 0.9:
            raise ValueError("BDG2 quality cohort retention below 0.9")
        if cohort_size < 30:
            raise ValueError("BDG2 quality cohort requires at least 30 meters")

        connection.execute(
            """
            CREATE TEMP TABLE supported_groups_shape AS
            SELECT usage, count(*) AS group_meter_count,
                   fsum(sqm) AS group_sqm,
                   fsum(sqm) / (SELECT fsum(sqm) FROM cohort_shape) AS sqm_share
            FROM cohort_shape
            GROUP BY usage
            HAVING count(*) >= 3
               AND fsum(sqm) / (SELECT fsum(sqm) FROM cohort_shape) >= 0.05
            """
        )
        supported_group_count = int(
            connection.execute(
                "SELECT count(*) FROM supported_groups_shape"
            ).fetchone()[0]
        )
        if supported_group_count == 0:
            raise ValueError("BDG2 load-shape context has no supported usage group")

        connection.execute(
            """
            CREATE TEMP TABLE weeks_shape AS
            SELECT week_index,
                   CAST(? AS TIMESTAMP)
                       + week_index * INTERVAL '7 days' AS week_start,
                   CAST(? AS TIMESTAMP)
                       + (week_index + 1) * INTERVAL '7 days' AS week_end
            FROM range(12) AS values(week_index)
            """,
            [start.isoformat(), start.isoformat()],
        )
        connection.execute(
            """
            CREATE TEMP TABLE meter_week_shape AS
            SELECT w.week_index, c.building_id,
                   count(e.timestamp) AS row_count,
                   count(*) FILTER (
                       WHERE coalesce(isfinite(e.load), false)
                   ) AS finite_count,
                   fsum(e.load) FILTER (
                       WHERE coalesce(isfinite(e.load), false)
                   ) AS weekly_total
            FROM weeks_shape w
            CROSS JOIN cohort_shape c
            LEFT JOIN electricity_long e
              ON e.building_id = c.building_id
             AND e.timestamp >= w.week_start
             AND e.timestamp < w.week_end
            GROUP BY w.week_index, c.building_id
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE meter_week_audit_shape AS
            SELECT week_index,
                   count(*) FILTER (
                       WHERE row_count <> 168 OR finite_count <> 168
                   ) AS incomplete_meter_count,
                   count(*) FILTER (
                       WHERE row_count = 168
                         AND finite_count = 168
                         AND (
                             NOT coalesce(isfinite(weekly_total), false)
                             OR weekly_total <= 0
                         )
                   ) AS nonpositive_meter_count
            FROM meter_week_shape
            GROUP BY week_index
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE weather_week_shape AS
            SELECT w.week_index,
                   count(r.timestamp) AS row_count,
                   count(DISTINCT r.timestamp) AS distinct_count,
                   count(*) FILTER (
                       WHERE r.timestamp = date_trunc('hour', r.timestamp)
                   ) AS aligned_count,
                   count(*) FILTER (
                       WHERE coalesce(isfinite(r.temperature), false)
                   ) AS finite_count,
                   fsum(r.temperature) FILTER (
                       WHERE coalesce(isfinite(r.temperature), false)
                   ) / 168.0 AS temperature_mean
            FROM weeks_shape w
            LEFT JOIN weather_raw r
              ON r.timestamp >= w.week_start
             AND r.timestamp < w.week_end
            GROUP BY w.week_index
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE week_audit_shape AS
            SELECT w.week_index, w.week_start, w.week_end,
                   weather.temperature_mean,
                   CASE
                       WHEN meter.incomplete_meter_count > 0
                           THEN 'meter_completeness'
                       WHEN meter.nonpositive_meter_count > 0
                           THEN 'nonpositive_weekly_total'
                       WHEN weather.row_count <> 168
                         OR weather.distinct_count <> 168
                         OR weather.aligned_count <> 168
                         OR weather.finite_count <> 168
                           THEN 'weather_completeness'
                       ELSE 'eligible'
                   END AS status
            FROM weeks_shape w
            JOIN meter_week_audit_shape meter USING (week_index)
            JOIN weather_week_shape weather USING (week_index)
            """
        )
        week_status_row = connection.execute(
            """
            SELECT count(*) FILTER (WHERE status = 'meter_completeness'),
                   count(*) FILTER (WHERE status = 'nonpositive_weekly_total'),
                   count(*) FILTER (WHERE status = 'weather_completeness'),
                   count(*) FILTER (WHERE status = 'eligible')
            FROM week_audit_shape
            """
        ).fetchone()
        week_exclusion_counts = {
            "meter_completeness": int(week_status_row[0]),
            "nonpositive_weekly_total": int(week_status_row[1]),
            "weather_completeness": int(week_status_row[2]),
        }
        valid_week_count = int(week_status_row[3])
        connection.execute(
            """
            CREATE TEMP TABLE valid_weeks_shape AS
            SELECT week_index, week_start, week_end, temperature_mean
            FROM week_audit_shape
            WHERE status = 'eligible'
            """
        )

        connection.execute(
            """
            CREATE TEMP TABLE site_hour_intensity_shape AS
            SELECT w.week_index,
                   date_diff('hour', w.week_start, e.timestamp) AS hour_of_week,
                   fsum(e.load) / (SELECT fsum(sqm) FROM cohort_shape) AS intensity
            FROM valid_weeks_shape w
            JOIN electricity_long e
              ON e.timestamp >= w.week_start AND e.timestamp < w.week_end
            JOIN cohort_shape c ON c.building_id = e.building_id
            GROUP BY w.week_index, hour_of_week
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE site_profiles_shape AS
            SELECT week_index, hour_of_week,
                   intensity
                       / fsum(intensity) OVER (PARTITION BY week_index) AS profile
            FROM site_hour_intensity_shape
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE group_hour_intensity_shape AS
            SELECT w.week_index, c.usage,
                   date_diff('hour', w.week_start, e.timestamp) AS hour_of_week,
                   fsum(e.load) / max(g.group_sqm) AS intensity
            FROM valid_weeks_shape w
            JOIN electricity_long e
              ON e.timestamp >= w.week_start AND e.timestamp < w.week_end
            JOIN cohort_shape c ON c.building_id = e.building_id
            JOIN supported_groups_shape g ON g.usage = c.usage
            GROUP BY w.week_index, c.usage, hour_of_week
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE group_profiles_shape AS
            SELECT week_index, usage, hour_of_week,
                   intensity / fsum(intensity) OVER (
                       PARTITION BY week_index, usage
                   ) AS profile
            FROM group_hour_intensity_shape
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE matched_pairs_shape AS
            SELECT a.week_index AS week_a_index,
                   b.week_index AS week_b_index,
                   CAST(a.week_start AS DATE) AS week_a_start,
                   CAST(b.week_start AS DATE) AS week_b_start,
                   round(abs(a.temperature_mean - b.temperature_mean), 12)
                       AS temperature_diff
            FROM valid_weeks_shape a
            JOIN valid_weeks_shape b ON a.week_start < b.week_start
            WHERE round(abs(a.temperature_mean - b.temperature_mean), 12) <= 1.0
            """
        )
        matched_pair_count = int(
            connection.execute(
                "SELECT count(*) FROM matched_pairs_shape"
            ).fetchone()[0]
        )
        if matched_pair_count < 5:
            raise ValueError("BDG2 load-shape requires at least five matched week pairs")

        connection.execute(
            """
            CREATE TEMP TABLE site_tv_shape AS
            SELECT pairs.week_a_index, pairs.week_b_index,
                   pairs.week_a_start, pairs.week_b_start,
                   pairs.temperature_diff,
                   round(0.5 * fsum(abs(a.profile - b.profile)), 12) AS site_tv
            FROM matched_pairs_shape pairs
            JOIN site_profiles_shape a
              ON a.week_index = pairs.week_a_index
            JOIN site_profiles_shape b
              ON b.week_index = pairs.week_b_index
             AND b.hour_of_week = a.hour_of_week
            GROUP BY pairs.week_a_index, pairs.week_b_index,
                     pairs.week_a_start, pairs.week_b_start,
                     pairs.temperature_diff
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE group_tv_shape AS
            SELECT pairs.week_a_index, pairs.week_b_index,
                   pairs.week_a_start, pairs.week_b_start,
                   a.usage,
                   round(0.5 * fsum(abs(a.profile - b.profile)), 12) AS group_tv,
                   max(groups.group_meter_count) AS group_meter_count,
                   round(max(groups.sqm_share), 12) AS group_sqm_share
            FROM matched_pairs_shape pairs
            JOIN group_profiles_shape a
              ON a.week_index = pairs.week_a_index
            JOIN group_profiles_shape b
              ON b.week_index = pairs.week_b_index
             AND b.usage = a.usage
             AND b.hour_of_week = a.hour_of_week
            JOIN supported_groups_shape groups ON groups.usage = a.usage
            GROUP BY pairs.week_a_index, pairs.week_b_index,
                     pairs.week_a_start, pairs.week_b_start, a.usage
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE shape_audit AS
            WITH metrics AS (
                SELECT site.week_a_start, site.week_b_start,
                       groups.usage AS primaryspaceusage,
                       site.temperature_diff, site.site_tv,
                       groups.group_tv, groups.group_sqm_share,
                       groups.group_meter_count,
                       round(groups.group_tv - site.site_tv, 12) AS excess_tv
                FROM site_tv_shape site
                JOIN group_tv_shape groups
                  ON groups.week_a_index = site.week_a_index
                 AND groups.week_b_index = site.week_b_index
            )
            SELECT *,
                   CASE
                       WHEN site_tv > 0.15 THEN 'site_tv'
                       WHEN group_tv < 0.03 THEN 'group_tv'
                       WHEN excess_tv < 0.015 THEN 'excess_tv'
                       ELSE 'eligible'
                   END AS status
            FROM metrics
            """
        )
        shape_status_row = connection.execute(
            """
            SELECT count(*) FILTER (WHERE status = 'site_tv'),
                   count(*) FILTER (WHERE status = 'group_tv'),
                   count(*) FILTER (WHERE status = 'excess_tv')
            FROM shape_audit
            """
        ).fetchone()
        shape_exclusion_counts = {
            "site_tv": int(shape_status_row[0]),
            "group_tv": int(shape_status_row[1]),
            "excess_tv": int(shape_status_row[2]),
        }
        relation_rows = connection.execute(
            """
            SELECT CAST(week_a_start AS VARCHAR),
                   CAST(week_b_start AS VARCHAR),
                   primaryspaceusage, temperature_diff, site_tv, group_tv,
                   excess_tv, group_sqm_share, group_meter_count
            FROM shape_audit
            WHERE status = 'eligible'
            ORDER BY excess_tv DESC, group_tv DESC,
                     week_a_start ASC, week_b_start ASC,
                     primaryspaceusage ASC
            """
        ).fetchall()
        candidates = [
            {
                "week_a_start": str(row[0]),
                "week_b_start": str(row[1]),
                "primaryspaceusage": str(row[2]),
                "temperature_diff": _round12(row[3]),
                "site_tv": _round12(row[4]),
                "group_tv": _round12(row[5]),
                "excess_tv": _round12(row[6]),
                "group_sqm_share": _round12(row[7]),
                "group_meter_count": int(row[8]),
            }
            for row in relation_rows
        ]
        if len(candidates) < 10:
            raise ValueError("BDG2 load-shape requires at least ten final rows")
        winner, runner = candidates[:2]
        winner_margin = _round12(winner["excess_tv"] - runner["excess_tv"])
        if winner_margin < 0.001:
            raise ValueError("BDG2 load-shape winner margin below 0.001")
        relation_inputs = [
            {
                key: row[key]
                for key in (
                    "week_a_start",
                    "week_b_start",
                    "primaryspaceusage",
                    "temperature_diff",
                    "site_tv",
                    "group_tv",
                    "group_sqm_share",
                    "group_meter_count",
                )
            }
            for row in candidates
        ]
        _, relation_hash = ndjson_fixed12_v1(relation_inputs)
        full_answer = {
            "site_id": str(bundle.context["site_id"]),
            "week_a_start": winner["week_a_start"],
            "week_b_start": winner["week_b_start"],
            "primaryspaceusage": winner["primaryspaceusage"],
            "excess_tv": winner["excess_tv"],
            "raw_meter_count": len(raw_meters),
            "cohort_size": cohort_size,
            "meter_retention": _round12(meter_retention_raw),
            "sqm_retention": _round12(sqm_retention_raw),
            "cohort_exclusion_counts": cohort_exclusion_counts,
            "valid_week_count": valid_week_count,
            "week_exclusion_counts": week_exclusion_counts,
            "supported_group_count": supported_group_count,
            "temperature_matched_pair_count": matched_pair_count,
            "shape_exclusion_counts": shape_exclusion_counts,
            "candidate_count": len(candidates),
            "winner_margin": winner_margin,
            "candidate_relation_sha256": relation_hash,
        }
        return OracleRun(
            full_answer=full_answer,
            candidate_count=len(candidates),
            winner_key=(
                winner["week_a_start"],
                winner["week_b_start"],
                winner["primaryspaceusage"],
            ),
            runner_up_key=(
                runner["week_a_start"],
                runner["week_b_start"],
                runner["primaryspaceusage"],
            ),
            winner_margin=winner_margin,
            candidate_relation_sha256=relation_hash,
        )
    finally:
        connection.close()


def execute_bdg2_pandas(
    operator_family: str, bundle: MaterializedBundle
) -> OracleRun:
    if operator_family == BDG2_POST_SHOCK_DEVIATION:
        return _execute_post_shock_pandas(bundle)
    if operator_family == BDG2_LOAD_SHAPE_DIVERGENCE:
        return _execute_load_shape_pandas(bundle)
    if operator_family == BDG2_WEATHER_SHOCK_RECOVERY:
        return execute_bdg2_recovery_pandas(bundle)
    raise ValueError(f"unknown or unsupported BDG2 operator family: {operator_family}")


def execute_bdg2_duckdb(
    operator_family: str, bundle: MaterializedBundle
) -> OracleRun:
    if operator_family == BDG2_POST_SHOCK_DEVIATION:
        return _execute_post_shock_duckdb(bundle)
    if operator_family == BDG2_LOAD_SHAPE_DIVERGENCE:
        return _execute_load_shape_duckdb(bundle)
    if operator_family == BDG2_WEATHER_SHOCK_RECOVERY:
        return execute_bdg2_recovery_duckdb(bundle)
    raise ValueError(f"unknown or unsupported BDG2 operator family: {operator_family}")
