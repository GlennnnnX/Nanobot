from __future__ import annotations

from pathlib import Path

import pytest

from public_mtts_generator.v2.artifacts import question_for
from public_mtts_generator.v2.generate_pilot import (
    ContextRejectedError,
    _base_context,
    _bundle_candidate_metrics,
    _executor_spec,
)
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
    OLIST_DATE_SHIFT_DAYS,
    V21_PILOT_FAMILIES,
)


def test_v21_executor_specs_preserve_both_stage_boundaries() -> None:
    tables = {"sales": "sales.csv", "calendar": "calendar.csv", "prices": "p.csv"}
    m5_context = {
        "state_id": "ST",
        "store_ids": ["S1", "S2"],
    }
    m5 = _executor_spec(M5_CASCADE_FAMILY, m5_context, tables)
    assert m5["stage1_day_end"] == "d_1855"
    assert m5["stage2_day_start"] == "d_1856"
    assert m5["candidate_store_ids"] == ["S1", "S2"]
    assert "store_id" not in m5
    assert "dept_id" not in m5
    m5_question = question_for(M5_CASCADE_FAMILY, m5_context)
    assert "M5 state `ST` stores `S1`, `S2`" in m5_question
    assert "all 28 post-event days through event day + 27" in m5_question
    assert "baseline week and all 28 post-event days must lie inside Stage 2" in (
        m5_question
    )

    favorita = _executor_spec(
        FAVORITA_CASCADE_FAMILY,
        {
            "state": "Pichincha",
            "store_type": "A",
            "start_date": "2017-04-24",
            "end_date": "2017-08-13",
        },
        {
            "train": "train.csv",
            "items": "items.csv",
            "stores": "stores.csv",
            "transactions": "transactions.csv",
        },
    )
    assert favorita["stage1_campaign_start"] == "2017-05-22"
    assert favorita["stage1_campaign_end"] == "2017-06-18"
    assert favorita["stage2_start"] == "2017-06-19"

    shifted_context = {
        "state": "Pichincha",
        "store_type": "A",
        "start_date": "2018-04-23",
        "end_date": "2018-08-12",
    }
    shifted = _executor_spec(
        FAVORITA_CASCADE_FAMILY,
        shifted_context,
        favorita["tables"],
    )
    assert shifted["stage1_campaign_start"] == "2018-05-21"
    assert shifted["stage1_campaign_end"] == "2018-06-17"
    assert shifted["stage2_start"] == "2018-06-18"
    shifted_question = question_for(FAVORITA_CASCADE_FAMILY, shifted_context)
    assert "2018-05-21..2018-06-17" in shifted_question
    assert "2018-06-18 through 2018-08-12" in shifted_question

    olist_context = {
        "customer_state": "SP",
        "start_date": "2017-01-01",
        "end_date": "2018-08-31",
    }
    olist_tables = {
        role: f"{role}.csv"
        for role in (
            "customers",
            "orders",
            "items",
            "payments",
            "reviews",
            "products",
            "sellers",
            "translation",
        )
    }
    olist = _executor_spec(OLIST_CASCADE_FAMILY, olist_context, olist_tables)
    assert olist["stage1_end_date"] == "2017-12-31"
    assert olist["stage2_start_date"] == "2018-01-01"
    assert olist["end_date"] == "2018-08-31"
    assert olist["minimum_stage1_orders"] == 8

    shifted_olist_context = {
        "customer_state": "SP",
        "start_date": "2018-01-01",
        "end_date": "2019-08-31",
    }
    shifted_olist = _executor_spec(
        OLIST_CASCADE_FAMILY,
        shifted_olist_context,
        olist_tables,
    )
    assert OLIST_DATE_SHIFT_DAYS == 365
    assert shifted_olist["stage1_end_date"] == "2018-12-31"
    assert shifted_olist["stage2_start_date"] == "2019-01-01"
    shifted_olist_question = question_for(
        OLIST_CASCADE_FAMILY,
        shifted_olist_context,
    )
    assert "at least 8 distinct orders" in shifted_olist_question
    assert "100 * late_scope_item_value / total_scope_item_value" in (
        shifted_olist_question
    )
    assert "100 * late_allocated_payment / total_allocated_payment" in (
        shifted_olist_question
    )
    assert "positive total item value and positive total payment value" in (
        shifted_olist_question
    )

    delay = _executor_spec(
        OLIST_DELAY_CASCADE_FAMILY,
        olist_context,
        olist_tables,
    )
    assert delay["stage1_end_date"] == "2017-12-31"
    assert delay["stage2_start_date"] == "2018-01-01"
    assert delay["minimum_stage1_orders"] == 8
    assert delay["minimum_stage2_orders"] == 8
    assert delay["minimum_stage2_reviewed_orders"] == 1
    delay_question = question_for(OLIST_DELAY_CASCADE_FAMILY, olist_context)
    assert "actual-delivery calendar date minus estimated-delivery" in delay_question
    assert "A scope is eligible only if all six blocks" in delay_question
    assert "truly adjacent eligible calendar months" in delay_question
    assert "largest signed increase" in delay_question
    assert "2018-01-01 through 2019-08-31" in shifted_olist_question
    assert "2018-01-01 through 2018-12-31" in shifted_olist_question
    assert "2019-01 through 2019-08" in shifted_olist_question


def test_olist_context_exposes_fixed_horizon_without_gold_cropping() -> None:
    visible, diagnostics = _base_context(
        {"customer_state": "SP", "candidate_customers": 41_746},
        OLIST_CASCADE_FAMILY,
    )

    assert visible == {
        "customer_state": "SP",
        "start_date": "2017-01-01",
        "end_date": "2018-08-31",
    }
    assert diagnostics == {"source_candidate_customers": 41_746}


def test_v21_wrapper_requests_two_families_by_four_tasks(
    monkeypatch, tmp_path: Path
) -> None:
    import public_mtts_generator.v2.generate_v21_pilot as module

    observed = {}

    def fake_generate(**kwargs):
        observed.update(kwargs)
        return {"output_tree_sha256": "tree"}

    monkeypatch.setattr(module, "_generate_pilot", fake_generate)
    result = module.generate_v21_pilot(
        output_root=tmp_path / "out",
        olist_root=tmp_path / "olist",
        favorita_root=tmp_path / "favorita",
        favorita_train_cache=tmp_path / "cache.parquet",
    )

    assert result == {"output_tree_sha256": "tree"}
    assert observed["family_names"] == V21_PILOT_FAMILIES
    assert observed["olist_root"] == tmp_path / "olist"
    assert observed["m5_root"] is None
    assert observed["tasks_per_family"] == 4
    assert observed["tasks_per_family_overrides"] == {
        OLIST_DELAY_CASCADE_FAMILY: 3,
    }
    assert observed["pilot_label"] == "v2.1"


def test_v21_families_replace_easy_m5_with_olist() -> None:
    assert V21_PILOT_FAMILIES == (
        OLIST_DELAY_CASCADE_FAMILY,
        FAVORITA_CASCADE_FAMILY,
    )


def test_v21_difficulty_gate_rejects_single_stage1_candidate(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot.cascade_candidate_search_metrics",
        lambda spec, bundle: {
            "scanned_entity_count": 100,
            "scanned_window_count": 4,
            "eligible_candidate_count": 3,
            "stage1_candidate_count": 1,
            "stage2_candidate_count": 3,
        },
    )
    with pytest.raises(ContextRejectedError, match="Stage 1 candidates"):
        _bundle_candidate_metrics(
            FAVORITA_CASCADE_FAMILY,
            {"family": FAVORITA_CASCADE_FAMILY},
            tmp_path,
        )
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot.cascade_candidate_search_metrics",
        lambda spec, bundle: {
            "scanned_entity_count": 100,
            "scanned_window_count": 5,
            "eligible_candidate_count": 3,
            "stage1_candidate_count": 2,
            "stage2_candidate_count": 3,
        },
    )
    assert _bundle_candidate_metrics(
        FAVORITA_CASCADE_FAMILY,
        {"family": FAVORITA_CASCADE_FAMILY},
        tmp_path,
    )["stage1_candidate_count"] == 2


def test_delay_family_rejects_narrow_stage1_winner_margin(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "public_mtts_generator.v2.generate_pilot.olist_delay_candidate_search_metrics",
        lambda spec, bundle: {
            "scanned_entity_count": 100,
            "scanned_window_count": 14,
            "stage1_block_count": 6,
            "stage2_month_count": 8,
            "eligible_candidate_count": 7,
            "stage1_candidate_count": 4,
            "stage2_pair_count": 7,
            "stage1_winner_margin_days": 0.2,
        },
    )

    with pytest.raises(ContextRejectedError, match="winner margin"):
        _bundle_candidate_metrics(
            OLIST_DELAY_CASCADE_FAMILY,
            {"family": OLIST_DELAY_CASCADE_FAMILY},
            tmp_path,
        )
