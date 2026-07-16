from __future__ import annotations

from public_mtts_generator.v3.p2_cohort import select_fixed_cohort


def _pair(program: str, episode: str, task: str):
    agent = {"task_id": task}
    gold = {
        "task_id": task,
        "provenance": {
            "program_sha256": program * 64,
            "episode_sha256": episode * 64,
        },
    }
    return agent, gold


def test_fixed_cohort_round_robins_programs_before_second_episodes() -> None:
    rows = [
        _pair("b", "2", "b2"),
        _pair("a", "2", "a2"),
        _pair("b", "1", "b1"),
        _pair("a", "1", "a1"),
        _pair("c", "1", "c1"),
    ]

    selected, inventory = select_fixed_cohort(
        rows,
        count=4,
        excluded_task_ids=set(),
        max_episodes_per_program=2,
    )

    assert [pair[0]["task_id"] for pair in selected] == ["a1", "b1", "c1", "a2"]
    assert sum(row["status"] == "selected" for row in inventory) == 4


def test_fixed_cohort_excludes_calibration_and_deduplicates_exact_rows() -> None:
    keep = _pair("a", "1", "keep")
    rows = [keep, keep, _pair("b", "1", "calibration")]

    selected, inventory = select_fixed_cohort(
        rows,
        count=1,
        excluded_task_ids={"calibration"},
        max_episodes_per_program=2,
    )

    assert [pair[0]["task_id"] for pair in selected] == ["keep"]
    assert any(row["status"] == "duplicate_exact" for row in inventory)
    assert any(row["status"] == "excluded_calibration_split" for row in inventory)
