from __future__ import annotations

from pathlib import Path

import pytest

from public_mtts_generator.v2.artifacts import question_for
from public_mtts_generator.v2.generate_pilot import (
    ContextRejectedError,
    _bundle_candidate_metrics,
    _executor_spec,
)
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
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
        m5_root=tmp_path / "m5",
        favorita_root=tmp_path / "favorita",
        favorita_train_cache=tmp_path / "cache.parquet",
    )

    assert result == {"output_tree_sha256": "tree"}
    assert observed["family_names"] == V21_PILOT_FAMILIES
    assert observed["tasks_per_family"] == 4
    assert observed["pilot_label"] == "v2.1"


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
