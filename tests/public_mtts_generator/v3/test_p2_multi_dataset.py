from pathlib import Path

import pytest

from public_mtts_generator.v3 import p2_multi_dataset


def test_render_intent_only_hides_plan_and_keeps_business_context() -> None:
    text = p2_multi_dataset.render_intent_only(
        dataset="bdg2",
        family="bdg2_weather_shock_recovery_cascade",
        fixed_context={
            "site_id": "Fox",
            "start": "2017-01-01",
            "end": "2017-04-01",
        },
        catalogs=[
            {"name": "electricity.csv", "columns": ["timestamp", "building_a"]},
            {"name": "weather.csv", "columns": ["timestamp", "airTemperature"]},
        ],
    )

    assert "Business intent:" in text
    assert "site_id" in text
    assert "airTemperature" in text
    assert "metric formula" in text
    assert "operator_dag" not in text
    assert "checkpoint" not in text
    assert "winner_margin" not in text
    assert "Return exactly one raw JSON object" in text


def test_render_intent_only_fails_closed_for_unknown_family() -> None:
    with pytest.raises(ValueError, match="unsupported P2 family"):
        p2_multi_dataset.render_intent_only(
            dataset="m5",
            family="made_up_family",
            fixed_context={"state": "CA"},
            catalogs=[{"name": "sales.csv", "columns": ["id", "d_1"]}],
        )


def test_fixed_selection_requires_every_family_quota() -> None:
    rows = []
    for family, quota in p2_multi_dataset.FAMILY_QUOTAS.items():
        dataset = next(
            name
            for name in p2_multi_dataset.DATASET_QUOTAS
            if family.startswith(name)
        )
        for index in range(quota):
            task_id = f"{family}:{index}"
            rows.append(
                (
                    {"task_id": task_id},
                    {
                        "task_id": task_id,
                        "provenance": {"dataset": dataset, "family": family},
                    },
                    Path("source"),
                )
            )

    selected = p2_multi_dataset._select_rows(reversed(rows))

    assert len(selected) == 50
    assert [row[0]["task_id"] for row in selected[:5]] == sorted(
        row[0]["task_id"]
        for row in rows
        if row[1]["provenance"]["family"]
        == "bdg2_post_shock_load_deviation"
    )

    with pytest.raises(ValueError, match="family quota source mismatch"):
        p2_multi_dataset._select_rows(rows[:-1])


def test_derived_task_id_is_deterministic_and_opaque() -> None:
    first = p2_multi_dataset._derived_task_id("public_mtts:v2:source:abc")
    second = p2_multi_dataset._derived_task_id("public_mtts:v2:source:abc")

    assert first == second
    assert first.startswith("public_mtts:v3:p2multi:")
    assert "source" not in first
    assert "abc" not in first
