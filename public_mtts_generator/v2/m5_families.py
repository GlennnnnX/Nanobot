from __future__ import annotations

import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd


REVENUE_FAMILY = "m5_revenue_window_extrema"
PRICE_FAMILY = "m5_same_store_price_adjusted"
SUPPORTED_FAMILIES = frozenset({REVENUE_FAMILY, PRICE_FAMILY})

_DAY_RE = re.compile(r"^d_([1-9][0-9]*)$")
_REQUIRED_TABLE_ROLES = ("sales", "calendar", "prices")


def _day_number(value: Any, *, field: str) -> int:
    match = _DAY_RE.fullmatch(str(value))
    if match is None:
        raise ValueError(f"{field} must use d_<positive integer> form")
    return int(match.group(1))


def _finite_float(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _validated_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    family = str(spec.get("family") or "")
    if family not in SUPPORTED_FAMILIES:
        raise ValueError(f"unsupported M5 family: {family or '<missing>'}")
    tables = spec.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("spec.tables must be an object")
    missing_roles = [role for role in _REQUIRED_TABLE_ROLES if role not in tables]
    if missing_roles:
        raise ValueError(f"spec.tables missing roles: {', '.join(missing_roles)}")

    day_start = _day_number(spec.get("day_start"), field="day_start")
    day_end = _day_number(spec.get("day_end"), field="day_end")
    if day_end < day_start:
        raise ValueError("day_end must not precede day_start")
    day_count = day_end - day_start + 1
    if day_count < 14 or day_count % 7:
        raise ValueError("M5 context horizon must contain complete 7-day blocks")

    store_id = spec.get("store_id")
    if not isinstance(store_id, str) or not store_id:
        raise ValueError("store_id must be a non-empty string")
    dept_id = spec.get("dept_id")
    if family == PRICE_FAMILY and (not isinstance(dept_id, str) or not dept_id):
        raise ValueError("dept_id must be a non-empty string for price-adjusted tasks")

    return {
        "family": family,
        "tables": {role: str(tables[role]) for role in _REQUIRED_TABLE_ROLES},
        "day_start": day_start,
        "day_end": day_end,
        "day_names": [f"d_{number}" for number in range(day_start, day_end + 1)],
        "store_id": store_id,
        "dept_id": dept_id,
        "minimum_previous_revenue": _finite_float(
            spec.get("minimum_previous_revenue", 100.0),
            field="minimum_previous_revenue",
        ),
        "minimum_price_change_fraction": _finite_float(
            spec.get("minimum_price_change_fraction", 0.02),
            field="minimum_price_change_fraction",
        ),
        "minimum_pre_sales": _finite_float(
            spec.get("minimum_pre_sales", 7.0),
            field="minimum_pre_sales",
        ),
        "minimum_controls": int(spec.get("minimum_controls", 5)),
    }


def _bundle_paths(config: Mapping[str, Any], bundle_dir: Path) -> dict[str, Path]:
    root = Path(bundle_dir)
    paths = {role: root / name for role, name in config["tables"].items()}
    missing = [f"{role}={path}" for role, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("M5 bundle missing files: " + ", ".join(missing))
    return paths


def _calendar_frame(config: Mapping[str, Any], path: Path) -> pd.DataFrame:
    calendar = pd.read_csv(path, usecols=["d", "date", "wm_yr_wk"])
    calendar["_day_number"] = calendar["d"].map(
        lambda value: _day_number(value, field="calendar.d")
    )
    calendar = calendar[
        calendar["_day_number"].between(config["day_start"], config["day_end"])
    ].copy()
    calendar = calendar.sort_values("_day_number").reset_index(drop=True)
    expected_days = config["day_names"]
    if calendar["d"].astype(str).tolist() != expected_days:
        raise ValueError("calendar does not contain each configured day exactly once")
    calendar["date"] = pd.to_datetime(calendar["date"], errors="coerce")
    if calendar["date"].isna().any() or calendar["wm_yr_wk"].isna().any():
        raise ValueError("calendar contains missing date or wm_yr_wk")
    expected_dates = pd.date_range(
        calendar["date"].iloc[0], periods=len(calendar), freq="D"
    )
    if not calendar["date"].reset_index(drop=True).equals(pd.Series(expected_dates)):
        raise ValueError("calendar context must be daily and contiguous")
    calendar["_day_ordinal"] = range(len(calendar))
    calendar["_block"] = calendar["_day_ordinal"] // 7
    return calendar


def _sales_frame(config: Mapping[str, Any], path: Path) -> pd.DataFrame:
    id_columns = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]
    requested = [*id_columns, *config["day_names"]]
    header = pd.read_csv(path, nrows=0).columns.tolist()
    missing = [column for column in requested if column not in header]
    if missing:
        raise ValueError(f"sales table missing columns: {', '.join(missing)}")
    sales = pd.read_csv(path, usecols=requested)
    candidate_store_ids = config.get("candidate_store_ids")
    if candidate_store_ids is None:
        sales = sales[sales["store_id"].astype(str) == config["store_id"]].copy()
    else:
        sales = sales[
            sales["store_id"].astype(str).isin(candidate_store_ids)
        ].copy()
    if config["family"] == PRICE_FAMILY:
        sales = sales[sales["dept_id"].astype(str) == config["dept_id"]].copy()
    if sales.empty:
        raise ValueError("sales table has no rows for the configured context")
    if sales.duplicated(["store_id", "item_id"]).any():
        raise ValueError("sales table has duplicate store_id,item_id rows")
    return sales


def _prices_frame(
    config: Mapping[str, Any],
    path: Path,
    *,
    item_ids: set[str],
    week_ids: set[Any],
) -> pd.DataFrame:
    chunks: list[pd.DataFrame] = []
    for chunk in pd.read_csv(
        path,
        usecols=["store_id", "item_id", "wm_yr_wk", "sell_price"],
        chunksize=500_000,
    ):
        candidate_store_ids = config.get("candidate_store_ids")
        store_matches = (
            chunk["store_id"].astype(str).eq(config["store_id"])
            if candidate_store_ids is None
            else chunk["store_id"].astype(str).isin(candidate_store_ids)
        )
        matched = chunk[
            store_matches
            & chunk["item_id"].astype(str).isin(item_ids)
            & chunk["wm_yr_wk"].isin(week_ids)
        ]
        if not matched.empty:
            chunks.append(matched)
    prices = (
        pd.concat(chunks, ignore_index=True)
        if chunks
        else pd.DataFrame(columns=["store_id", "item_id", "wm_yr_wk", "sell_price"])
    )
    if prices.duplicated(["store_id", "item_id", "wm_yr_wk"]).any():
        raise ValueError("prices table has duplicate store_id,item_id,wm_yr_wk rows")
    prices["sell_price"] = pd.to_numeric(prices["sell_price"], errors="coerce")
    return prices


def _pandas_daily(config: Mapping[str, Any], paths: Mapping[str, Path]) -> pd.DataFrame:
    calendar = _calendar_frame(config, paths["calendar"])
    sales = _sales_frame(config, paths["sales"])
    prices = _prices_frame(
        config,
        paths["prices"],
        item_ids=set(sales["item_id"].astype(str)),
        week_ids=set(calendar["wm_yr_wk"]),
    )
    id_columns = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]
    daily = sales.melt(
        id_vars=id_columns,
        value_vars=config["day_names"],
        var_name="d",
        value_name="units",
    )
    daily["units"] = pd.to_numeric(daily["units"], errors="coerce")
    if daily["units"].isna().any():
        raise ValueError("sales context contains missing or non-numeric units")
    daily = daily.merge(
        calendar[["d", "date", "wm_yr_wk", "_day_ordinal", "_block"]],
        on="d",
        how="left",
        validate="many_to_one",
    )
    daily = daily.merge(
        prices,
        on=["store_id", "item_id", "wm_yr_wk"],
        how="left",
        validate="many_to_one",
    )
    return daily


def _pandas_revenue_candidates(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> pd.DataFrame:
    daily = _pandas_daily(config, paths)
    daily["_invalid_price"] = daily["units"].ne(0) & daily["sell_price"].isna()
    daily["_revenue"] = daily["units"] * daily["sell_price"]
    daily.loc[daily["units"].eq(0), "_revenue"] = 0.0
    blocks = (
        daily.groupby(["store_id", "dept_id", "_block"], as_index=False, dropna=False)
        .agg(
            window_start=("date", "min"),
            window_end=("date", "max"),
            day_count=("date", "nunique"),
            revenue=("_revenue", "sum"),
            invalid_price=("_invalid_price", "any"),
        )
        .sort_values(["store_id", "dept_id", "_block"])
    )
    group = blocks.groupby(["store_id", "dept_id"], sort=False)
    blocks["previous_block"] = group["_block"].shift(1)
    blocks["previous_start"] = group["window_start"].shift(1)
    blocks["previous_end"] = group["window_end"].shift(1)
    blocks["previous_revenue"] = group["revenue"].shift(1)
    blocks["previous_invalid_price"] = group["invalid_price"].shift(1)
    candidates = blocks[
        blocks["previous_block"].notna()
        & blocks["_block"].sub(blocks["previous_block"]).eq(1)
        & blocks["day_count"].eq(7)
        & ~blocks["invalid_price"]
        & ~blocks["previous_invalid_price"].fillna(True).astype(bool)
        & blocks["previous_revenue"].ge(config["minimum_previous_revenue"])
    ].copy()
    if candidates.empty:
        raise ValueError(f"{REVENUE_FAMILY}: no eligible candidates")
    candidates["revenue_delta"] = candidates["revenue"] - candidates["previous_revenue"]
    candidates["pct_change"] = (
        candidates["revenue_delta"] / candidates["previous_revenue"]
    )
    return candidates


def _pandas_revenue(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> dict[str, Any]:
    candidates = _pandas_revenue_candidates(config, paths)
    candidates["_dept_sort"] = candidates["dept_id"].astype(str)
    winner = candidates.sort_values(
        ["pct_change", "revenue_delta", "_dept_sort", "window_start"],
        kind="mergesort",
    ).iloc[0]
    return {
        "store_id": str(winner["store_id"]),
        "dept_id": str(winner["dept_id"]),
        "previous_window": {
            "start": winner["previous_start"].date().isoformat(),
            "end": winner["previous_end"].date().isoformat(),
        },
        "current_window": {
            "start": winner["window_start"].date().isoformat(),
            "end": winner["window_end"].date().isoformat(),
        },
        "previous_revenue": float(winner["previous_revenue"]),
        "current_revenue": float(winner["revenue"]),
        "revenue_delta": float(winner["revenue_delta"]),
        "pct_change": float(winner["pct_change"]),
    }


def _pandas_price_adjusted_candidates(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> pd.DataFrame:
    daily = _pandas_daily(config, paths).sort_values(["item_id", "_block", "date"])
    block_weeks = daily.groupby("_block")["wm_yr_wk"].nunique()
    if not block_weeks.eq(1).all():
        raise ValueError("price-adjusted 7-day blocks must align with M5 weeks")
    item_blocks = (
        daily.groupby(["store_id", "dept_id", "item_id", "_block"], as_index=False)
        .agg(
            window_start=("date", "min"),
            window_end=("date", "max"),
            day_count=("date", "nunique"),
            sales=("units", "sum"),
            priced_days=("sell_price", "count"),
            price_count=("sell_price", "nunique"),
            price=("sell_price", "first"),
        )
        .sort_values(["item_id", "_block"])
    )
    groups = item_blocks.groupby(["store_id", "dept_id", "item_id"], sort=False)
    for column in (
        "_block",
        "window_start",
        "window_end",
        "day_count",
        "sales",
        "priced_days",
        "price_count",
        "price",
    ):
        item_blocks[f"previous_{column}"] = groups[column].shift(1)
    adjacent = item_blocks[
        item_blocks["_block"].sub(item_blocks["previous__block"]).eq(1)
        & item_blocks["day_count"].eq(7)
        & item_blocks["previous_day_count"].eq(7)
        & item_blocks["priced_days"].eq(7)
        & item_blocks["previous_priced_days"].eq(7)
        & item_blocks["price_count"].eq(1)
        & item_blocks["previous_price_count"].eq(1)
        & item_blocks["previous_sales"].ge(config["minimum_pre_sales"])
    ].copy()
    if adjacent.empty:
        raise ValueError(f"{PRICE_FAMILY}: no eligible candidates")
    adjacent["sales_change_fraction"] = (
        adjacent["sales"] - adjacent["previous_sales"]
    ) / adjacent["previous_sales"]
    stable_controls = adjacent[adjacent["price"].eq(adjacent["previous_price"])]
    control_stats = stable_controls.groupby("_block", as_index=False).agg(
        control_median=("sales_change_fraction", "median"),
        control_count=("item_id", "size"),
    )
    events = adjacent[
        adjacent["price"].gt(0)
        & adjacent["previous_price"].gt(0)
        & (
            adjacent["price"].div(adjacent["previous_price"]).sub(1).abs()
            >= config["minimum_price_change_fraction"]
        )
    ].merge(control_stats, on="_block", how="inner", validate="many_to_one")
    events = events[events["control_count"].ge(config["minimum_controls"])].copy()
    if events.empty:
        raise ValueError(f"{PRICE_FAMILY}: no eligible candidates")
    events["adjusted_change_pp"] = 100.0 * (
        events["sales_change_fraction"] - events["control_median"]
    )
    return events


def _pandas_price_adjusted(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> dict[str, Any]:
    events = _pandas_price_adjusted_candidates(config, paths)
    events["_absolute_adjusted"] = events["adjusted_change_pp"].abs()
    events["_item_sort"] = events["item_id"].astype(str)
    winner = events.sort_values(
        ["_absolute_adjusted", "_item_sort", "window_start"],
        ascending=[False, True, True],
        kind="mergesort",
    ).iloc[0]
    return {
        "store_id": str(winner["store_id"]),
        "dept_id": str(winner["dept_id"]),
        "treated_item_id": str(winner["item_id"]),
        "event_date": winner["window_start"].date().isoformat(),
        "pre_window": {
            "start": winner["previous_window_start"].date().isoformat(),
            "end": winner["previous_window_end"].date().isoformat(),
        },
        "post_window": {
            "start": winner["window_start"].date().isoformat(),
            "end": winner["window_end"].date().isoformat(),
        },
        "price_before": float(winner["previous_price"]),
        "price_after": float(winner["price"]),
        "pre_sales": float(winner["previous_sales"]),
        "post_sales": float(winner["sales"]),
        "treated_sales_change_fraction": float(winner["sales_change_fraction"]),
        "control_median_sales_change_fraction": float(winner["control_median"]),
        "adjusted_change_pp": float(winner["adjusted_change_pp"]),
        "eligible_control_count": int(winner["control_count"]),
    }


def m5_candidate_search_metrics(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, int]:
    """Count the actual scanned and eligible relation in a materialized bundle."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    sales = _sales_frame(config, paths["sales"])
    scanned_windows = len(config["day_names"]) // 7 - 1
    if config["family"] == REVENUE_FAMILY:
        candidates = _pandas_revenue_candidates(config, paths)
        entity_column = "dept_id"
        window_column = "window_start"
        scanned_entities = int(sales["dept_id"].nunique())
    else:
        candidates = _pandas_price_adjusted_candidates(config, paths)
        entity_column = "item_id"
        window_column = "window_start"
        scanned_entities = int(sales["item_id"].nunique())
    return {
        "scanned_entity_count": scanned_entities,
        "scanned_window_count": int(scanned_windows),
        "eligible_candidate_count": int(len(candidates)),
        "eligible_entity_count": int(candidates[entity_column].nunique()),
        "eligible_window_count": int(candidates[window_column].nunique()),
    }


def execute_m5_pandas(spec: Mapping[str, Any], bundle_dir: Path) -> dict[str, Any]:
    """Compute a complete M5 candidate search with the Pandas primary executor."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    if config["family"] == REVENUE_FAMILY:
        return _pandas_revenue(config, paths)
    return _pandas_price_adjusted(config, paths)


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _duckdb_connection(config: Mapping[str, Any], paths: Mapping[str, Path]):
    try:
        import duckdb
    except (
        ImportError
    ) as exc:  # pragma: no cover - dependency error is environment-specific
        raise RuntimeError("DuckDB is required for the independent M5 oracle") from exc

    connection = duckdb.connect(":memory:")
    connection.execute(
        "CREATE TEMP TABLE sales_all AS SELECT * FROM read_csv_auto(?, header=true)",
        [str(paths["sales"])],
    )
    candidate_store_ids = config.get("candidate_store_ids")
    if candidate_store_ids is None:
        where = "CAST(store_id AS VARCHAR) = ?"
        parameters: list[Any] = [config["store_id"]]
    else:
        placeholders = ",".join("?" for _ in candidate_store_ids)
        where = f"CAST(store_id AS VARCHAR) IN ({placeholders})"
        parameters = list(candidate_store_ids)
    if config["family"] == PRICE_FAMILY:
        where += " AND CAST(dept_id AS VARCHAR) = ?"
        parameters.append(config["dept_id"])
    connection.execute(
        f"CREATE TEMP TABLE sales_context AS SELECT * FROM sales_all WHERE {where}",
        parameters,
    )
    if connection.execute("SELECT count(*) FROM sales_context").fetchone()[0] == 0:
        raise ValueError("sales table has no rows for the configured context")
    duplicate_sales = connection.execute(
        """
        SELECT count(*) FROM (
          SELECT store_id, item_id FROM sales_context
          GROUP BY store_id, item_id HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_sales:
        raise ValueError("sales table has duplicate store_id,item_id rows")

    connection.execute(
        """
        CREATE TEMP TABLE calendar_scope AS
        SELECT
          CAST(d AS VARCHAR) AS d,
          CAST(date AS DATE) AS date,
          wm_yr_wk,
          CAST(regexp_extract(CAST(d AS VARCHAR), '^d_([0-9]+)$', 1) AS INTEGER)
            AS day_number
        FROM read_csv_auto(?, header=true)
        WHERE day_number BETWEEN ? AND ?
        ORDER BY day_number
        """,
        [str(paths["calendar"]), config["day_start"], config["day_end"]],
    )
    calendar_rows = connection.execute(
        "SELECT day_number, date FROM calendar_scope ORDER BY day_number"
    ).fetchall()
    expected_numbers = list(range(config["day_start"], config["day_end"] + 1))
    if [row[0] for row in calendar_rows] != expected_numbers:
        raise ValueError("calendar does not contain each configured day exactly once")
    if any(
        (calendar_rows[index][1] - calendar_rows[index - 1][1]).days != 1
        for index in range(1, len(calendar_rows))
    ):
        raise ValueError("calendar context must be daily and contiguous")
    connection.execute(
        """
        CREATE TEMP TABLE calendar_numbered AS
        SELECT *, row_number() OVER (ORDER BY day_number) - 1 AS day_ordinal
        FROM calendar_scope
        """
    )
    connection.execute(
        "CREATE TEMP TABLE prices_source AS SELECT * FROM read_csv_auto(?, header=true)",
        [str(paths["prices"])],
    )
    duplicate_prices = connection.execute(
        """
        SELECT count(*) FROM (
          SELECT store_id, item_id, wm_yr_wk FROM prices_source
          GROUP BY store_id, item_id, wm_yr_wk HAVING count(*) > 1
        )
        """
    ).fetchone()[0]
    if duplicate_prices:
        raise ValueError("prices table has duplicate store_id,item_id,wm_yr_wk rows")
    day_columns = ", ".join(_quote_identifier(day) for day in config["day_names"])
    connection.execute(
        f"""
        CREATE TEMP TABLE sales_long AS
        UNPIVOT sales_context
        ON {day_columns}
        INTO NAME d VALUE units
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE daily AS
        SELECT
          CAST(s.store_id AS VARCHAR) AS store_id,
          CAST(s.item_id AS VARCHAR) AS item_id,
          CAST(s.dept_id AS VARCHAR) AS dept_id,
          c.d,
          c.date,
          c.wm_yr_wk,
          c.day_ordinal,
          CAST(s.units AS DOUBLE) AS units,
          CAST(p.sell_price AS DOUBLE) AS sell_price
        FROM sales_long s
        INNER JOIN calendar_numbered c ON CAST(s.d AS VARCHAR) = c.d
        LEFT JOIN prices_source p
          ON CAST(s.store_id AS VARCHAR) = CAST(p.store_id AS VARCHAR)
         AND CAST(s.item_id AS VARCHAR) = CAST(p.item_id AS VARCHAR)
         AND c.wm_yr_wk = p.wm_yr_wk
        """
    )
    if connection.execute("SELECT count(*) FROM daily WHERE units IS NULL").fetchone()[
        0
    ]:
        raise ValueError("sales context contains missing or non-numeric units")
    return connection


def _duckdb_row(connection, query: str, parameters: list[Any]) -> dict[str, Any]:
    cursor = connection.execute(query, parameters)
    row = cursor.fetchone()
    if row is None:
        return {}
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _iso_date(value: Any) -> str:
    return pd.Timestamp(value).date().isoformat()


def _duckdb_revenue(config: Mapping[str, Any], connection) -> dict[str, Any]:
    winner = _duckdb_row(
        connection,
        """
        WITH blocks AS (
          SELECT
            store_id,
            dept_id,
            CAST(floor(day_ordinal / 7.0) AS INTEGER) AS block_index,
            min(date) AS window_start,
            max(date) AS window_end,
            count(DISTINCT date) AS day_count,
            sum(CASE WHEN units = 0 THEN 0 ELSE units * sell_price END) AS revenue,
            bool_or(units <> 0 AND sell_price IS NULL) AS invalid_price
          FROM daily
          GROUP BY store_id, dept_id, block_index
        ), paired AS (
          SELECT
            *,
            lag(block_index) OVER entity_window AS previous_block,
            lag(window_start) OVER entity_window AS previous_start,
            lag(window_end) OVER entity_window AS previous_end,
            lag(revenue) OVER entity_window AS previous_revenue,
            lag(invalid_price) OVER entity_window AS previous_invalid_price
          FROM blocks
          WINDOW entity_window AS (PARTITION BY store_id, dept_id ORDER BY block_index)
        ), candidates AS (
          SELECT
            *,
            revenue - previous_revenue AS revenue_delta,
            (revenue - previous_revenue) / previous_revenue AS pct_change
          FROM paired
          WHERE block_index - previous_block = 1
            AND day_count = 7
            AND NOT invalid_price
            AND NOT previous_invalid_price
            AND previous_revenue >= ?
        )
        SELECT * FROM candidates
        ORDER BY pct_change, revenue_delta, dept_id, window_start
        LIMIT 1
        """,
        [config["minimum_previous_revenue"]],
    )
    if not winner:
        raise ValueError(f"{REVENUE_FAMILY}: no eligible candidates")
    return {
        "store_id": winner["store_id"],
        "dept_id": winner["dept_id"],
        "previous_window": {
            "start": _iso_date(winner["previous_start"]),
            "end": _iso_date(winner["previous_end"]),
        },
        "current_window": {
            "start": _iso_date(winner["window_start"]),
            "end": _iso_date(winner["window_end"]),
        },
        "previous_revenue": float(winner["previous_revenue"]),
        "current_revenue": float(winner["revenue"]),
        "revenue_delta": float(winner["revenue_delta"]),
        "pct_change": float(winner["pct_change"]),
    }


def _duckdb_price_adjusted(config: Mapping[str, Any], connection) -> dict[str, Any]:
    winner = _duckdb_row(
        connection,
        """
        WITH weeks AS (
          SELECT
            wm_yr_wk,
            min(date) AS week_start,
            max(date) AS week_end,
            count(*) AS day_count,
            dense_rank() OVER (ORDER BY min(date)) - 1 AS week_position
          FROM calendar_numbered
          GROUP BY wm_yr_wk
          HAVING count(*) = 7
        ), scoped_prices AS (
          SELECT
            CAST(p.store_id AS VARCHAR) AS store_id,
            CAST(p.item_id AS VARCHAR) AS item_id,
            w.week_start,
            w.week_end,
            w.week_position,
            CAST(p.sell_price AS DOUBLE) AS sell_price
          FROM prices_source p
          INNER JOIN weeks w ON p.wm_yr_wk = w.wm_yr_wk
          WHERE CAST(p.store_id AS VARCHAR) = ?
            AND CAST(p.item_id AS VARCHAR) IN (SELECT DISTINCT item_id FROM daily)
        ), price_history AS (
          SELECT
            *,
            lag(sell_price) OVER item_window AS previous_price,
            lag(week_position) OVER item_window AS previous_week_position
          FROM scoped_prices
          WINDOW item_window AS (PARTITION BY store_id, item_id ORDER BY week_position)
        ), events AS (
          SELECT
            *,
            week_start - INTERVAL 7 DAY AS pre_start,
            week_start - INTERVAL 1 DAY AS pre_end,
            week_start AS post_start,
            week_start + INTERVAL 6 DAY AS post_end
          FROM price_history
          WHERE week_position - previous_week_position = 1
            AND sell_price > 0
            AND previous_price > 0
            AND abs(sell_price / previous_price - 1) >= ?
            AND week_start - INTERVAL 7 DAY >= (SELECT min(date) FROM calendar_numbered)
            AND week_start + INTERVAL 6 DAY <= (SELECT max(date) FROM calendar_numbered)
        ), treated AS (
          SELECT
            e.store_id,
            e.item_id,
            e.week_start AS event_date,
            e.pre_start,
            e.pre_end,
            e.post_start,
            e.post_end,
            e.previous_price,
            e.sell_price,
            sum(d.units) FILTER (WHERE d.date BETWEEN e.pre_start AND e.pre_end) AS pre_sales,
            sum(d.units) FILTER (WHERE d.date BETWEEN e.post_start AND e.post_end) AS post_sales,
            count(DISTINCT d.date) AS observed_days,
            count(d.sell_price) AS priced_days,
            count(DISTINCT d.sell_price) FILTER (
              WHERE d.date BETWEEN e.pre_start AND e.pre_end
            ) AS pre_price_count,
            count(DISTINCT d.sell_price) FILTER (
              WHERE d.date BETWEEN e.post_start AND e.post_end
            ) AS post_price_count
          FROM events e
          INNER JOIN daily d
            ON d.store_id = e.store_id
           AND d.item_id = e.item_id
           AND d.date BETWEEN e.pre_start AND e.post_end
          GROUP BY
            e.store_id, e.item_id, e.week_start, e.pre_start, e.pre_end,
            e.post_start, e.post_end, e.previous_price, e.sell_price
          HAVING observed_days = 14
             AND priced_days = 14
             AND pre_price_count = 1
             AND post_price_count = 1
             AND pre_sales >= ?
        ), controls AS (
          SELECT
            t.store_id,
            t.item_id AS treated_item_id,
            t.event_date,
            t.pre_start,
            t.pre_end,
            t.post_start,
            t.post_end,
            t.previous_price,
            t.sell_price,
            t.pre_sales AS treated_pre_sales,
            t.post_sales AS treated_post_sales,
            d.item_id AS control_item_id,
            sum(d.units) FILTER (WHERE d.date BETWEEN t.pre_start AND t.pre_end)
              AS control_pre_sales,
            sum(d.units) FILTER (WHERE d.date BETWEEN t.post_start AND t.post_end)
              AS control_post_sales,
            count(DISTINCT d.date) AS observed_days,
            count(d.sell_price) AS priced_days,
            count(DISTINCT d.sell_price) AS price_count
          FROM treated t
          INNER JOIN daily d
            ON d.store_id = t.store_id
           AND d.item_id <> t.item_id
           AND d.date BETWEEN t.pre_start AND t.post_end
          GROUP BY
            t.store_id, t.item_id, t.event_date, t.pre_start, t.pre_end,
            t.post_start, t.post_end, t.previous_price, t.sell_price,
            t.pre_sales, t.post_sales, d.item_id
          HAVING observed_days = 14
             AND priced_days = 14
             AND price_count = 1
             AND control_pre_sales >= ?
        ), control_stats AS (
          SELECT
            store_id,
            treated_item_id,
            event_date,
            pre_start,
            pre_end,
            post_start,
            post_end,
            previous_price,
            sell_price,
            treated_pre_sales,
            treated_post_sales,
            median((control_post_sales - control_pre_sales) / control_pre_sales)
              AS control_median,
            count(*) AS control_count
          FROM controls
          GROUP BY ALL
          HAVING count(*) >= ?
        ), candidates AS (
          SELECT
            *,
            (treated_post_sales - treated_pre_sales) / treated_pre_sales
              AS treated_fraction,
            100 * (
              (treated_post_sales - treated_pre_sales) / treated_pre_sales
              - control_median
            ) AS adjusted_change_pp
          FROM control_stats
        )
        SELECT * FROM candidates
        ORDER BY abs(adjusted_change_pp) DESC, treated_item_id, event_date
        LIMIT 1
        """,
        [
            config["store_id"],
            config["minimum_price_change_fraction"],
            config["minimum_pre_sales"],
            config["minimum_pre_sales"],
            config["minimum_controls"],
        ],
    )
    if not winner:
        raise ValueError(f"{PRICE_FAMILY}: no eligible candidates")
    return {
        "store_id": winner["store_id"],
        "dept_id": config["dept_id"],
        "treated_item_id": winner["treated_item_id"],
        "event_date": _iso_date(winner["event_date"]),
        "pre_window": {
            "start": _iso_date(winner["pre_start"]),
            "end": _iso_date(winner["pre_end"]),
        },
        "post_window": {
            "start": _iso_date(winner["post_start"]),
            "end": _iso_date(winner["post_end"]),
        },
        "price_before": float(winner["previous_price"]),
        "price_after": float(winner["sell_price"]),
        "pre_sales": float(winner["treated_pre_sales"]),
        "post_sales": float(winner["treated_post_sales"]),
        "treated_sales_change_fraction": float(winner["treated_fraction"]),
        "control_median_sales_change_fraction": float(winner["control_median"]),
        "adjusted_change_pp": float(winner["adjusted_change_pp"]),
        "eligible_control_count": int(winner["control_count"]),
    }


def execute_m5_duckdb(spec: Mapping[str, Any], bundle_dir: Path) -> dict[str, Any]:
    """Compute the same full search in independent DuckDB SQL."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    connection = _duckdb_connection(config, paths)
    try:
        if config["family"] == REVENUE_FAMILY:
            return _duckdb_revenue(config, connection)
        return _duckdb_price_adjusted(config, connection)
    finally:
        connection.close()


def assert_m5_answers_match(
    primary: Any,
    oracle: Any,
    *,
    absolute_tolerance: float = 1e-10,
    relative_tolerance: float = 1e-8,
) -> None:
    """Assert exact structure/labels and tolerant finite numeric agreement."""

    def compare(left: Any, right: Any, path: str) -> None:
        if isinstance(left, Mapping) or isinstance(right, Mapping):
            if not isinstance(left, Mapping) or not isinstance(right, Mapping):
                raise AssertionError(f"{path}: mapping type mismatch")
            if set(left) != set(right):
                raise AssertionError(
                    f"{path}: key mismatch {sorted(left)} != {sorted(right)}"
                )
            for key in left:
                compare(left[key], right[key], f"{path}.{key}" if path else str(key))
            return
        if isinstance(left, list) or isinstance(right, list):
            if not isinstance(left, list) or not isinstance(right, list):
                raise AssertionError(f"{path}: list type mismatch")
            if len(left) != len(right):
                raise AssertionError(f"{path}: list length mismatch")
            for index, (left_item, right_item) in enumerate(zip(left, right)):
                compare(
                    left_item, right_item, f"{path}.{index}" if path else str(index)
                )
            return
        if (
            isinstance(left, (int, float))
            and not isinstance(left, bool)
            and isinstance(right, (int, float))
            and not isinstance(right, bool)
        ):
            left_number = float(left)
            right_number = float(right)
            if not math.isfinite(left_number) or not math.isfinite(right_number):
                raise AssertionError(f"{path}: non-finite numeric value")
            if not math.isclose(
                left_number,
                right_number,
                abs_tol=absolute_tolerance,
                rel_tol=relative_tolerance,
            ):
                raise AssertionError(f"{path}: {left_number!r} != {right_number!r}")
            return
        if type(left) is not type(right) or left != right:
            raise AssertionError(f"{path}: {left!r} != {right!r}")

    compare(primary, oracle, "")
