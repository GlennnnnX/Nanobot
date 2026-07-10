from __future__ import annotations

from pathlib import Path

import pandas as pd

from public_mtts_generator.v2.sources import FavoritaSource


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
