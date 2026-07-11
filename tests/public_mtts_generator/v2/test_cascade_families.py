from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.cascade_families import (
    assert_cascade_answers_match,
    cascade_candidate_search_metrics,
    execute_cascade_duckdb,
    execute_cascade_pandas,
)
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
)
from public_mtts_generator.v2.validation import (
    assert_leave_one_table_rejected,
    assert_metamorphic_relation,
    assert_semantic_table_necessity,
    execute_dual_oracle,
)


def test_m5_recovery_date_shifts_with_metamorphic_calendar() -> None:
    base = {
        "event_date": "2020-03-04",
        "recovery_date": "2020-03-16",
        "adjusted_cumulative_effect_pp": -20.0,
    }
    shifted = {
        "event_date": "2021-03-03",
        "recovery_date": "2021-03-15",
        "adjusted_cumulative_effect_pp": -20.0,
    }
    assert_metamorphic_relation(
        M5_CASCADE_FAMILY,
        base,
        shifted,
        variant_kind="date_shift",
        date_shift_days=364,
    )


def _write_m5_bundle(root: Path) -> None:
    root.mkdir()
    dates = pd.date_range("2020-01-01", periods=112, freq="D")
    pd.DataFrame(
        {
            "d": [f"d_{day}" for day in range(1, 113)],
            "date": dates.strftime("%Y-%m-%d"),
            "wm_yr_wk": [1000 + offset // 7 for offset in range(112)],
            "day_number": range(1, 113),
        }
    ).to_csv(root / "calendar.csv", index=False)

    items = [
        ("D1_T", "D1", "S1"),
        *((f"D1_C{index}", "D1", "S1") for index in range(1, 6)),
        ("D2_T", "D2", "S1"),
        *((f"D2_C{index}", "D2", "S1") for index in range(1, 6)),
        ("D3_T", "D3", "S2"),
        *((f"D3_C{index}", "D3", "S2") for index in range(1, 6)),
    ]
    stage1_totals = {
        "D1": [1000.0, 800.0, 600.0, 500.0],
        "D2": [1000.0, 950.0, 900.0, 850.0],
        "D3": [1000.0, 980.0, 960.0, 940.0],
    }
    sales_rows: list[dict[str, object]] = []
    for item_id, dept_id, store_id in items:
        units: list[float] = []
        for total in stage1_totals[dept_id]:
            units.extend([total / (14 * 6)] * 14)
        for week in range(8):
            value = 10.0
            if item_id == "D2_T" and week > 0:
                value = 100.0
            if item_id == "D3_T" and week > 0:
                value = 200.0
            units.extend([value] * 7)
        if item_id == "D1_T":
            units[63:69] = [5.0] * 6
        sales_rows.append(
            {
                "item_id": item_id,
                "dept_id": dept_id,
                "cat_id": "CAT",
                "store_id": store_id,
                "state_id": "ST",
                **{f"d_{day}": units[day - 1] for day in range(1, 113)},
            }
        )
    pd.DataFrame(sales_rows).to_csv(
        root / "sales_train_validation.csv", index=False
    )

    prices = []
    for item_id, _, store_id in items:
        for week in range(16):
            price = 1.0
            if item_id == "D1_T" and week >= 9:
                price = 1.2
            if item_id == "D2_T" and week >= 9:
                price = 2.0
            if item_id == "D3_T" and week >= 9:
                price = 3.0
            prices.append(
                {
                    "store_id": store_id,
                    "item_id": item_id,
                    "wm_yr_wk": 1000 + week,
                    "sell_price": price,
                }
            )
    pd.DataFrame(prices).to_csv(root / "sell_prices.csv", index=False)


def _m5_spec() -> dict[str, object]:
    return {
        "family": M5_CASCADE_FAMILY,
        "tables": {
            "sales": "sales_train_validation.csv",
            "calendar": "calendar.csv",
            "prices": "sell_prices.csv",
        },
        "day_start": "d_1",
        "day_end": "d_112",
        "stage1_day_end": "d_56",
        "stage2_day_start": "d_57",
        "candidate_store_ids": ["S1", "S2"],
        "minimum_stage1_previous_revenue": 200.0,
        "minimum_price_change_fraction": 0.02,
        "minimum_baseline_sales": 7.0,
        "minimum_controls": 5,
        "recovery_rolling_days": 7,
        "maximum_recovery_days": 28,
    }


def test_m5_cascade_restricts_price_search_to_stage1_department(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "m5"
    _write_m5_bundle(bundle)

    pandas_answer = execute_cascade_pandas(_m5_spec(), bundle)
    duckdb_answer = execute_cascade_duckdb(_m5_spec(), bundle)
    assert_cascade_answers_match(pandas_answer, duckdb_answer)

    assert pandas_answer["selected_dept_id"] == "D1"
    assert pandas_answer["selected_store_id"] == "S1"
    assert pandas_answer["treated_item_id"] == "D1_T"
    assert pandas_answer["event_date"] == "2020-03-04"
    assert pandas_answer["recovery_date"] == "2020-03-16"
    assert pandas_answer["stage1_block_changes"] == pytest.approx(
        [-0.2, -0.25, -1.0 / 6.0]
    )
    assert pandas_answer["stage1_median_change"] == pytest.approx(-0.2)
    assert pandas_answer["adjusted_cumulative_effect_pp"] == pytest.approx(
        -300.0 / 13.0
    )
    primary, oracle = execute_dual_oracle(M5_CASCADE_FAMILY, _m5_spec(), bundle)
    assert_cascade_answers_match(primary, oracle)
    assert cascade_candidate_search_metrics(_m5_spec(), bundle) == {
        "scanned_entity_count": 18,
        "scanned_window_count": 10,
        "eligible_candidate_count": 1,
        "stage1_candidate_count": 3,
        "stage2_candidate_count": 1,
    }
    assert assert_leave_one_table_rejected(M5_CASCADE_FAMILY, _m5_spec(), bundle) == 3
    assert assert_semantic_table_necessity(M5_CASCADE_FAMILY, _m5_spec(), bundle) == 3


def _campaign_rows(
    *,
    item_nbr: int,
    start: str,
    promotion_sales: float,
    lag_baselines: dict[int, float],
) -> list[dict[str, object]]:
    active_dates = pd.date_range(start, periods=3, freq="D")
    by_date: dict[str, dict[str, object]] = {}

    def add(date: pd.Timestamp, sales: float, promoted: bool) -> None:
        key = date.date().isoformat()
        by_date[key] = {
            "date": key,
            "store_nbr": 1,
            "item_nbr": item_nbr,
            "unit_sales": sales,
            "onpromotion": str(promoted),
        }

    add(active_dates[0] - pd.Timedelta(days=1), 10.0, False)
    add(active_dates[-1] + pd.Timedelta(days=1), 10.0, False)
    for active_date in active_dates:
        add(active_date, promotion_sales, True)
        for lag, baseline in lag_baselines.items():
            add(active_date - pd.Timedelta(days=lag), baseline, False)
    return list(by_date.values())


def _write_favorita_bundle(root: Path) -> None:
    root.mkdir()
    stage2_dates = pd.date_range("2020-02-26", periods=56, freq="D")
    train = [
        *_campaign_rows(
            item_nbr=101,
            start="2020-02-10",
            promotion_sales=30.0,
            lag_baselines={7: 10.0, 14: 10.0, 21: 10.0, 28: 10.0},
        ),
        *_campaign_rows(
            item_nbr=102,
            start="2020-02-15",
            promotion_sales=60.0,
            lag_baselines={7: 12.0, 14: 12.0, 21: 12.0, 28: 40.0},
        ),
    ]
    for offset, date in enumerate(stage2_dates):
        block = offset // 14
        train.extend(
            [
                {
                    "date": date.date().isoformat(),
                    "store_nbr": 1,
                    "item_nbr": 101,
                    "unit_sales": [10.0, 20.0, 30.0, 40.0][block],
                    "onpromotion": "False",
                },
                {
                    "date": date.date().isoformat(),
                    "store_nbr": 1,
                    "item_nbr": 102,
                    "unit_sales": [10.0, 100.0, 10.0, 100.0][block],
                    "onpromotion": "False",
                },
            ]
        )
    pd.DataFrame(train).sort_values(["date", "item_nbr"]).to_csv(
        root / "train.csv", index=False
    )
    pd.DataFrame(
        [
            {"item_nbr": 101, "family": "F1", "class": 1, "perishable": 0},
            {"item_nbr": 102, "family": "F2", "class": 2, "perishable": 0},
        ]
    ).to_csv(root / "items.csv", index=False)
    pd.DataFrame(
        [
            {
                "store_nbr": 1,
                "city": "Quito",
                "state": "Pichincha",
                "type": "A",
                "cluster": 1,
            }
        ]
    ).to_csv(root / "stores.csv", index=False)
    pd.DataFrame(
        [
            {
                "date": date.date().isoformat(),
                "store_nbr": 1,
                "transactions": 100,
            }
            for date in stage2_dates
        ]
    ).to_csv(root / "transactions.csv", index=False)


def _favorita_spec() -> dict[str, object]:
    return {
        "family": FAVORITA_CASCADE_FAMILY,
        "tables": {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
            "transactions": "transactions.csv",
        },
        "start_date": "2020-01-01",
        "end_date": "2020-04-21",
        "stage1_campaign_start": "2020-01-29",
        "stage1_campaign_end": "2020-02-25",
        "stage2_start": "2020-02-26",
        "target_state": "Pichincha",
        "target_store_type": "A",
        "matched_baseline_lags_days": [7, 14, 21, 28],
        "minimum_campaign_days": 3,
        "maximum_campaign_days": 7,
        "minimum_lag_baseline_mean": 10.0,
        "minimum_previous_sales": 100.0,
        "mixed_driver_fraction": 0.01,
    }


def test_favorita_cascade_uses_robust_campaign_and_dependent_family_scope(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "favorita"
    _write_favorita_bundle(bundle)

    pandas_answer = execute_cascade_pandas(_favorita_spec(), bundle)
    duckdb_answer = execute_cascade_duckdb(_favorita_spec(), bundle)
    assert_cascade_answers_match(pandas_answer, duckdb_answer)

    assert pandas_answer["item_nbr"] == 101
    assert pandas_answer["family"] == "F1"
    assert pandas_answer["promotion_window"] == {
        "start": "2020-02-10",
        "end": "2020-02-12",
    }
    assert pandas_answer["robust_uplift_ratio"] == pytest.approx(2.0)
    assert pandas_answer["current_window"] == {
        "start": "2020-03-11",
        "end": "2020-03-24",
    }
    assert pandas_answer["sales_delta"] == pytest.approx(140.0)
    assert pandas_answer["dominant_driver"] == "sales_per_transaction"
    primary, oracle = execute_dual_oracle(
        FAVORITA_CASCADE_FAMILY, _favorita_spec(), bundle
    )
    assert_cascade_answers_match(primary, oracle)
    assert cascade_candidate_search_metrics(_favorita_spec(), bundle) == {
        "scanned_entity_count": 2,
        "scanned_window_count": 5,
        "eligible_candidate_count": 3,
        "stage1_candidate_count": 2,
        "stage2_candidate_count": 3,
    }
    assert (
        assert_leave_one_table_rejected(
            FAVORITA_CASCADE_FAMILY, _favorita_spec(), bundle
        )
        == 4
    )
    assert (
        assert_semantic_table_necessity(
            FAVORITA_CASCADE_FAMILY, _favorita_spec(), bundle
        )
        == 4
    )


def test_favorita_cascade_pandas_is_invariant_to_train_row_order(
    tmp_path: Path,
) -> None:
    base = tmp_path / "base"
    shuffled = tmp_path / "shuffled"
    _write_favorita_bundle(base)
    shutil.copytree(base, shuffled)
    train = pd.read_csv(shuffled / "train.csv")
    train.sample(frac=1.0, random_state=7).to_csv(
        shuffled / "train.csv", index=False
    )

    expected = execute_cascade_pandas(_favorita_spec(), base)
    observed = execute_cascade_pandas(_favorita_spec(), shuffled)
    assert_cascade_answers_match(expected, observed)
