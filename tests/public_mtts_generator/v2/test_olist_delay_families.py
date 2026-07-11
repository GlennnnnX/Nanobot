from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.models import OLIST_DELAY_CASCADE_FAMILY
from public_mtts_generator.v2.olist_delay_families import (
    _validated_spec,
    assert_olist_delay_answers_match,
    execute_olist_delay_duckdb,
    execute_olist_delay_pandas,
    olist_delay_candidate_search_metrics,
)
from public_mtts_generator.v2.validation import (
    NoEligibleCandidatesError,
    execute_dual_oracle,
)


TABLES = {
    "customers": "olist_customers_dataset.csv",
    "orders": "olist_orders_dataset.csv",
    "items": "olist_order_items_dataset.csv",
    "payments": "olist_order_payments_dataset.csv",
    "reviews": "olist_order_reviews_dataset.csv",
    "products": "olist_products_dataset.csv",
    "sellers": "olist_sellers_dataset.csv",
    "translation": "product_category_name_translation.csv",
}


def _spec() -> dict[str, object]:
    return {
        "family": OLIST_DELAY_CASCADE_FAMILY,
        "tables": TABLES,
        "customer_state": "ST",
        "start_date": "2017-01-01",
        "stage1_end_date": "2017-12-31",
        "stage2_start_date": "2018-01-01",
        "end_date": "2018-08-31",
        "minimum_stage1_orders": 1,
        "minimum_stage1_value": 1.0,
        "minimum_stage2_orders": 2,
        "minimum_stage2_allocated_payment": 1.0,
        "minimum_stage2_reviewed_orders": 1,
    }


def _order(order_id: str, purchase: str, *, delay_days: int) -> dict[str, object]:
    purchased = pd.Timestamp(purchase)
    estimated = purchased + pd.Timedelta(days=5)
    return {
        "order_id": order_id,
        "customer_id": "C1",
        "order_status": "delivered",
        "order_purchase_timestamp": purchased,
        "order_approved_at": purchased,
        "order_delivered_carrier_date": purchased + pd.Timedelta(days=1),
        "order_delivered_customer_date": estimated
        + pd.Timedelta(days=delay_days),
        "order_estimated_delivery_date": estimated,
    }


def _write_bundle(root: Path) -> None:
    root.mkdir()
    pd.DataFrame(
        [
            {
                "customer_id": "C1",
                "customer_unique_id": "U1",
                "customer_zip_code_prefix": "1",
                "customer_city": "x",
                "customer_state": "ST",
            }
        ]
    ).to_csv(root / TABLES["customers"], index=False)
    pd.DataFrame(
        [
            {
                "product_id": "PA",
                "product_category_name": "cat_a_pt",
            },
            {
                "product_id": "PB",
                "product_category_name": "cat_b_pt",
            },
        ]
    ).to_csv(root / TABLES["products"], index=False)
    pd.DataFrame(
        [
            {
                "product_category_name": "cat_a_pt",
                "product_category_name_english": "cat_a",
            },
            {
                "product_category_name": "cat_b_pt",
                "product_category_name_english": "cat_b",
            },
        ]
    ).to_csv(root / TABLES["translation"], index=False)
    pd.DataFrame(
        [
            {
                "seller_id": "SA",
                "seller_zip_code_prefix": "1",
                "seller_city": "x",
                "seller_state": "SP",
            },
            {
                "seller_id": "SB",
                "seller_zip_code_prefix": "2",
                "seller_city": "y",
                "seller_state": "RJ",
            },
        ]
    ).to_csv(root / TABLES["sellers"], index=False)

    orders: list[dict[str, object]] = []
    items: list[dict[str, object]] = []
    payments: list[dict[str, object]] = []
    reviews: list[dict[str, object]] = []

    def add_order(
        order_id: str,
        purchase: str,
        *,
        delay_days: int,
        product_id: str,
        seller_id: str,
        scope_value: float = 100.0,
        payment_values: list[float] | None = None,
        review_scores: list[int] | None = None,
        add_other_scope: bool = False,
    ) -> None:
        purchased = pd.Timestamp(purchase)
        orders.append(_order(order_id, purchase, delay_days=delay_days))
        items.append(
            {
                "order_id": order_id,
                "order_item_id": 1,
                "product_id": product_id,
                "seller_id": seller_id,
                "shipping_limit_date": purchased + pd.Timedelta(days=2),
                "price": scope_value,
                "freight_value": 0.0,
            }
        )
        if add_other_scope:
            items.append(
                {
                    "order_id": order_id,
                    "order_item_id": 2,
                    "product_id": "PB",
                    "seller_id": "SB",
                    "shipping_limit_date": purchased + pd.Timedelta(days=2),
                    "price": 100.0 - scope_value,
                    "freight_value": 0.0,
                }
            )
        for sequence, value in enumerate(payment_values or [100.0], start=1):
            payments.append(
                {
                    "order_id": order_id,
                    "payment_sequential": sequence,
                    "payment_type": "credit_card",
                    "payment_installments": 1,
                    "payment_value": value,
                }
            )
        for sequence, score in enumerate(review_scores or [], start=1):
            reviews.append(
                {
                    "review_id": f"R-{order_id}-{sequence}",
                    "order_id": order_id,
                    "review_score": score,
                    "review_comment_title": None,
                    "review_comment_message": None,
                    "review_creation_date": purchased + pd.Timedelta(days=11),
                    "review_answer_timestamp": purchased + pd.Timedelta(days=12),
                }
            )

    block_dates = [
        "2017-01-15",
        "2017-03-15",
        "2017-05-15",
        "2017-07-15",
        "2017-09-15",
        "2017-11-15",
    ]
    for index, purchase in enumerate(block_dates):
        add_order(
            f"A{index}",
            purchase,
            delay_days=index,
            product_id="PA",
            seller_id="SA",
        )
        add_order(
            f"B{index}",
            purchase,
            delay_days=0,
            product_id="PB",
            seller_id="SB",
        )

    # January's allocated-payment weights are 80 and 20. Its delay level is 1.
    add_order(
        "JAN-1",
        "2018-01-10",
        delay_days=0,
        product_id="PA",
        seller_id="SA",
        scope_value=40.0,
        payment_values=[100.0, 100.0],
        review_scores=[2, 6],
        add_other_scope=True,
    )
    add_order(
        "JAN-2",
        "2018-01-20",
        delay_days=5,
        product_id="PA",
        seller_id="SA",
        scope_value=20.0,
        review_scores=[4],
        add_other_scope=True,
    )
    # February's delay denominator includes both orders, while its review
    # denominator must exclude the unreviewed 20-payment order.
    add_order(
        "FEB-1",
        "2018-02-10",
        delay_days=0,
        product_id="PA",
        seller_id="SA",
        scope_value=20.0,
        review_scores=[],
        add_other_scope=True,
    )
    add_order(
        "FEB-2",
        "2018-02-20",
        delay_days=5,
        product_id="PA",
        seller_id="SA",
        scope_value=80.0,
        review_scores=[1, 3],
        add_other_scope=True,
    )
    # March is absent. April must not pair with February merely because both
    # are eligible. April-May is a true adjacent pair but has a negative change.
    for month, delay_days, review_score in (
        ("2018-04", 20, 3),
        ("2018-05", 10, 4),
    ):
        for suffix in ("1", "2"):
            add_order(
                f"{month}-{suffix}",
                f"{month}-{10 if suffix == '1' else 20:02d}",
                delay_days=delay_days,
                product_id="PA",
                seller_id="SA",
                scope_value=50.0,
                payment_values=[200.0],
                review_scores=[review_score],
                add_other_scope=True,
            )

    pd.DataFrame(orders).to_csv(root / TABLES["orders"], index=False)
    pd.DataFrame(items).to_csv(root / TABLES["items"], index=False)
    pd.DataFrame(payments).to_csv(root / TABLES["payments"], index=False)
    pd.DataFrame(reviews).to_csv(root / TABLES["reviews"], index=False)


def test_delay_cascade_uses_order_grain_weights_and_true_month_adjacency(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)

    pandas_answer = execute_olist_delay_pandas(_spec(), bundle)
    duckdb_answer = execute_olist_delay_duckdb(_spec(), bundle)
    assert_olist_delay_answers_match(pandas_answer, duckdb_answer)

    assert pandas_answer["selected_seller_state"] == "SP"
    assert pandas_answer["selected_category"] == "cat_a"
    assert pandas_answer["stage1_block_mean_delay_days"] == pytest.approx(
        [0, 1, 2, 3, 4, 5]
    )
    assert pandas_answer["stage1_block_order_counts"] == [1, 1, 1, 1, 1, 1]
    assert pandas_answer["stage1_block_total_values"] == pytest.approx(
        [100, 100, 100, 100, 100, 100]
    )
    assert pandas_answer["stage1_adjacent_changes_days"] == pytest.approx(
        [1, 1, 1, 1, 1]
    )
    assert pandas_answer["stage1_median_change_days"] == pytest.approx(1.0)
    assert pandas_answer["previous_month"] == "2018-01"
    assert pandas_answer["current_month"] == "2018-02"
    assert pandas_answer["previous_weighted_delay_days"] == pytest.approx(1.0)
    assert pandas_answer["current_weighted_delay_days"] == pytest.approx(4.0)
    assert pandas_answer["delay_change_days"] == pytest.approx(3.0)
    assert pandas_answer["previous_weighted_review_score"] == pytest.approx(4.0)
    assert pandas_answer["current_weighted_review_score"] == pytest.approx(2.0)
    assert pandas_answer["review_score_change"] == pytest.approx(-2.0)
    assert pandas_answer["previous_reviewed_order_count"] == 2
    assert pandas_answer["current_reviewed_order_count"] == 1

    assert olist_delay_candidate_search_metrics(_spec(), bundle) == {
        "scanned_entity_count": 2,
        "scanned_window_count": 14,
        "stage1_block_count": 6,
        "stage2_month_count": 8,
        "eligible_candidate_count": 2,
        "stage2_pair_count": 2,
        "stage1_candidate_count": 2,
        "stage1_winner_margin_days": pytest.approx(1.0),
    }


def test_delay_cascade_default_thresholds_and_calendar_contract() -> None:
    spec = _spec()
    for field in (
        "minimum_stage1_orders",
        "minimum_stage1_value",
        "minimum_stage2_orders",
        "minimum_stage2_allocated_payment",
        "minimum_stage2_reviewed_orders",
    ):
        spec.pop(field)
    config = _validated_spec(spec)
    assert config["minimum_stage1_orders"] == 8
    assert config["minimum_stage1_value"] == 500.0
    assert config["minimum_stage2_orders"] == 8
    assert config["minimum_stage2_allocated_payment"] == 500.0
    assert config["minimum_stage2_reviewed_orders"] == 1

    spec["stage2_start_date"] = "2018-01-02"
    with pytest.raises(ValueError, match="first day of a month"):
        _validated_spec(spec)


def test_delay_cascade_requires_an_adjacent_eligible_month_pair(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)
    orders_path = bundle / TABLES["orders"]
    orders = pd.read_csv(orders_path)
    orders = orders[
        ~orders["order_id"].str.startswith(("FEB-", "2018-05-"))
    ]
    orders.to_csv(orders_path, index=False)

    for executor in (execute_olist_delay_pandas, execute_olist_delay_duckdb):
        with pytest.raises(ValueError, match="no adjacent eligible month pairs"):
            executor(_spec(), bundle)

    with pytest.raises(NoEligibleCandidatesError):
        execute_dual_oracle(OLIST_DELAY_CASCADE_FAMILY, _spec(), bundle)


def test_delay_cascade_rejects_non_numeric_review_scores_in_both_oracles(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)
    reviews_path = bundle / TABLES["reviews"]
    reviews = pd.read_csv(reviews_path)
    reviews["review_score"] = reviews["review_score"].astype(object)
    reviews.loc[0, "review_score"] = "not-a-score"
    reviews.to_csv(reviews_path, index=False)

    for executor in (execute_olist_delay_pandas, execute_olist_delay_duckdb):
        with pytest.raises(ValueError, match="review_score must be finite"):
            executor(_spec(), bundle)
