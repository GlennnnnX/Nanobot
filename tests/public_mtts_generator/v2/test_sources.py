from __future__ import annotations

from pathlib import Path

import pandas as pd

from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
)
from public_mtts_generator.v2.sources import FavoritaSource, M5Source


def _partial_baseline_rows(item_nbr: int, start: str) -> list[dict[str, object]]:
    active_dates = pd.date_range(start, periods=3, freq="D")
    rows = [
        {
            "date": date.date().isoformat(),
            "store_nbr": 1,
            "item_nbr": item_nbr,
            "unit_sales": 50.0,
            "onpromotion": "True",
        }
        for date in active_dates
    ]
    rows.extend(
        [
            {
                "date": (active_dates[0] - pd.Timedelta(days=1)).date().isoformat(),
                "store_nbr": 1,
                "item_nbr": item_nbr,
                "unit_sales": 0.0,
                "onpromotion": "False",
            },
            {
                "date": (active_dates[-1] + pd.Timedelta(days=1)).date().isoformat(),
                "store_nbr": 1,
                "item_nbr": item_nbr,
                "unit_sales": 0.0,
                "onpromotion": "False",
            },
        ]
    )
    missing = active_dates[0] - pd.Timedelta(days=28)
    for active_date in active_dates:
        for lag in (7, 14, 21, 28):
            baseline_date = active_date - pd.Timedelta(days=lag)
            if baseline_date == missing:
                continue
            rows.append(
                {
                    "date": baseline_date.date().isoformat(),
                    "store_nbr": 1,
                    "item_nbr": item_nbr,
                    "unit_sales": 10.0,
                    "onpromotion": "False",
                }
            )
    return rows


def test_promotion_context_discovery_rejects_partial_matched_lags(
    tmp_path: Path,
) -> None:
    starts = ("2017-06-01", "2017-06-01", "2017-06-15", "2017-06-15", "2017-07-01")
    train = [
        row
        for item_nbr, start in zip(range(101, 106), starts)
        for row in _partial_baseline_rows(item_nbr, start)
    ]
    pd.DataFrame(train).to_csv(tmp_path / "train.csv", index=False)
    pd.DataFrame(
        [{"item_nbr": item_nbr, "family": "GROCERY I"} for item_nbr in range(101, 106)]
    ).to_csv(tmp_path / "items.csv", index=False)
    pd.DataFrame([{"store_nbr": 1, "state": "Pichincha", "type": "A"}]).to_csv(
        tmp_path / "stores.csv", index=False
    )
    pd.DataFrame([{"date": "2017-06-01", "store_nbr": 1, "transactions": 100}]).to_csv(
        tmp_path / "transactions.csv", index=False
    )

    source = FavoritaSource.load(tmp_path)

    assert source.promotion_contexts() == []
    assert source.cascade_contexts() == [
        {"state": "Pichincha", "store_type": "A"}
    ]


def test_m5_cascade_materialization_keeps_all_departments(tmp_path: Path) -> None:
    root = tmp_path / "m5"
    root.mkdir()
    sales = pd.DataFrame(
        [
            {
                "item_id": "I1",
                "dept_id": "D1",
                "cat_id": "C",
                "store_id": "S1",
                "state_id": "ST",
                "d_1800": 1,
            },
            {
                "item_id": "I2",
                "dept_id": "D2",
                "cat_id": "C",
                "store_id": "S1",
                "state_id": "ST",
                "d_1800": 2,
            },
            {
                "item_id": "I3",
                "dept_id": "D3",
                "cat_id": "C",
                "store_id": "S2",
                "state_id": "ST",
                "d_1800": 3,
            },
        ]
    )
    calendar = pd.DataFrame(
        [{"d": "d_1800", "date": "2020-01-01", "wm_yr_wk": 1000}]
    )
    sales_path = root / "sales_train_validation.csv"
    sales.to_csv(sales_path, index=False)
    calendar.to_csv(root / "calendar.csv", index=False)
    pd.DataFrame(
        [
            {"store_id": store, "item_id": item, "wm_yr_wk": 1000, "sell_price": 1}
            for store, item in (("S1", "I1"), ("S1", "I2"), ("S2", "I3"))
        ]
    ).to_csv(root / "sell_prices.csv", index=False)
    source = M5Source(root=root, sales_path=sales_path, sales=sales, calendar=calendar)

    assert source.cascade_contexts() == [
        {"state_id": "ST", "store_ids": ["S1", "S2"]}
    ]
    output = tmp_path / "m5-bundle"
    source.materialize(
        context={"state_id": "ST", "store_ids": ["S1", "S2"]},
        day_start=1800,
        day_end=1800,
        output_dir=output,
    )
    materialized = pd.read_csv(output / "sales_train_validation.csv")
    assert set(materialized["dept_id"]) == {"D1", "D2", "D3"}
    assert set(materialized["store_id"]) == {"S1", "S2"}


def test_favorita_cascade_materialization_keeps_full_four_table_horizon(
    tmp_path: Path,
) -> None:
    root = tmp_path / "favorita"
    root.mkdir()
    stores = pd.DataFrame(
        [
            {
                "store_nbr": store,
                "state": "Pichincha" if store <= 4 else "Guayas",
                "type": "A" if store <= 4 else "B",
            }
            for store in range(1, 7)
        ]
    )
    items = pd.DataFrame([{"item_nbr": 101, "family": "F1"}])
    train = pd.DataFrame(
        [
            {
                "id": index,
                "date": date,
                "store_nbr": store,
                "item_nbr": 101,
                "unit_sales": 1.0,
                "onpromotion": False,
            }
            for index, (store, date) in enumerate(
                (store, date)
                for store in range(1, 7)
                for date in ("2017-04-24", "2017-08-13")
            )
        ]
    )
    transactions = pd.DataFrame(
        [
            {"date": date, "store_nbr": store, "transactions": 100}
            for store in range(1, 7)
            for date in ("2017-04-24", "2017-08-13")
        ]
    )
    train.to_csv(root / "train.csv", index=False)
    items.to_csv(root / "items.csv", index=False)
    stores.to_csv(root / "stores.csv", index=False)
    transactions.to_csv(root / "transactions.csv", index=False)
    source = FavoritaSource.load(root)

    output = tmp_path / "favorita-bundle"
    roles, selected_stores = source.materialize(
        family=FAVORITA_CASCADE_FAMILY,
        context={"state": "Pichincha", "store_type": "A"},
        output_dir=output,
    )
    assert roles == {
        "train": "train.csv",
        "items": "items.csv",
        "stores": "stores.csv",
        "transactions": "transactions.csv",
    }
    assert len(selected_stores) == 6
    assert pd.read_csv(output / "train.csv")["date"].min() == "2017-04-24"
    assert pd.read_csv(output / "transactions.csv")["date"].min() == "2017-04-24"
