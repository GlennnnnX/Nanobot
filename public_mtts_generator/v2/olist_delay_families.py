from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from public_mtts_generator.v2.cascade_families import (
    assert_cascade_answers_match,
)
from public_mtts_generator.v2.models import OLIST_DELAY_CASCADE_FAMILY


TABLE_ROLES = (
    "customers",
    "orders",
    "items",
    "payments",
    "reviews",
    "products",
    "sellers",
    "translation",
)


def _finite_float(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field} must be finite")
    return result


def _positive_int(value: Any, *, field: str) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if result < 1:
        raise ValueError(f"{field} must be positive")
    return result


def _required_string(spec: Mapping[str, Any], field: str) -> str:
    value = spec.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _validated_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    if str(spec.get("family") or "") != OLIST_DELAY_CASCADE_FAMILY:
        raise ValueError("not an Olist delivery-delay cascade spec")
    tables = spec.get("tables")
    if not isinstance(tables, Mapping):
        raise ValueError("spec.tables must be an object")
    missing = [role for role in TABLE_ROLES if role not in tables]
    if missing:
        raise ValueError(f"spec.tables missing roles: {', '.join(missing)}")

    start = pd.Timestamp(_required_string(spec, "start_date"))
    stage1_end = pd.Timestamp(_required_string(spec, "stage1_end_date"))
    stage2_start = pd.Timestamp(_required_string(spec, "stage2_start_date"))
    end = pd.Timestamp(_required_string(spec, "end_date"))
    if start.day != 1 or stage2_start.day != 1:
        raise ValueError("Olist stages must start on the first day of a month")
    if stage2_start != start + pd.DateOffset(years=1):
        raise ValueError("Olist Stage 2 must start one year after context start")
    if stage1_end != stage2_start - pd.Timedelta(days=1):
        raise ValueError("Olist Stage 1 must end immediately before Stage 2")
    if end != stage2_start + pd.DateOffset(months=8) - pd.Timedelta(days=1):
        raise ValueError("Olist Stage 2 must contain exactly eight calendar months")

    minimum_stage1_value = _finite_float(
        spec.get("minimum_stage1_value", 500.0),
        field="minimum_stage1_value",
    )
    minimum_stage2_allocated_payment = _finite_float(
        spec.get("minimum_stage2_allocated_payment", 500.0),
        field="minimum_stage2_allocated_payment",
    )
    if minimum_stage1_value <= 0:
        raise ValueError("minimum_stage1_value must be positive")
    if minimum_stage2_allocated_payment <= 0:
        raise ValueError("minimum_stage2_allocated_payment must be positive")

    return {
        "family": OLIST_DELAY_CASCADE_FAMILY,
        "tables": {role: str(tables[role]) for role in TABLE_ROLES},
        "customer_state": _required_string(spec, "customer_state"),
        "start_date": start,
        "stage1_end_date": stage1_end,
        "stage2_start_date": stage2_start,
        "end_date": end,
        "minimum_stage1_orders": _positive_int(
            spec.get("minimum_stage1_orders", 8),
            field="minimum_stage1_orders",
        ),
        "minimum_stage1_value": minimum_stage1_value,
        "minimum_stage2_orders": _positive_int(
            spec.get("minimum_stage2_orders", 8),
            field="minimum_stage2_orders",
        ),
        "minimum_stage2_allocated_payment": minimum_stage2_allocated_payment,
        "minimum_stage2_reviewed_orders": _positive_int(
            spec.get("minimum_stage2_reviewed_orders", 1),
            field="minimum_stage2_reviewed_orders",
        ),
    }


def _bundle_paths(config: Mapping[str, Any], bundle_dir: Path) -> dict[str, Path]:
    paths = {
        role: bundle_dir / str(config["tables"][role]) for role in TABLE_ROLES
    }
    missing = [f"{role}={path}" for role, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "Olist delivery-delay bundle missing files: " + ", ".join(missing)
        )
    return paths


def _unique(frame: pd.DataFrame, columns: list[str], *, table: str) -> None:
    if frame.duplicated(columns).any():
        raise ValueError(f"{table} has duplicate key: {','.join(columns)}")


def _validated_nonnegative_series(
    frame: pd.DataFrame,
    column: str,
    *,
    label: str,
) -> pd.Series:
    values = pd.to_numeric(frame[column], errors="coerce")
    if (
        values.isna().any()
        or not values.map(math.isfinite).all()
        or values.lt(0).any()
    ):
        raise ValueError(f"{label} must be finite and non-negative")
    return values.astype(float)


def _pandas_scope_orders(
    config: Mapping[str, Any], paths: Mapping[str, Path]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    customers = pd.read_csv(paths["customers"], dtype=str)
    orders = pd.read_csv(paths["orders"])
    for column in (
        "order_purchase_timestamp",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ):
        orders[column] = pd.to_datetime(orders[column], errors="raise", format="mixed")
    items = pd.read_csv(paths["items"])
    products = pd.read_csv(paths["products"], dtype={"product_id": str})
    sellers = pd.read_csv(paths["sellers"], dtype={"seller_id": str})
    translation = pd.read_csv(paths["translation"], dtype=str)

    _unique(customers, ["customer_id"], table="customers")
    _unique(orders, ["order_id"], table="orders")
    _unique(items, ["order_id", "order_item_id"], table="items")
    _unique(products, ["product_id"], table="products")
    _unique(sellers, ["seller_id"], table="sellers")
    _unique(translation, ["product_category_name"], table="translation")

    target_customers = customers[
        customers["customer_state"].astype(str).eq(config["customer_state"])
    ][["customer_id"]]
    delivered = orders.merge(
        target_customers,
        on="customer_id",
        how="inner",
        validate="many_to_one",
    )
    delivered = delivered[
        delivered["order_purchase_timestamp"].between(
            config["start_date"],
            config["end_date"] + pd.Timedelta(days=1),
            inclusive="left",
        )
        & delivered["order_status"].astype(str).eq("delivered")
        & delivered["order_delivered_customer_date"].notna()
        & delivered["order_estimated_delivery_date"].notna()
    ].copy()
    if delivered.empty:
        raise ValueError(
            f"{OLIST_DELAY_CASCADE_FAMILY}: no eligible stage1 candidates"
        )
    delivered["purchase_date"] = delivered[
        "order_purchase_timestamp"
    ].dt.normalize()
    delivered["delivery_delay_days"] = (
        delivered["order_delivered_customer_date"].dt.normalize()
        - delivered["order_estimated_delivery_date"].dt.normalize()
    ).dt.days.astype(float)

    item_rows = items.merge(
        delivered[["order_id", "purchase_date", "delivery_delay_days"]],
        on="order_id",
        how="inner",
        validate="many_to_one",
    )
    item_rows = (
        item_rows.merge(
            products[["product_id", "product_category_name"]],
            on="product_id",
            how="inner",
            validate="many_to_one",
        )
        .merge(
            translation,
            on="product_category_name",
            how="left",
            validate="many_to_one",
        )
        .merge(
            sellers[["seller_id", "seller_state"]],
            on="seller_id",
            how="inner",
            validate="many_to_one",
        )
    )
    item_rows["category"] = item_rows["product_category_name_english"].fillna(
        item_rows["product_category_name"]
    ).fillna("<missing>")
    item_rows["item_value"] = _validated_nonnegative_series(
        item_rows,
        "price",
        label="Olist price and freight",
    ) + _validated_nonnegative_series(
        item_rows,
        "freight_value",
        label="Olist price and freight",
    )

    scope_orders = item_rows.groupby(
        [
            "order_id",
            "purchase_date",
            "delivery_delay_days",
            "seller_state",
            "category",
        ],
        as_index=False,
    ).agg(scope_item_value=("item_value", "sum"))
    order_totals = item_rows.groupby("order_id", as_index=False).agg(
        total_order_item_value=("item_value", "sum")
    )
    return scope_orders, order_totals


def _pandas_stage1(
    scope_orders: pd.DataFrame,
    config: Mapping[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    stage1 = scope_orders[
        scope_orders["purchase_date"].le(config["stage1_end_date"])
    ].copy()
    stage1["block_index"] = (
        (stage1["purchase_date"].dt.year - config["start_date"].year) * 12
        + stage1["purchase_date"].dt.month
        - config["start_date"].month
    ) // 2
    stage1["weighted_delay"] = (
        stage1["scope_item_value"] * stage1["delivery_delay_days"]
    )
    blocks = stage1.groupby(
        ["seller_state", "category", "block_index"],
        as_index=False,
    ).agg(
        order_count=("order_id", "nunique"),
        total_value=("scope_item_value", "sum"),
        weighted_delay=("weighted_delay", "sum"),
    )
    blocks["mean_delay_days"] = blocks["weighted_delay"] / blocks["total_value"]

    candidates: list[dict[str, Any]] = []
    for (seller_state, category), group in blocks.groupby(
        ["seller_state", "category"], sort=False
    ):
        ranked = group.sort_values("block_index", kind="mergesort")
        if (
            ranked["block_index"].tolist() != list(range(6))
            or not ranked["order_count"].ge(config["minimum_stage1_orders"]).all()
            or not ranked["total_value"].ge(config["minimum_stage1_value"]).all()
        ):
            continue
        levels = [float(value) for value in ranked["mean_delay_days"]]
        changes = [levels[index] - levels[index - 1] for index in range(1, 6)]
        candidates.append(
            {
                "seller_state": str(seller_state),
                "category": str(category),
                "block_order_counts": [
                    int(value) for value in ranked["order_count"]
                ],
                "block_total_values": [
                    float(value) for value in ranked["total_value"]
                ],
                "block_mean_delay_days": levels,
                "adjacent_changes_days": changes,
                "median_change_days": float(pd.Series(changes).median()),
            }
        )
    if not candidates:
        raise ValueError(
            f"{OLIST_DELAY_CASCADE_FAMILY}: no eligible stage1 candidates"
        )
    ranked_candidates = sorted(
        candidates,
        key=lambda row: (
            -row["median_change_days"],
            row["seller_state"],
            row["category"],
        ),
    )
    return ranked_candidates[0], ranked_candidates


def _pandas_stage2(
    scope_orders: pd.DataFrame,
    order_totals: pd.DataFrame,
    config: Mapping[str, Any],
    paths: Mapping[str, Path],
    stage1: Mapping[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payments = pd.read_csv(paths["payments"])
    reviews = pd.read_csv(paths["reviews"])
    _unique(payments, ["order_id", "payment_sequential"], table="payments")
    payments["payment_value"] = _validated_nonnegative_series(
        payments,
        "payment_value",
        label="Olist payment_value",
    )
    review_values = pd.to_numeric(reviews["review_score"], errors="coerce")
    invalid_review = reviews["review_score"].notna() & (
        review_values.isna() | ~review_values.fillna(0).map(math.isfinite)
    )
    if invalid_review.any():
        raise ValueError("Olist review_score must be finite when present")
    reviews = reviews.assign(review_score=review_values)

    payment_totals = payments.groupby("order_id", as_index=False).agg(
        payment_value=("payment_value", "sum")
    )
    review_means = reviews.groupby("order_id", as_index=False).agg(
        review_score=("review_score", "mean")
    )
    selected = scope_orders[
        scope_orders["seller_state"].astype(str).eq(stage1["seller_state"])
        & scope_orders["category"].astype(str).eq(stage1["category"])
        & scope_orders["purchase_date"].between(
            config["stage2_start_date"], config["end_date"]
        )
    ].copy()
    selected = (
        selected.merge(
            order_totals,
            on="order_id",
            how="inner",
            validate="one_to_one",
        )
        .merge(
            payment_totals,
            on="order_id",
            how="inner",
            validate="one_to_one",
        )
        .merge(
            review_means,
            on="order_id",
            how="left",
            validate="one_to_one",
        )
    )
    selected = selected[
        selected["total_order_item_value"].gt(0)
        & selected["payment_value"].gt(0)
    ].copy()
    selected["allocated_payment"] = (
        selected["payment_value"]
        * selected["scope_item_value"]
        / selected["total_order_item_value"]
    )
    selected["purchase_month"] = selected["purchase_date"].dt.strftime("%Y-%m")

    eligible_months: list[dict[str, Any]] = []
    for purchase_month, group in selected.groupby("purchase_month", sort=True):
        order_count = int(group["order_id"].nunique())
        allocated_payment = float(group["allocated_payment"].sum())
        reviewed = group[group["review_score"].notna()]
        reviewed_order_count = int(reviewed["order_id"].nunique())
        if (
            order_count < config["minimum_stage2_orders"]
            or allocated_payment < config["minimum_stage2_allocated_payment"]
            or reviewed_order_count < config["minimum_stage2_reviewed_orders"]
        ):
            continue
        weighted_delay = float(
            (group["allocated_payment"] * group["delivery_delay_days"]).sum()
            / allocated_payment
        )
        reviewed_payment = float(reviewed["allocated_payment"].sum())
        if reviewed_payment <= 0:
            continue
        weighted_review = float(
            (reviewed["allocated_payment"] * reviewed["review_score"]).sum()
            / reviewed_payment
        )
        eligible_months.append(
            {
                "purchase_month": str(purchase_month),
                "order_count": order_count,
                "allocated_payment": allocated_payment,
                "reviewed_order_count": reviewed_order_count,
                "weighted_delay_days": weighted_delay,
                "weighted_review_score": weighted_review,
            }
        )

    pairs: list[dict[str, Any]] = []
    for previous, current in zip(eligible_months, eligible_months[1:]):
        previous_period = pd.Period(previous["purchase_month"], freq="M")
        current_period = pd.Period(current["purchase_month"], freq="M")
        if current_period.ordinal - previous_period.ordinal != 1:
            continue
        pairs.append(
            {
                "previous": previous,
                "current": current,
                "delay_change_days": (
                    current["weighted_delay_days"]
                    - previous["weighted_delay_days"]
                ),
                "review_score_change": (
                    current["weighted_review_score"]
                    - previous["weighted_review_score"]
                ),
            }
        )
    if not pairs:
        raise ValueError(
            f"{OLIST_DELAY_CASCADE_FAMILY}: no adjacent eligible month pairs"
        )
    ranked_pairs = sorted(
        pairs,
        key=lambda row: (
            -row["delay_change_days"],
            row["current"]["purchase_month"],
        ),
    )
    return ranked_pairs[0], ranked_pairs


def _execute_pandas_parts(
    spec: Mapping[str, Any],
    bundle_dir: Path,
) -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    dict[str, Any],
    list[dict[str, Any]],
    int,
]:
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    scope_orders, order_totals = _pandas_scope_orders(config, paths)
    stage1, stage1_candidates = _pandas_stage1(scope_orders, config)
    pair, pairs = _pandas_stage2(
        scope_orders,
        order_totals,
        config,
        paths,
        stage1,
    )
    scanned_entity_count = int(
        scope_orders[
            scope_orders["purchase_date"].le(config["stage1_end_date"])
        ][["seller_state", "category"]]
        .drop_duplicates()
        .shape[0]
    )
    return stage1, stage1_candidates, pair, pairs, scanned_entity_count


def _answer(
    config: Mapping[str, Any],
    stage1: Mapping[str, Any],
    pair: Mapping[str, Any],
) -> dict[str, Any]:
    previous = pair["previous"]
    current = pair["current"]
    return {
        "customer_state": config["customer_state"],
        "selected_seller_state": stage1["seller_state"],
        "selected_category": stage1["category"],
        "stage1_block_order_counts": stage1["block_order_counts"],
        "stage1_block_total_values": stage1["block_total_values"],
        "stage1_block_mean_delay_days": stage1["block_mean_delay_days"],
        "stage1_adjacent_changes_days": stage1["adjacent_changes_days"],
        "stage1_median_change_days": stage1["median_change_days"],
        "previous_month": previous["purchase_month"],
        "current_month": current["purchase_month"],
        "previous_order_count": previous["order_count"],
        "current_order_count": current["order_count"],
        "previous_allocated_payment_value": previous["allocated_payment"],
        "current_allocated_payment_value": current["allocated_payment"],
        "previous_reviewed_order_count": previous["reviewed_order_count"],
        "current_reviewed_order_count": current["reviewed_order_count"],
        "previous_weighted_delay_days": previous["weighted_delay_days"],
        "current_weighted_delay_days": current["weighted_delay_days"],
        "delay_change_days": pair["delay_change_days"],
        "previous_weighted_review_score": previous["weighted_review_score"],
        "current_weighted_review_score": current["weighted_review_score"],
        "review_score_change": pair["review_score_change"],
    }


def execute_olist_delay_pandas(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_spec(spec)
    stage1, _, pair, _, _ = _execute_pandas_parts(spec, bundle_dir)
    return _answer(config, stage1, pair)


def _quote_path(path: Path) -> str:
    return str(path).replace("'", "''")


def _duckdb_assert_unique(
    connection: Any,
    table: str,
    columns: tuple[str, ...],
) -> None:
    column_list = ",".join(columns)
    duplicate = connection.execute(
        f"SELECT 1 FROM {table} GROUP BY {column_list} HAVING count(*)>1 LIMIT 1"
    ).fetchone()
    if duplicate is not None:
        raise ValueError(f"{table} has duplicate key: {column_list}")


def execute_olist_delay_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("DuckDB is required for the Olist delay oracle") from exc

    connection = duckdb.connect(":memory:")
    try:
        for role, path in paths.items():
            connection.execute(
                f"CREATE VIEW {role} AS SELECT * FROM "
                f"read_csv_auto('{_quote_path(path)}', header=true)"
            )
        for table, columns in (
            ("customers", ("customer_id",)),
            ("orders", ("order_id",)),
            ("items", ("order_id", "order_item_id")),
            ("products", ("product_id",)),
            ("sellers", ("seller_id",)),
            ("translation", ("product_category_name",)),
            ("payments", ("order_id", "payment_sequential")),
        ):
            _duckdb_assert_unique(connection, table, columns)

        invalid_item_values = connection.execute(
            """
            SELECT count(*) FROM (
              SELECT try_cast(price AS DOUBLE) price_value,
                try_cast(freight_value AS DOUBLE) freight_value
              FROM items
            )
            WHERE price_value IS NULL OR freight_value IS NULL
              OR NOT isfinite(price_value) OR NOT isfinite(freight_value)
              OR price_value<0 OR freight_value<0
            """
        ).fetchone()[0]
        if invalid_item_values:
            raise ValueError("Olist price and freight must be finite and non-negative")
        invalid_payment_values = connection.execute(
            """
            SELECT count(*) FROM (
              SELECT try_cast(payment_value AS DOUBLE) payment_value
              FROM payments
            )
            WHERE payment_value IS NULL OR NOT isfinite(payment_value)
              OR payment_value<0
            """
        ).fetchone()[0]
        if invalid_payment_values:
            raise ValueError("Olist payment_value must be finite and non-negative")
        invalid_review_values = connection.execute(
            """
            SELECT count(*) FROM (
              SELECT review_score,try_cast(review_score AS DOUBLE) review_value
              FROM reviews
            )
            WHERE review_score IS NOT NULL
              AND (review_value IS NULL OR NOT isfinite(review_value))
            """
        ).fetchone()[0]
        if invalid_review_values:
            raise ValueError("Olist review_score must be finite when present")

        cursor = connection.execute(
            """
            WITH delivered AS (
              SELECT o.order_id,o.order_purchase_timestamp,
                CAST(o.order_purchase_timestamp AS DATE) purchase_date,
                date_diff(
                  'day',
                  CAST(o.order_estimated_delivery_date AS DATE),
                  CAST(o.order_delivered_customer_date AS DATE)
                ) delivery_delay_days
              FROM orders o INNER JOIN customers c USING(customer_id)
              WHERE c.customer_state=? AND o.order_status='delivered'
                AND o.order_purchase_timestamp>=? AND o.order_purchase_timestamp<?
                AND o.order_delivered_customer_date IS NOT NULL
                AND o.order_estimated_delivery_date IS NOT NULL
            ), item_enriched AS (
              SELECT d.order_id,d.purchase_date,d.delivery_delay_days,
                s.seller_state,
                coalesce(
                  t.product_category_name_english,
                  p.product_category_name,
                  '<missing>'
                ) category,
                CAST(i.price AS DOUBLE)+CAST(i.freight_value AS DOUBLE) item_value
              FROM delivered d INNER JOIN items i USING(order_id)
              INNER JOIN products p USING(product_id)
              LEFT JOIN translation t USING(product_category_name)
              INNER JOIN sellers s USING(seller_id)
            ), scope_orders AS (
              SELECT order_id,purchase_date,delivery_delay_days,
                seller_state,category,sum(item_value) scope_item_value
              FROM item_enriched GROUP BY ALL
            ), order_totals AS (
              SELECT order_id,sum(item_value) total_order_item_value
              FROM item_enriched GROUP BY order_id
            ), stage1_blocks AS (
              SELECT seller_state,category,
                CAST(floor(date_diff('month',?::DATE,purchase_date)/2.0)
                  AS INTEGER) block_index,
                count(DISTINCT order_id) order_count,
                sum(scope_item_value) total_value,
                sum(scope_item_value*delivery_delay_days)/sum(scope_item_value)
                  mean_delay_days
              FROM scope_orders WHERE purchase_date<=? GROUP BY ALL
            ), eligible_scopes AS (
              SELECT seller_state,category FROM stage1_blocks GROUP BY ALL
              HAVING count(*)=6 AND min(block_index)=0 AND max(block_index)=5
                AND min(order_count)>=? AND min(total_value)>=?
            ), stage1_paired AS (
              SELECT b.*,
                lag(mean_delay_days) OVER scope_window previous_mean_delay_days
              FROM stage1_blocks b INNER JOIN eligible_scopes e
                USING(seller_state,category)
              WINDOW scope_window AS (
                PARTITION BY seller_state,category ORDER BY block_index
              )
            ), stage1_scores AS (
              SELECT seller_state,category,
                list(order_count ORDER BY block_index)
                  stage1_block_order_counts,
                list(total_value ORDER BY block_index)
                  stage1_block_total_values,
                list(mean_delay_days ORDER BY block_index)
                  block_mean_delay_days,
                list(mean_delay_days-previous_mean_delay_days ORDER BY block_index)
                  FILTER(WHERE previous_mean_delay_days IS NOT NULL)
                  adjacent_changes_days,
                median(mean_delay_days-previous_mean_delay_days)
                  FILTER(WHERE previous_mean_delay_days IS NOT NULL)
                  median_change_days
              FROM stage1_paired GROUP BY ALL
            ), selected_scope AS (
              SELECT * FROM stage1_scores
              ORDER BY median_change_days DESC,seller_state,category LIMIT 1
            ), payment_totals AS (
              SELECT order_id,sum(CAST(payment_value AS DOUBLE)) payment_value
              FROM payments GROUP BY order_id
            ), review_means AS (
              SELECT order_id,avg(try_cast(review_score AS DOUBLE)) review_score
              FROM reviews GROUP BY order_id
            ), stage2_rows AS (
              SELECT so.*,
                pt.payment_value*so.scope_item_value/ot.total_order_item_value
                  allocated_payment,
                rm.review_score
              FROM scope_orders so INNER JOIN selected_scope ss
                USING(seller_state,category)
              INNER JOIN order_totals ot USING(order_id)
              INNER JOIN payment_totals pt USING(order_id)
              LEFT JOIN review_means rm USING(order_id)
              WHERE so.purchase_date BETWEEN ? AND ?
                AND ot.total_order_item_value>0 AND pt.payment_value>0
            ), monthly AS (
              SELECT CAST(date_trunc('month',purchase_date) AS DATE) purchase_month,
                count(DISTINCT order_id) order_count,
                sum(allocated_payment) allocated_payment,
                count(DISTINCT order_id) FILTER(WHERE review_score IS NOT NULL)
                  reviewed_order_count,
                sum(allocated_payment*delivery_delay_days)/sum(allocated_payment)
                  weighted_delay_days,
                sum(allocated_payment*review_score)
                  FILTER(WHERE review_score IS NOT NULL)
                  /sum(allocated_payment) FILTER(WHERE review_score IS NOT NULL)
                  weighted_review_score
              FROM stage2_rows GROUP BY purchase_month
            ), eligible_months AS (
              SELECT * FROM monthly
              WHERE order_count>=? AND allocated_payment>=?
                AND reviewed_order_count>=?
                AND weighted_review_score IS NOT NULL
            ), adjacent_pairs AS (
              SELECT previous.purchase_month previous_month,
                current.purchase_month current_month,
                previous.order_count previous_order_count,
                current.order_count current_order_count,
                previous.allocated_payment previous_allocated_payment,
                current.allocated_payment current_allocated_payment,
                previous.reviewed_order_count previous_reviewed_order_count,
                current.reviewed_order_count current_reviewed_order_count,
                previous.weighted_delay_days previous_weighted_delay_days,
                current.weighted_delay_days current_weighted_delay_days,
                current.weighted_delay_days-previous.weighted_delay_days
                  delay_change_days,
                previous.weighted_review_score previous_weighted_review_score,
                current.weighted_review_score current_weighted_review_score,
                current.weighted_review_score-previous.weighted_review_score
                  review_score_change
              FROM eligible_months previous INNER JOIN eligible_months current
                ON current.purchase_month=previous.purchase_month+INTERVAL 1 MONTH
            ), selected_pair AS (
              SELECT * FROM adjacent_pairs
              ORDER BY delay_change_days DESC,current_month LIMIT 1
            )
            SELECT ss.*,
              sp.previous_month,sp.current_month,
              sp.previous_order_count,sp.current_order_count,
              sp.previous_allocated_payment,sp.current_allocated_payment,
              sp.previous_reviewed_order_count,sp.current_reviewed_order_count,
              sp.previous_weighted_delay_days,sp.current_weighted_delay_days,
              sp.delay_change_days,
              sp.previous_weighted_review_score,sp.current_weighted_review_score,
              sp.review_score_change
            FROM selected_scope ss LEFT JOIN selected_pair sp ON true
            """,
            [
                config["customer_state"],
                config["start_date"],
                config["end_date"] + pd.Timedelta(days=1),
                config["start_date"],
                config["stage1_end_date"],
                config["minimum_stage1_orders"],
                config["minimum_stage1_value"],
                config["stage2_start_date"],
                config["end_date"],
                config["minimum_stage2_orders"],
                config["minimum_stage2_allocated_payment"],
                config["minimum_stage2_reviewed_orders"],
            ],
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(
                f"{OLIST_DELAY_CASCADE_FAMILY}: no eligible stage1 candidates"
            )
        winner = {
            column[0]: value for column, value in zip(cursor.description, row)
        }
        if winner["current_month"] is None:
            raise ValueError(
                f"{OLIST_DELAY_CASCADE_FAMILY}: no adjacent eligible month pairs"
            )
    finally:
        connection.close()

    stage1 = {
        "seller_state": str(winner["seller_state"]),
        "category": str(winner["category"]),
        "block_order_counts": [
            int(value) for value in winner["stage1_block_order_counts"]
        ],
        "block_total_values": [
            float(value) for value in winner["stage1_block_total_values"]
        ],
        "block_mean_delay_days": [
            float(value) for value in winner["block_mean_delay_days"]
        ],
        "adjacent_changes_days": [
            float(value) for value in winner["adjacent_changes_days"]
        ],
        "median_change_days": float(winner["median_change_days"]),
    }
    pair = {
        "previous": {
            "purchase_month": winner["previous_month"].strftime("%Y-%m"),
            "order_count": int(winner["previous_order_count"]),
            "allocated_payment": float(winner["previous_allocated_payment"]),
            "reviewed_order_count": int(winner["previous_reviewed_order_count"]),
            "weighted_delay_days": float(winner["previous_weighted_delay_days"]),
            "weighted_review_score": float(
                winner["previous_weighted_review_score"]
            ),
        },
        "current": {
            "purchase_month": winner["current_month"].strftime("%Y-%m"),
            "order_count": int(winner["current_order_count"]),
            "allocated_payment": float(winner["current_allocated_payment"]),
            "reviewed_order_count": int(winner["current_reviewed_order_count"]),
            "weighted_delay_days": float(winner["current_weighted_delay_days"]),
            "weighted_review_score": float(winner["current_weighted_review_score"]),
        },
        "delay_change_days": float(winner["delay_change_days"]),
        "review_score_change": float(winner["review_score_change"]),
    }
    return _answer(config, stage1, pair)


def olist_delay_candidate_search_metrics(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, int | float]:
    _, stage1_candidates, _, pairs, scanned_entity_count = _execute_pandas_parts(
        spec, bundle_dir
    )
    winner_margin = 0.0
    if len(stage1_candidates) > 1:
        winner_margin = float(
            stage1_candidates[0]["median_change_days"]
            - stage1_candidates[1]["median_change_days"]
        )
    return {
        "scanned_entity_count": scanned_entity_count,
        "scanned_window_count": 14,
        "stage1_block_count": 6,
        "stage2_month_count": 8,
        "eligible_candidate_count": int(len(pairs)),
        "stage2_pair_count": int(len(pairs)),
        "stage1_candidate_count": int(len(stage1_candidates)),
        "stage1_winner_margin_days": winner_margin,
    }


def assert_olist_delay_answers_match(
    primary: Mapping[str, Any], oracle: Mapping[str, Any]
) -> None:
    assert_cascade_answers_match(primary, oracle)
