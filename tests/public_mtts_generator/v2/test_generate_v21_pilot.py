from __future__ import annotations

from pathlib import Path

from public_mtts_generator.v2.generate_pilot import _executor_spec
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
    V21_PILOT_FAMILIES,
)


def test_v21_executor_specs_preserve_both_stage_boundaries() -> None:
    tables = {"sales": "sales.csv", "calendar": "calendar.csv", "prices": "p.csv"}
    m5 = _executor_spec(M5_CASCADE_FAMILY, {"store_id": "S1"}, tables)
    assert m5["stage1_day_end"] == "d_1855"
    assert m5["stage2_day_start"] == "d_1856"
    assert "dept_id" not in m5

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
