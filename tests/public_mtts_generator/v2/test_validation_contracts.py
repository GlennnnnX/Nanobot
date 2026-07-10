from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from public_mtts_generator.v2.artifacts import build_task_artifacts, visible_answer
from public_mtts_generator.v2.generate_pilot import (
    GeneratedTask,
    _artifact_hashes,
    _bundle_candidate_metrics,
    _difficulty_metrics,
)
from public_mtts_generator.v2.validation import (
    assert_semantic_table_necessity,
    assert_visible_leaf_coverage,
)


FAMILY_CASES: dict[str, dict[str, Any]] = {
    "m5_revenue_window_extrema": {
        "dataset": "m5",
        "context": {"store_id": "S1"},
        "tables": {
            "sales": "sales.csv",
            "calendar": "calendar.csv",
            "prices": "prices.csv",
        },
        "headers": {
            "sales.csv": ["store_id", "item_id", "dept_id", "d_1800"],
            "calendar.csv": ["d", "date", "wm_yr_wk"],
            "prices.csv": ["store_id", "item_id", "wm_yr_wk", "sell_price"],
        },
        "answer": {
            "store_id": "S1",
            "dept_id": "D1",
            "previous_window": {"start": "2020-01-01", "end": "2020-01-07"},
            "current_window": {"start": "2020-01-08", "end": "2020-01-14"},
            "previous_revenue": 100.0,
            "current_revenue": 75.0,
            "revenue_delta": -25.0,
            "pct_change": -0.25,
        },
        "visible_fields": [
            "dept_id",
            "previous_window",
            "current_window",
            "pct_change",
        ],
        "checkpoints": [
            "selected_entity",
            "selected_adjacent_windows",
            "window_revenue_arithmetic",
            "final_metric",
        ],
    },
    "m5_same_store_price_adjusted": {
        "dataset": "m5",
        "context": {"store_id": "S1", "dept_id": "D1"},
        "tables": {
            "sales": "sales.csv",
            "calendar": "calendar.csv",
            "prices": "prices.csv",
        },
        "headers": {
            "sales.csv": ["store_id", "item_id", "dept_id", "d_1800"],
            "calendar.csv": ["d", "date", "wm_yr_wk"],
            "prices.csv": ["store_id", "item_id", "wm_yr_wk", "sell_price"],
        },
        "answer": {
            "store_id": "S1",
            "dept_id": "D1",
            "treated_item_id": "I1",
            "event_date": "2020-01-08",
            "pre_window": {"start": "2020-01-01", "end": "2020-01-07"},
            "post_window": {"start": "2020-01-08", "end": "2020-01-14"},
            "price_before": 1.0,
            "price_after": 1.1,
            "pre_sales": 7.0,
            "post_sales": 14.0,
            "treated_sales_change_fraction": 1.0,
            "control_median_sales_change_fraction": 0.25,
            "adjusted_change_pp": 75.0,
            "eligible_control_count": 5,
        },
        "visible_fields": [
            "treated_item_id",
            "event_date",
            "adjusted_change_pp",
        ],
        "checkpoints": [
            "treated_event",
            "treated_change",
            "same_grain_controls",
            "final_metric",
        ],
    },
    "favorita_contiguous_promotion_lift": {
        "dataset": "favorita",
        "context": {
            "state": "Pichincha",
            "store_type": "A",
            "target_family": "GROCERY I",
        },
        "tables": {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
        },
        "headers": {
            "train.csv": [
                "date",
                "store_nbr",
                "item_nbr",
                "unit_sales",
                "onpromotion",
            ],
            "items.csv": ["item_nbr", "family"],
            "stores.csv": ["store_nbr", "state", "type"],
        },
        "answer": {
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
        },
        "visible_fields": [
            "store_nbr",
            "item_nbr",
            "promotion_window",
            "uplift_ratio",
        ],
        "checkpoints": [
            "maximal_campaign",
            "promotion_aggregation",
            "matched_lag_baseline",
            "final_metric",
        ],
    },
    "favorita_transaction_shapley_decomposition": {
        "dataset": "favorita",
        "context": {"state": "Pichincha", "store_type": "A"},
        "tables": {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
            "transactions": "transactions.csv",
        },
        "headers": {
            "train.csv": ["date", "store_nbr", "item_nbr", "unit_sales"],
            "items.csv": ["item_nbr", "family"],
            "stores.csv": ["store_nbr", "state", "type"],
            "transactions.csv": ["date", "store_nbr", "transactions"],
        },
        "answer": {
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
        },
        "visible_fields": [
            "store_nbr",
            "family",
            "current_window",
            "sales_delta",
            "dominant_driver",
        ],
        "checkpoints": [
            "selected_store_family_windows",
            "factor_levels",
            "symmetric_decomposition",
            "final_driver",
        ],
    },
}


def _write_headers(root: Path, headers: dict[str, list[str]]) -> None:
    root.mkdir()
    for name, columns in headers.items():
        (root / name).write_text(",".join(columns) + "\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("family", "filename", "columns", "message"),
    [
        (
            "m5_revenue_window_extrema",
            "prices.csv",
            ["store_id", "item_id", "sell_price"],
            "calendar-to-price week key missing",
        ),
        (
            "favorita_contiguous_promotion_lift",
            "train.csv",
            [
                "date",
                "store_nbr",
                "item_nbr",
                "unit_sales",
                "onpromotion",
                "family",
            ],
            "semantic columns duplicated elsewhere",
        ),
        (
            "favorita_transaction_shapley_decomposition",
            "transactions.csv",
            ["date", "store_nbr"],
            "lacks unique semantic columns",
        ),
    ],
)
def test_semantic_table_necessity_rejects_missing_or_duplicated_semantics(
    tmp_path: Path,
    family: str,
    filename: str,
    columns: list[str],
    message: str,
) -> None:
    case = FAMILY_CASES[family]
    headers = {name: list(value) for name, value in case["headers"].items()}
    headers[filename] = columns
    bundle = tmp_path / family
    _write_headers(bundle, headers)

    with pytest.raises(AssertionError, match=message):
        assert_semantic_table_necessity(
            family,
            {"tables": case["tables"]},
            bundle,
        )


@pytest.mark.parametrize("family", FAMILY_CASES)
def test_each_family_has_compact_visible_output_and_four_hidden_checkpoints(
    tmp_path: Path,
    family: str,
) -> None:
    case = FAMILY_CASES[family]
    bundle = tmp_path / family
    _write_headers(bundle, case["headers"])

    agent, gold = build_task_artifacts(
        family=family,
        dataset=case["dataset"],
        context=case["context"],
        bundle_dir=bundle,
        bundle_rel_dir=Path("task_data/opaque"),
        table_roles=case["tables"],
        oracle_spec={
            "family": family,
            "tables": case["tables"],
            **case["context"],
        },
        full_answer=case["answer"],
        oracle_answer=case["answer"],
        semantic_group_id="sg_hidden",
        variant_kind="base",
        date_shift_days=0,
        source_hashes={"fixture": "a" * 64},
    )

    schema = agent["expected_output_schema"]
    assert schema["required"] == case["visible_fields"]
    assert list(schema["properties"]) == case["visible_fields"]
    assert schema["additionalProperties"] is False
    assert list(visible_answer(family, case["answer"])) == case["visible_fields"]
    assert len(case["visible_fields"]) <= 5
    assert_visible_leaf_coverage(agent, gold)

    checkpoints = gold["gold_program"]["checkpoint_contract"]
    assert [row["checkpoint"] for row in checkpoints] == case["checkpoints"]
    assert len(checkpoints) == 4
    serialized_agent = json.dumps(agent, sort_keys=True)
    assert "checkpoint_contract" not in serialized_agent
    assert "full_oracle_answer" not in serialized_agent


def test_artifact_identity_and_field_order_are_repeatable(tmp_path: Path) -> None:
    family = "m5_same_store_price_adjusted"
    case = FAMILY_CASES[family]
    bundle = tmp_path / "bundle"
    _write_headers(bundle, case["headers"])
    kwargs = {
        "family": family,
        "dataset": case["dataset"],
        "context": case["context"],
        "bundle_dir": bundle,
        "bundle_rel_dir": Path("task_data/opaque"),
        "table_roles": case["tables"],
        "oracle_spec": {
            "family": family,
            "tables": case["tables"],
            **case["context"],
        },
        "full_answer": case["answer"],
        "oracle_answer": case["answer"],
        "semantic_group_id": "sg_repeatable",
        "variant_kind": "base",
        "date_shift_days": 0,
        "source_hashes": {"fixture": "a" * 64},
    }

    first_agent, first_gold = build_task_artifacts(**kwargs)
    second_agent, second_gold = build_task_artifacts(**kwargs)

    assert first_agent == second_agent
    assert first_gold == second_gold
    assert first_agent["task_id"] == first_gold["task_id"]
    assert first_agent["source_item_id"] == first_agent["task_id"].rsplit(":", 1)[1]
    assert len(first_agent["source_item_id"]) == 24
    assert list(first_agent) == [
        "task_id",
        "source",
        "source_item_id",
        "split",
        "track",
        "question",
        "input_files",
        "input_context",
        "metrics",
        "answer_contract",
        "expected_output_schema",
        "output_mode",
        "reporting",
    ]
    assert list(first_gold) == [
        "task_id",
        "gold_answer",
        "gold_evidence",
        "gold_program",
        "validation",
        "provenance",
        "scoring",
    ]
    assert first_agent["input_files"] == [
        "task_data/opaque/sales.csv",
        "task_data/opaque/calendar.csv",
        "task_data/opaque/prices.csv",
    ]

    reordered_agent, _ = build_task_artifacts(
        **{
            **kwargs,
            "context": {"dept_id": "D1", "store_id": "S1"},
            "table_roles": dict(reversed(list(case["tables"].items()))),
        }
    )
    assert reordered_agent["task_id"] == first_agent["task_id"]

    changed_contract_agent, _ = build_task_artifacts(
        **{
            **kwargs,
            "oracle_spec": {**kwargs["oracle_spec"], "minimum_controls": 99},
        }
    )
    assert changed_contract_agent["task_id"] != first_agent["task_id"]


def _difficulty_base(
    root: Path,
    *,
    required_join_count: int = 2,
    dag_depth: int = 6,
    table_count: int = 3,
) -> GeneratedTask:
    root.mkdir()
    sales_lines = ["dept_id", "D1"]
    (root / "sales.csv").write_text("\n".join(sales_lines) + "\n", encoding="utf-8")
    (root / "calendar.csv").write_text("d\nd_1800\n", encoding="utf-8")
    (root / "prices.csv").write_text("sell_price\n1\n", encoding="utf-8")
    tables = {
        "sales": "sales.csv",
        "calendar": "calendar.csv",
        "prices": "prices.csv",
    }
    tables = dict(list(tables.items())[:table_count])
    return GeneratedTask(
        family="m5_revenue_window_extrema",
        dataset="m5",
        context={"store_id": "S1"},
        diagnostics={},
        spec={"tables": tables},
        bundle_dir=root,
        agent_task={"task_id": "public_mtts:v2:difficulty"},
        gold_row={
            "gold_program": {
                "required_join_count": required_join_count,
                "operator_dag": [f"op-{index}" for index in range(dag_depth)],
                "checkpoint_contract": [
                    {"checkpoint": f"cp-{index}"} for index in range(4)
                ],
            }
        },
        full_answer={},
        semantic_group_id="sg_difficulty",
    )


def test_difficulty_metrics_accept_thresholds_and_report_checkpoint_depth(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _difficulty_base(tmp_path / "valid")
    candidate_metrics = {
        "scanned_entity_count": 5,
        "scanned_window_count": 11,
        "eligible_candidate_count": 8,
        "eligible_entity_count": 5,
        "eligible_window_count": 4,
    }
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot._bundle_candidate_metrics",
        lambda *_args: candidate_metrics,
    )

    metrics = _difficulty_metrics(base)

    assert metrics["materialized_table_count"] == 3
    assert metrics["required_join_count"] == 2
    assert metrics["scanned_entity_count"] == 5
    assert metrics["scanned_window_count"] == 11
    assert metrics["eligible_candidate_count"] == 8
    assert metrics["operator_dag_depth"] == 6
    assert metrics["checkpoint_count"] == 4


def test_difficulty_metrics_reject_empty_required_table(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = _difficulty_base(tmp_path / "empty")
    (base.bundle_dir / "sales.csv").write_text("dept_id\n", encoding="utf-8")
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot._bundle_candidate_metrics",
        lambda *_args: {},
    )

    with pytest.raises(AssertionError, match="empty required tables"):
        _difficulty_metrics(base)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"table_count": 2}, "insufficient materialized tables"),
        ({"required_join_count": 1}, "insufficient required joins"),
        ({"dag_depth": 5}, "operator chain too short"),
    ],
)
def test_difficulty_metrics_reject_below_threshold_tasks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    overrides: dict[str, int],
    message: str,
) -> None:
    base = _difficulty_base(tmp_path / message.split()[1], **overrides)
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot._bundle_candidate_metrics",
        lambda *_args: {
            "scanned_entity_count": 5,
            "scanned_window_count": 11,
            "eligible_candidate_count": 8,
            "eligible_entity_count": 5,
            "eligible_window_count": 4,
        },
    )

    with pytest.raises(AssertionError, match=message):
        _difficulty_metrics(base)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("scanned_entity_count", 4, "insufficient scanned entities"),
        ("scanned_window_count", 2, "insufficient scanned windows"),
        ("eligible_candidate_count", 2, "insufficient eligible candidates"),
    ],
)
def test_bundle_candidate_metrics_rejects_shallow_search_space(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: int,
    message: str,
) -> None:
    metrics = {
        "scanned_entity_count": 5,
        "scanned_window_count": 11,
        "eligible_candidate_count": 8,
        "eligible_entity_count": 5,
        "eligible_window_count": 4,
    }
    metrics[field] = value
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot.m5_candidate_search_metrics",
        lambda *_args: metrics,
    )

    with pytest.raises(AssertionError, match=message):
        _bundle_candidate_metrics(
            "m5_revenue_window_extrema",
            {},
            tmp_path,
        )


def test_artifact_hashes_bind_validation_report(tmp_path: Path) -> None:
    for name in (
        "agent_tasks.jsonl",
        "gold_key.jsonl",
        "metamorphic_agent_tasks.jsonl",
        "metamorphic_gold_key.jsonl",
        "human_audit_checklist.csv",
        "README.md",
        "validation_report.json",
    ):
        (tmp_path / name).write_text(name, encoding="utf-8")
    task_data = tmp_path / "task_data" / "opaque"
    task_data.mkdir(parents=True)
    (task_data / "table.csv").write_text("x\n1\n", encoding="utf-8")

    hashes = _artifact_hashes(tmp_path)

    assert "validation_report.json" in hashes
    assert "task_data_tree" in hashes
