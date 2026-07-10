from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.m5_families import (
    assert_m5_answers_match,
    execute_m5_duckdb,
    execute_m5_pandas,
    m5_candidate_search_metrics,
)
from public_mtts_generator.v2.validation import assert_semantic_table_necessity


SALES_NAME = "sales_train_validation.csv"


def _write_bundle(
    root: Path,
    *,
    sales_rows: list[dict[str, object]],
    prices: list[dict[str, object]],
    weeks: int,
) -> None:
    root.mkdir(parents=True)
    day_count = weeks * 7
    dates = pd.date_range("2020-01-01", periods=day_count, freq="D")
    pd.DataFrame(
        {
            "date": dates.date.astype(str),
            "wm_yr_wk": [100 + offset // 7 for offset in range(day_count)],
            "weekday": dates.day_name(),
            "wday": [offset % 7 + 1 for offset in range(day_count)],
            "month": dates.month,
            "year": dates.year,
            "d": [f"d_{offset + 1}" for offset in range(day_count)],
        }
    ).to_csv(root / "calendar.csv", index=False)
    pd.DataFrame(sales_rows).to_csv(root / SALES_NAME, index=False)
    pd.DataFrame(prices).to_csv(root / "sell_prices.csv", index=False)


def _sales_row(
    item_id: str,
    dept_id: str,
    blocks: list[list[float]],
    *,
    store_id: str = "S1",
) -> dict[str, object]:
    values = [value for block in blocks for value in block]
    row: dict[str, object] = {
        "id": f"{item_id}_{store_id}",
        "item_id": item_id,
        "dept_id": dept_id,
        "cat_id": "C1",
        "store_id": store_id,
        "state_id": "ST",
    }
    row.update({f"d_{index}": value for index, value in enumerate(values, start=1)})
    return row


def _prices(
    item_id: str,
    values: list[float | None],
    *,
    store_id: str = "S1",
) -> list[dict[str, object]]:
    return [
        {
            "store_id": store_id,
            "item_id": item_id,
            "wm_yr_wk": 100 + index,
            "sell_price": value,
        }
        for index, value in enumerate(values)
        if value is not None
    ]


def _spec(
    family: str, *, end_day: int, dept_id: str | None = None
) -> dict[str, object]:
    spec: dict[str, object] = {
        "family": family,
        "tables": {
            "sales": SALES_NAME,
            "calendar": "calendar.csv",
            "prices": "sell_prices.csv",
        },
        "day_start": "d_1",
        "day_end": f"d_{end_day}",
        "store_id": "S1",
    }
    if dept_id is not None:
        spec["dept_id"] = dept_id
    return spec


def test_revenue_extrema_compares_all_adjacent_blocks_and_rejects_missing_price(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "bundle"
    _write_bundle(
        bundle,
        weeks=3,
        sales_rows=[
            _sales_row("A", "D1", [[20.0] * 7, [10.0] * 7, [10.0] * 7]),
            _sales_row(
                "B",
                "D2",
                [[200.0 / 7.0] * 7, [100.0 / 7.0] * 7, [100.0 / 7.0] * 7],
            ),
            # This would win with pct_change=-1, but its non-zero first block has no price.
            _sales_row("Z", "D0", [[30.0] * 7, [0.0] * 7, [0.0] * 7]),
        ],
        prices=[
            *_prices("A", [1.0, 1.0, 1.0]),
            *_prices("B", [1.0, 1.0, 1.0]),
            *_prices("Z", [None, 1.0, 1.0]),
        ],
    )
    spec = _spec("m5_revenue_window_extrema", end_day=21)

    pandas_answer = execute_m5_pandas(spec, bundle)
    duckdb_answer = execute_m5_duckdb(spec, bundle)

    expected = {
        "store_id": "S1",
        "dept_id": "D2",
        "previous_window": {"start": "2020-01-01", "end": "2020-01-07"},
        "current_window": {"start": "2020-01-08", "end": "2020-01-14"},
        "previous_revenue": 200.0,
        "current_revenue": 100.0,
        "revenue_delta": -100.0,
        "pct_change": -0.5,
    }
    assert_m5_answers_match(pandas_answer, expected)
    assert_m5_answers_match(duckdb_answer, expected)
    assert_m5_answers_match(pandas_answer, duckdb_answer)
    assert (
        assert_semantic_table_necessity("m5_revenue_window_extrema", spec, bundle) == 3
    )
    assert m5_candidate_search_metrics(spec, bundle) == {
        "scanned_entity_count": 3,
        "scanned_window_count": 2,
        "eligible_candidate_count": 3,
        "eligible_entity_count": 2,
        "eligible_window_count": 2,
    }


def test_same_store_price_adjusted_uses_fraction_median_and_frozen_tiebreak(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "bundle"
    stable = [[2.0] * 7, [2.0] * 7, [2.0] * 7]
    sales_rows = [
        _sales_row("A", "D1", [[1.0] * 7, [5.0] * 7, [5.0] * 7]),
        _sales_row("B", "D1", [[1.0] * 7, [1.0] * 7, [5.0] * 7]),
        _sales_row("D", "D1", [[1.0] * 7, [100.0] * 7, [100.0] * 7]),
        *[_sales_row(f"C{index}", "D1", stable) for index in range(1, 6)],
    ]
    prices = [
        *_prices("A", [1.0, 1.1, 1.1]),
        *_prices("B", [1.0, 1.0, 1.1]),
        # A sub-threshold price change must not become a treated event or a control.
        *_prices("D", [1.0, 1.01, 1.01]),
    ]
    for index in range(1, 6):
        prices.extend(_prices(f"C{index}", [1.0, 1.0, 1.0]))
    _write_bundle(bundle, weeks=3, sales_rows=sales_rows, prices=prices)
    spec = _spec("m5_same_store_price_adjusted", end_day=21, dept_id="D1")

    pandas_answer = execute_m5_pandas(spec, bundle)
    duckdb_answer = execute_m5_duckdb(spec, bundle)

    # A and B both have adjusted_change_pp=400. A wins the item_id,event_date tie-break.
    expected = {
        "store_id": "S1",
        "dept_id": "D1",
        "treated_item_id": "A",
        "event_date": "2020-01-08",
        "pre_window": {"start": "2020-01-01", "end": "2020-01-07"},
        "post_window": {"start": "2020-01-08", "end": "2020-01-14"},
        "price_before": 1.0,
        "price_after": 1.1,
        "pre_sales": 7.0,
        "post_sales": 35.0,
        "treated_sales_change_fraction": 4.0,
        "control_median_sales_change_fraction": 0.0,
        "adjusted_change_pp": 400.0,
        "eligible_control_count": 6,
    }
    assert_m5_answers_match(pandas_answer, expected)
    assert_m5_answers_match(duckdb_answer, expected)
    assert_m5_answers_match(pandas_answer, duckdb_answer)
    assert (
        assert_semantic_table_necessity("m5_same_store_price_adjusted", spec, bundle)
        == 3
    )
    assert m5_candidate_search_metrics(spec, bundle) == {
        "scanned_entity_count": 8,
        "scanned_window_count": 2,
        "eligible_candidate_count": 2,
        "eligible_entity_count": 2,
        "eligible_window_count": 2,
    }


@pytest.mark.parametrize("executor", [execute_m5_pandas, execute_m5_duckdb])
def test_same_store_price_adjusted_never_borrows_cross_store_controls(
    tmp_path: Path,
    executor,
) -> None:
    bundle = tmp_path / "bundle"
    sales_rows = [_sales_row("A", "D1", [[1.0] * 7, [4.0] * 7])]
    prices = _prices("A", [1.0, 1.1])
    for index in range(1, 5):
        sales_rows.append(_sales_row(f"C{index}", "D1", [[2.0] * 7, [2.0] * 7]))
        prices.extend(_prices(f"C{index}", [1.0, 1.0]))
    for index in range(1, 4):
        sales_rows.append(
            _sales_row(f"X{index}", "D1", [[2.0] * 7, [2.0] * 7], store_id="S2")
        )
        prices.extend(_prices(f"X{index}", [1.0, 1.0], store_id="S2"))
    _write_bundle(bundle, weeks=2, sales_rows=sales_rows, prices=prices)
    spec = _spec("m5_same_store_price_adjusted", end_day=14, dept_id="D1")

    with pytest.raises(ValueError, match="no eligible candidates"):
        executor(spec, bundle)


def test_oracle_comparison_reports_the_exact_mismatching_path() -> None:
    primary = {"entity": "A", "value": 1.0, "window": {"start": "2020-01-01"}}
    oracle = deepcopy(primary)
    oracle["window"]["start"] = "2020-01-02"

    with pytest.raises(AssertionError, match=r"window\.start"):
        assert_m5_answers_match(primary, oracle)
