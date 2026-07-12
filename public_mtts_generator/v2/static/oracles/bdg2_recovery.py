from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import pandas as pd

from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun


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
