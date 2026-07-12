from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.artifacts import question_for
from public_mtts_generator.v2.metamorphic import date_shift_bundle
from public_mtts_generator.v2.models import (
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
)
from public_mtts_generator.v2.olist_families import (
    _validated_spec,
    assert_olist_answers_match,
    execute_olist_duckdb,
    execute_olist_pandas,
    olist_candidate_search_metrics,
)
from public_mtts_generator.v2.sources import OlistSource
from public_mtts_generator.v2.validation import (
    assert_leave_one_table_rejected,
    assert_metamorphic_relation,
    assert_semantic_table_necessity,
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
        "family": OLIST_CASCADE_FAMILY,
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
        "minimum_late_reviewed_orders": 1,
        "minimum_ontime_reviewed_orders": 1,
    }


def _order(
    order_id: str,
    purchase: str,
    *,
    late: bool,
) -> dict[str, object]:
    purchased = pd.Timestamp(purchase)
    estimated = purchased + pd.Timedelta(days=5)
    delivered = purchased + pd.Timedelta(days=10 if late else 3)
    return {
        "order_id": order_id,
        "customer_id": "C1",
        "order_status": "delivered",
        "order_purchase_timestamp": purchased,
        "order_approved_at": purchased,
        "order_delivered_carrier_date": purchased + pd.Timedelta(days=1),
        "order_delivered_customer_date": delivered,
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
                "product_name_lenght": 1,
                "product_description_lenght": 1,
                "product_photos_qty": 1,
                "product_weight_g": 1,
                "product_length_cm": 1,
                "product_height_cm": 1,
                "product_width_cm": 1,
            },
            {
                "product_id": "PB",
                "product_category_name": "cat_b_pt",
                "product_name_lenght": 1,
                "product_description_lenght": 1,
                "product_photos_qty": 1,
                "product_weight_g": 1,
                "product_length_cm": 1,
                "product_height_cm": 1,
                "product_width_cm": 1,
            },
        ]
    ).to_csv(root / TABLES["products"], index=False)
    pd.DataFrame(
        [
            {"product_category_name": "cat_a_pt", "product_category_name_english": "cat_a"},
            {"product_category_name": "cat_b_pt", "product_category_name_english": "cat_b"},
        ]
    ).to_csv(root / TABLES["translation"], index=False)
    pd.DataFrame(
        [
            {"seller_id": "SA", "seller_zip_code_prefix": "1", "seller_city": "x", "seller_state": "SP"},
            {"seller_id": "SB", "seller_zip_code_prefix": "2", "seller_city": "y", "seller_state": "RJ"},
        ]
    ).to_csv(root / TABLES["sellers"], index=False)

    block_dates = pd.to_datetime(
        ["2017-01-15", "2017-03-15", "2017-05-15", "2017-07-15", "2017-09-15", "2017-11-15"]
    )
    a_late = [False, False, False, True, True, True]
    b_late = [True, False, True, False, True, False]
    orders: list[dict[str, object]] = []
    items: list[dict[str, object]] = []
    payments: list[dict[str, object]] = []
    reviews: list[dict[str, object]] = []

    def add_scope_order(
        order_id: str,
        purchase: pd.Timestamp,
        *,
        late: bool,
        product_id: str,
        seller_id: str,
    ) -> None:
        orders.append(_order(order_id, purchase.date().isoformat(), late=late))
        items.append(
            {
                "order_id": order_id,
                "order_item_id": 1,
                "product_id": product_id,
                "seller_id": seller_id,
                "shipping_limit_date": purchase + pd.Timedelta(days=2),
                "price": 100.0,
                "freight_value": 0.0,
            }
        )
        payments.append(
            {
                "order_id": order_id,
                "payment_sequential": 1,
                "payment_type": "credit_card",
                "payment_installments": 1,
                "payment_value": 100.0,
            }
        )
        reviews.append(
            {
                "review_id": f"R-{order_id}",
                "order_id": order_id,
                "review_score": 1 if late else 5,
                "review_comment_title": None,
                "review_comment_message": None,
                "review_creation_date": purchase + pd.Timedelta(days=11),
                "review_answer_timestamp": purchase + pd.Timedelta(days=12),
            }
        )

    for index, purchase in enumerate(block_dates):
        add_scope_order(
            f"A{index}", purchase, late=a_late[index], product_id="PA", seller_id="SA"
        )
        add_scope_order(
            f"B{index}", purchase, late=b_late[index], product_id="PB", seller_id="SB"
        )

    def add_stage2_order(
        order_id: str,
        purchase: str,
        *,
        late: bool,
        scope_value: float,
        payment_values: list[float],
        review_scores: list[int],
    ) -> None:
        purchased = pd.Timestamp(purchase)
        orders.append(_order(order_id, purchase, late=late))
        items.extend(
            [
                {
                    "order_id": order_id,
                    "order_item_id": 1,
                    "product_id": "PA",
                    "seller_id": "SA",
                    "shipping_limit_date": purchased + pd.Timedelta(days=2),
                    "price": scope_value,
                    "freight_value": 0.0,
                },
                {
                    "order_id": order_id,
                    "order_item_id": 2,
                    "product_id": "PB",
                    "seller_id": "SB",
                    "shipping_limit_date": purchased + pd.Timedelta(days=2),
                    "price": 100.0 - scope_value,
                    "freight_value": 0.0,
                },
            ]
        )
        for sequence, value in enumerate(payment_values, start=1):
            payments.append(
                {
                    "order_id": order_id,
                    "payment_sequential": sequence,
                    "payment_type": "credit_card",
                    "payment_installments": 1,
                    "payment_value": value,
                }
            )
        for sequence, score in enumerate(review_scores, start=1):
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

    add_stage2_order(
        "JAN-L", "2018-01-10", late=True, scope_value=40.0,
        payment_values=[100.0, 100.0], review_scores=[1, 3]
    )
    add_stage2_order(
        "JAN-O", "2018-01-20", late=False, scope_value=40.0,
        payment_values=[100.0], review_scores=[5]
    )
    add_stage2_order(
        "FEB-L", "2018-02-10", late=True, scope_value=20.0,
        payment_values=[100.0], review_scores=[2]
    )
    add_stage2_order(
        "FEB-O", "2018-02-20", late=False, scope_value=80.0,
        payment_values=[100.0], review_scores=[5]
    )

    pd.DataFrame(orders).to_csv(root / TABLES["orders"], index=False)
    pd.DataFrame(items).to_csv(root / TABLES["items"], index=False)
    pd.DataFrame(payments).to_csv(root / TABLES["payments"], index=False)
    pd.DataFrame(reviews).to_csv(root / TABLES["reviews"], index=False)


def test_olist_cascade_preaggregates_many_to_many_order_children(tmp_path: Path) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)

    pandas_answer = execute_olist_pandas(_spec(), bundle)
    duckdb_answer = execute_olist_duckdb(_spec(), bundle)
    assert_olist_answers_match(pandas_answer, duckdb_answer)

    assert pandas_answer["selected_seller_state"] == "SP"
    assert pandas_answer["selected_category"] == "cat_a"
    assert pandas_answer["selected_month"] == "2018-01"
    assert pandas_answer["late_payment_share_pp"] == pytest.approx(200.0 / 3.0)
    assert pandas_answer["review_score_gap"] == pytest.approx(-3.0)
    assert pandas_answer["selected_month_order_count"] == 2
    assert pandas_answer["late_reviewed_order_count"] == 1
    assert pandas_answer["ontime_reviewed_order_count"] == 1
    assert olist_candidate_search_metrics(_spec(), bundle) == {
        "scanned_entity_count": 2,
        "scanned_window_count": 14,
        "eligible_candidate_count": 2,
        "stage1_candidate_count": 2,
        "stage2_candidate_count": 2,
    }


def test_olist_default_contract_uses_eight_orders_and_month_boundaries() -> None:
    spec = _spec()
    spec.pop("minimum_stage1_orders")
    assert _validated_spec(spec)["minimum_stage1_orders"] == 8

    spec["start_date"] = "2017-01-02"
    spec["stage1_end_date"] = "2018-01-01"
    spec["stage2_start_date"] = "2018-01-02"
    spec["end_date"] = "2018-09-01"
    with pytest.raises(ValueError, match="first day of a month"):
        _validated_spec(spec)


@pytest.mark.parametrize("invalid_value", [-1.0, float("inf")])
def test_olist_oracles_reject_invalid_item_components(
    tmp_path: Path,
    invalid_value: float,
) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)
    items_path = bundle / TABLES["items"]
    items = pd.read_csv(items_path)
    items.loc[0, "freight_value"] = invalid_value
    items.to_csv(items_path, index=False)

    for executor in (execute_olist_pandas, execute_olist_duckdb):
        with pytest.raises(
            ValueError,
            match="price and freight must be finite and non-negative",
        ):
            executor(_spec(), bundle)


def test_delivery_on_estimated_calendar_day_is_not_late(tmp_path: Path) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)
    orders_path = bundle / TABLES["orders"]
    orders = pd.read_csv(orders_path)
    for column in (
        "order_purchase_timestamp",
        "order_approved_at",
        "order_delivered_carrier_date",
        "order_delivered_customer_date",
        "order_estimated_delivery_date",
    ):
        orders[column] = pd.to_datetime(orders[column]).dt.strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    target = orders["order_id"].eq("A3")
    estimated = pd.to_datetime(
        orders.loc[target, "order_estimated_delivery_date"]
    )
    orders.loc[target, "order_delivered_customer_date"] = (
        estimated + pd.Timedelta(hours=18)
    ).dt.strftime("%Y-%m-%d %H:%M:%S")
    orders.to_csv(orders_path, index=False)

    pandas_answer = execute_olist_pandas(_spec(), bundle)
    duckdb_answer = execute_olist_duckdb(_spec(), bundle)
    assert_olist_answers_match(pandas_answer, duckdb_answer)
    assert pandas_answer["stage1_block_late_shares_pp"][3] == pytest.approx(0.0)


def test_olist_source_materializes_all_required_roles_for_state(tmp_path: Path) -> None:
    source_root = tmp_path / "source"
    _write_bundle(source_root)
    source = OlistSource.load(source_root)
    output = tmp_path / "materialized"
    roles = source.materialize(
        context={
            "customer_state": "ST",
            "start_date": "2017-01-01",
            "end_date": "2018-08-31",
        },
        output_dir=output,
    )

    assert roles == TABLES
    assert set(path.name for path in output.iterdir()) == set(TABLES.values())
    assert set(pd.read_csv(output / TABLES["customers"])["customer_state"]) == {
        "ST"
    }


def test_olist_context_pool_is_top_four_states_before_seeded_ranking(
    tmp_path: Path,
) -> None:
    counts = {"SP": 10_000, "RJ": 9_000, "MG": 8_000, "RS": 7_000, "PR": 6_000}
    customers = pd.DataFrame(
        [
            {"customer_id": f"{state}-{index}", "customer_state": state}
            for state, count in counts.items()
            for index in range(count)
        ]
    )
    source = OlistSource(root=tmp_path, customers=customers, orders=pd.DataFrame())

    contexts = source.cascade_contexts()

    assert {row["customer_state"] for row in contexts} == {"SP", "RJ", "MG", "RS"}
    assert "PR" not in {row["customer_state"] for row in contexts}
    delay_contexts = source.cascade_contexts(family=OLIST_DELAY_CASCADE_FAMILY)
    assert {row["customer_state"] for row in delay_contexts} == {
        "SP",
        "RJ",
        "MG",
        "RS",
    }


def test_olist_family_is_wired_through_all_validity_dispatches(tmp_path: Path) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)

    primary, oracle = execute_dual_oracle(OLIST_CASCADE_FAMILY, _spec(), bundle)
    assert_olist_answers_match(primary, oracle)
    assert assert_leave_one_table_rejected(
        OLIST_CASCADE_FAMILY,
        _spec(),
        bundle,
    ) == len(TABLES)
    assert assert_semantic_table_necessity(
        OLIST_CASCADE_FAMILY,
        _spec(),
        bundle,
    ) == len(TABLES)


def test_olist_date_shift_preserves_month_windows_and_oracle_relation(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "olist"
    _write_bundle(bundle)
    shifted_bundle = tmp_path / "shifted"
    date_shift_bundle(bundle, shifted_bundle, dataset="olist", days=365)

    base, _ = execute_dual_oracle(OLIST_CASCADE_FAMILY, _spec(), bundle)
    shifted_context = {
        "customer_state": "ST",
        "start_date": "2018-01-01",
        "end_date": "2019-08-31",
    }
    shifted_spec = {
        **_spec(),
        "start_date": "2018-01-01",
        "stage1_end_date": "2018-12-31",
        "stage2_start_date": "2019-01-01",
        "end_date": "2019-08-31",
    }
    shifted, _ = execute_dual_oracle(
        OLIST_CASCADE_FAMILY,
        shifted_spec,
        shifted_bundle,
    )

    assert shifted["selected_month"] == "2019-01"
    assert_metamorphic_relation(
        OLIST_CASCADE_FAMILY,
        base,
        shifted,
        variant_kind="date_shift",
        date_shift_days=365,
    )
    question = question_for(OLIST_CASCADE_FAMILY, shifted_context)
    assert "2018-01-01 through 2019-08-31" in question
