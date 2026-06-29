from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import pandas as pd


def load_table(registry: Any, table_id: str) -> pd.DataFrame:
    """Load a profiled table by id from a registry-like object."""
    return registry.load_table(table_id)


def select_metric(frame: pd.DataFrame, metric: str) -> pd.Series:
    if metric not in frame.columns:
        raise KeyError(f"metric column not found: {metric}")
    return pd.to_numeric(frame[metric], errors="coerce")


def filter_dim(frame: pd.DataFrame, column: str, value: Any) -> pd.DataFrame:
    if column not in frame.columns:
        raise KeyError(f"dimension column not found: {column}")
    return frame[frame[column] == value].copy()


def align_period(
    current_period: str,
    reference_period: str | None = None,
    *,
    mode: str = "yoy",
) -> tuple[str, str]:
    current = pd.Period(str(current_period), freq="M")
    if reference_period is None:
        if mode == "yoy":
            reference = current - 12
        elif mode == "mom":
            reference = current - 1
        else:
            raise ValueError(f"unsupported alignment mode: {mode}")
    else:
        reference = pd.Period(str(reference_period), freq="M")
    return str(current), str(reference)


def join_table(
    left: pd.DataFrame,
    right: pd.DataFrame,
    keys: list[str],
    *,
    how: str = "inner",
    suffixes: tuple[str, str] = ("_left", "_right"),
) -> pd.DataFrame:
    missing = [key for key in keys if key not in left.columns or key not in right.columns]
    if missing:
        raise KeyError(f"join keys missing from one side: {missing}")
    return left.merge(right, on=keys, how=how, suffixes=suffixes)


def rollup(
    frame: pd.DataFrame,
    group_by: list[str],
    *,
    value_col: str,
    agg: str = "sum",
    output_col: str | None = None,
) -> pd.DataFrame:
    if value_col not in frame.columns:
        raise KeyError(f"value column not found: {value_col}")
    for column in group_by:
        if column not in frame.columns:
            raise KeyError(f"group column not found: {column}")
    out_col = output_col or value_col
    grouped = frame.groupby(group_by, dropna=False)[value_col].agg(agg).reset_index()
    if out_col != value_col:
        grouped = grouped.rename(columns={value_col: out_col})
    return grouped


def drilldown(
    frame: pd.DataFrame,
    parent_dim: str,
    child_dim: str,
    *,
    parent_value: Any | None = None,
) -> pd.DataFrame:
    for column in [parent_dim, child_dim]:
        if column not in frame.columns:
            raise KeyError(f"drilldown column not found: {column}")
    if parent_value is None:
        return frame[[parent_dim, child_dim]].drop_duplicates().copy()
    return frame[frame[parent_dim] == parent_value].copy()


def cumulative_to_monthly(
    frame: pd.DataFrame,
    *,
    value_col: str,
    time_col: str,
    group_cols: list[str],
    output_col: str = "monthly_value",
) -> pd.DataFrame:
    for column in [value_col, time_col, *group_cols]:
        if column not in frame.columns:
            raise KeyError(f"column not found: {column}")
    result = frame.copy()
    result[time_col] = result[time_col].map(_month_string)
    result[value_col] = pd.to_numeric(result[value_col], errors="coerce")
    sort_cols = [*group_cols, time_col]
    result = result.sort_values(sort_cols).reset_index(drop=True)
    monthly = result.groupby(group_cols, dropna=False)[value_col].diff()
    result[output_col] = monthly.fillna(result[value_col])
    return result


def yoy(current: float | int | None, previous: float | int | None) -> float | None:
    return _rate(current, previous)


def mom(current: float | int | None, previous: float | int | None) -> float | None:
    return _rate(current, previous)


def share_of_total(part: float | int | None, total: float | int | None) -> float | None:
    if part is None or total in (None, 0):
        return None
    return float(part) / float(total)


def contribution_to_growth(
    current_by_group: dict[str, float],
    previous_by_group: dict[str, float],
) -> list[dict[str, float | str]]:
    groups = sorted(set(current_by_group) & set(previous_by_group))
    deltas = {
        group: float(current_by_group[group]) - float(previous_by_group[group])
        for group in groups
    }
    total_delta = sum(deltas.values())
    rows: list[dict[str, float | str]] = []
    for group in groups:
        contribution = None if total_delta == 0 else deltas[group] / total_delta
        rows.append(
            {
                "group": group,
                "current": float(current_by_group[group]),
                "previous": float(previous_by_group[group]),
                "growth_amount": deltas[group],
                "total_growth_amount": total_delta,
                "contribution_rate": contribution,
            }
        )
    return sorted(rows, key=lambda item: abs(float(item["growth_amount"])), reverse=True)


def topk(
    rows: Iterable[dict[str, Any]] | pd.DataFrame,
    metric: str,
    *,
    k: int,
    ascending: bool = False,
) -> list[dict[str, Any]]:
    if isinstance(rows, pd.DataFrame):
        frame = rows.sort_values(metric, ascending=ascending).head(k)
        return frame.to_dict(orient="records")
    return sorted(rows, key=lambda row: row[metric], reverse=not ascending)[:k]


def window_stat(
    frame: pd.DataFrame,
    metric: str,
    *,
    window: int,
    stat: str,
    time_col: str = "period",
    group_cols: list[str] | None = None,
) -> pd.DataFrame:
    group_cols = group_cols or []
    for column in [metric, time_col, *group_cols]:
        if column not in frame.columns:
            raise KeyError(f"column not found: {column}")
    result = frame.copy()
    result[time_col] = result[time_col].map(_month_string)
    result[metric] = pd.to_numeric(result[metric], errors="coerce")
    result = result.sort_values([*group_cols, time_col])
    roll = result.groupby(group_cols, dropna=False)[metric] if group_cols else result[metric]
    if group_cols:
        result[f"{metric}_{stat}_{window}"] = roll.transform(
            lambda series: getattr(series.rolling(window, min_periods=window), stat)()
        )
    else:
        result[f"{metric}_{stat}_{window}"] = getattr(
            roll.rolling(window, min_periods=window), stat
        )()
    return result


def consecutive_condition(
    frame: pd.DataFrame,
    condition: str | Callable[[pd.Series], bool],
    *,
    min_len: int,
    time_col: str = "period",
    group_cols: list[str] | None = None,
) -> list[dict[str, Any]]:
    group_cols = group_cols or []
    for column in [time_col, *group_cols]:
        if column not in frame.columns:
            raise KeyError(f"column not found: {column}")
    result = frame.copy()
    result[time_col] = result[time_col].map(_month_string)
    if isinstance(condition, str):
        if condition not in result.columns:
            raise KeyError(f"condition column not found: {condition}")
        result["_condition"] = result[condition].astype(bool)
    else:
        result["_condition"] = result.apply(condition, axis=1)

    windows: list[dict[str, Any]] = []
    grouped = result.groupby(group_cols, dropna=False) if group_cols else [((), result)]
    for group_key, group in grouped:
        group = group.sort_values(time_col)
        run_start: str | None = None
        run_rows: list[dict[str, Any]] = []
        for _, row in group.iterrows():
            if bool(row["_condition"]):
                if run_start is None:
                    run_start = row[time_col]
                run_rows.append(row.to_dict())
                continue
            if len(run_rows) >= min_len and run_start is not None:
                windows.append(_window_record(group_cols, group_key, run_start, run_rows))
            run_start = None
            run_rows = []
        if len(run_rows) >= min_len and run_start is not None:
            windows.append(_window_record(group_cols, group_key, run_start, run_rows))
    return windows


def coverage_guard(
    frame: pd.DataFrame,
    *,
    coverage_col: str,
    threshold: float,
) -> pd.DataFrame:
    if coverage_col not in frame.columns:
        raise KeyError(f"coverage column not found: {coverage_col}")
    result = frame.copy()
    result[coverage_col] = pd.to_numeric(result[coverage_col], errors="coerce")
    return result[result[coverage_col] >= threshold].copy()


def reconcile_total(
    summary_table: pd.DataFrame,
    detail_table: pd.DataFrame,
    *,
    keys: list[str],
    summary_value_col: str,
    detail_value_col: str,
    tolerance: float = 1e-6,
) -> pd.DataFrame:
    detail_rollup = rollup(
        detail_table,
        keys,
        value_col=detail_value_col,
        agg="sum",
        output_col="_detail_total",
    )
    summary = summary_table[[*keys, summary_value_col]].copy()
    summary[summary_value_col] = pd.to_numeric(summary[summary_value_col], errors="coerce")
    reconciled = summary.merge(detail_rollup, on=keys, how="outer")
    reconciled["_detail_total"] = pd.to_numeric(reconciled["_detail_total"], errors="coerce")
    reconciled["difference"] = reconciled[summary_value_col] - reconciled["_detail_total"]
    reconciled["is_consistent"] = reconciled["difference"].abs() <= tolerance
    return reconciled


def abstain_if_missing(required_evidence: dict[str, Any]) -> str | None:
    missing = [
        name
        for name, present in required_evidence.items()
        if present in (False, None, "", []) or (isinstance(present, float) and pd.isna(present))
    ]
    if not missing:
        return None
    return "缺少必需证据: " + ", ".join(missing)


def emit_json(payload: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    required = schema.get("required", [])
    missing = [key for key in required if key not in payload]
    if missing:
        raise ValueError(f"payload missing required keys: {missing}")
    return payload


def _rate(current: float | int | None, previous: float | int | None) -> float | None:
    if current is None or previous in (None, 0):
        return None
    return (float(current) - float(previous)) / float(previous)


def _month_string(value: Any) -> str:
    if isinstance(value, pd.Period):
        return str(value.asfreq("M"))
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m")
    text = str(value)
    if len(text) >= 7:
        return text[:7]
    return str(pd.Period(text, freq="M"))


def _window_record(
    group_cols: list[str],
    group_key: Any,
    run_start: str,
    run_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    if not isinstance(group_key, tuple):
        group_key = (group_key,)
    group = dict(zip(group_cols, group_key))
    return {
        "group": group,
        "start_period": run_start,
        "end_period": run_rows[-1]["period"],
        "length": len(run_rows),
        "rows": run_rows,
    }
