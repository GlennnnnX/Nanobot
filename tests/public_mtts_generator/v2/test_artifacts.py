from __future__ import annotations

import csv
import json
from copy import deepcopy
from pathlib import Path

from hybrid_benchmark.task_views import assert_agent_safe_task
from public_mtts_generator.v2.artifacts import (
    _checkpoint_contract,
    _oracle_agreement,
    build_task_artifacts,
    output_schema,
    visible_answer,
    write_human_audit_checklist,
)
from public_mtts_generator.v2.models import (
    FAMILY_SPECS,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
)
from public_mtts_generator.v2.metamorphic import (
    date_shift_bundle,
    row_order_shuffle_bundle,
)
from public_mtts_generator.v2.sources import rank_contexts


def _bundle(root: Path) -> None:
    root.mkdir()
    (root / "sales.csv").write_text(
        "item_id,dept_id,store_id,d_1\nI1,D1,S1,2\n",
        encoding="utf-8",
    )
    (root / "calendar.csv").write_text(
        "d,date,wm_yr_wk\nd_1,2020-01-01,1\n",
        encoding="utf-8",
    )
    (root / "prices.csv").write_text(
        "store_id,item_id,wm_yr_wk,sell_price\nS1,I1,1,2\n",
        encoding="utf-8",
    )


def test_compact_agent_answer_hides_full_checkpoints_and_group_id(
    tmp_path: Path,
) -> None:
    bundle = tmp_path / "bundle"
    _bundle(bundle)
    full = {
        "store_id": "S1",
        "dept_id": "D1",
        "previous_window": {"start": "2020-01-01", "end": "2020-01-07"},
        "current_window": {"start": "2020-01-08", "end": "2020-01-14"},
        "previous_revenue": 100.0,
        "current_revenue": 75.0,
        "revenue_delta": -25.0,
        "pct_change": -0.25,
    }
    agent, gold = build_task_artifacts(
        family="m5_revenue_window_extrema",
        dataset="m5",
        context={"store_id": "S1"},
        bundle_dir=bundle,
        bundle_rel_dir=Path("task_data/opaque"),
        table_roles={
            "sales": "sales.csv",
            "calendar": "calendar.csv",
            "prices": "prices.csv",
        },
        oracle_spec={
            "family": "m5_revenue_window_extrema",
            "tables": {
                "sales": "sales.csv",
                "calendar": "calendar.csv",
                "prices": "prices.csv",
            },
            "day_start": "d_1",
            "day_end": "d_14",
            "store_id": "S1",
        },
        full_answer=full,
        oracle_answer=full,
        semantic_group_id="sg_hidden",
        variant_kind="base",
        date_shift_days=0,
        source_hashes={"fixture": "a" * 64},
    )

    assert_agent_safe_task(agent)
    serialized = json.dumps(agent, sort_keys=True)
    assert "sg_hidden" not in serialized
    assert "full_oracle_answer" not in serialized
    assert "m5_revenue_window_extrema" not in serialized
    assert agent["expected_output_schema"]["required"] == [
        "dept_id",
        "previous_window",
        "current_window",
        "pct_change",
    ]
    assert visible_answer("m5_revenue_window_extrema", full) == {
        "dept_id": "D1",
        "previous_window": full["previous_window"],
        "current_window": full["current_window"],
        "pct_change": -0.25,
    }
    assert gold["provenance"]["semantic_task_group_id"] == "sg_hidden"
    checkpoints = gold["gold_program"]["checkpoint_contract"]
    assert [row["checkpoint"] for row in checkpoints] == [
        "selected_entity",
        "selected_adjacent_windows",
        "window_revenue_arithmetic",
        "final_metric",
    ]
    assert checkpoints[2]["values"]["revenue_delta"] == -25.0
    assert gold["gold_program"]["required_join_count"] == 2
    assert gold["gold_program"]["substantive_join_count"] == 2
    assert gold["gold_program"]["label_join_count"] == 0

    noisy_oracle = deepcopy(full)
    noisy_oracle["pct_change"] += 7e-12
    noisy_agent, noisy_gold = build_task_artifacts(
        family="m5_revenue_window_extrema",
        dataset="m5",
        context={"store_id": "S1"},
        bundle_dir=bundle,
        bundle_rel_dir=Path("task_data/opaque"),
        table_roles={
            "sales": "sales.csv",
            "calendar": "calendar.csv",
            "prices": "prices.csv",
        },
        oracle_spec={
            "family": "m5_revenue_window_extrema",
            "tables": {
                "sales": "sales.csv",
                "calendar": "calendar.csv",
                "prices": "prices.csv",
            },
            "day_start": "d_1",
            "day_end": "d_14",
            "store_id": "S1",
        },
        full_answer=full,
        oracle_answer=noisy_oracle,
        semantic_group_id="sg_hidden",
        variant_kind="base",
        date_shift_days=0,
        source_hashes={"fixture": "a" * 64},
    )
    assert noisy_agent == agent
    assert noisy_gold == gold


def test_all_v2_output_schemas_are_small_and_closed() -> None:
    families = {
        "m5_revenue_window_extrema": 4,
        "m5_same_store_price_adjusted": 3,
        "favorita_contiguous_promotion_lift": 4,
        "favorita_transaction_shapley_decomposition": 5,
    }
    for family, maximum_fields in families.items():
        schema = output_schema(family)
        assert schema["additionalProperties"] is False
        assert len(schema["required"]) <= maximum_fields


def test_v21_cascade_contracts_are_compact_and_stage_ordered() -> None:
    m5_schema = output_schema("m5_dept_price_cascade")
    assert m5_schema["required"] == [
        "selected_store_id",
        "treated_item_id",
        "event_date",
        "recovery_date",
        "adjusted_cumulative_effect_pp",
    ]
    assert m5_schema["additionalProperties"] is False
    m5_checkpoints = _checkpoint_contract(
        "m5_dept_price_cascade",
        {
            "store_id": "S1",
            "selected_store_id": "S1",
            "selected_dept_id": "D1",
            "stage1_block_changes": [-0.4, -0.2, 0.1],
            "stage1_median_change": -0.2,
            "treated_item_id": "I1",
            "event_date": "2020-03-01",
            "baseline_window": {"start": "2020-02-23", "end": "2020-02-29"},
            "recovery_date": "2020-03-13",
            "response_window": {"start": "2020-03-01", "end": "2020-03-13"},
            "price_before": 1.0,
            "price_after": 1.2,
            "baseline_sales": 70.0,
            "baseline_daily_sales": 10.0,
            "response_sales": 100.0,
            "treated_cumulative_deviation_fraction": -3.0 / 13.0,
            "control_median_cumulative_deviation_fraction": 0.0,
            "eligible_control_count": 5,
            "adjusted_cumulative_effect_pp": -300.0 / 13.0,
        },
    )
    assert [row["checkpoint"] for row in m5_checkpoints] == [
        "stage1_department_selection",
        "stage2_price_event_and_recovery",
        "stage2_dynamic_horizon_controls",
        "final_cumulative_effect",
    ]

    favorita_schema = output_schema("favorita_promotion_transaction_cascade")
    assert favorita_schema["required"] == [
        "store_nbr",
        "promotion_window",
        "current_window",
        "sales_delta",
        "dominant_driver",
    ]
    assert favorita_schema["additionalProperties"] is False
    favorita_checkpoints = _checkpoint_contract(
        "favorita_promotion_transaction_cascade",
        {
            "store_nbr": 1,
            "item_nbr": 101,
            "family": "F1",
            "promotion_window": {"start": "2020-01-29", "end": "2020-01-31"},
            "lag_uplift_ratios": [0.5, 0.4, 0.3, 0.2],
            "robust_uplift_ratio": 0.2,
            "previous_window": {"start": "2020-02-01", "end": "2020-02-14"},
            "current_window": {"start": "2020-02-15", "end": "2020-02-28"},
            "previous_sales": 100.0,
            "current_sales": 150.0,
            "previous_transactions": 1000,
            "current_transactions": 1100,
            "previous_sales_per_transaction": 0.1,
            "current_sales_per_transaction": 150.0 / 1100.0,
            "sales_delta": 50.0,
            "transaction_contribution": 10.0,
            "sales_per_transaction_contribution": 40.0,
            "reconstruction_residual": 0.0,
            "dominant_driver": "sales_per_transaction",
        },
    )
    assert [row["checkpoint"] for row in favorita_checkpoints] == [
        "stage1_robust_campaign",
        "stage2_selected_store_family_windows",
        "stage2_symmetric_decomposition",
        "final_driver",
    ]

    olist_schema = output_schema(OLIST_CASCADE_FAMILY)
    assert olist_schema["required"] == [
        "selected_seller_state",
        "selected_category",
        "selected_month",
        "late_payment_share_pp",
        "review_score_gap",
    ]
    assert olist_schema["additionalProperties"] is False
    assert olist_schema["properties"]["selected_month"]["pattern"] == r"^\d{4}-\d{2}$"

    delay_schema = output_schema(OLIST_DELAY_CASCADE_FAMILY)
    assert delay_schema["required"] == [
        "selected_seller_state",
        "selected_category",
        "current_month",
        "delay_change_days",
        "review_score_change",
    ]
    assert delay_schema["properties"]["current_month"]["pattern"] == (
        r"^\d{4}-\d{2}$"
    )
    assert delay_schema["additionalProperties"] is False
    delay_family_spec = FAMILY_SPECS[OLIST_DELAY_CASCADE_FAMILY]
    assert delay_family_spec.required_join_count == 7
    assert delay_family_spec.substantive_join_count == 6
    assert delay_family_spec.label_join_count == 1

    delay_checkpoints = _checkpoint_contract(
        OLIST_DELAY_CASCADE_FAMILY,
        {
            "customer_state": "ST",
            "selected_seller_state": "SP",
            "selected_category": "cat_a",
            "stage1_block_order_counts": [8, 9, 10, 11, 12, 13],
            "stage1_block_total_values": [500, 600, 700, 800, 900, 1000],
            "stage1_block_mean_delay_days": [0, 1, 2, 3, 4, 5],
            "stage1_adjacent_changes_days": [1, 1, 1, 1, 1],
            "stage1_median_change_days": 1,
            "previous_month": "2018-01",
            "current_month": "2018-02",
            "previous_order_count": 8,
            "current_order_count": 9,
            "previous_reviewed_order_count": 7,
            "current_reviewed_order_count": 8,
            "previous_allocated_payment_value": 500,
            "current_allocated_payment_value": 600,
            "previous_weighted_delay_days": 1,
            "current_weighted_delay_days": 2,
            "previous_weighted_review_score": 4,
            "current_weighted_review_score": 3,
            "delay_change_days": 1,
            "review_score_change": -1,
        },
    )
    assert delay_checkpoints[0]["values"]["stage1_block_order_counts"] == [
        8,
        9,
        10,
        11,
        12,
        13,
    ]
    assert delay_checkpoints[1]["values"]["previous_reviewed_order_count"] == 7
    assert delay_checkpoints[1]["values"]["current_reviewed_order_count"] == 8


def test_context_ranking_and_metamorphic_writes_are_deterministic(
    tmp_path: Path,
) -> None:
    contexts = [{"store_id": "B"}, {"store_id": "A"}, {"store_id": "C"}]
    first = rank_contexts(
        "m5_revenue_window_extrema",
        contexts,
        key_fields=("store_id",),
    )
    second = rank_contexts(
        "m5_revenue_window_extrema",
        list(reversed(contexts)),
        key_fields=("store_id",),
    )
    assert first == second

    source = tmp_path / "source"
    source.mkdir()
    (source / "train.csv").write_text(
        "date,x\n2020-01-01,a\n2020-01-02,b\n2020-01-03,c\n",
        encoding="utf-8",
    )
    shuffled_a = tmp_path / "shuffle-a"
    shuffled_b = tmp_path / "shuffle-b"
    row_order_shuffle_bundle(source, shuffled_a, seed=7)
    row_order_shuffle_bundle(source, shuffled_b, seed=7)
    assert (shuffled_a / "train.csv").read_bytes() == (
        shuffled_b / "train.csv"
    ).read_bytes()

    shifted = tmp_path / "shifted"
    date_shift_bundle(source, shifted, dataset="favorita", days=364)
    assert "2020-12-30" in (shifted / "train.csv").read_text(encoding="utf-8")


def test_row_order_shuffle_preserves_multiline_csv_records(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "reviews.csv").write_text(
        'id,text\n1,"first line\nsecond line"\n2,plain\n',
        encoding="utf-8",
    )
    shifted = tmp_path / "shuffled"

    row_order_shuffle_bundle(source, shifted, seed=7)

    with (source / "reviews.csv").open(encoding="utf-8", newline="") as handle:
        source_rows = list(csv.reader(handle))
    with (shifted / "reviews.csv").open(encoding="utf-8", newline="") as handle:
        shifted_rows = list(csv.reader(handle))
    assert shifted_rows[0] == source_rows[0]
    assert sorted(shifted_rows[1:]) == sorted(source_rows[1:])


def test_human_audit_checklist_requires_independent_gold_review(tmp_path: Path) -> None:
    path = tmp_path / "audit.csv"
    write_human_audit_checklist(
        path,
        [
            {
                "task_id": "public_mtts:v2:test",
                "dataset": "m5",
                "family": "m5_revenue_window_extrema",
                "variant_kind": "base",
            }
        ],
    )

    header = path.read_text(encoding="utf-8").splitlines()[0].split(",")
    for field in (
        "question_oracle_equivalent",
        "blind_recompute_match",
        "winner_runner_up_verified",
        "checkpoint_arithmetic_verified",
        "boundary_and_tiebreak_verified",
    ):
        assert field in header


def test_oracle_evidence_canonicalizes_tolerance_noise_and_signed_zero() -> None:
    agreement = _oracle_agreement(
        {"zero": 0.0, "value": 1.0},
        {"zero": -1e-12, "value": 1.0 + 7e-12},
    )

    assert agreement["primary_answer_sha256"] == agreement["duckdb_answer_sha256"]
    assert agreement["numeric_comparison"]["max_absolute_difference"] == 0.0
