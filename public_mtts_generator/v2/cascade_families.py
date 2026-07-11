from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from public_mtts_generator.v2.favorita_families import (
    _bundle_paths as _favorita_bundle_paths,
    _driver,
    _duckdb_connection as _favorita_duckdb_connection,
    _duckdb_row as _favorita_duckdb_row,
    _pandas_joined as _favorita_pandas_joined,
    _pandas_transactions as _favorita_pandas_transactions,
)
from public_mtts_generator.v2.m5_families import (
    _bundle_paths as _m5_bundle_paths,
    _day_number,
    _duckdb_connection as _m5_duckdb_connection,
    _duckdb_row as _m5_duckdb_row,
    _pandas_daily as _m5_pandas_daily,
)
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
)


MATCHED_BASELINE_LAGS = (7, 14, 21, 28)


def _finite_float(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _validated_m5_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    if str(spec.get("family") or "") != M5_CASCADE_FAMILY:
        raise ValueError("not an M5 cascade spec")
    tables = spec.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("spec.tables must be an object")
    roles = ("sales", "calendar", "prices")
    missing = [role for role in roles if role not in tables]
    if missing:
        raise ValueError(f"spec.tables missing roles: {', '.join(missing)}")
    day_start = _day_number(spec.get("day_start"), field="day_start")
    day_end = _day_number(spec.get("day_end"), field="day_end")
    stage1_day_end = _day_number(
        spec.get("stage1_day_end"), field="stage1_day_end"
    )
    stage2_day_start = _day_number(
        spec.get("stage2_day_start"), field="stage2_day_start"
    )
    if day_end - day_start + 1 != 112:
        raise ValueError("M5 cascade horizon must contain exactly 112 days")
    if stage1_day_end - day_start + 1 != 56:
        raise ValueError("M5 cascade Stage 1 must contain exactly 56 days")
    if stage2_day_start != stage1_day_end + 1 or day_end - stage2_day_start + 1 != 56:
        raise ValueError("M5 cascade Stage 2 must be the following 56 days")
    recovery_rolling_days = int(spec.get("recovery_rolling_days", 7))
    maximum_recovery_days = int(spec.get("maximum_recovery_days", 28))
    if recovery_rolling_days != 7:
        raise ValueError("M5 cascade recovery rolling window must be 7 days")
    if maximum_recovery_days != 28:
        raise ValueError("M5 cascade maximum recovery horizon must be 28 days")
    candidate_store_ids = spec.get("candidate_store_ids")
    if (
        not isinstance(candidate_store_ids, list)
        or not candidate_store_ids
        or not all(isinstance(value, str) and value for value in candidate_store_ids)
    ):
        raise ValueError("candidate_store_ids must be a non-empty string list")
    if len(set(candidate_store_ids)) != len(candidate_store_ids):
        raise ValueError("candidate_store_ids must be unique")
    return {
        "family": M5_CASCADE_FAMILY,
        "tables": {role: str(tables[role]) for role in roles},
        "day_start": day_start,
        "day_end": day_end,
        "day_names": [f"d_{day}" for day in range(day_start, day_end + 1)],
        "stage1_day_end": stage1_day_end,
        "stage2_day_start": stage2_day_start,
        "stage1_day_count": 56,
        "stage2_offset": 56,
        "stage2_day_count": 56,
        "candidate_store_ids": list(candidate_store_ids),
        "minimum_stage1_previous_revenue": _finite_float(
            spec.get("minimum_stage1_previous_revenue", 200.0),
            field="minimum_stage1_previous_revenue",
        ),
        "minimum_price_change_fraction": _finite_float(
            spec.get("minimum_price_change_fraction", 0.02),
            field="minimum_price_change_fraction",
        ),
        "minimum_baseline_sales": _finite_float(
            spec.get("minimum_baseline_sales", 7.0),
            field="minimum_baseline_sales",
        ),
        "minimum_controls": int(spec.get("minimum_controls", 5)),
        "recovery_rolling_days": recovery_rolling_days,
        "maximum_recovery_days": maximum_recovery_days,
    }


def _m5_stage1(
    daily: pd.DataFrame, config: Mapping[str, Any]
) -> tuple[pd.Series, pd.DataFrame]:
    selected = daily[daily["_day_ordinal"] < config["stage1_day_count"]].copy()
    selected["_invalid_price"] = selected["units"].ne(0) & selected[
        "sell_price"
    ].isna()
    selected["_revenue"] = selected["units"] * selected["sell_price"]
    selected.loc[selected["units"].eq(0), "_revenue"] = 0.0
    selected["_stage1_block"] = selected["_day_ordinal"] // 14
    blocks = (
        selected.groupby(["store_id", "dept_id", "_stage1_block"], as_index=False)
        .agg(
            day_count=("date", "nunique"),
            revenue=("_revenue", "sum"),
            invalid_price=("_invalid_price", "any"),
        )
        .sort_values(["store_id", "dept_id", "_stage1_block"])
    )
    complete = blocks.groupby(["store_id", "dept_id"], sort=False).filter(
        lambda group: (
            len(group) == 4
            and group["_stage1_block"].tolist() == [0, 1, 2, 3]
            and group["day_count"].eq(14).all()
            and not group["invalid_price"].any()
            and group.iloc[:3]["revenue"]
            .ge(config["minimum_stage1_previous_revenue"])
            .all()
        )
    )
    if complete.empty:
        raise ValueError(f"{M5_CASCADE_FAMILY}: no eligible candidates")
    groups = complete.groupby(["store_id", "dept_id"], sort=False)
    complete["previous_revenue"] = groups["revenue"].shift(1)
    complete["change"] = (
        complete["revenue"] - complete["previous_revenue"]
    ) / complete["previous_revenue"]
    scores = (
        complete.dropna(subset=["change"])
        .groupby(["store_id", "dept_id"], as_index=False)
        .agg(
            stage1_median_change=("change", "median"),
            stage1_block_changes=("change", list),
        )
    )
    ranked = scores.sort_values(
        ["stage1_median_change", "store_id", "dept_id"], kind="mergesort"
    )
    return ranked.iloc[0], ranked


def _m5_stage2(
    daily: pd.DataFrame,
    config: Mapping[str, Any],
    selected_store_id: str,
    selected_dept_id: str,
) -> tuple[pd.Series, pd.DataFrame]:
    selected = daily[
        (daily["_day_ordinal"] >= config["stage2_offset"])
        & daily["store_id"].astype(str).eq(selected_store_id)
        & daily["dept_id"].astype(str).eq(selected_dept_id)
    ].copy()
    selected["_stage2_week"] = (
        selected["_day_ordinal"] - config["stage2_offset"]
    ) // 7
    weeks = (
        selected.groupby(
            ["store_id", "dept_id", "item_id", "_stage2_week"], as_index=False
        )
        .agg(
            window_start=("date", "min"),
            window_end=("date", "max"),
            day_count=("date", "nunique"),
            sales=("units", "sum"),
            priced_days=("sell_price", "count"),
            price_count=("sell_price", "nunique"),
            price=("sell_price", "first"),
        )
        .sort_values(["item_id", "_stage2_week"])
    )
    groups = weeks.groupby(["store_id", "dept_id", "item_id"], sort=False)
    for column in (
        "_stage2_week",
        "window_start",
        "window_end",
        "day_count",
        "sales",
        "priced_days",
        "price_count",
        "price",
    ):
        weeks[f"previous_{column}"] = groups[column].shift(1)
    adjacent = weeks[
        weeks["_stage2_week"].sub(weeks["previous__stage2_week"]).eq(1)
        & weeks["day_count"].eq(7)
        & weeks["previous_day_count"].eq(7)
        & weeks["priced_days"].eq(7)
        & weeks["previous_priced_days"].eq(7)
        & weeks["price_count"].eq(1)
        & weeks["previous_price_count"].eq(1)
        & weeks["previous_sales"].ge(config["minimum_baseline_sales"])
        & weeks["_stage2_week"]
        .mul(7)
        .add(config["maximum_recovery_days"])
        .le(config["stage2_day_count"])
    ].copy()
    if adjacent.empty:
        raise ValueError(f"{M5_CASCADE_FAMILY}: no eligible candidates")
    events = adjacent[
        adjacent["price"].gt(0)
        & adjacent["previous_price"].gt(0)
        & adjacent["price"]
        .div(adjacent["previous_price"])
        .sub(1)
        .abs()
        .ge(config["minimum_price_change_fraction"])
    ].copy()
    candidates: list[dict[str, Any]] = []
    rolling_days = int(config["recovery_rolling_days"])
    maximum_recovery_days = int(config["maximum_recovery_days"])
    for event in events.itertuples(index=False):
        event_date = pd.Timestamp(event.window_start)
        maximum_recovery_date = event_date + pd.Timedelta(
            days=maximum_recovery_days - 1
        )
        treated_daily = selected[
            selected["item_id"].astype(str).eq(str(event.item_id))
            & selected["date"].between(event_date, maximum_recovery_date)
        ].sort_values("date", kind="mergesort")
        if len(treated_daily) != maximum_recovery_days:
            continue
        treated_daily = treated_daily.copy()
        treated_daily["_recovery_mean"] = treated_daily["units"].rolling(
            rolling_days, min_periods=rolling_days
        ).mean()
        baseline_daily_sales = float(event.previous_sales) / 7.0
        recovered = treated_daily[
            treated_daily["_recovery_mean"].ge(baseline_daily_sales)
        ]
        if recovered.empty:
            continue
        recovery_date = pd.Timestamp(recovered.iloc[0]["date"])
        response = treated_daily[treated_daily["date"].le(recovery_date)]
        if (
            response["sell_price"].isna().any()
            or response["sell_price"].nunique() != 1
            or not response["sell_price"].eq(float(event.price)).all()
        ):
            continue
        response_day_count = len(response)
        response_sales = float(response["units"].sum())
        expected_response_sales = baseline_daily_sales * response_day_count
        treated_deviation = (
            response_sales - expected_response_sales
        ) / expected_response_sales

        interval_start = pd.Timestamp(event.previous_window_start)
        interval = selected[
            selected["date"].between(interval_start, recovery_date)
            & ~selected["item_id"].astype(str).eq(str(event.item_id))
        ].copy()
        interval["_baseline_units"] = interval["units"].where(
            interval["date"].lt(event_date), 0.0
        )
        interval["_response_units"] = interval["units"].where(
            interval["date"].ge(event_date), 0.0
        )
        expected_day_count = 7 + response_day_count
        controls = interval.groupby("item_id", as_index=False).agg(
            day_count=("date", "nunique"),
            priced_days=("sell_price", "count"),
            price_count=("sell_price", "nunique"),
            baseline_sales=("_baseline_units", "sum"),
            response_sales=("_response_units", "sum"),
        )
        controls = controls[
            controls["day_count"].eq(expected_day_count)
            & controls["priced_days"].eq(expected_day_count)
            & controls["price_count"].eq(1)
            & controls["baseline_sales"].ge(config["minimum_baseline_sales"])
        ].copy()
        if len(controls) < config["minimum_controls"]:
            continue
        controls["baseline_daily_sales"] = controls["baseline_sales"] / 7.0
        controls["expected_response_sales"] = (
            controls["baseline_daily_sales"] * response_day_count
        )
        controls["cumulative_deviation_fraction"] = (
            controls["response_sales"] - controls["expected_response_sales"]
        ) / controls["expected_response_sales"]
        control_median = float(controls["cumulative_deviation_fraction"].median())
        adjusted_effect = 100.0 * (treated_deviation - control_median)
        candidates.append(
            {
                "store_id": str(event.store_id),
                "dept_id": str(event.dept_id),
                "item_id": str(event.item_id),
                "event_date": event_date,
                "baseline_start": pd.Timestamp(event.previous_window_start),
                "baseline_end": pd.Timestamp(event.previous_window_end),
                "recovery_date": recovery_date,
                "price_before": float(event.previous_price),
                "price_after": float(event.price),
                "baseline_sales": float(event.previous_sales),
                "baseline_daily_sales": baseline_daily_sales,
                "response_sales": response_sales,
                "response_day_count": response_day_count,
                "treated_cumulative_deviation_fraction": treated_deviation,
                "control_median_cumulative_deviation_fraction": control_median,
                "control_count": int(len(controls)),
                "adjusted_cumulative_effect_pp": adjusted_effect,
                "_absolute_adjusted": abs(adjusted_effect),
            }
        )
    if not candidates:
        raise ValueError(f"{M5_CASCADE_FAMILY}: no eligible candidates")
    ranked = pd.DataFrame(candidates).sort_values(
        ["_absolute_adjusted", "item_id", "event_date"],
        ascending=[False, True, True],
        kind="mergesort",
    )
    return ranked.iloc[0], ranked


def _execute_m5_pandas(spec: Mapping[str, Any], bundle_dir: Path) -> dict[str, Any]:
    config = _validated_m5_spec(spec)
    paths = _m5_bundle_paths(config, bundle_dir)
    daily = _m5_pandas_daily(config, paths)
    stage1, _ = _m5_stage1(daily, config)
    selected_store_id = str(stage1["store_id"])
    selected_dept_id = str(stage1["dept_id"])
    stage2, _ = _m5_stage2(
        daily, config, selected_store_id, selected_dept_id
    )
    return {
        "selected_store_id": selected_store_id,
        "selected_dept_id": selected_dept_id,
        "stage1_block_changes": [float(value) for value in stage1["stage1_block_changes"]],
        "stage1_median_change": float(stage1["stage1_median_change"]),
        "treated_item_id": str(stage2["item_id"]),
        "event_date": stage2["event_date"].date().isoformat(),
        "baseline_window": {
            "start": stage2["baseline_start"].date().isoformat(),
            "end": stage2["baseline_end"].date().isoformat(),
        },
        "recovery_date": stage2["recovery_date"].date().isoformat(),
        "response_window": {
            "start": stage2["event_date"].date().isoformat(),
            "end": stage2["recovery_date"].date().isoformat(),
        },
        "price_before": float(stage2["price_before"]),
        "price_after": float(stage2["price_after"]),
        "baseline_sales": float(stage2["baseline_sales"]),
        "baseline_daily_sales": float(stage2["baseline_daily_sales"]),
        "response_sales": float(stage2["response_sales"]),
        "treated_cumulative_deviation_fraction": float(
            stage2["treated_cumulative_deviation_fraction"]
        ),
        "control_median_cumulative_deviation_fraction": float(
            stage2["control_median_cumulative_deviation_fraction"]
        ),
        "eligible_control_count": int(stage2["control_count"]),
        "adjusted_cumulative_effect_pp": float(
            stage2["adjusted_cumulative_effect_pp"]
        ),
    }


def _required_string(spec: Mapping[str, Any], field: str) -> str:
    value = spec.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _validated_favorita_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    if str(spec.get("family") or "") != FAVORITA_CASCADE_FAMILY:
        raise ValueError("not a Favorita cascade spec")
    tables = spec.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("spec.tables must be an object")
    roles = ("train", "items", "stores", "transactions")
    missing = [role for role in roles if role not in tables]
    if missing:
        raise ValueError(f"spec.tables missing roles: {', '.join(missing)}")
    start = pd.Timestamp(_required_string(spec, "start_date"))
    end = pd.Timestamp(_required_string(spec, "end_date"))
    campaign_start = pd.Timestamp(_required_string(spec, "stage1_campaign_start"))
    campaign_end = pd.Timestamp(_required_string(spec, "stage1_campaign_end"))
    stage2_start = pd.Timestamp(_required_string(spec, "stage2_start"))
    if pd.isna(start) or pd.isna(end) or not start <= campaign_start <= campaign_end:
        raise ValueError("invalid Favorita cascade Stage 1 horizon")
    if stage2_start != campaign_end + pd.Timedelta(days=1):
        raise ValueError("Favorita cascade Stage 2 must follow Stage 1")
    if (end - stage2_start).days + 1 != 56:
        raise ValueError("Favorita cascade Stage 2 must contain exactly 56 days")
    supplied_lags = tuple(
        int(value)
        for value in spec.get("matched_baseline_lags_days", MATCHED_BASELINE_LAGS)
    )
    if supplied_lags != MATCHED_BASELINE_LAGS:
        raise ValueError("matched baseline lags must be exactly 7,14,21,28")
    return {
        "family": FAVORITA_CASCADE_FAMILY,
        "tables": {role: str(tables[role]) for role in roles},
        "start_date": start,
        "end_date": end,
        "stage1_campaign_start": campaign_start,
        "stage1_campaign_end": campaign_end,
        "stage2_start": stage2_start,
        "stage2_days": 56,
        "target_state": _required_string(spec, "target_state"),
        "target_store_type": _required_string(spec, "target_store_type"),
        "matched_baseline_lags_days": supplied_lags,
        "minimum_campaign_days": int(spec.get("minimum_campaign_days", 3)),
        "maximum_campaign_days": int(spec.get("maximum_campaign_days", 7)),
        "minimum_lag_baseline_mean": _finite_float(
            spec.get("minimum_lag_baseline_mean", 10.0),
            field="minimum_lag_baseline_mean",
        ),
        "minimum_previous_sales": _finite_float(
            spec.get("minimum_previous_sales", 100.0),
            field="minimum_previous_sales",
        ),
        "mixed_driver_fraction": _finite_float(
            spec.get("mixed_driver_fraction", 0.01),
            field="mixed_driver_fraction",
        ),
    }


def _explicit_false(row: pd.Series) -> bool:
    value = row["onpromotion"]
    return not pd.isna(value) and not bool(value) and float(row["unit_sales"]) >= 0


def _favorita_stage1(
    joined: pd.DataFrame, config: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    promoted = joined[joined["onpromotion"].fillna(False)].sort_values(
        ["store_nbr", "item_nbr", "date"], kind="mergesort"
    )
    groups = promoted.groupby(["store_nbr", "item_nbr"], sort=False)
    promoted["_new_run"] = groups["date"].diff().dt.days.ne(1).astype(int)
    promoted["_run"] = promoted.groupby(
        ["store_nbr", "item_nbr"], sort=False
    )["_new_run"].cumsum()
    campaigns = promoted.groupby(
        ["store_nbr", "item_nbr", "family", "_run"], as_index=False
    ).agg(
        promotion_start=("date", "min"),
        promotion_end=("date", "max"),
        promotion_day_count=("date", "size"),
        promotion_mean_sales=("unit_sales", "mean"),
    )
    campaigns = campaigns[
        campaigns["promotion_start"].between(
            config["stage1_campaign_start"], config["stage1_campaign_end"]
        )
        & campaigns["promotion_end"].le(config["stage1_campaign_end"])
        & campaigns["promotion_day_count"].between(
            config["minimum_campaign_days"], config["maximum_campaign_days"]
        )
    ]
    lookup = joined.set_index(["store_nbr", "item_nbr", "date"])
    candidates: list[dict[str, Any]] = []
    for campaign in campaigns.itertuples(index=False):
        before_key = (
            campaign.store_nbr,
            campaign.item_nbr,
            campaign.promotion_start - pd.Timedelta(days=1),
        )
        after_key = (
            campaign.store_nbr,
            campaign.item_nbr,
            campaign.promotion_end + pd.Timedelta(days=1),
        )
        if before_key not in lookup.index or after_key not in lookup.index:
            continue
        if not _explicit_false(lookup.loc[before_key]) or not _explicit_false(
            lookup.loc[after_key]
        ):
            continue
        active_dates = pd.date_range(
            campaign.promotion_start, campaign.promotion_end, freq="D"
        )
        baseline_means: list[float] = []
        valid = True
        for lag in config["matched_baseline_lags_days"]:
            values: list[float] = []
            for active_date in active_dates:
                key = (
                    campaign.store_nbr,
                    campaign.item_nbr,
                    active_date - pd.Timedelta(days=lag),
                )
                if key not in lookup.index or not _explicit_false(lookup.loc[key]):
                    valid = False
                    break
                values.append(float(lookup.loc[key]["unit_sales"]))
            if not valid:
                break
            baseline_mean = sum(values) / len(values)
            if baseline_mean < config["minimum_lag_baseline_mean"]:
                valid = False
                break
            baseline_means.append(baseline_mean)
        if not valid:
            continue
        promotion_mean = float(campaign.promotion_mean_sales)
        lag_uplifts = [
            (promotion_mean - baseline) / baseline for baseline in baseline_means
        ]
        candidates.append(
            {
                "store_nbr": int(campaign.store_nbr),
                "item_nbr": int(campaign.item_nbr),
                "family": str(campaign.family),
                "promotion_start": campaign.promotion_start,
                "promotion_end": campaign.promotion_end,
                "promotion_day_count": int(campaign.promotion_day_count),
                "promotion_mean_sales": promotion_mean,
                "lag_baseline_means": baseline_means,
                "lag_uplift_ratios": lag_uplifts,
                "robust_uplift_ratio": min(lag_uplifts),
            }
        )
    if not candidates:
        raise ValueError(f"{FAVORITA_CASCADE_FAMILY}: no eligible candidates")
    ranked = sorted(
        candidates,
        key=lambda row: (
            -row["robust_uplift_ratio"],
            row["store_nbr"],
            row["item_nbr"],
            row["promotion_start"],
        ),
    )
    return ranked[0], ranked


def _favorita_stage2(
    joined: pd.DataFrame,
    paths: Mapping[str, Path],
    config: Mapping[str, Any],
    stage1: Mapping[str, Any],
) -> tuple[pd.Series, pd.DataFrame]:
    selected = joined[
        joined["store_nbr"].eq(stage1["store_nbr"])
        & joined["family"].astype(str).eq(stage1["family"])
        & joined["date"].between(config["stage2_start"], config["end_date"])
    ].copy()
    daily_sales = (
        selected.groupby(["store_nbr", "family", "date"], as_index=False)[
            "unit_sales"
        ]
        .sum()
        .rename(columns={"unit_sales": "sales"})
    )
    transactions = _favorita_pandas_transactions(config, paths)
    daily = daily_sales.merge(
        transactions, on=["store_nbr", "date"], how="left", validate="one_to_one"
    )
    if (
        len(daily) != config["stage2_days"]
        or daily["date"].nunique() != config["stage2_days"]
        or daily["transactions"].isna().any()
        or not daily["transactions"].gt(0).all()
    ):
        raise ValueError(f"{FAVORITA_CASCADE_FAMILY}: no eligible candidates")
    daily["_block"] = (
        daily["date"] - config["stage2_start"]
    ).dt.days // 14
    blocks = (
        daily.groupby(["store_nbr", "family", "_block"], as_index=False)
        .agg(
            window_start=("date", "min"),
            window_end=("date", "max"),
            day_count=("date", "nunique"),
            sales=("sales", "sum"),
            transactions=("transactions", "sum"),
        )
        .sort_values("_block")
    )
    for column in (
        "_block",
        "window_start",
        "window_end",
        "day_count",
        "sales",
        "transactions",
    ):
        blocks[f"previous_{column}"] = blocks[column].shift(1)
    candidates = blocks[
        blocks["_block"].sub(blocks["previous__block"]).eq(1)
        & blocks["day_count"].eq(14)
        & blocks["previous_day_count"].eq(14)
        & blocks["previous_sales"].ge(config["minimum_previous_sales"])
    ].copy()
    if candidates.empty:
        raise ValueError(f"{FAVORITA_CASCADE_FAMILY}: no eligible candidates")
    candidates["previous_rate"] = (
        candidates["previous_sales"] / candidates["previous_transactions"]
    )
    candidates["current_rate"] = candidates["sales"] / candidates["transactions"]
    candidates["sales_delta"] = candidates["sales"] - candidates["previous_sales"]
    candidates["transaction_delta"] = (
        candidates["transactions"] - candidates["previous_transactions"]
    )
    candidates["rate_delta"] = candidates["current_rate"] - candidates[
        "previous_rate"
    ]
    candidates["interaction"] = (
        candidates["transaction_delta"] * candidates["rate_delta"]
    )
    candidates["transaction_contribution"] = (
        candidates["transaction_delta"] * candidates["previous_rate"]
        + 0.5 * candidates["interaction"]
    )
    candidates["rate_contribution"] = (
        candidates["previous_transactions"] * candidates["rate_delta"]
        + 0.5 * candidates["interaction"]
    )
    candidates["residual"] = (
        candidates["sales_delta"]
        - candidates["transaction_contribution"]
        - candidates["rate_contribution"]
    )
    candidates["_absolute_delta"] = candidates["sales_delta"].abs()
    ranked = candidates.sort_values(
        ["_absolute_delta", "window_start"],
        ascending=[False, True],
        kind="mergesort",
    )
    return ranked.iloc[0], ranked


def _execute_favorita_pandas(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_favorita_spec(spec)
    paths = _favorita_bundle_paths(config, bundle_dir)
    joined = _favorita_pandas_joined(config, paths)
    stage1, _ = _favorita_stage1(joined, config)
    stage2, _ = _favorita_stage2(joined, paths, config, stage1)
    previous_transactions = float(stage2["previous_transactions"])
    current_transactions = float(stage2["transactions"])
    transaction_contribution = float(stage2["transaction_contribution"])
    rate_contribution = float(stage2["rate_contribution"])
    sales_delta = float(stage2["sales_delta"])
    return {
        "store_nbr": int(stage1["store_nbr"]),
        "item_nbr": int(stage1["item_nbr"]),
        "family": str(stage1["family"]),
        "promotion_day_count": int(stage1["promotion_day_count"]),
        "promotion_mean_sales": float(stage1["promotion_mean_sales"]),
        "lag_baseline_means": [
            float(value) for value in stage1["lag_baseline_means"]
        ],
        "lag_uplift_ratios": [
            float(value) for value in stage1["lag_uplift_ratios"]
        ],
        "robust_uplift_ratio": float(stage1["robust_uplift_ratio"]),
        "promotion_window": {
            "start": stage1["promotion_start"].date().isoformat(),
            "end": stage1["promotion_end"].date().isoformat(),
        },
        "previous_window": {
            "start": stage2["previous_window_start"].date().isoformat(),
            "end": stage2["previous_window_end"].date().isoformat(),
        },
        "current_window": {
            "start": stage2["window_start"].date().isoformat(),
            "end": stage2["window_end"].date().isoformat(),
        },
        "previous_sales": float(stage2["previous_sales"]),
        "current_sales": float(stage2["sales"]),
        "previous_transactions": int(previous_transactions),
        "current_transactions": int(current_transactions),
        "previous_sales_per_transaction": float(stage2["previous_rate"]),
        "current_sales_per_transaction": float(stage2["current_rate"]),
        "sales_delta": sales_delta,
        "transaction_delta": int(current_transactions - previous_transactions),
        "sales_per_transaction_delta": float(stage2["rate_delta"]),
        "interaction_term": float(stage2["interaction"]),
        "transaction_contribution": transaction_contribution,
        "sales_per_transaction_contribution": rate_contribution,
        "reconstruction_residual": float(stage2["residual"]),
        "dominant_driver": _driver(
            transaction_contribution,
            rate_contribution,
            sales_delta,
            config["mixed_driver_fraction"],
        ),
    }


def execute_cascade_pandas(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    family = str(spec.get("family") or "")
    if family == M5_CASCADE_FAMILY:
        return _execute_m5_pandas(spec, bundle_dir)
    if family == FAVORITA_CASCADE_FAMILY:
        return _execute_favorita_pandas(spec, bundle_dir)
    raise ValueError(f"unsupported cascade family: {family or '<missing>'}")


def cascade_candidate_search_metrics(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, int]:
    family = str(spec.get("family") or "")
    if family == M5_CASCADE_FAMILY:
        config = _validated_m5_spec(spec)
        paths = _m5_bundle_paths(config, bundle_dir)
        daily = _m5_pandas_daily(config, paths)
        stage1, stage1_candidates = _m5_stage1(daily, config)
        _, stage2_candidates = _m5_stage2(
            daily,
            config,
            str(stage1["store_id"]),
            str(stage1["dept_id"]),
        )
        return {
            "scanned_entity_count": int(
                daily[["store_id", "item_id"]].drop_duplicates().shape[0]
            ),
            "scanned_window_count": 10,
            "eligible_candidate_count": int(len(stage2_candidates)),
            "stage1_candidate_count": int(len(stage1_candidates)),
            "stage2_candidate_count": int(len(stage2_candidates)),
        }
    if family == FAVORITA_CASCADE_FAMILY:
        config = _validated_favorita_spec(spec)
        paths = _favorita_bundle_paths(config, bundle_dir)
        joined = _favorita_pandas_joined(config, paths)
        stage1, stage1_candidates = _favorita_stage1(joined, config)
        _, stage2_candidates = _favorita_stage2(joined, paths, config, stage1)
        return {
            "scanned_entity_count": int(joined["item_nbr"].nunique()),
            "scanned_window_count": int(
                len(stage1_candidates) + len(stage2_candidates)
            ),
            "eligible_candidate_count": int(len(stage2_candidates)),
            "stage1_candidate_count": int(len(stage1_candidates)),
            "stage2_candidate_count": int(len(stage2_candidates)),
        }
    raise ValueError(f"unsupported cascade family: {family or '<missing>'}")


def execute_cascade_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    family = str(spec.get("family") or "")
    if family == M5_CASCADE_FAMILY:
        return _execute_m5_duckdb(spec, bundle_dir)
    if family == FAVORITA_CASCADE_FAMILY:
        return _execute_favorita_duckdb(spec, bundle_dir)
    raise ValueError(f"unsupported cascade family: {family or '<missing>'}")


def _execute_m5_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_m5_spec(spec)
    paths = _m5_bundle_paths(config, bundle_dir)
    connection = _m5_duckdb_connection(config, paths)
    try:
        winner = _m5_duckdb_row(
            connection,
            """
            WITH stage1_blocks AS (
              SELECT
                store_id,
                dept_id,
                CAST(floor(day_ordinal / 14.0) AS INTEGER) AS block_index,
                count(DISTINCT date) AS day_count,
                sum(CASE WHEN units = 0 THEN 0 ELSE units * sell_price END) AS revenue,
                bool_or(units <> 0 AND sell_price IS NULL) AS invalid_price
              FROM daily
              WHERE day_ordinal < ?
              GROUP BY store_id, dept_id, block_index
            ), eligible_depts AS (
              SELECT store_id, dept_id
              FROM stage1_blocks
              GROUP BY store_id, dept_id
              HAVING count(*) = 4
                 AND min(day_count) = 14
                 AND max(day_count) = 14
                 AND NOT bool_or(invalid_price)
                 AND min(revenue) FILTER (WHERE block_index < 3) >= ?
            ), stage1_paired AS (
              SELECT
                b.*,
                lag(block_index) OVER dept_window AS previous_block,
                lag(revenue) OVER dept_window AS previous_revenue
              FROM stage1_blocks b
              INNER JOIN eligible_depts e USING (store_id, dept_id)
              WINDOW dept_window AS (
                PARTITION BY store_id, dept_id ORDER BY block_index
              )
            ), stage1_changes AS (
              SELECT
                *,
                (revenue - previous_revenue) / previous_revenue AS change
              FROM stage1_paired
              WHERE block_index - previous_block = 1
            ), stage1_scores AS (
              SELECT
                store_id,
                dept_id,
                median(change) AS median_change,
                list(change ORDER BY block_index) AS block_changes
              FROM stage1_changes
              GROUP BY store_id, dept_id
              HAVING count(*) = 3
            ), selected_dept AS (
              SELECT * FROM stage1_scores
              ORDER BY median_change, store_id, dept_id
              LIMIT 1
            ), stage2_weeks AS (
              SELECT
                d.store_id,
                d.dept_id,
                d.item_id,
                CAST(floor((d.day_ordinal - ?) / 7.0) AS INTEGER) AS week_index,
                min(d.date) AS window_start,
                max(d.date) AS window_end,
                count(DISTINCT d.date) AS day_count,
                sum(d.units) AS sales,
                count(d.sell_price) AS priced_days,
                count(DISTINCT d.sell_price) AS price_count,
                min(d.sell_price) AS price
              FROM daily d
              INNER JOIN selected_dept sd USING (store_id, dept_id)
              WHERE d.day_ordinal >= ?
              GROUP BY d.store_id, d.dept_id, d.item_id, week_index
            ), stage2_paired AS (
              SELECT
                *,
                lag(week_index) OVER item_window AS previous_week,
                lag(window_start) OVER item_window AS previous_window_start,
                lag(window_end) OVER item_window AS previous_window_end,
                lag(day_count) OVER item_window AS previous_day_count,
                lag(sales) OVER item_window AS previous_sales,
                lag(priced_days) OVER item_window AS previous_priced_days,
                lag(price_count) OVER item_window AS previous_price_count,
                lag(price) OVER item_window AS previous_price
              FROM stage2_weeks
              WINDOW item_window AS (
                PARTITION BY store_id, dept_id, item_id ORDER BY week_index
              )
            ), price_events AS (
              SELECT *
              FROM stage2_paired
              WHERE week_index - previous_week = 1
                AND day_count = 7
                AND previous_day_count = 7
                AND priced_days = 7
                AND previous_priced_days = 7
                AND price_count = 1
                AND previous_price_count = 1
                AND previous_sales >= ?
                AND week_index * 7 + ? <= ?
                AND price > 0
                AND previous_price > 0
                AND abs(price / previous_price - 1) >= ?
            ), treated_path AS (
              SELECT
                e.*,
                d.date AS response_date,
                d.units AS response_units,
                d.sell_price AS response_price,
                count(*) OVER event_window AS rolling_day_count,
                sum(d.units) OVER event_window AS rolling_sales
              FROM price_events e
              INNER JOIN daily d
                ON d.store_id = e.store_id
               AND d.dept_id = e.dept_id
               AND d.item_id = e.item_id
               AND date_diff('day', e.window_start, d.date) BETWEEN 0 AND ? - 1
              WINDOW event_window AS (
                PARTITION BY e.store_id,e.dept_id,e.item_id,e.window_start
                ORDER BY d.date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
              )
            ), event_recoveries AS (
              SELECT
                store_id,dept_id,item_id,week_index,window_start,window_end,
                previous_window_start,previous_window_end,previous_sales,
                previous_price,price,
                min(response_date) FILTER (
                  WHERE rolling_day_count = 7
                    AND rolling_sales / 7.0 >= previous_sales / 7.0
                ) AS recovery_date
              FROM treated_path
              GROUP BY ALL
            ), treatment_stats AS (
              SELECT
                r.*,
                count(DISTINCT d.date) AS response_day_count,
                count(d.sell_price) AS response_priced_days,
                count(DISTINCT d.sell_price) AS response_price_count,
                min(d.sell_price) AS observed_response_price,
                sum(d.units) AS response_sales
              FROM event_recoveries r
              INNER JOIN daily d
                ON d.store_id = r.store_id
               AND d.dept_id = r.dept_id
               AND d.item_id = r.item_id
               AND d.date BETWEEN r.window_start AND r.recovery_date
              WHERE r.recovery_date IS NOT NULL
              GROUP BY ALL
              HAVING response_day_count = date_diff(
                       'day', window_start, recovery_date
                     ) + 1
                 AND response_priced_days = response_day_count
                 AND response_price_count = 1
                 AND observed_response_price = price
            ), eligible_treatments AS (
              SELECT
                *,
                previous_sales / 7.0 AS baseline_daily_sales,
                (response_sales - (previous_sales / 7.0) * response_day_count)
                  / ((previous_sales / 7.0) * response_day_count)
                  AS treated_deviation
              FROM treatment_stats
            ), control_paths AS (
              SELECT
                t.store_id,t.dept_id,t.item_id,t.week_index,t.window_start,
                t.window_end,t.previous_window_start,t.previous_window_end,
                t.previous_sales,t.previous_price,t.price,t.recovery_date,
                t.response_day_count,t.response_sales,t.baseline_daily_sales,
                t.treated_deviation,
                c.item_id AS control_item_id,
                count(DISTINCT c.date) AS control_day_count,
                count(c.sell_price) AS control_priced_days,
                count(DISTINCT c.sell_price) AS control_price_count,
                sum(c.units) FILTER (WHERE c.date < t.window_start)
                  AS control_baseline_sales,
                sum(c.units) FILTER (WHERE c.date >= t.window_start)
                  AS control_response_sales
              FROM eligible_treatments t
              INNER JOIN daily c
                ON c.store_id = t.store_id
               AND c.dept_id = t.dept_id
               AND c.item_id <> t.item_id
               AND c.date BETWEEN t.previous_window_start AND t.recovery_date
              GROUP BY ALL
              HAVING control_day_count = 7 + t.response_day_count
                 AND control_priced_days = control_day_count
                 AND control_price_count = 1
                 AND control_baseline_sales >= ?
            ), control_deviations AS (
              SELECT
                *,
                (control_response_sales
                  - (control_baseline_sales / 7.0) * response_day_count)
                  / ((control_baseline_sales / 7.0) * response_day_count)
                  AS control_deviation
              FROM control_paths
            ), control_stats AS (
              SELECT
                store_id,dept_id,item_id,week_index,window_start,window_end,
                previous_window_start,previous_window_end,previous_sales,
                previous_price,price,recovery_date,response_day_count,
                response_sales,baseline_daily_sales,treated_deviation,
                median(control_deviation) AS control_median,
                count(*) AS control_count
              FROM control_deviations
              GROUP BY ALL
              HAVING count(*) >= ?
            ), scored_events AS (
              SELECT
                *,
                100 * (treated_deviation - control_median)
                  AS adjusted_cumulative_effect_pp
              FROM control_stats
            )
            SELECT
              e.*,
              sd.median_change,
              sd.block_changes
            FROM scored_events e
            CROSS JOIN selected_dept sd
            ORDER BY abs(e.adjusted_cumulative_effect_pp) DESC,
              e.item_id,e.window_start
            LIMIT 1
            """,
            [
                config["stage1_day_count"],
                config["minimum_stage1_previous_revenue"],
                config["stage2_offset"],
                config["stage2_offset"],
                config["minimum_baseline_sales"],
                config["maximum_recovery_days"],
                config["stage2_day_count"],
                config["minimum_price_change_fraction"],
                config["maximum_recovery_days"],
                config["minimum_baseline_sales"],
                config["minimum_controls"],
            ],
        )
    finally:
        connection.close()
    if not winner:
        raise ValueError(f"{M5_CASCADE_FAMILY}: no eligible candidates")
    return {
        "selected_store_id": str(winner["store_id"]),
        "selected_dept_id": str(winner["dept_id"]),
        "stage1_block_changes": [float(value) for value in winner["block_changes"]],
        "stage1_median_change": float(winner["median_change"]),
        "treated_item_id": str(winner["item_id"]),
        "event_date": pd.Timestamp(winner["window_start"]).date().isoformat(),
        "baseline_window": {
            "start": pd.Timestamp(winner["previous_window_start"]).date().isoformat(),
            "end": pd.Timestamp(winner["previous_window_end"]).date().isoformat(),
        },
        "recovery_date": pd.Timestamp(winner["recovery_date"]).date().isoformat(),
        "response_window": {
            "start": pd.Timestamp(winner["window_start"]).date().isoformat(),
            "end": pd.Timestamp(winner["recovery_date"]).date().isoformat(),
        },
        "price_before": float(winner["previous_price"]),
        "price_after": float(winner["price"]),
        "baseline_sales": float(winner["previous_sales"]),
        "baseline_daily_sales": float(winner["baseline_daily_sales"]),
        "response_sales": float(winner["response_sales"]),
        "treated_cumulative_deviation_fraction": float(
            winner["treated_deviation"]
        ),
        "control_median_cumulative_deviation_fraction": float(
            winner["control_median"]
        ),
        "eligible_control_count": int(winner["control_count"]),
        "adjusted_cumulative_effect_pp": float(
            winner["adjusted_cumulative_effect_pp"]
        ),
    }


def _execute_favorita_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_favorita_spec(spec)
    paths = _favorita_bundle_paths(config, bundle_dir)
    connection = _favorita_duckdb_connection(config, paths)
    try:
        winner = _favorita_duckdb_row(
            connection,
            """
            WITH target AS (
              SELECT * FROM joined WHERE state = ? AND store_type = ?
            ), promo_only AS (
              SELECT *, CASE WHEN date - lag(date) OVER item_window = 1
                THEN 0 ELSE 1 END AS new_run
              FROM target WHERE onpromotion = true
              WINDOW item_window AS (PARTITION BY store_nbr, item_nbr ORDER BY date)
            ), tagged AS (
              SELECT *, sum(new_run) OVER (
                PARTITION BY store_nbr, item_nbr ORDER BY date
                ROWS UNBOUNDED PRECEDING
              ) AS run_id
              FROM promo_only
            ), campaigns AS (
              SELECT store_nbr,item_nbr,family,run_id,
                min(date) AS promotion_start,max(date) AS promotion_end,
                count(*) AS promotion_day_count,
                avg(unit_sales) AS promotion_mean_sales
              FROM tagged
              GROUP BY ALL
              HAVING count(*) BETWEEN ? AND ?
                 AND min(date) BETWEEN ? AND ?
                 AND max(date) <= ?
            ), bounded AS (
              SELECT c.* FROM campaigns c
              INNER JOIN target before_row
                ON before_row.store_nbr=c.store_nbr
               AND before_row.item_nbr=c.item_nbr
               AND before_row.date=c.promotion_start-INTERVAL 1 DAY
               AND before_row.onpromotion=false AND before_row.unit_sales>=0
              INNER JOIN target after_row
                ON after_row.store_nbr=c.store_nbr
               AND after_row.item_nbr=c.item_nbr
               AND after_row.date=c.promotion_end+INTERVAL 1 DAY
               AND after_row.onpromotion=false AND after_row.unit_sales>=0
            ), lags(lag_days) AS (VALUES (7),(14),(21),(28)), lag_scores AS (
              SELECT c.store_nbr,c.item_nbr,c.family,c.run_id,
                c.promotion_start,c.promotion_end,c.promotion_day_count,
                c.promotion_mean_sales,l.lag_days,
                avg(b.unit_sales) AS baseline_mean,
                (c.promotion_mean_sales-avg(b.unit_sales))/avg(b.unit_sales)
                  AS lag_uplift
              FROM bounded c
              INNER JOIN tagged p
                ON p.store_nbr=c.store_nbr AND p.item_nbr=c.item_nbr
               AND p.run_id=c.run_id
              CROSS JOIN lags l
              LEFT JOIN target b
                ON b.store_nbr=c.store_nbr AND b.item_nbr=c.item_nbr
               AND b.date=p.date-l.lag_days*INTERVAL 1 DAY
              GROUP BY c.store_nbr,c.item_nbr,c.family,c.run_id,
                c.promotion_start,c.promotion_end,c.promotion_day_count,
                c.promotion_mean_sales,l.lag_days
              HAVING count(b.date)=c.promotion_day_count
                 AND bool_and(b.onpromotion=false AND b.unit_sales>=0)
                 AND avg(b.unit_sales)>=?
            ), campaign_scores AS (
              SELECT store_nbr,item_nbr,family,promotion_start,promotion_end,
                promotion_day_count,promotion_mean_sales,
                list(baseline_mean ORDER BY lag_days) AS lag_baseline_means,
                list(lag_uplift ORDER BY lag_days) AS lag_uplift_ratios,
                min(lag_uplift) AS robust_uplift_ratio
              FROM lag_scores GROUP BY ALL HAVING count(*)=4
            ), selected_campaign AS (
              SELECT * FROM campaign_scores
              ORDER BY robust_uplift_ratio DESC,store_nbr,item_nbr,promotion_start
              LIMIT 1
            ), stage2_sales AS (
              SELECT t.store_nbr,t.family,t.date,sum(t.unit_sales) AS sales
              FROM target t INNER JOIN selected_campaign c
                ON t.store_nbr=c.store_nbr AND t.family=c.family
              WHERE t.date BETWEEN ? AND ?
              GROUP BY ALL
            ), stage2_daily AS (
              SELECT s.*,CAST(tx.transactions AS BIGINT) AS transactions
              FROM stage2_sales s LEFT JOIN transactions_source tx
                ON CAST(tx.store_nbr AS INTEGER)=s.store_nbr
               AND CAST(tx.date AS DATE)=s.date
            ), eligible_stage2 AS (
              SELECT store_nbr,family FROM stage2_daily GROUP BY ALL
              HAVING count(DISTINCT date)=? AND count(transactions)=?
                 AND min(transactions)>0
            ), blocks AS (
              SELECT d.store_nbr,d.family,
                CAST(floor(date_diff('day',CAST(? AS DATE),d.date)/14.0)
                  AS INTEGER) AS block_index,
                min(d.date) AS window_start,max(d.date) AS window_end,
                count(DISTINCT d.date) AS day_count,sum(d.sales) AS sales,
                sum(d.transactions) AS transactions
              FROM stage2_daily d INNER JOIN eligible_stage2 e
                USING(store_nbr,family)
              GROUP BY d.store_nbr,d.family,block_index
            ), paired AS (
              SELECT *,lag(block_index) OVER block_window AS previous_block,
                lag(window_start) OVER block_window AS previous_window_start,
                lag(window_end) OVER block_window AS previous_window_end,
                lag(day_count) OVER block_window AS previous_day_count,
                lag(sales) OVER block_window AS previous_sales,
                lag(transactions) OVER block_window AS previous_transactions
              FROM blocks WINDOW block_window AS (
                PARTITION BY store_nbr,family ORDER BY block_index
              )
            ), rates AS (
              SELECT *,previous_sales/previous_transactions AS previous_rate,
                sales/transactions AS current_rate,
                sales-previous_sales AS sales_delta,
                transactions-previous_transactions AS transaction_delta
              FROM paired WHERE block_index-previous_block=1
                AND day_count=14 AND previous_day_count=14
                AND previous_sales>=?
            ), deltas AS (
              SELECT *,current_rate-previous_rate AS rate_delta FROM rates
            ), interactions AS (
              SELECT *,transaction_delta*rate_delta AS interaction FROM deltas
            ), contributions AS (
              SELECT *,transaction_delta*previous_rate+0.5*interaction
                  AS transaction_contribution,
                previous_transactions*rate_delta+0.5*interaction
                  AS rate_contribution
              FROM interactions
            ), candidates AS (
              SELECT *,sales_delta-transaction_contribution-rate_contribution
                AS residual FROM contributions
            )
            SELECT c.*,s.* EXCLUDE(store_nbr,family)
            FROM candidates c CROSS JOIN selected_campaign s
            ORDER BY abs(c.sales_delta) DESC,c.window_start LIMIT 1
            """,
            [
                config["target_state"],
                config["target_store_type"],
                config["minimum_campaign_days"],
                config["maximum_campaign_days"],
                config["stage1_campaign_start"].date(),
                config["stage1_campaign_end"].date(),
                config["stage1_campaign_end"].date(),
                config["minimum_lag_baseline_mean"],
                config["stage2_start"].date(),
                config["end_date"].date(),
                config["stage2_days"],
                config["stage2_days"],
                config["stage2_start"].date(),
                config["minimum_previous_sales"],
            ],
        )
    finally:
        connection.close()
    if not winner:
        raise ValueError(f"{FAVORITA_CASCADE_FAMILY}: no eligible candidates")
    previous_transactions = float(winner["previous_transactions"])
    current_transactions = float(winner["transactions"])
    transaction_contribution = float(winner["transaction_contribution"])
    rate_contribution = float(winner["rate_contribution"])
    sales_delta = float(winner["sales_delta"])
    return {
        "store_nbr": int(winner["store_nbr"]),
        "item_nbr": int(winner["item_nbr"]),
        "family": str(winner["family"]),
        "promotion_day_count": int(winner["promotion_day_count"]),
        "promotion_mean_sales": float(winner["promotion_mean_sales"]),
        "lag_baseline_means": [float(v) for v in winner["lag_baseline_means"]],
        "lag_uplift_ratios": [float(v) for v in winner["lag_uplift_ratios"]],
        "robust_uplift_ratio": float(winner["robust_uplift_ratio"]),
        "promotion_window": {
            "start": pd.Timestamp(winner["promotion_start"]).date().isoformat(),
            "end": pd.Timestamp(winner["promotion_end"]).date().isoformat(),
        },
        "previous_window": {
            "start": pd.Timestamp(winner["previous_window_start"]).date().isoformat(),
            "end": pd.Timestamp(winner["previous_window_end"]).date().isoformat(),
        },
        "current_window": {
            "start": pd.Timestamp(winner["window_start"]).date().isoformat(),
            "end": pd.Timestamp(winner["window_end"]).date().isoformat(),
        },
        "previous_sales": float(winner["previous_sales"]),
        "current_sales": float(winner["sales"]),
        "previous_transactions": int(previous_transactions),
        "current_transactions": int(current_transactions),
        "previous_sales_per_transaction": float(winner["previous_rate"]),
        "current_sales_per_transaction": float(winner["current_rate"]),
        "sales_delta": sales_delta,
        "transaction_delta": int(current_transactions-previous_transactions),
        "sales_per_transaction_delta": float(winner["rate_delta"]),
        "interaction_term": float(winner["interaction"]),
        "transaction_contribution": transaction_contribution,
        "sales_per_transaction_contribution": rate_contribution,
        "reconstruction_residual": float(winner["residual"]),
        "dominant_driver": _driver(
            transaction_contribution,rate_contribution,sales_delta,
            config["mixed_driver_fraction"],
        ),
    }


def assert_cascade_answers_match(
    primary: Any,
    oracle: Any,
    *,
    absolute_tolerance: float = 1e-10,
    relative_tolerance: float = 1e-8,
) -> None:
    def compare(left: Any, right: Any, path: str) -> None:
        if isinstance(left, Mapping) or isinstance(right, Mapping):
            if not isinstance(left, Mapping) or not isinstance(right, Mapping):
                raise AssertionError(f"{path}: mapping type mismatch")
            if set(left) != set(right):
                raise AssertionError(f"{path}: key mismatch")
            for key in left:
                compare(left[key], right[key], f"{path}.{key}" if path else str(key))
            return
        if isinstance(left, list) or isinstance(right, list):
            if not isinstance(left, list) or not isinstance(right, list):
                raise AssertionError(f"{path}: list type mismatch")
            if len(left) != len(right):
                raise AssertionError(f"{path}: list length mismatch")
            for index, (left_item, right_item) in enumerate(zip(left, right)):
                compare(left_item, right_item, f"{path}.{index}")
            return
        if (
            isinstance(left, (int, float))
            and not isinstance(left, bool)
            and isinstance(right, (int, float))
            and not isinstance(right, bool)
        ):
            if not math.isclose(
                float(left),
                float(right),
                abs_tol=absolute_tolerance,
                rel_tol=relative_tolerance,
            ):
                raise AssertionError(f"{path}: numeric mismatch {left} != {right}")
            return
        if left != right:
            raise AssertionError(f"{path}: value mismatch {left!r} != {right!r}")

    compare(primary, oracle, "")
