from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from public_mtts_generator.v2.cascade_families import (
    assert_cascade_answers_match,
)
from public_mtts_generator.v2.models import OLIST_CASCADE_FAMILY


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


def _required_string(spec: Mapping[str, Any], field: str) -> str:
    value = spec.get(field)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be a non-empty string")
    return value


def _validated_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    if str(spec.get("family") or "") != OLIST_CASCADE_FAMILY:
        raise ValueError("not an Olist cascade spec")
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
    if stage2_start != start + pd.DateOffset(years=1):
        raise ValueError("Olist Stage 2 must start one year after context start")
    if start.day != 1 or stage2_start.day != 1:
        raise ValueError("Olist stages must start on the first day of a month")
    if stage1_end != stage2_start - pd.Timedelta(days=1):
        raise ValueError("Olist Stage 1 must end immediately before Stage 2")
    if end != stage2_start + pd.DateOffset(months=8) - pd.Timedelta(days=1):
        raise ValueError("Olist Stage 2 must contain exactly eight calendar months")
    return {
        "family": OLIST_CASCADE_FAMILY,
        "tables": {role: str(tables[role]) for role in TABLE_ROLES},
        "customer_state": _required_string(spec, "customer_state"),
        "start_date": start,
        "stage1_end_date": stage1_end,
        "stage2_start_date": stage2_start,
        "end_date": end,
        "minimum_stage1_orders": int(spec.get("minimum_stage1_orders", 8)),
        "minimum_stage1_value": _finite_float(
            spec.get("minimum_stage1_value", 500.0),
            field="minimum_stage1_value",
        ),
        "minimum_stage2_orders": int(spec.get("minimum_stage2_orders", 10)),
        "minimum_stage2_allocated_payment": _finite_float(
            spec.get("minimum_stage2_allocated_payment", 500.0),
            field="minimum_stage2_allocated_payment",
        ),
        "minimum_late_reviewed_orders": int(
            spec.get("minimum_late_reviewed_orders", 2)
        ),
        "minimum_ontime_reviewed_orders": int(
            spec.get("minimum_ontime_reviewed_orders", 5)
        ),
    }


def _bundle_paths(config: Mapping[str, Any], bundle_dir: Path) -> dict[str, Path]:
    paths = {
        role: bundle_dir / str(config["tables"][role]) for role in TABLE_ROLES
    }
    missing = [f"{role}={path}" for role, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Olist bundle missing files: " + ", ".join(missing))
    return paths


def _unique(frame: pd.DataFrame, columns: list[str], *, table: str) -> None:
    if frame.duplicated(columns).any():
        raise ValueError(f"{table} has duplicate key: {','.join(columns)}")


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
    ][["customer_id", "customer_state"]]
    scoped_orders = orders.merge(
        target_customers, on="customer_id", how="inner", validate="many_to_one"
    )
    scoped_orders = scoped_orders[
        scoped_orders["order_purchase_timestamp"].between(
            config["start_date"], config["end_date"] + pd.Timedelta(days=1),
            inclusive="left",
        )
        & scoped_orders["order_status"].astype(str).eq("delivered")
        & scoped_orders["order_delivered_customer_date"].notna()
        & scoped_orders["order_estimated_delivery_date"].notna()
    ].copy()
    if scoped_orders.empty:
        raise ValueError(f"{OLIST_CASCADE_FAMILY}: no eligible candidates")
    scoped_orders["purchase_date"] = scoped_orders[
        "order_purchase_timestamp"
    ].dt.normalize()
    scoped_orders["late"] = scoped_orders[
        "order_delivered_customer_date"
    ].dt.normalize().gt(scoped_orders["order_estimated_delivery_date"].dt.normalize())

    item_rows = items.merge(
        scoped_orders[["order_id", "purchase_date", "late"]],
        on="order_id",
        how="inner",
        validate="many_to_one",
    )
    item_rows = item_rows.merge(
        products[["product_id", "product_category_name"]],
        on="product_id",
        how="inner",
        validate="many_to_one",
    ).merge(
        translation,
        on="product_category_name",
        how="left",
        validate="many_to_one",
    ).merge(
        sellers[["seller_id", "seller_state"]],
        on="seller_id",
        how="inner",
        validate="many_to_one",
    )
    item_rows["category"] = item_rows["product_category_name_english"].fillna(
        item_rows["product_category_name"]
    ).fillna("<missing>")
    price = pd.to_numeric(item_rows["price"], errors="coerce")
    freight = pd.to_numeric(item_rows["freight_value"], errors="coerce")
    if any(
        values.isna().any()
        or not values.map(math.isfinite).all()
        or values.lt(0).any()
        for values in (price, freight)
    ):
        raise ValueError("Olist price and freight must be finite and non-negative")
    item_rows["item_value"] = price + freight
    scope_orders = item_rows.groupby(
        ["order_id", "purchase_date", "late", "seller_state", "category"],
        as_index=False,
    ).agg(scope_item_value=("item_value", "sum"))
    order_totals = item_rows.groupby("order_id", as_index=False).agg(
        total_order_item_value=("item_value", "sum")
    )
    return scope_orders, order_totals


def _pandas_stage1(
    scope_orders: pd.DataFrame, config: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    stage1 = scope_orders[
        scope_orders["purchase_date"].le(config["stage1_end_date"])
    ].copy()
    stage1["block_index"] = (
        (stage1["purchase_date"].dt.year - config["start_date"].year) * 12
        + stage1["purchase_date"].dt.month
        - config["start_date"].month
    ) // 2
    stage1["late_value"] = stage1["scope_item_value"].where(
        stage1["late"], 0.0
    )
    blocks = stage1.groupby(
        ["seller_state", "category", "block_index"], as_index=False
    ).agg(
        order_count=("order_id", "nunique"),
        total_value=("scope_item_value", "sum"),
        late_value=("late_value", "sum"),
    )
    blocks["late_share_pp"] = 100.0 * blocks["late_value"] / blocks["total_value"]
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
        shares = [float(value) for value in ranked["late_share_pp"]]
        changes = [shares[index] - shares[index - 1] for index in range(1, 6)]
        candidates.append(
            {
                "seller_state": str(seller_state),
                "category": str(category),
                "block_late_shares_pp": shares,
                "adjacent_changes_pp": changes,
                "median_change_pp": float(pd.Series(changes).median()),
            }
        )
    if not candidates:
        raise ValueError(f"{OLIST_CASCADE_FAMILY}: no eligible candidates")
    ranked_candidates = sorted(
        candidates,
        key=lambda row: (
            -row["median_change_pp"],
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
    selected = selected.merge(
        order_totals, on="order_id", how="inner", validate="one_to_one"
    ).merge(
        payment_totals, on="order_id", how="inner", validate="one_to_one"
    ).merge(
        review_means, on="order_id", how="left", validate="one_to_one"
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
    candidates: list[dict[str, Any]] = []
    for purchase_month, group in selected.groupby("purchase_month", sort=True):
        order_count = int(group["order_id"].nunique())
        allocated_payment = float(group["allocated_payment"].sum())
        late_reviewed = group[group["late"] & group["review_score"].notna()]
        ontime_reviewed = group[~group["late"] & group["review_score"].notna()]
        if (
            order_count < config["minimum_stage2_orders"]
            or allocated_payment < config["minimum_stage2_allocated_payment"]
            or late_reviewed["order_id"].nunique()
            < config["minimum_late_reviewed_orders"]
            or ontime_reviewed["order_id"].nunique()
            < config["minimum_ontime_reviewed_orders"]
        ):
            continue
        late_payment = float(
            group.loc[group["late"], "allocated_payment"].sum()
        )
        late_review = float(
            (late_reviewed["allocated_payment"] * late_reviewed["review_score"]).sum()
            / late_reviewed["allocated_payment"].sum()
        )
        ontime_review = float(
            (
                ontime_reviewed["allocated_payment"]
                * ontime_reviewed["review_score"]
            ).sum()
            / ontime_reviewed["allocated_payment"].sum()
        )
        candidates.append(
            {
                "purchase_month": str(purchase_month),
                "order_count": order_count,
                "allocated_payment": allocated_payment,
                "late_payment_share_pp": 100.0 * late_payment / allocated_payment,
                "late_reviewed_order_count": int(
                    late_reviewed["order_id"].nunique()
                ),
                "ontime_reviewed_order_count": int(
                    ontime_reviewed["order_id"].nunique()
                ),
                "late_weighted_review_score": late_review,
                "ontime_weighted_review_score": ontime_review,
                "review_score_gap": late_review - ontime_review,
            }
        )
    if not candidates:
        raise ValueError(f"{OLIST_CASCADE_FAMILY}: no eligible candidates")
    ranked = sorted(
        candidates,
        key=lambda row: (-row["late_payment_share_pp"], row["purchase_month"]),
    )
    return ranked[0], ranked


def _execute_pandas_parts(
    spec: Mapping[str, Any], bundle_dir: Path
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
    stage2, stage2_candidates = _pandas_stage2(
        scope_orders, order_totals, config, paths, stage1
    )
    scanned_entity_count = int(
        scope_orders[
            scope_orders["purchase_date"].le(config["stage1_end_date"])
        ][["seller_state", "category"]]
        .drop_duplicates()
        .shape[0]
    )
    return (
        stage1,
        stage1_candidates,
        stage2,
        stage2_candidates,
        scanned_entity_count,
    )


def execute_olist_pandas(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_spec(spec)
    stage1, _, stage2, _, _ = _execute_pandas_parts(spec, bundle_dir)
    return {
        "customer_state": config["customer_state"],
        "selected_seller_state": stage1["seller_state"],
        "selected_category": stage1["category"],
        "stage1_block_late_shares_pp": stage1["block_late_shares_pp"],
        "stage1_adjacent_changes_pp": stage1["adjacent_changes_pp"],
        "stage1_median_change_pp": stage1["median_change_pp"],
        "selected_month": stage2["purchase_month"],
        "selected_month_order_count": stage2["order_count"],
        "allocated_payment_value": stage2["allocated_payment"],
        "late_payment_share_pp": stage2["late_payment_share_pp"],
        "late_reviewed_order_count": stage2["late_reviewed_order_count"],
        "ontime_reviewed_order_count": stage2["ontime_reviewed_order_count"],
        "late_weighted_review_score": stage2["late_weighted_review_score"],
        "ontime_weighted_review_score": stage2["ontime_weighted_review_score"],
        "review_score_gap": stage2["review_score_gap"],
    }


def _quote_path(path: Path) -> str:
    return str(path).replace("'", "''")


def execute_olist_duckdb(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, Any]:
    config = _validated_spec(spec)
    paths = _bundle_paths(config, bundle_dir)
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("DuckDB is required for the Olist oracle") from exc
    connection = duckdb.connect(":memory:")
    try:
        for role, path in paths.items():
            connection.execute(
                f"CREATE VIEW {role} AS SELECT * FROM "
                f"read_csv_auto('{_quote_path(path)}', header=true)"
            )
        invalid_item_values = connection.execute(
            """
            SELECT count(*) FROM (
              SELECT try_cast(price AS DOUBLE) AS price_value,
                try_cast(freight_value AS DOUBLE) AS freight_value
              FROM items
            )
            WHERE price_value IS NULL OR freight_value IS NULL
              OR NOT isfinite(price_value) OR NOT isfinite(freight_value)
              OR price_value<0 OR freight_value<0
            """
        ).fetchone()[0]
        if invalid_item_values:
            raise ValueError(
                "Olist price and freight must be finite and non-negative"
            )
        cursor = connection.execute(
            """
            WITH delivered AS (
              SELECT o.*,c.customer_state,
                CAST(CAST(o.order_delivered_customer_date AS DATE)
                  > CAST(o.order_estimated_delivery_date AS DATE)
                  AS INTEGER) AS late,
                CAST(o.order_purchase_timestamp AS DATE) AS purchase_date
              FROM orders o INNER JOIN customers c USING(customer_id)
              WHERE c.customer_state=? AND o.order_status='delivered'
                AND o.order_purchase_timestamp>=? AND o.order_purchase_timestamp<?
                AND o.order_delivered_customer_date IS NOT NULL
                AND o.order_estimated_delivery_date IS NOT NULL
            ), item_enriched AS (
              SELECT d.customer_state,d.order_id,d.purchase_date,d.late,
                s.seller_state,
                coalesce(t.product_category_name_english,
                  p.product_category_name,'<missing>') AS category,
                CAST(i.price AS DOUBLE)+CAST(i.freight_value AS DOUBLE) item_value
              FROM delivered d INNER JOIN items i USING(order_id)
              INNER JOIN products p USING(product_id)
              LEFT JOIN translation t USING(product_category_name)
              INNER JOIN sellers s USING(seller_id)
              WHERE i.price>=0 AND i.freight_value>=0
            ), scope_orders AS (
              SELECT customer_state,order_id,purchase_date,late,seller_state,category,
                sum(item_value) scope_item_value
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
                100*sum(scope_item_value*late)/sum(scope_item_value) late_share_pp
              FROM scope_orders WHERE purchase_date<=? GROUP BY ALL
            ), eligible_scopes AS (
              SELECT seller_state,category FROM stage1_blocks GROUP BY ALL
              HAVING count(*)=6 AND min(block_index)=0 AND max(block_index)=5
                AND min(order_count)>=? AND min(total_value)>=?
            ), stage1_paired AS (
              SELECT b.*,
                lag(late_share_pp) OVER scope_window previous_late_share_pp
              FROM stage1_blocks b INNER JOIN eligible_scopes e
                USING(seller_state,category)
              WINDOW scope_window AS (
                PARTITION BY seller_state,category ORDER BY block_index
              )
            ), stage1_scores AS (
              SELECT seller_state,category,
                list(late_share_pp ORDER BY block_index) block_late_shares_pp,
                list(late_share_pp-previous_late_share_pp ORDER BY block_index)
                  FILTER(WHERE previous_late_share_pp IS NOT NULL)
                  adjacent_changes_pp,
                median(late_share_pp-previous_late_share_pp)
                  FILTER(WHERE previous_late_share_pp IS NOT NULL)
                  median_change_pp
              FROM stage1_paired GROUP BY ALL
            ), selected_scope AS (
              SELECT * FROM stage1_scores
              ORDER BY median_change_pp DESC,seller_state,category LIMIT 1
            ), payment_totals AS (
              SELECT order_id,sum(payment_value) payment_value
              FROM payments GROUP BY order_id
            ), review_means AS (
              SELECT order_id,avg(review_score) review_score
              FROM reviews GROUP BY order_id
            ), stage2_rows AS (
              SELECT so.*,pt.payment_value*so.scope_item_value
                  /ot.total_order_item_value allocated_payment,rm.review_score
              FROM scope_orders so INNER JOIN selected_scope ss
                USING(seller_state,category)
              INNER JOIN order_totals ot USING(order_id)
              INNER JOIN payment_totals pt USING(order_id)
              LEFT JOIN review_means rm USING(order_id)
              WHERE so.purchase_date BETWEEN ? AND ?
                AND ot.total_order_item_value>0 AND pt.payment_value>0
            ), monthly AS (
              SELECT strftime(purchase_date,'%Y-%m') purchase_month,
                count(DISTINCT order_id) order_count,
                sum(allocated_payment) allocated_payment,
                100*sum(allocated_payment*late)/sum(allocated_payment)
                  late_payment_share_pp,
                count(DISTINCT order_id) FILTER(
                  WHERE late=1 AND review_score IS NOT NULL
                ) late_reviewed_order_count,
                count(DISTINCT order_id) FILTER(
                  WHERE late=0 AND review_score IS NOT NULL
                ) ontime_reviewed_order_count,
                sum(allocated_payment*review_score) FILTER(
                  WHERE late=1 AND review_score IS NOT NULL
                )/sum(allocated_payment) FILTER(
                  WHERE late=1 AND review_score IS NOT NULL
                ) late_weighted_review_score,
                sum(allocated_payment*review_score) FILTER(
                  WHERE late=0 AND review_score IS NOT NULL
                )/sum(allocated_payment) FILTER(
                  WHERE late=0 AND review_score IS NOT NULL
                ) ontime_weighted_review_score
              FROM stage2_rows GROUP BY purchase_month
            ), eligible_months AS (
              SELECT *,late_weighted_review_score-ontime_weighted_review_score
                review_score_gap
              FROM monthly WHERE order_count>=? AND allocated_payment>=?
                AND late_reviewed_order_count>=?
                AND ontime_reviewed_order_count>=?
            )
            SELECT em.*,ss.* FROM eligible_months em CROSS JOIN selected_scope ss
            ORDER BY late_payment_share_pp DESC,purchase_month LIMIT 1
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
                config["minimum_late_reviewed_orders"],
                config["minimum_ontime_reviewed_orders"],
            ],
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"{OLIST_CASCADE_FAMILY}: no eligible candidates")
        winner = {
            column[0]: value for column, value in zip(cursor.description, row)
        }
    finally:
        connection.close()
    return {
        "customer_state": config["customer_state"],
        "selected_seller_state": str(winner["seller_state"]),
        "selected_category": str(winner["category"]),
        "stage1_block_late_shares_pp": [
            float(value) for value in winner["block_late_shares_pp"]
        ],
        "stage1_adjacent_changes_pp": [
            float(value) for value in winner["adjacent_changes_pp"]
        ],
        "stage1_median_change_pp": float(winner["median_change_pp"]),
        "selected_month": str(winner["purchase_month"]),
        "selected_month_order_count": int(winner["order_count"]),
        "allocated_payment_value": float(winner["allocated_payment"]),
        "late_payment_share_pp": float(winner["late_payment_share_pp"]),
        "late_reviewed_order_count": int(winner["late_reviewed_order_count"]),
        "ontime_reviewed_order_count": int(winner["ontime_reviewed_order_count"]),
        "late_weighted_review_score": float(
            winner["late_weighted_review_score"]
        ),
        "ontime_weighted_review_score": float(
            winner["ontime_weighted_review_score"]
        ),
        "review_score_gap": float(winner["review_score_gap"]),
    }


def olist_candidate_search_metrics(
    spec: Mapping[str, Any], bundle_dir: Path
) -> dict[str, int]:
    _, stage1_candidates, _, stage2_candidates, scanned_entity_count = (
        _execute_pandas_parts(
        spec, bundle_dir
        )
    )
    return {
        "scanned_entity_count": scanned_entity_count,
        "scanned_window_count": 14,
        "eligible_candidate_count": int(len(stage2_candidates)),
        "stage1_candidate_count": int(len(stage1_candidates)),
        "stage2_candidate_count": int(len(stage2_candidates)),
    }


def assert_olist_answers_match(
    primary: Mapping[str, Any], oracle: Mapping[str, Any]
) -> None:
    assert_cascade_answers_match(primary, oracle)
