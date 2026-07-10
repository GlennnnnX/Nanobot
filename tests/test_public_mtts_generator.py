from __future__ import annotations

import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.scripts.build_pool import build_pool


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(rows[0])
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(str(row.get(column, "")) for column in columns))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _schema_node_at_path(schema: dict[str, object], path: str) -> dict[str, object]:
    current = schema
    for part in path.split("."):
        assert current["type"] == "object"
        assert part in current["required"]
        current = current["properties"][part]
    return current


def _assert_schema_requires_nested_value(schema: dict[str, object], value: object) -> None:
    if isinstance(value, dict):
        assert schema["type"] == "object"
        assert set(schema["required"]) == set(value)
        assert schema["additionalProperties"] is False
        properties = schema["properties"]
        for key, child in value.items():
            _assert_schema_requires_nested_value(properties[key], child)
    elif isinstance(value, list) and value:
        assert schema["type"] == "array"
        _assert_schema_requires_nested_value(schema["items"], value[0])


def _write_m5_fixture(root: Path) -> None:
    days = [f"d_{idx}" for idx in range(1, 29)]
    rows = []
    for item_id, dept_id, cat_id, store_id, state_id, values in [
        (
            "FOODS_1",
            "FOODS",
            "FOODS",
            "CA_1",
            "CA",
            [10] * 7 + [4] * 7 + [5] * 7 + [1] * 7,
        ),
        (
            "FOODS_2",
            "FOODS",
            "FOODS",
            "CA_2",
            "CA",
            [1] * 7 + [20] * 7 + [6] * 14,
        ),
        (
            "HOBBIES_1",
            "HOBBIES",
            "HOBBIES",
            "TX_1",
            "TX",
            [3] * 28,
        ),
    ]:
        row = {
            "id": f"{item_id}_{store_id}_validation",
            "item_id": item_id,
            "dept_id": dept_id,
            "cat_id": cat_id,
            "store_id": store_id,
            "state_id": state_id,
        }
        row.update(dict(zip(days, values, strict=True)))
        rows.append(row)
    _write_csv(root / "sales_train_validation.csv", rows)

    start = date(2020, 1, 1)
    calendar = []
    for idx, day in enumerate(days, start=1):
        calendar.append(
            {
                "d": day,
                "date": start + timedelta(days=idx - 1),
                "wm_yr_wk": 1 if idx <= 14 else 2,
                "snap_CA": 1 if idx in {8, 9, 10} else 0,
                "snap_TX": 0,
            }
        )
    _write_csv(root / "calendar.csv", calendar)
    _write_csv(
        root / "sell_prices.csv",
        [
            {"store_id": "CA_1", "item_id": "FOODS_1", "wm_yr_wk": 1, "sell_price": 1.0},
            {"store_id": "CA_1", "item_id": "FOODS_1", "wm_yr_wk": 2, "sell_price": 2.0},
            {"store_id": "CA_2", "item_id": "FOODS_2", "wm_yr_wk": 1, "sell_price": 1.0},
            {"store_id": "CA_2", "item_id": "FOODS_2", "wm_yr_wk": 2, "sell_price": 1.0},
            {"store_id": "TX_1", "item_id": "HOBBIES_1", "wm_yr_wk": 1, "sell_price": 1.0},
            {"store_id": "TX_1", "item_id": "HOBBIES_1", "wm_yr_wk": 2, "sell_price": 1.0},
        ],
    )


def _write_m5_diversity_fixture(root: Path) -> None:
    days = [f"d_{idx}" for idx in range(1, 29)]
    series = [
        (
            "FOODS_DOWN",
            "FOODS",
            "FOODS",
            "CA_1",
            "CA",
            [20] * 7 + [1] * 7 + [10] * 14,
        ),
        (
            "FOODS_CONTROL",
            "FOODS",
            "FOODS",
            "CA_2",
            "CA",
            [1] * 7 + [40] * 7 + [8] * 14,
        ),
        (
            "HOBBIES_DOWN",
            "HOBBIES",
            "HOBBIES",
            "TX_1",
            "TX",
            [15] * 7 + [1] * 7 + [9] * 14,
        ),
        (
            "HOBBIES_CONTROL",
            "HOBBIES",
            "HOBBIES",
            "TX_2",
            "TX",
            [1] * 7 + [30] * 7 + [7] * 14,
        ),
    ]
    rows = []
    for item_id, dept_id, cat_id, store_id, state_id, values in series:
        row = {
            "id": f"{item_id}_{store_id}_validation",
            "item_id": item_id,
            "dept_id": dept_id,
            "cat_id": cat_id,
            "store_id": store_id,
            "state_id": state_id,
        }
        row.update(dict(zip(days, values, strict=True)))
        rows.append(row)
    _write_csv(root / "sales_train_validation.csv", rows)

    start = date(2020, 1, 1)
    calendar = []
    for idx, day in enumerate(days, start=1):
        calendar.append(
            {
                "d": day,
                "date": start + timedelta(days=idx - 1),
                "wm_yr_wk": 1 + ((idx - 1) // 7),
                "snap_CA": 0,
                "snap_TX": 0,
            }
        )
    _write_csv(root / "calendar.csv", calendar)
    prices = []
    for store_id, item_id, weekly_prices in [
        ("CA_1", "FOODS_DOWN", [1.0, 2.0, 2.0, 2.0]),
        ("CA_2", "FOODS_CONTROL", [1.0, 1.0, 1.0, 1.0]),
        ("TX_1", "HOBBIES_DOWN", [1.0, 3.0, 3.0, 3.0]),
        ("TX_2", "HOBBIES_CONTROL", [1.0, 1.0, 1.0, 1.0]),
    ]:
        for week, sell_price in enumerate(weekly_prices, start=1):
            prices.append(
                {
                    "store_id": store_id,
                    "item_id": item_id,
                    "wm_yr_wk": week,
                    "sell_price": sell_price,
                }
            )
    _write_csv(root / "sell_prices.csv", prices)


def _write_favorita_fixture(root: Path) -> None:
    start = date(2020, 1, 1)
    train = []
    row_id = 1
    for idx in range(28):
        current = start + timedelta(days=idx)
        promotion = 10 <= idx <= 12
        for item_nbr, family, base in [(101, "GROCERY", 10), (102, "GROCERY", 8)]:
            train.append(
                {
                    "id": row_id,
                    "date": current,
                    "store_nbr": 1,
                    "item_nbr": item_nbr,
                    "unit_sales": 45 if promotion and item_nbr == 101 else base + (18 if idx >= 14 else 0),
                    "onpromotion": "True" if promotion and item_nbr == 101 else "False",
                }
            )
            row_id += 1
    _write_csv(root / "train.csv", train)
    _write_csv(root / "stores.csv", [{"store_nbr": 1, "city": "Quito", "state": "Pichincha", "type": "A", "cluster": 1}])
    _write_csv(
        root / "items.csv",
        [
            {"item_nbr": 101, "family": "GROCERY", "class": 1, "perishable": 0},
            {"item_nbr": 102, "family": "GROCERY", "class": 1, "perishable": 0},
        ],
    )
    _write_csv(
        root / "transactions.csv",
        [
            {"date": start + timedelta(days=idx), "store_nbr": 1, "transactions": 100 if idx < 14 else 90}
            for idx in range(28)
        ],
    )
    _write_csv(root / "oil.csv", [{"date": start + timedelta(days=idx), "dcoilwtico": 50 + idx} for idx in range(28)])
    _write_csv(
        root / "holidays_events.csv",
        [
            {
                "date": start + timedelta(days=10),
                "type": "Holiday",
                "locale": "National",
                "locale_name": "Ecuador",
                "description": "Fixture Holiday",
                "transferred": "False",
            }
        ],
    )


def _write_favorita_event_fixture(root: Path) -> None:
    start = date(2020, 1, 1)
    train = []
    row_id = 1
    for idx in range(21):
        current = start + timedelta(days=idx)
        is_event = idx == 10
        for item_nbr, family, base, event_sales in [
            (101, "GROCERY", 10, 60),
            (201, "HOUSEHOLD", 8, 40),
        ]:
            train.append(
                {
                    "id": row_id,
                    "date": current,
                    "store_nbr": 1,
                    "item_nbr": item_nbr,
                    "unit_sales": event_sales if is_event else base,
                    "onpromotion": "False",
                }
            )
            row_id += 1
    _write_csv(root / "train.csv", train)
    _write_csv(root / "stores.csv", [{"store_nbr": 1, "city": "Quito", "state": "Pichincha", "type": "A", "cluster": 1}])
    _write_csv(
        root / "items.csv",
        [
            {"item_nbr": 101, "family": "GROCERY", "class": 1, "perishable": 0},
            {"item_nbr": 201, "family": "HOUSEHOLD", "class": 2, "perishable": 0},
        ],
    )
    _write_csv(
        root / "transactions.csv",
        [{"date": start + timedelta(days=idx), "store_nbr": 1, "transactions": 100 + idx} for idx in range(21)],
    )
    _write_csv(root / "oil.csv", [{"date": start + timedelta(days=idx), "dcoilwtico": 50 + idx} for idx in range(21)])
    _write_csv(
        root / "holidays_events.csv",
        [
            {
                "date": start + timedelta(days=10),
                "type": "Holiday",
                "locale": "National",
                "locale_name": "Ecuador",
                "description": "Fixture Holiday",
                "transferred": "False",
            }
        ],
    )


def _write_favorita_promotion_topk_fixture(root: Path) -> None:
    start = date(2020, 1, 1)
    low_items = [(1000 + idx, "GROCERY", 10, 12) for idx in range(24)]
    items = low_items + [(9999, "GROCERY", 10, 100)]
    train = []
    row_id = 1
    for idx in range(35):
        current = start + timedelta(days=idx)
        for item_nbr, _family, baseline_sales, promotion_sales in items:
            low_item_promotion = 10 <= idx <= 12
            top_item_promotion = 24 <= idx <= 26
            promotion = top_item_promotion if item_nbr == 9999 else low_item_promotion
            train.append(
                {
                    "id": row_id,
                    "date": current,
                    "store_nbr": 1,
                    "item_nbr": item_nbr,
                    "unit_sales": promotion_sales if promotion else baseline_sales,
                    "onpromotion": "True" if promotion else "False",
                }
            )
            row_id += 1
    _write_csv(root / "train.csv", train)
    _write_csv(root / "stores.csv", [{"store_nbr": 1, "city": "Quito", "state": "Pichincha", "type": "A", "cluster": 1}])
    _write_csv(
        root / "items.csv",
        [
            {"item_nbr": item_nbr, "family": family, "class": 1, "perishable": 0}
            for item_nbr, family, _baseline_sales, _promotion_sales in items
        ],
    )
    _write_csv(
        root / "transactions.csv",
        [{"date": start + timedelta(days=idx), "store_nbr": 1, "transactions": 100} for idx in range(35)],
    )
    _write_csv(root / "oil.csv", [{"date": start + timedelta(days=idx), "dcoilwtico": 50 + idx} for idx in range(35)])
    _write_csv(
        root / "holidays_events.csv",
        [
            {
                "date": start + timedelta(days=10),
                "type": "Holiday",
                "locale": "National",
                "locale_name": "Ecuador",
                "description": "Fixture Holiday",
                "transferred": "False",
            }
        ],
    )


def test_public_mtts_generator_creates_canonical_hard_tasks(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")

    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"
    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        favorita_start_date="2020-01-05",
        max_favorita_rows=100,
    )

    rows = read_jsonl(output_path)
    families = {row["task_family"] for row in rows}
    assert summary["accepted"] == len(rows)
    assert len(rows) >= 6
    assert {
        "m5_rolling_window_extrema",
        "m5_hierarchy_reversal",
        "m5_price_lag_control",
        "favorita_promotion_uplift_control",
        "favorita_transaction_normalization",
    }.issubset(families)
    assert all(row["source"] == "public_mtts" for row in rows)
    assert all(row["track"] == "business_multi_table_ts" for row in rows)
    assert all(row["answer_contract"] == "raw_json" for row in rows)
    assert all(row["expected_output_schema"]["type"] == "object" for row in rows)
    assert all(row["metadata"]["temporal_depth"] >= 2 for row in rows)
    assert all(row["metadata"]["table_depth"] >= 2 for row in rows)
    assert all(Path(path).exists() for row in rows for path in row["input_files"])
    assert all("task_data" in Path(path).parts for row in rows for path in row["input_files"])
    assert not any(Path(path).name == "observations.csv" for row in rows for path in row["input_files"])
    assert all(row["metadata"]["table_depth"] == len(row["input_files"]) for row in rows)
    assert all(
        Path(path).name != "task_metadata.json"
        for row in rows
        for path in row["input_files"]
    )
    assert all("task_family" not in row["input_context"] for row in rows)
    assert all("join_graph" not in row["input_context"] for row in rows)

    m5_task = next(row for row in rows if row["metadata"]["source_dataset"] == "m5")
    assert {"sales_train_validation.csv", "calendar.csv", "sell_prices.csv"}.issubset(
        {Path(path).name for path in m5_task["input_files"]}
    )

    favorita_task = next(row for row in rows if row["metadata"]["source_dataset"] == "favorita")
    assert {
        "train.csv",
        "items.csv",
        "stores.csv",
        "transactions.csv",
        "oil.csv",
        "holidays_events.csv",
    }.issubset({Path(path).name for path in favorita_task["input_files"]})
    assert favorita_task["input_context"]["source_tables"]


def test_public_mtts_generator_exposes_complete_nested_schema_without_gold_values(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"
    generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        favorita_start_date="2020-01-05",
        max_favorita_rows=100,
    )

    rows = read_jsonl(output_path)
    assert rows
    for row in rows:
        schema = row["expected_output_schema"]
        assert schema == row["input_context"]["expected_output_schema"]
        assert schema["required"] == ["answer", "evidence", "causal_language"]
        assert schema["additionalProperties"] is False
        _assert_schema_requires_nested_value(
            schema["properties"]["answer"],
            row["gold_answer"]["answer"],
        )

        evidence_items = schema["properties"]["evidence"]["items"]
        assert evidence_items["required"] == ["tables", "columns"]
        assert evidence_items["properties"] == {
            "tables": {"type": "array", "items": {"type": "string"}},
            "columns": {"type": "array", "items": {"type": "string"}},
        }
        assert evidence_items["additionalProperties"] is False

        numeric_specs = row["gold_answer"]["numeric_answers"]
        temporal_specs = row["gold_answer"]["temporal"]["windows"]
        for spec in numeric_specs:
            assert _schema_node_at_path(schema, spec["path"])["type"] in {"integer", "number"}
        for spec in temporal_specs:
            assert _schema_node_at_path(schema, spec["path"])["type"] == "object"

        serialized_schema = json.dumps(schema, ensure_ascii=False, sort_keys=True)
        for spec in numeric_specs:
            assert json.dumps(spec["expected"], ensure_ascii=False) not in serialized_schema


def test_schema_for_answer_infers_recursive_json_types_without_values() -> None:
    from public_mtts_generator.generate_tasks import _schema_for_answer

    schema = _schema_for_answer(
        {
            "confirmed": True,
            "count": 7,
            "metric": 987654321.125,
            "label": "fixture-secret",
            "optional": None,
            "rows": [{"name": "row-secret", "value": 2.5}],
        }
    )
    answer = schema["properties"]["answer"]

    assert answer["properties"]["confirmed"] == {"type": "boolean"}
    assert answer["properties"]["count"] == {"type": "integer"}
    assert answer["properties"]["metric"] == {"type": "number"}
    assert answer["properties"]["label"] == {"type": "string"}
    assert answer["properties"]["optional"] == {"type": "null"}
    assert answer["properties"]["rows"] == {
        "type": "array",
        "items": {
            "type": "object",
            "required": ["name", "value"],
            "properties": {
                "name": {"type": "string"},
                "value": {"type": "number"},
            },
            "additionalProperties": False,
        },
    }
    serialized_schema = json.dumps(schema, ensure_ascii=False, sort_keys=True)
    assert "987654321.125" not in serialized_schema
    assert "fixture-secret" not in serialized_schema
    assert "row-secret" not in serialized_schema


def test_hybrid_pool_ingests_public_mtts_source(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    task_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"
    generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=task_path,
        max_tasks=10,
    )

    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "public_mtts": {
                        "enabled": True,
                        "raw_path": "outputs/public_mtts/public_mtts_tasks.jsonl",
                        "split": "generated",
                        "sample_limit": None,
                        "license_note": "fixture",
                        "reporting": {
                            "headline_eligible": False,
                            "exclusion_reason": "legacy_fixture_auxiliary",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = build_pool(root=tmp_path, registry_path=registry_path, strict_sources=True)

    assert result["validation_status"] == "ok"
    assert result["total_tasks"] >= 5
    pool_rows = read_jsonl(tmp_path / "outputs/benchmark_pool/benchmark_pool.jsonl")
    assert {row["source"] for row in pool_rows} == {"public_mtts"}
    assert {row["track"] for row in pool_rows} == {"business_multi_table_ts"}


def test_public_mtts_recipe_validation_accepts_supported_recipe() -> None:
    from public_mtts_generator.recipes import TaskRecipe, validate_recipe

    recipe = validate_recipe(
        {
            "recipe_id": "favorita_tx_norm_top_spt_delta",
            "source_dataset": "favorita",
            "family": "favorita_transaction_normalization",
            "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
            "join_keys": [
                {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
            ],
            "grain": ["store_nbr", "family"],
            "time_column": "date",
            "selection_strategy": "largest_sales_per_transaction_delta",
            "question_style": "diagnostic_decomposition",
            "limit": 3,
        }
    )

    assert isinstance(recipe, TaskRecipe)
    assert recipe.recipe_id == "favorita_tx_norm_top_spt_delta"
    assert recipe.limit == 3
    assert recipe.min_table_depth == 2


def test_public_mtts_recipe_validation_accepts_oil_holiday_event_window() -> None:
    from public_mtts_generator.recipes import validate_recipe

    recipe = validate_recipe(
        {
            "recipe_id": "favorita_oil_holiday_001",
            "source_dataset": "favorita",
            "family": "favorita_oil_holiday_event_window",
            "tables": ["train.csv", "items.csv", "stores.csv", "oil.csv", "holidays_events.csv"],
            "join_keys": [
                {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                {"left": "train.csv", "right": "stores.csv", "keys": ["store_nbr"]},
                {"left": "train.csv", "right": "oil.csv", "keys": ["date"]},
                {"left": "train.csv", "right": "holidays_events.csv", "keys": ["date"]},
            ],
            "grain": ["store_nbr", "family", "date"],
            "time_column": "date",
            "selection_strategy": "largest_event_window_sales_delta",
            "question_style": "event_window_context",
            "limit": 2,
            "min_table_depth": 5,
        }
    )

    assert recipe.family == "favorita_oil_holiday_event_window"
    assert recipe.limit == 2


def test_public_mtts_recipe_validation_rejects_unknown_strategy() -> None:
    import pytest

    from public_mtts_generator.recipes import RecipeValidationError, validate_recipe

    with pytest.raises(RecipeValidationError, match="unsupported selection_strategy"):
        validate_recipe(
            {
                "recipe_id": "bad",
                "source_dataset": "favorita",
                "family": "favorita_transaction_normalization",
                "tables": ["train.csv", "items.csv", "transactions.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "made_up_strategy",
            }
        )


def test_public_mtts_recipe_validation_rejects_join_keys_outside_tables() -> None:
    import pytest

    from public_mtts_generator.recipes import RecipeValidationError, validate_recipe

    with pytest.raises(RecipeValidationError, match="join_keys references missing table"):
        validate_recipe(
            {
                "recipe_id": "bad_join",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "transactions.csv", "keys": ["date"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
            }
        )


def test_public_mtts_generator_compiles_recipe_tasks_without_id_collisions(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "tx_norm_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_transaction_normalization",
                "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
                "join_keys": [
                    {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                    {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
                ],
                "grain": ["store_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_sales_per_transaction_delta",
                "limit": 2,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=20,
        max_favorita_rows=100,
        favorita_start_date="2020-01-05",
        recipes_path=recipes_path,
    )

    rows = read_jsonl(output_path)
    recipe_rows = [row for row in rows if row["metadata"].get("recipe_id") == "tx_norm_codex_001"]
    assert summary["recipe_tasks"] == len(recipe_rows)
    assert recipe_rows
    assert len({row["task_id"] for row in rows}) == len(rows)
    assert all(row["task_id"].startswith("public_mtts:favorita_recipe_tx_norm_codex_001_") for row in recipe_rows)
    assert all(Path(path).name != "observations.csv" for row in recipe_rows for path in row["input_files"])
    assert all(gold_recomputed_from_bounded_input(row) is True for row in recipe_rows)


def test_public_mtts_recipe_can_emit_multiple_m5_hierarchy_and_price_lag_tasks(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_m5_diversity_fixture(tmp_path / "data/raw/m5")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes = [
        {
            "recipe_id": "m5_hierarchy_diverse",
            "source_dataset": "m5",
            "family": "m5_hierarchy_reversal",
            "tables": ["sales_train_validation.csv", "calendar.csv", "sell_prices.csv"],
            "join_keys": [
                {"left": "sales_train_validation.csv", "right": "calendar.csv", "keys": ["d"]},
                {"left": "sales_train_validation.csv", "right": "sell_prices.csv", "keys": ["item_id", "store_id"]},
            ],
            "grain": ["state_id", "store_id", "cat_id", "date"],
            "time_column": "date",
            "selection_strategy": "parent_up_child_down",
            "limit": 2,
            "min_table_depth": 3,
        },
        {
            "recipe_id": "m5_price_lag_diverse",
            "source_dataset": "m5",
            "family": "m5_price_lag_control",
            "tables": ["sales_train_validation.csv", "calendar.csv", "sell_prices.csv"],
            "join_keys": [
                {"left": "sales_train_validation.csv", "right": "calendar.csv", "keys": ["d"]},
                {"left": "sales_train_validation.csv", "right": "sell_prices.csv", "keys": ["item_id", "store_id"]},
            ],
            "grain": ["item_id", "store_id", "date"],
            "time_column": "date",
            "selection_strategy": "first_price_change_with_controls",
            "limit": 2,
            "min_table_depth": 3,
        },
    ]
    recipes_path.write_text("\n".join(json.dumps(recipe) for recipe in recipes) + "\n", encoding="utf-8")
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        max_m5_series=100,
        recipes_path=recipes_path,
        recipes_only=True,
    )

    rows = read_jsonl(output_path)

    assert summary["recipe_tasks"] == 4
    assert Counter(row["task_family"] for row in rows) == {
        "m5_hierarchy_reversal": 2,
        "m5_price_lag_control": 2,
    }
    assert all(row["metadata"]["table_depth"] == 3 for row in rows)
    assert all(gold_recomputed_from_bounded_input(row) is True for row in rows)


def test_public_mtts_recipe_can_emit_multiple_transaction_windows(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "tx_norm_multi_window",
                "source_dataset": "favorita",
                "family": "favorita_transaction_normalization",
                "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
                "join_keys": [
                    {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                    {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
                ],
                "grain": ["store_nbr", "family", "date"],
                "time_column": "date",
                "selection_strategy": "largest_sales_per_transaction_delta",
                "limit": 2,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        max_favorita_rows=100,
        favorita_start_date="2020-01-01",
        recipes_path=recipes_path,
        recipes_only=True,
    )

    rows = read_jsonl(output_path)

    assert summary["recipe_tasks"] == 2
    assert len(rows) == 2
    assert all(row["task_family"] == "favorita_transaction_normalization" for row in rows)
    assert all(gold_recomputed_from_bounded_input(row) is True for row in rows)


def test_public_mtts_recipe_can_emit_oil_holiday_event_window_tasks(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_favorita_event_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "favorita_oil_holiday_001",
                "source_dataset": "favorita",
                "family": "favorita_oil_holiday_event_window",
                "tables": ["train.csv", "items.csv", "stores.csv", "oil.csv", "holidays_events.csv"],
                "join_keys": [
                    {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                    {"left": "train.csv", "right": "stores.csv", "keys": ["store_nbr"]},
                    {"left": "train.csv", "right": "oil.csv", "keys": ["date"]},
                    {"left": "train.csv", "right": "holidays_events.csv", "keys": ["date"]},
                ],
                "grain": ["store_nbr", "family", "date"],
                "time_column": "date",
                "selection_strategy": "largest_event_window_sales_delta",
                "limit": 2,
                "min_table_depth": 5,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        max_favorita_rows=100,
        favorita_start_date="2020-01-01",
        recipes_path=recipes_path,
        recipes_only=True,
    )

    rows = read_jsonl(output_path)

    assert summary["recipe_tasks"] == 2
    assert len(rows) == 2
    assert all(row["task_family"] == "favorita_oil_holiday_event_window" for row in rows)
    assert {row["gold_answer"]["answer"]["event_type"] for row in rows} == {"Holiday"}
    assert all(row["metadata"]["table_depth"] == 6 for row in rows)
    assert all(gold_recomputed_from_bounded_input(row) is True for row in rows)


def test_public_mtts_recipe_selects_global_largest_abs_promotion_uplift(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_promotion_topk_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "promo_codex_topk",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
                "limit": 1,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=1,
        max_favorita_rows=1000,
        favorita_start_date="2020-01-01",
        recipes_path=recipes_path,
        recipes_only=True,
    )
    rows = read_jsonl(output_path)

    assert summary["recipe_tasks"] == 1
    assert len(rows) == 1
    assert rows[0]["gold_answer"]["answer"]["item_nbr"] == 9999
    assert rows[0]["gold_answer"]["answer"]["uplift_ratio"] == 9.0


def test_public_mtts_recipe_task_ids_are_stable_when_earlier_recipes_change(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    promotion_recipe = {
        "recipe_id": "promo_codex_001",
        "source_dataset": "favorita",
        "family": "favorita_promotion_uplift_control",
        "tables": ["train.csv", "items.csv", "stores.csv"],
        "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
        "grain": ["store_nbr", "item_nbr", "family"],
        "time_column": "date",
        "selection_strategy": "largest_abs_promotion_uplift",
        "limit": 1,
    }
    transaction_recipe = {
        "recipe_id": "tx_norm_codex_001",
        "source_dataset": "favorita",
        "family": "favorita_transaction_normalization",
        "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
        "join_keys": [
            {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
            {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
        ],
        "grain": ["store_nbr", "family"],
        "time_column": "date",
        "selection_strategy": "largest_sales_per_transaction_delta",
        "limit": 2,
    }
    only_transaction_path = tmp_path / "only_transaction_recipes.jsonl"
    only_transaction_path.write_text(json.dumps(transaction_recipe) + "\n", encoding="utf-8")
    combined_path = tmp_path / "combined_recipes.jsonl"
    combined_path.write_text(
        json.dumps(promotion_recipe) + "\n" + json.dumps(transaction_recipe) + "\n",
        encoding="utf-8",
    )

    first_output = tmp_path / "outputs/first/public_mtts_tasks.jsonl"
    second_output = tmp_path / "outputs/second/public_mtts_tasks.jsonl"
    common_kwargs = {
        "repo_root": tmp_path,
        "m5_root": tmp_path / "data/raw/m5",
        "favorita_root": tmp_path / "data/raw/favorita",
        "max_tasks": 20,
        "max_favorita_rows": 100,
        "favorita_start_date": "2020-01-05",
    }
    generate_public_mtts_tasks(
        **common_kwargs,
        output_path=first_output,
        recipes_path=only_transaction_path,
    )
    generate_public_mtts_tasks(
        **common_kwargs,
        output_path=second_output,
        recipes_path=combined_path,
    )

    first_ids = [
        row["task_id"]
        for row in read_jsonl(first_output)
        if row["metadata"].get("recipe_id") == "tx_norm_codex_001"
    ]
    second_ids = [
        row["task_id"]
        for row in read_jsonl(second_output)
        if row["metadata"].get("recipe_id") == "tx_norm_codex_001"
    ]

    assert first_ids
    assert second_ids == first_ids


def test_public_mtts_recipe_summary_counts_only_written_recipe_tasks(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "promo_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
                "limit": 1,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=1,
        max_favorita_rows=100,
        favorita_start_date="2020-01-05",
        recipes_path=recipes_path,
    )
    rows = read_jsonl(output_path)

    assert summary["recipe_tasks"] == 0
    assert not any(row["metadata"].get("recipe_id") == "promo_codex_001" for row in rows)


def test_public_mtts_generator_cli_accepts_recipes_path(tmp_path: Path) -> None:
    import subprocess
    import sys

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "promo_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
                "limit": 1,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "public_mtts_generator.generate_tasks",
            "--root",
            str(tmp_path),
            "--out",
            str(output_path),
            "--recipes",
            str(recipes_path),
            "--favorita-start-date",
            "2020-01-05",
            "--max-favorita-rows",
            "100",
            "--max-tasks",
            "20",
        ],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=True,
    )

    rows = read_jsonl(output_path)
    assert "recipe_tasks" in completed.stdout
    assert any(row["metadata"].get("recipe_id") == "promo_codex_001" for row in rows)


def test_public_mtts_generator_cli_accepts_recipes_only(tmp_path: Path) -> None:
    import subprocess
    import sys

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "promo_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
                "limit": 1,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "public_mtts_generator.generate_tasks",
            "--root",
            str(tmp_path),
            "--out",
            str(output_path),
            "--recipes",
            str(recipes_path),
            "--recipes-only",
            "--favorita-start-date",
            "2020-01-05",
            "--max-favorita-rows",
            "100",
            "--max-tasks",
            "1",
        ],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=True,
    )

    rows = read_jsonl(output_path)
    assert "recipe_tasks" in completed.stdout
    assert len(rows) == 1
    assert rows[0]["metadata"].get("recipe_id") == "promo_codex_001"
    assert rows[0]["task_id"].startswith("public_mtts:favorita_recipe_promo_codex_001_")


def test_bounded_promotion_extract_can_reproduce_gold_baseline(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"
    generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=10,
        favorita_start_date="2020-01-05",
        max_favorita_rows=100,
    )

    task = next(row for row in read_jsonl(output_path) if row["task_family"] == "favorita_promotion_uplift_control")
    input_names = {Path(path).name for path in task["input_files"]}

    assert "observations.csv" not in input_names
    assert {"train.csv", "items.csv", "stores.csv"}.issubset(input_names)
    assert gold_recomputed_from_bounded_input(task) is True


def test_bounded_m5_extract_does_not_truncate_required_rows() -> None:
    from public_mtts_generator.generate_tasks import _bounded_m5_rows

    import pandas as pd

    frame = pd.DataFrame(
        [
            {
                "date": "2020-01-01",
                "item_id": f"item_{index}",
                "dept_id": "FOODS",
                "cat_id": "FOODS",
                "store_id": "CA_1",
                "state_id": "CA",
                "sales": 1,
                "sell_price": 1.0,
            }
            for index in range(6001)
        ]
    )
    task = {
        "task_family": "m5_rolling_window_extrema",
        "gold_answer": {
            "answer": {
                "store_id": "CA_1",
                "cat_id": "FOODS",
                "window": {"start": "2020-01-01", "end": "2020-01-01"},
            },
            "evidence": {"required_time_windows": ["2020-01-01..2020-01-01"]},
        },
    }

    bounded = _bounded_m5_rows(frame, task)

    assert len(bounded) == 6001


def test_transaction_extract_excludes_rows_without_transaction_denominator() -> None:
    from public_mtts_generator.generate_tasks import _bounded_favorita_rows

    import pandas as pd

    frame = pd.DataFrame(
        [
            {
                "date": "2020-01-01",
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "unit_sales": 10.0,
                "transactions": 100,
            },
            {
                "date": "2020-01-02",
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "unit_sales": 99.0,
                "transactions": None,
            },
        ]
    )
    task = {
        "task_family": "favorita_transaction_normalization",
        "gold_answer": {
            "answer": {
                "store_nbr": 1,
                "family": "GROCERY",
                "previous_window": {"start": "2020-01-01", "end": "2020-01-01"},
                "current_window": {"start": "2020-01-02", "end": "2020-01-02"},
            },
            "evidence": {"required_time_windows": ["2020-01-01..2020-01-02"]},
        },
    }

    bounded = _bounded_favorita_rows(frame, task)

    assert len(bounded) == 1
    assert bounded.iloc[0]["date"] == pd.Timestamp("2020-01-01")


def test_public_mtts_empty_generated_file_is_gracefully_skipped(tmp_path: Path) -> None:
    task_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"
    task_path.parent.mkdir(parents=True)
    task_path.write_text("", encoding="utf-8")
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "public_mtts": {
                        "enabled": True,
                        "raw_path": "outputs/public_mtts/public_mtts_tasks.jsonl",
                        "split": "generated",
                        "sample_limit": None,
                        "license_note": "fixture",
                        "reporting": {
                            "headline_eligible": False,
                            "exclusion_reason": "empty_fixture_auxiliary",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = build_pool(root=tmp_path, registry_path=registry_path, strict_sources=False)

    assert result["total_tasks"] == 0
    assert "public_mtts" in result["skipped_sources"]


def test_public_mtts_stable_ids_preserve_existing_family_ranges() -> None:
    from public_mtts_generator.generate_tasks import _stable_source_item_id

    assert _stable_source_item_id("m5", "m5_rolling_window_extrema", 1) == "m5_0001"
    assert _stable_source_item_id("m5", "m5_rolling_window_extrema", 4) == "m5_0004"
    assert _stable_source_item_id("m5", "m5_hierarchy_reversal", 1) == "m5_0005"
    assert _stable_source_item_id("m5", "m5_price_lag_control", 1) == "m5_0006"
    assert _stable_source_item_id("m5", "m5_rolling_window_extrema", 5) == "m5_0007"
    assert (
        _stable_source_item_id("favorita", "favorita_promotion_uplift_control", 1)
        == "favorita_0007"
    )
    assert (
        _stable_source_item_id("favorita", "favorita_promotion_uplift_control", 4)
        == "favorita_0010"
    )
    assert (
        _stable_source_item_id("favorita", "favorita_transaction_normalization", 1)
        == "favorita_0011"
    )
    assert (
        _stable_source_item_id("favorita", "favorita_promotion_uplift_control", 5)
        == "favorita_0105"
    )
