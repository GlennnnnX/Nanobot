from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd


PROMOTION_FAMILY = "favorita_contiguous_promotion_lift"
TRANSACTION_FAMILY = "favorita_transaction_shapley_decomposition"
SUPPORTED_FAMILIES = frozenset({PROMOTION_FAMILY, TRANSACTION_FAMILY})
MATCHED_BASELINE_LAGS = (7, 14, 21, 28)


def _finite_float(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _required_string(spec: Mapping[str, Any], field: str) -> str:
    value = spec.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _validated_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    family = str(spec.get("family") or "")
    if family not in SUPPORTED_FAMILIES:
        raise ValueError(f"unsupported Favorita family: {family or '<missing>'}")
    tables = spec.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("spec.tables must be an object")
    roles = ["train", "items", "stores"]
    if family == TRANSACTION_FAMILY:
        roles.append("transactions")
    missing_roles = [role for role in roles if role not in tables]
    if missing_roles:
        raise ValueError(f"spec.tables missing roles: {', '.join(missing_roles)}")

    start = pd.Timestamp(_required_string(spec, "start_date"))
    end = pd.Timestamp(_required_string(spec, "end_date"))
    if pd.isna(start) or pd.isna(end) or end < start:
        raise ValueError("start_date/end_date must define a valid inclusive horizon")
    horizon_days = (end - start).days + 1
    target_family = spec.get("target_family")
    if family == PROMOTION_FAMILY and (
        not isinstance(target_family, str) or not target_family
    ):
        raise ValueError("target_family must be a non-empty string for promotion tasks")
    supplied_lags = tuple(spec.get("matched_baseline_lags_days", MATCHED_BASELINE_LAGS))
    if family == PROMOTION_FAMILY and supplied_lags != MATCHED_BASELINE_LAGS:
        raise ValueError("promotion matched baseline lags must be exactly 7,14,21,28")
    if family == TRANSACTION_FAMILY and (horizon_days < 28 or horizon_days % 14):
        raise ValueError("transaction horizon must contain complete 14-day blocks")

    return {
        "family": family,
        "tables": {role: str(tables[role]) for role in roles},
        "start_date": start,
        "end_date": end,
        "horizon_days": horizon_days,
        "target_state": _required_string(spec, "target_state"),
        "target_store_type": _required_string(spec, "target_store_type"),
        "target_family": target_family,
        "minimum_campaign_days": int(spec.get("minimum_campaign_days", 3)),
        "maximum_campaign_days": int(spec.get("maximum_campaign_days", 7)),
        "minimum_baseline_mean": _finite_float(
            spec.get("minimum_baseline_mean", 10.0), field="minimum_baseline_mean"
        ),
        "minimum_previous_sales": _finite_float(
            spec.get("minimum_previous_sales", 100.0), field="minimum_previous_sales"
        ),
        "mixed_driver_fraction": _finite_float(
            spec.get("mixed_driver_fraction", 0.01), field="mixed_driver_fraction"
        ),
    }


def _bundle_paths(config: Mapping[str, Any], bundle_dir: Path) -> dict[str, Path]:
    root = Path(bundle_dir)
    paths = {role: root / name for role, name in config["tables"].items()}
    missing = [f"{role}={path}" for role, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Favorita bundle missing files: " + ", ".join(missing))
    return paths


def _parse_promotion(series: pd.Series) -> pd.Series:
    normalized = series.astype("string").str.strip().str.lower()
    invalid = normalized.notna() & ~normalized.isin(["true", "false"])
    if invalid.any():
        values = sorted(set(normalized[invalid].astype(str)))
        raise ValueError(f"train.onpromotion has invalid values: {', '.join(values)}")
    return normalized.map({"true": True, "false": False}).astype("boolean")


def _pandas_joined(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> pd.DataFrame:
    train = pd.read_csv(
        paths["train"],
        usecols=["date", "store_nbr", "item_nbr", "unit_sales", "onpromotion"],
        dtype={"onpromotion": "string"},
    )
    train["date"] = pd.to_datetime(train["date"], errors="coerce")
    train["unit_sales"] = pd.to_numeric(train["unit_sales"], errors="coerce")
    if train["date"].isna().any() or train["unit_sales"].isna().any():
        raise ValueError("train contains missing or invalid date/unit_sales")
    train["onpromotion"] = _parse_promotion(train["onpromotion"])
    train = train[
        train["date"].between(config["start_date"], config["end_date"])
    ].copy()
    if train.duplicated(["date", "store_nbr", "item_nbr"]).any():
        raise ValueError("train has duplicate date,store_nbr,item_nbr rows")

    items = pd.read_csv(paths["items"], usecols=["item_nbr", "family"])
    stores = pd.read_csv(paths["stores"], usecols=["store_nbr", "state", "type"])
    if items.duplicated("item_nbr").any():
        raise ValueError("items has duplicate item_nbr rows")
    if stores.duplicated("store_nbr").any():
        raise ValueError("stores has duplicate store_nbr rows")
    joined = train.merge(items, on="item_nbr", how="left", validate="many_to_one")
    joined = joined.merge(stores, on="store_nbr", how="left", validate="many_to_one")
    if joined[["family", "state", "type"]].isna().any().any():
        raise ValueError("train contains item/store keys missing from dimensions")
    joined = joined[
        joined["state"].astype(str).eq(config["target_state"])
        & joined["type"].astype(str).eq(config["target_store_type"])
    ].copy()
    if joined.empty:
        raise ValueError("Favorita bundle has no rows for the requested state/type")
    return joined


def _explicit_false(row: pd.Series) -> bool:
    value = row["onpromotion"]
    return not pd.isna(value) and not bool(value) and float(row["unit_sales"]) >= 0


def _pandas_promotion_candidates(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> list[dict[str, Any]]:
    joined = _pandas_joined(config, paths)
    joined = joined[
        joined["family"].astype(str).eq(config["target_family"])
    ].sort_values(["store_nbr", "item_nbr", "date"])
    promoted = joined[joined["onpromotion"].fillna(False)].copy()
    if promoted.empty:
        raise ValueError(f"{PROMOTION_FAMILY}: no eligible candidates")
    groups = promoted.groupby(["store_nbr", "item_nbr"], sort=False)
    promoted["_new_run"] = groups["date"].diff().dt.days.ne(1).astype(int)
    promoted["_run"] = promoted.groupby(["store_nbr", "item_nbr"], sort=False)[
        "_new_run"
    ].cumsum()
    campaigns = promoted.groupby(
        ["store_nbr", "item_nbr", "family", "_run"], as_index=False
    ).agg(
        promotion_start=("date", "min"),
        promotion_end=("date", "max"),
        promotion_day_count=("date", "size"),
        promotion_total_sales=("unit_sales", "sum"),
    )
    campaigns = campaigns[
        campaigns["promotion_day_count"].between(
            config["minimum_campaign_days"], config["maximum_campaign_days"]
        )
    ]
    lookup = joined.set_index(["store_nbr", "item_nbr", "date"])
    if not lookup.index.is_unique:
        raise ValueError("promotion context has duplicate store,item,date rows")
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
        baseline_rows: list[pd.Series] = []
        complete = True
        for active_date in pd.date_range(
            campaign.promotion_start, campaign.promotion_end, freq="D"
        ):
            for lag in MATCHED_BASELINE_LAGS:
                key = (
                    campaign.store_nbr,
                    campaign.item_nbr,
                    active_date - pd.Timedelta(days=lag),
                )
                if key not in lookup.index or not _explicit_false(lookup.loc[key]):
                    complete = False
                    break
                baseline_rows.append(lookup.loc[key])
            if not complete:
                break
        expected_count = int(campaign.promotion_day_count) * len(MATCHED_BASELINE_LAGS)
        if not complete or len(baseline_rows) != expected_count:
            continue
        baseline_total = float(sum(float(row["unit_sales"]) for row in baseline_rows))
        baseline_mean = baseline_total / expected_count
        if baseline_mean < config["minimum_baseline_mean"]:
            continue
        promotion_total = float(campaign.promotion_total_sales)
        promotion_days = int(campaign.promotion_day_count)
        promotion_mean = promotion_total / promotion_days
        candidates.append(
            {
                "store_nbr": int(campaign.store_nbr),
                "item_nbr": int(campaign.item_nbr),
                "family": str(campaign.family),
                "promotion_start": pd.Timestamp(campaign.promotion_start),
                "promotion_end": pd.Timestamp(campaign.promotion_end),
                "promotion_day_count": promotion_days,
                "promotion_total_sales": promotion_total,
                "promotion_mean_sales": promotion_mean,
                "baseline_count": expected_count,
                "baseline_total": baseline_total,
                "baseline_mean": baseline_mean,
                "uplift_ratio": (promotion_mean - baseline_mean) / baseline_mean,
            }
        )
    if not candidates:
        raise ValueError(f"{PROMOTION_FAMILY}: no eligible candidates")
    return candidates


def _pandas_promotion(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> dict[str, Any]:
    candidates = _pandas_promotion_candidates(config, paths)
    winner = min(
        candidates,
        key=lambda row: (
            -row["uplift_ratio"],
            row["store_nbr"],
            row["item_nbr"],
            row["promotion_start"],
        ),
    )
    return _promotion_answer(winner)


def _promotion_answer(winner: Mapping[str, Any]) -> dict[str, Any]:
    start = pd.Timestamp(winner["promotion_start"])
    end = pd.Timestamp(winner["promotion_end"])
    return {
        "store_nbr": int(winner["store_nbr"]),
        "item_nbr": int(winner["item_nbr"]),
        "family": str(winner["family"]),
        "promotion_window": {
            "start": start.date().isoformat(),
            "end": end.date().isoformat(),
        },
        "promotion_day_count": int(winner["promotion_day_count"]),
        "promotion_total_sales": float(winner["promotion_total_sales"]),
        "promotion_mean_sales": float(winner["promotion_mean_sales"]),
        "matched_baseline_lags_days": list(MATCHED_BASELINE_LAGS),
        "matched_baseline_observation_count": int(winner["baseline_count"]),
        "matched_baseline_total_sales": float(winner["baseline_total"]),
        "matched_baseline_mean_sales": float(winner["baseline_mean"]),
        "baseline_reference_envelope": {
            "start": (start - pd.Timedelta(days=28)).date().isoformat(),
            "end": (end - pd.Timedelta(days=7)).date().isoformat(),
        },
        "uplift_ratio": float(winner["uplift_ratio"]),
    }


def _pandas_transactions(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> pd.DataFrame:
    transactions = pd.read_csv(
        paths["transactions"], usecols=["date", "store_nbr", "transactions"]
    )
    transactions["date"] = pd.to_datetime(transactions["date"], errors="coerce")
    transactions["transactions"] = pd.to_numeric(
        transactions["transactions"], errors="coerce"
    )
    if transactions[["date", "transactions"]].isna().any().any():
        raise ValueError("transactions contains missing/invalid values")
    transactions = transactions[
        transactions["date"].between(config["start_date"], config["end_date"])
    ].copy()
    if transactions.duplicated(["date", "store_nbr"]).any():
        raise ValueError("transactions has duplicate date,store_nbr rows")
    if not transactions["transactions"].mod(1).eq(0).all():
        raise ValueError("transactions values must be integers")
    return transactions


def _driver(
    transaction_contribution: float,
    rate_contribution: float,
    sales_delta: float,
    mixed_fraction: float,
) -> str:
    difference = abs(abs(transaction_contribution) - abs(rate_contribution))
    if difference <= mixed_fraction * max(abs(sales_delta), 1.0):
        return "mixed"
    if abs(transaction_contribution) > abs(rate_contribution):
        return "transactions"
    return "sales_per_transaction"


def _pandas_transaction_candidates(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> pd.DataFrame:
    joined = _pandas_joined(config, paths)
    daily_sales = (
        joined.groupby(["store_nbr", "family", "date"], as_index=False)["unit_sales"]
        .sum()
        .rename(columns={"unit_sales": "sales"})
    )
    transactions = _pandas_transactions(config, paths)
    daily = daily_sales.merge(
        transactions,
        on=["store_nbr", "date"],
        how="left",
        validate="many_to_one",
    )
    complete = daily.groupby(["store_nbr", "family"], sort=False).filter(
        lambda group: (
            len(group) == config["horizon_days"]
            and group["date"].nunique() == config["horizon_days"]
            and group["transactions"].notna().all()
            and group["transactions"].gt(0).all()
        )
    )
    if complete.empty:
        raise ValueError(f"{TRANSACTION_FAMILY}: no eligible candidates")
    complete = complete.copy()
    complete["_block"] = (complete["date"] - config["start_date"]).dt.days // 14
    blocks = (
        complete.groupby(["store_nbr", "family", "_block"], as_index=False)
        .agg(
            window_start=("date", "min"),
            window_end=("date", "max"),
            day_count=("date", "nunique"),
            sales=("sales", "sum"),
            transactions=("transactions", "sum"),
        )
        .sort_values(["store_nbr", "family", "_block"])
    )
    groups = blocks.groupby(["store_nbr", "family"], sort=False)
    for column in (
        "_block",
        "window_start",
        "window_end",
        "day_count",
        "sales",
        "transactions",
    ):
        blocks[f"previous_{column}"] = groups[column].shift(1)
    candidates = blocks[
        blocks["_block"].sub(blocks["previous__block"]).eq(1)
        & blocks["day_count"].eq(14)
        & blocks["previous_day_count"].eq(14)
        & blocks["previous_sales"].ge(config["minimum_previous_sales"])
    ].copy()
    if candidates.empty:
        raise ValueError(f"{TRANSACTION_FAMILY}: no eligible candidates")
    candidates["previous_rate"] = (
        candidates["previous_sales"] / candidates["previous_transactions"]
    )
    candidates["current_rate"] = candidates["sales"] / candidates["transactions"]
    candidates["sales_delta"] = candidates["sales"] - candidates["previous_sales"]
    candidates["transaction_delta"] = (
        candidates["transactions"] - candidates["previous_transactions"]
    )
    candidates["rate_delta"] = candidates["current_rate"] - candidates["previous_rate"]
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
    return candidates


def _pandas_transaction(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> dict[str, Any]:
    candidates = _pandas_transaction_candidates(config, paths)
    candidates["_absolute_delta"] = candidates["sales_delta"].abs()
    candidates["_family_sort"] = candidates["family"].astype(str)
    winner = candidates.sort_values(
        ["_absolute_delta", "store_nbr", "_family_sort", "window_start"],
        ascending=[False, True, True, True],
        kind="mergesort",
    ).iloc[0]
    return _transaction_answer(winner, config["mixed_driver_fraction"])


def favorita_candidate_search_metrics(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, int]:
    """Count search-space and final eligible rows from the physical task bundle."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    joined = _pandas_joined(config, paths)
    if config["family"] == PROMOTION_FAMILY:
        target = joined[
            joined["family"].astype(str).eq(config["target_family"])
        ].sort_values(["store_nbr", "item_nbr", "date"])
        promoted = target[target["onpromotion"].fillna(False)].copy()
        groups = promoted.groupby(["store_nbr", "item_nbr"], sort=False)
        promoted["_new_run"] = groups["date"].diff().dt.days.ne(1).astype(int)
        promoted["_run"] = promoted.groupby(["store_nbr", "item_nbr"], sort=False)[
            "_new_run"
        ].cumsum()
        scanned = promoted.groupby(
            ["store_nbr", "item_nbr", "_run"], as_index=False
        ).agg(window_start=("date", "min"), day_count=("date", "size"))
        scanned = scanned[
            scanned["day_count"].between(
                config["minimum_campaign_days"], config["maximum_campaign_days"]
            )
        ]
        candidates = _pandas_promotion_candidates(config, paths)
        eligible_entities = {
            (int(row["store_nbr"]), int(row["item_nbr"])) for row in candidates
        }
        eligible_windows = {pd.Timestamp(row["promotion_start"]) for row in candidates}
        scanned_entities = int(
            target[["store_nbr", "item_nbr"]].drop_duplicates().shape[0]
        )
        scanned_windows = int(scanned["window_start"].nunique())
        return {
            "scanned_entity_count": scanned_entities,
            "scanned_window_count": scanned_windows,
            "eligible_candidate_count": len(candidates),
            "eligible_entity_count": len(eligible_entities),
            "eligible_window_count": len(eligible_windows),
        }

    candidates = _pandas_transaction_candidates(config, paths)
    target = joined[["store_nbr", "family"]].drop_duplicates()
    return {
        "scanned_entity_count": int(len(target)),
        "scanned_window_count": int(config["horizon_days"] // 14 - 1),
        "eligible_candidate_count": int(len(candidates)),
        "eligible_entity_count": int(
            candidates[["store_nbr", "family"]].drop_duplicates().shape[0]
        ),
        "eligible_window_count": int(candidates["window_start"].nunique()),
    }


def _transaction_answer(
    winner: Mapping[str, Any], mixed_driver_fraction: float
) -> dict[str, Any]:
    previous_transactions = float(winner["previous_transactions"])
    current_transactions = float(winner["transactions"])
    if not previous_transactions.is_integer() or not current_transactions.is_integer():
        raise ValueError("aggregated transactions must be integers")
    sales_delta = float(winner["sales_delta"])
    transaction_contribution = float(winner["transaction_contribution"])
    rate_contribution = float(winner["rate_contribution"])
    return {
        "store_nbr": int(winner["store_nbr"]),
        "family": str(winner["family"]),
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
        "transaction_delta": int(current_transactions - previous_transactions),
        "sales_per_transaction_delta": float(winner["rate_delta"]),
        "interaction_term": float(winner["interaction"]),
        "transaction_contribution": transaction_contribution,
        "sales_per_transaction_contribution": rate_contribution,
        "reconstruction_residual": float(winner["residual"]),
        "dominant_driver": _driver(
            transaction_contribution,
            rate_contribution,
            sales_delta,
            mixed_driver_fraction,
        ),
    }


def execute_favorita_pandas(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    """Run the complete candidate search with the Pandas primary executor."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    if config["family"] == PROMOTION_FAMILY:
        return _pandas_promotion(config, paths)
    return _pandas_transaction(config, paths)


def _duckdb_connection(config: Mapping[str, Any], paths: Mapping[str, Path]):
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "DuckDB is required for the independent Favorita oracle"
        ) from exc
    connection = duckdb.connect(":memory:")
    connection.execute("SET enable_progress_bar = false")
    connection.execute(
        "CREATE TEMP TABLE train_source AS SELECT * FROM read_csv_auto(?, header=true)",
        [str(paths["train"])],
    )
    connection.execute(
        "CREATE TEMP TABLE items_source AS SELECT * FROM read_csv_auto(?, header=true)",
        [str(paths["items"])],
    )
    connection.execute(
        "CREATE TEMP TABLE stores_source AS SELECT * FROM read_csv_auto(?, header=true)",
        [str(paths["stores"])],
    )
    invalid_promotions = connection.execute(
        """
        SELECT DISTINCT lower(trim(CAST(onpromotion AS VARCHAR)))
        FROM train_source
        WHERE onpromotion IS NOT NULL
          AND lower(trim(CAST(onpromotion AS VARCHAR))) NOT IN ('true', 'false')
        """
    ).fetchall()
    if invalid_promotions:
        raise ValueError("train.onpromotion has invalid values")
    for table, keys, message in (
        (
            "train_source",
            "date, store_nbr, item_nbr",
            "train has duplicate date,store_nbr,item_nbr rows",
        ),
        ("items_source", "item_nbr", "items has duplicate item_nbr rows"),
        ("stores_source", "store_nbr", "stores has duplicate store_nbr rows"),
    ):
        duplicate = connection.execute(
            f"SELECT count(*) FROM (SELECT {keys} FROM {table} GROUP BY {keys} HAVING count(*) > 1)"
        ).fetchone()[0]
        if duplicate:
            raise ValueError(message)
    connection.execute(
        """
        CREATE TEMP TABLE joined AS
        SELECT
          CAST(t.date AS DATE) AS date,
          CAST(t.store_nbr AS INTEGER) AS store_nbr,
          CAST(t.item_nbr AS INTEGER) AS item_nbr,
          CAST(t.unit_sales AS DOUBLE) AS unit_sales,
          CASE
            WHEN lower(trim(CAST(t.onpromotion AS VARCHAR))) = 'true' THEN true
            WHEN lower(trim(CAST(t.onpromotion AS VARCHAR))) = 'false' THEN false
            ELSE NULL
          END AS onpromotion,
          CAST(i.family AS VARCHAR) AS family,
          CAST(s.state AS VARCHAR) AS state,
          CAST(s.type AS VARCHAR) AS store_type
        FROM train_source t
        LEFT JOIN items_source i USING (item_nbr)
        LEFT JOIN stores_source s USING (store_nbr)
        WHERE CAST(t.date AS DATE) BETWEEN ? AND ?
        """,
        [config["start_date"].date(), config["end_date"].date()],
    )
    if connection.execute(
        "SELECT count(*) FROM joined WHERE family IS NULL OR state IS NULL OR store_type IS NULL OR date IS NULL OR unit_sales IS NULL"
    ).fetchone()[0]:
        raise ValueError(
            "train contains invalid values or keys missing from dimensions"
        )
    if config["family"] == TRANSACTION_FAMILY:
        connection.execute(
            "CREATE TEMP TABLE transactions_source AS SELECT * FROM read_csv_auto(?, header=true)",
            [str(paths["transactions"])],
        )
        duplicate_transactions = connection.execute(
            """
            SELECT count(*) FROM (
              SELECT date, store_nbr FROM transactions_source
              GROUP BY date, store_nbr HAVING count(*) > 1
            )
            """
        ).fetchone()[0]
        if duplicate_transactions:
            raise ValueError("transactions has duplicate date,store_nbr rows")
    return connection


def _duckdb_row(connection, query: str, parameters: list[Any]) -> dict[str, Any]:
    cursor = connection.execute(query, parameters)
    row = cursor.fetchone()
    if row is None:
        return {}
    return {column[0]: value for column, value in zip(cursor.description, row)}


def _duckdb_promotion(config: Mapping[str, Any], connection) -> dict[str, Any]:
    winner = _duckdb_row(
        connection,
        """
        WITH target AS (
          SELECT * FROM joined
          WHERE state = ? AND store_type = ? AND family = ?
        ), promo_only AS (
          SELECT
            *,
            CASE WHEN date - lag(date) OVER item_window = 1 THEN 0 ELSE 1 END AS new_run
          FROM target
          WHERE onpromotion = true
          WINDOW item_window AS (PARTITION BY store_nbr, item_nbr ORDER BY date)
        ), tagged AS (
          SELECT
            *,
            sum(new_run) OVER (
              PARTITION BY store_nbr, item_nbr ORDER BY date ROWS UNBOUNDED PRECEDING
            ) AS run_id
          FROM promo_only
        ), campaigns AS (
          SELECT
            store_nbr,
            item_nbr,
            family,
            run_id,
            min(date) AS promotion_start,
            max(date) AS promotion_end,
            count(*) AS promotion_day_count,
            sum(unit_sales) AS promotion_total_sales
          FROM tagged
          GROUP BY ALL
          HAVING count(*) BETWEEN ? AND ?
        ), bounded AS (
          SELECT c.*
          FROM campaigns c
          INNER JOIN target before_row
            ON before_row.store_nbr = c.store_nbr
           AND before_row.item_nbr = c.item_nbr
           AND before_row.date = c.promotion_start - INTERVAL 1 DAY
           AND before_row.onpromotion = false
           AND before_row.unit_sales >= 0
          INNER JOIN target after_row
            ON after_row.store_nbr = c.store_nbr
           AND after_row.item_nbr = c.item_nbr
           AND after_row.date = c.promotion_end + INTERVAL 1 DAY
           AND after_row.onpromotion = false
           AND after_row.unit_sales >= 0
        ), lags(lag_days) AS (VALUES (7), (14), (21), (28)), baselines AS (
          SELECT
            c.store_nbr,
            c.item_nbr,
            c.family,
            c.run_id,
            c.promotion_start,
            c.promotion_end,
            c.promotion_day_count,
            c.promotion_total_sales,
            count(b.date) AS baseline_count,
            sum(b.unit_sales) AS baseline_total,
            bool_and(b.onpromotion = false AND b.unit_sales >= 0) AS valid_baseline
          FROM bounded c
          INNER JOIN tagged p
            ON p.store_nbr = c.store_nbr
           AND p.item_nbr = c.item_nbr
           AND p.run_id = c.run_id
          CROSS JOIN lags l
          LEFT JOIN target b
            ON b.store_nbr = c.store_nbr
           AND b.item_nbr = c.item_nbr
           AND b.date = p.date - l.lag_days * INTERVAL 1 DAY
          GROUP BY ALL
        ), candidates AS (
          SELECT
            *,
            promotion_total_sales / promotion_day_count AS promotion_mean_sales,
            baseline_total / baseline_count AS baseline_mean,
            (promotion_total_sales / promotion_day_count - baseline_total / baseline_count)
              / (baseline_total / baseline_count) AS uplift_ratio
          FROM baselines
          WHERE valid_baseline
            AND baseline_count = promotion_day_count * 4
            AND baseline_total / baseline_count >= ?
        )
        SELECT * FROM candidates
        ORDER BY uplift_ratio DESC, store_nbr, item_nbr, promotion_start
        LIMIT 1
        """,
        [
            config["target_state"],
            config["target_store_type"],
            config["target_family"],
            config["minimum_campaign_days"],
            config["maximum_campaign_days"],
            config["minimum_baseline_mean"],
        ],
    )
    if not winner:
        raise ValueError(f"{PROMOTION_FAMILY}: no eligible candidates")
    start = pd.Timestamp(winner["promotion_start"])
    end = pd.Timestamp(winner["promotion_end"])
    return {
        "store_nbr": int(winner["store_nbr"]),
        "item_nbr": int(winner["item_nbr"]),
        "family": str(winner["family"]),
        "promotion_window": {
            "start": start.date().isoformat(),
            "end": end.date().isoformat(),
        },
        "promotion_day_count": int(winner["promotion_day_count"]),
        "promotion_total_sales": float(winner["promotion_total_sales"]),
        "promotion_mean_sales": float(winner["promotion_mean_sales"]),
        "matched_baseline_lags_days": [7, 14, 21, 28],
        "matched_baseline_observation_count": int(winner["baseline_count"]),
        "matched_baseline_total_sales": float(winner["baseline_total"]),
        "matched_baseline_mean_sales": float(winner["baseline_mean"]),
        "baseline_reference_envelope": {
            "start": (start - pd.Timedelta(days=28)).date().isoformat(),
            "end": (end - pd.Timedelta(days=7)).date().isoformat(),
        },
        "uplift_ratio": float(winner["uplift_ratio"]),
    }


def _duckdb_transaction(config: Mapping[str, Any], connection) -> dict[str, Any]:
    winner = _duckdb_row(
        connection,
        """
        WITH target AS (
          SELECT * FROM joined WHERE state = ? AND store_type = ?
        ), daily_sales AS (
          SELECT store_nbr, family, date, sum(unit_sales) AS sales
          FROM target
          GROUP BY ALL
        ), daily AS (
          SELECT
            s.*,
            CAST(t.transactions AS BIGINT) AS transactions
          FROM daily_sales s
          LEFT JOIN transactions_source t
            ON CAST(t.store_nbr AS INTEGER) = s.store_nbr
           AND CAST(t.date AS DATE) = s.date
        ), eligible_entities AS (
          SELECT store_nbr, family
          FROM daily
          GROUP BY ALL
          HAVING count(DISTINCT date) = ?
             AND count(transactions) = ?
             AND min(transactions) > 0
        ), blocks AS (
          SELECT
            d.store_nbr,
            d.family,
            CAST(floor(date_diff('day', CAST(? AS DATE), d.date) / 14.0) AS INTEGER)
              AS block_index,
            min(d.date) AS window_start,
            max(d.date) AS window_end,
            count(DISTINCT d.date) AS day_count,
            sum(d.sales) AS sales,
            sum(d.transactions) AS transactions
          FROM daily d
          INNER JOIN eligible_entities e USING (store_nbr, family)
          GROUP BY d.store_nbr, d.family, block_index
        ), paired AS (
          SELECT
            *,
            lag(block_index) OVER entity_window AS previous_block,
            lag(window_start) OVER entity_window AS previous_window_start,
            lag(window_end) OVER entity_window AS previous_window_end,
            lag(day_count) OVER entity_window AS previous_day_count,
            lag(sales) OVER entity_window AS previous_sales,
            lag(transactions) OVER entity_window AS previous_transactions
          FROM blocks
          WINDOW entity_window AS (PARTITION BY store_nbr, family ORDER BY block_index)
        ), rates AS (
          SELECT
            *,
            previous_sales / previous_transactions AS previous_rate,
            sales / transactions AS current_rate,
            sales - previous_sales AS sales_delta,
            transactions - previous_transactions AS transaction_delta
          FROM paired
          WHERE block_index - previous_block = 1
            AND day_count = 14
            AND previous_day_count = 14
            AND previous_sales >= ?
        ), deltas AS (
          SELECT *, current_rate - previous_rate AS rate_delta FROM rates
        ), interactions AS (
          SELECT *, transaction_delta * rate_delta AS interaction FROM deltas
        ), contributions AS (
          SELECT
            *,
            transaction_delta * previous_rate + 0.5 * interaction
              AS transaction_contribution,
            previous_transactions * rate_delta + 0.5 * interaction
              AS rate_contribution
          FROM interactions
        ), candidates AS (
          SELECT
            *,
            sales_delta - transaction_contribution - rate_contribution AS residual
          FROM contributions
        )
        SELECT *,
          CASE
            WHEN abs(abs(transaction_contribution) - abs(rate_contribution))
                 <= ? * greatest(abs(sales_delta), 1.0)
              THEN 'mixed'
            WHEN abs(transaction_contribution) > abs(rate_contribution)
              THEN 'transactions'
            ELSE 'sales_per_transaction'
          END AS dominant_driver
        FROM candidates
        ORDER BY abs(sales_delta) DESC, store_nbr, family, window_start
        LIMIT 1
        """,
        [
            config["target_state"],
            config["target_store_type"],
            config["horizon_days"],
            config["horizon_days"],
            config["start_date"].date(),
            config["minimum_previous_sales"],
            config["mixed_driver_fraction"],
        ],
    )
    if not winner:
        raise ValueError(f"{TRANSACTION_FAMILY}: no eligible candidates")
    previous_transactions = float(winner["previous_transactions"])
    current_transactions = float(winner["transactions"])
    if not previous_transactions.is_integer() or not current_transactions.is_integer():
        raise ValueError("aggregated transactions must be integers")
    return {
        "store_nbr": int(winner["store_nbr"]),
        "family": str(winner["family"]),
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
        "sales_delta": float(winner["sales_delta"]),
        "transaction_delta": int(current_transactions - previous_transactions),
        "sales_per_transaction_delta": float(winner["rate_delta"]),
        "interaction_term": float(winner["interaction"]),
        "transaction_contribution": float(winner["transaction_contribution"]),
        "sales_per_transaction_contribution": float(winner["rate_contribution"]),
        "reconstruction_residual": float(winner["residual"]),
        "dominant_driver": str(winner["dominant_driver"]),
    }


def execute_favorita_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    """Run an independent full candidate search in DuckDB SQL."""
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    connection = _duckdb_connection(config, paths)
    try:
        if config["family"] == PROMOTION_FAMILY:
            return _duckdb_promotion(config, connection)
        return _duckdb_transaction(config, connection)
    finally:
        connection.close()


def assert_favorita_answers_match(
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
