from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.favorita_families import (
    PROMOTION_FAMILY,
    TRANSACTION_FAMILY,
    assert_favorita_answers_match,
    execute_favorita_duckdb,
    execute_favorita_pandas,
    favorita_candidate_search_metrics,
)
from public_mtts_generator.v2.validation import assert_semantic_table_necessity


def _write_bundle(
    root: Path,
    *,
    train: list[dict[str, object]],
    items: list[dict[str, object]],
    stores: list[dict[str, object]],
    transactions: list[dict[str, object]] | None = None,
) -> None:
    root.mkdir(parents=True)
    train_frame = pd.DataFrame(train)
    train_frame.insert(0, "id", range(1, len(train_frame) + 1))
    train_frame.to_csv(root / "train.csv", index=False)
    pd.DataFrame(items).to_csv(root / "items.csv", index=False)
    pd.DataFrame(stores).to_csv(root / "stores.csv", index=False)
    if transactions is not None:
        pd.DataFrame(transactions).to_csv(root / "transactions.csv", index=False)


def _promotion_rows(
    *,
    store_nbr: int,
    item_nbr: int,
    promotion_sales: float,
    baseline_sales: float = 10.0,
    invalid_post_boundary: bool = False,
) -> list[dict[str, object]]:
    start = pd.Timestamp("2020-02-01")
    active_dates = pd.date_range(start, periods=3, freq="D")
    rows = [
        {
            "date": date.date().isoformat(),
            "store_nbr": store_nbr,
            "item_nbr": item_nbr,
            "unit_sales": promotion_sales,
            "onpromotion": "True",
        }
        for date in active_dates
    ]
    rows.extend(
        [
            {
                "date": "2020-01-31",
                "store_nbr": store_nbr,
                "item_nbr": item_nbr,
                "unit_sales": 0.0,
                "onpromotion": "False",
            },
            {
                "date": "2020-02-04",
                "store_nbr": store_nbr,
                "item_nbr": item_nbr,
                "unit_sales": -1.0 if invalid_post_boundary else 0.0,
                "onpromotion": "False",
            },
        ]
    )
    for active_date in active_dates:
        for lag in (7, 14, 21, 28):
            rows.append(
                {
                    "date": (active_date - pd.Timedelta(days=lag)).date().isoformat(),
                    "store_nbr": store_nbr,
                    "item_nbr": item_nbr,
                    "unit_sales": baseline_sales,
                    "onpromotion": "False",
                }
            )
    return rows


def _promotion_spec() -> dict[str, object]:
    return {
        "family": PROMOTION_FAMILY,
        "tables": {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
        },
        "start_date": "2020-01-01",
        "end_date": "2020-02-10",
        "target_state": "Pichincha",
        "target_store_type": "A",
        "target_family": "GROCERY I",
    }


def test_promotion_lift_uses_contiguous_campaigns_matched_lags_and_tiebreak(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "bundle"
    train = [
        *_promotion_rows(store_nbr=1, item_nbr=101, promotion_sales=50.0),
        # Same ratio as 101; item_nbr breaks the tie.
        *_promotion_rows(store_nbr=1, item_nbr=102, promotion_sales=50.0),
        # Higher apparent ratio, but the post boundary is negative and therefore invalid.
        *_promotion_rows(
            store_nbr=1,
            item_nbr=103,
            promotion_sales=100.0,
            invalid_post_boundary=True,
        ),
        # Distractor store outside the requested state/type.
        *_promotion_rows(store_nbr=2, item_nbr=104, promotion_sales=200.0),
    ]
    _write_bundle(
        bundle,
        train=train,
        items=[
            {"item_nbr": item, "family": "GROCERY I", "class": 1, "perishable": 0}
            for item in (101, 102, 103, 104)
        ],
        stores=[
            {
                "store_nbr": 1,
                "city": "Quito",
                "state": "Pichincha",
                "type": "A",
                "cluster": 1,
            },
            {
                "store_nbr": 2,
                "city": "Other",
                "state": "Guayas",
                "type": "B",
                "cluster": 2,
            },
        ],
    )
    spec = _promotion_spec()

    pandas_answer = execute_favorita_pandas(spec, bundle)
    duckdb_answer = execute_favorita_duckdb(spec, bundle)

    expected = {
        "store_nbr": 1,
        "item_nbr": 101,
        "family": "GROCERY I",
        "promotion_window": {"start": "2020-02-01", "end": "2020-02-03"},
        "promotion_day_count": 3,
        "promotion_total_sales": 150.0,
        "promotion_mean_sales": 50.0,
        "matched_baseline_lags_days": [7, 14, 21, 28],
        "matched_baseline_observation_count": 12,
        "matched_baseline_total_sales": 120.0,
        "matched_baseline_mean_sales": 10.0,
        "baseline_reference_envelope": {
            "start": "2020-01-04",
            "end": "2020-01-27",
        },
        "uplift_ratio": 4.0,
    }
    assert_favorita_answers_match(pandas_answer, expected)
    assert_favorita_answers_match(duckdb_answer, expected)
    assert_favorita_answers_match(pandas_answer, duckdb_answer)
    assert assert_semantic_table_necessity(PROMOTION_FAMILY, spec, bundle) == 3
    assert favorita_candidate_search_metrics(spec, bundle) == {
        "scanned_entity_count": 3,
        "scanned_window_count": 1,
        "eligible_candidate_count": 2,
        "eligible_entity_count": 2,
        "eligible_window_count": 1,
    }


def _transaction_spec() -> dict[str, object]:
    return {
        "family": TRANSACTION_FAMILY,
        "tables": {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
            "transactions": "transactions.csv",
        },
        "start_date": "2020-01-01",
        "end_date": "2020-02-11",
        "target_state": "Pichincha",
        "target_store_type": "A",
    }


def test_transaction_shapley_aggregates_transactions_once_and_scores_driver(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "bundle"
    dates = pd.date_range("2020-01-01", periods=42, freq="D")
    train: list[dict[str, object]] = []
    transactions: list[dict[str, object]] = []
    for store_nbr in (1, 2, 3):
        for offset, date in enumerate(dates):
            block = offset // 14
            if store_nbr == 1:
                item_sales = (10.0, 10.0) if block == 0 else (30.0, 10.0)
                transaction_count = 100
            elif store_nbr == 2:
                item_sales = (10.0, 10.0) if block == 0 else (30.0, 10.0)
                transaction_count = 50 if block == 0 else 100
            else:
                item_sales = (100.0, 100.0) if block == 0 else (500.0, 500.0)
                transaction_count = 100
            for item_nbr, unit_sales in zip((201, 202), item_sales):
                train.append(
                    {
                        "date": date.date().isoformat(),
                        "store_nbr": store_nbr,
                        "item_nbr": item_nbr,
                        "unit_sales": unit_sales,
                        "onpromotion": "False",
                    }
                )
            # A low-sales second family verifies eligibility is applied per store-family.
            train.append(
                {
                    "date": date.date().isoformat(),
                    "store_nbr": store_nbr,
                    "item_nbr": 203,
                    "unit_sales": 1.0,
                    "onpromotion": "False",
                }
            )
            transactions.append(
                {
                    "date": date.date().isoformat(),
                    "store_nbr": store_nbr,
                    "transactions": transaction_count,
                }
            )
    _write_bundle(
        bundle,
        train=train,
        items=[
            {"item_nbr": 201, "family": "F1", "class": 1, "perishable": 0},
            {"item_nbr": 202, "family": "F1", "class": 1, "perishable": 0},
            {"item_nbr": 203, "family": "F2", "class": 1, "perishable": 0},
        ],
        stores=[
            {
                "store_nbr": 1,
                "city": "Quito",
                "state": "Pichincha",
                "type": "A",
                "cluster": 1,
            },
            {
                "store_nbr": 2,
                "city": "Quito",
                "state": "Pichincha",
                "type": "A",
                "cluster": 1,
            },
            {
                "store_nbr": 3,
                "city": "Other",
                "state": "Guayas",
                "type": "B",
                "cluster": 2,
            },
        ],
        transactions=transactions,
    )
    spec = _transaction_spec()

    pandas_answer = execute_favorita_pandas(spec, bundle)
    duckdb_answer = execute_favorita_duckdb(spec, bundle)

    expected = {
        "store_nbr": 1,
        "family": "F1",
        "previous_window": {"start": "2020-01-01", "end": "2020-01-14"},
        "current_window": {"start": "2020-01-15", "end": "2020-01-28"},
        "previous_sales": 280.0,
        "current_sales": 560.0,
        "previous_transactions": 1400,
        "current_transactions": 1400,
        "previous_sales_per_transaction": 0.2,
        "current_sales_per_transaction": 0.4,
        "sales_delta": 280.0,
        "transaction_delta": 0,
        "sales_per_transaction_delta": 0.2,
        "interaction_term": 0.0,
        "transaction_contribution": 0.0,
        "sales_per_transaction_contribution": 280.0,
        "reconstruction_residual": 0.0,
        "dominant_driver": "sales_per_transaction",
    }
    assert_favorita_answers_match(pandas_answer, expected)
    assert_favorita_answers_match(duckdb_answer, expected)
    assert_favorita_answers_match(pandas_answer, duckdb_answer)
    assert assert_semantic_table_necessity(TRANSACTION_FAMILY, spec, bundle) == 4
    assert favorita_candidate_search_metrics(spec, bundle) == {
        "scanned_entity_count": 4,
        "scanned_window_count": 2,
        "eligible_candidate_count": 4,
        "eligible_entity_count": 2,
        "eligible_window_count": 2,
    }


@pytest.mark.parametrize("executor", [execute_favorita_pandas, execute_favorita_duckdb])
def test_transaction_requires_every_daily_transaction_observation(
    tmp_path: Path,
    executor,
) -> None:
    bundle = tmp_path / executor.__name__
    dates = pd.date_range("2020-01-01", periods=42, freq="D")
    train = [
        {
            "date": date.date().isoformat(),
            "store_nbr": 1,
            "item_nbr": 201,
            "unit_sales": 10.0,
            "onpromotion": "False",
        }
        for date in dates
    ]
    transactions = [
        {
            "date": date.date().isoformat(),
            "store_nbr": 1,
            "transactions": 100,
        }
        for date in dates
        if date != dates[20]
    ]
    _write_bundle(
        bundle,
        train=train,
        items=[{"item_nbr": 201, "family": "F1", "class": 1, "perishable": 0}],
        stores=[
            {
                "store_nbr": 1,
                "city": "Quito",
                "state": "Pichincha",
                "type": "A",
                "cluster": 1,
            }
        ],
        transactions=transactions,
    )

    with pytest.raises(ValueError, match="no eligible candidates"):
        executor(_transaction_spec(), bundle)


def test_favorita_oracle_comparison_reports_nested_path() -> None:
    primary = {"store_nbr": 1, "window": {"start": "2020-01-01"}}
    oracle = deepcopy(primary)
    oracle["window"]["start"] = "2020-01-02"

    with pytest.raises(AssertionError, match=r"window\.start"):
        assert_favorita_answers_match(primary, oracle)
