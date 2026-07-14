from __future__ import annotations

import json
from pathlib import Path

from public_mtts_generator.hard_candidates import build_candidates


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(rows[0])
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(str(row.get(column, "")) for column in columns))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _promotion_task(tmp_path: Path, task_id: str, *, expected_uplift: float) -> dict:
    task_dir = tmp_path / task_id.replace(":", "_")
    _write_csv(
        task_dir / "observations.csv",
        [
            {
                "date": "2026-01-01",
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "unit_sales": 10.0,
                "onpromotion": "False",
            },
            {
                "date": "2026-01-02",
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "unit_sales": 20.0,
                "onpromotion": "True",
            },
            {
                "date": "2026-01-03",
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "unit_sales": 30.0,
                "onpromotion": "True",
            },
        ],
    )
    (task_dir / "task_metadata.json").write_text(
        json.dumps(
            {
                "task_id": task_id,
                "source_dataset": "favorita",
                "task_family": "favorita_promotion_uplift_control",
                "row_count": 3,
                "bounded": True,
            }
        ),
        encoding="utf-8",
    )
    return {
        "task_id": task_id,
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "task_family": "favorita_promotion_uplift_control",
        "input_files": [str(task_dir / "observations.csv"), str(task_dir / "task_metadata.json")],
        "metadata": {"source_dataset": "favorita"},
        "gold_answer": {
            "answer": {
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "promotion_avg_sales": 25.0,
                "baseline_avg_sales": 10.0,
                "uplift_ratio": expected_uplift,
            },
            "numeric_answers": [
                {
                    "path": "answer.uplift_ratio",
                    "expected": expected_uplift,
                    "relative_tolerance": 0.05,
                }
            ],
        },
    }


def _source_shaped_promotion_task(tmp_path: Path, task_id: str, *, expected_uplift: float) -> dict:
    task_dir = tmp_path / task_id.replace(":", "_")
    _write_csv(
        task_dir / "train.csv",
        [
            {
                "id": 1,
                "date": "2026-01-01",
                "store_nbr": 1,
                "item_nbr": 101,
                "unit_sales": 10.0,
                "onpromotion": "False",
            },
            {
                "id": 2,
                "date": "2026-01-02",
                "store_nbr": 1,
                "item_nbr": 101,
                "unit_sales": 20.0,
                "onpromotion": "True",
            },
            {
                "id": 3,
                "date": "2026-01-03",
                "store_nbr": 1,
                "item_nbr": 101,
                "unit_sales": 30.0,
                "onpromotion": "True",
            },
        ],
    )
    _write_csv(
        task_dir / "items.csv",
        [{"item_nbr": 101, "family": "GROCERY", "class": 1, "perishable": 0}],
    )
    _write_csv(
        task_dir / "stores.csv",
        [{"store_nbr": 1, "city": "Quito", "state": "Pichincha", "type": "A", "cluster": 1}],
    )
    _write_csv(
        task_dir / "transactions.csv",
        [
            {"date": "2026-01-01", "store_nbr": 1, "transactions": 100},
            {"date": "2026-01-02", "store_nbr": 1, "transactions": 100},
            {"date": "2026-01-03", "store_nbr": 1, "transactions": 100},
        ],
    )
    _write_csv(
        task_dir / "oil.csv",
        [
            {"date": "2026-01-01", "dcoilwtico": 50.0},
            {"date": "2026-01-02", "dcoilwtico": 51.0},
            {"date": "2026-01-03", "dcoilwtico": 52.0},
        ],
    )
    _write_csv(
        task_dir / "holidays_events.csv",
        [
            {
                "date": "2026-01-02",
                "type": "Holiday",
                "locale": "National",
                "locale_name": "Ecuador",
                "description": "Fixture Holiday",
                "transferred": "False",
            }
        ],
    )
    (task_dir / "task_metadata.json").write_text(
        json.dumps(
            {
                "task_id": task_id,
                "source_dataset": "favorita",
                "task_family": "favorita_promotion_uplift_control",
                "row_count": 10,
                "bounded": True,
                "source_shaped_tables": True,
            }
        ),
        encoding="utf-8",
    )
    input_files = [
        task_dir / "train.csv",
        task_dir / "items.csv",
        task_dir / "stores.csv",
        task_dir / "transactions.csv",
        task_dir / "oil.csv",
        task_dir / "holidays_events.csv",
        task_dir / "task_metadata.json",
    ]
    return {
        "task_id": task_id,
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "task_family": "favorita_promotion_uplift_control",
        "input_files": [str(path) for path in input_files],
        "metadata": {"source_dataset": "favorita"},
        "gold_answer": {
            "answer": {
                "store_nbr": 1,
                "item_nbr": 101,
                "family": "GROCERY",
                "promotion_avg_sales": 25.0,
                "baseline_avg_sales": 10.0,
                "uplift_ratio": expected_uplift,
            },
            "numeric_answers": [
                {
                    "path": "answer.uplift_ratio",
                    "expected": expected_uplift,
                    "relative_tolerance": 0.05,
                }
            ],
        },
    }


def _source_shaped_m5_rolling_task(tmp_path: Path, task_id: str, *, pct_change: float) -> dict:
    task_dir = tmp_path / task_id.replace(":", "_")
    _write_csv(
        task_dir / "sales_train_validation.csv",
        [
            {
                "id": "FOODS_1_CA_1_validation",
                "item_id": "FOODS_1",
                "dept_id": "FOODS_1",
                "cat_id": "FOODS",
                "store_id": "CA_1",
                "state_id": "CA",
                "d_1": 10,
                "d_2": 10,
                "d_3": 10,
                "d_4": 10,
            }
        ],
    )
    _write_csv(
        task_dir / "calendar.csv",
        [
            {"d": "d_1", "date": "2026-01-01", "wm_yr_wk": 1},
            {"d": "d_2", "date": "2026-01-02", "wm_yr_wk": 1},
            {"d": "d_3", "date": "2026-01-03", "wm_yr_wk": 1},
            {"d": "d_4", "date": "2026-01-04", "wm_yr_wk": 1},
        ],
    )
    _write_csv(
        task_dir / "sell_prices.csv",
        [{"store_id": "CA_1", "item_id": "FOODS_1", "wm_yr_wk": 1, "sell_price": 1.0}],
    )
    (task_dir / "task_metadata.json").write_text(
        json.dumps(
            {
                "task_id": task_id,
                "source_dataset": "m5",
                "task_family": "m5_rolling_window_extrema",
                "row_count": 6,
                "bounded": True,
                "source_shaped_tables": True,
            }
        ),
        encoding="utf-8",
    )
    return {
        "task_id": task_id,
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "task_family": "m5_rolling_window_extrema",
        "input_files": [
            str(task_dir / "sales_train_validation.csv"),
            str(task_dir / "calendar.csv"),
            str(task_dir / "sell_prices.csv"),
            str(task_dir / "task_metadata.json"),
        ],
        "metadata": {"source_dataset": "m5"},
        "gold_answer": {
            "answer": {
                "store_id": "CA_1",
                "cat_id": "FOODS",
                "previous_window": {"start": "2026-01-01", "end": "2026-01-02"},
                "window": {"start": "2026-01-03", "end": "2026-01-04"},
                "previous_sales": 20.0,
                "current_sales": 20.0,
                "delta": 0.0,
                "pct_change": pct_change,
            },
            "numeric_answers": [
                {"path": "answer.delta", "expected": 0.0, "relative_tolerance": 0.05},
                {"path": "answer.pct_change", "expected": pct_change, "relative_tolerance": 0.05},
            ],
        },
    }


def test_build_candidates_recomputes_gold_from_source_shaped_tables(tmp_path: Path) -> None:
    task = _source_shaped_promotion_task(
        tmp_path,
        "public_mtts:favorita_0100",
        expected_uplift=1.5,
    )
    result = {
        "task_id": "public_mtts:favorita_0100",
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "read benchmark_input/public_mtts_favorita_0100/train.csv",
        "stderr": "",
    }
    score = {
        "task_id": "public_mtts:favorita_0100",
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidates = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert candidates[0]["gold_recomputed_from_bounded_input"] is True
    assert candidates[0]["harness_clean"] is True


def test_build_candidates_recompute_checks_m5_pct_change(tmp_path: Path) -> None:
    task = _source_shaped_m5_rolling_task(
        tmp_path,
        "public_mtts:m5_0100",
        pct_change=9.0,
    )
    result = {
        "task_id": "public_mtts:m5_0100",
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
    }
    score = {
        "task_id": "public_mtts:m5_0100",
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidates = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert candidates[0]["gold_recomputed_from_bounded_input"] is False
    assert candidates[0]["failure_attribution"] == "harness_gold_recompute_failed"


def test_build_candidates_classifies_timeout_and_score_fail(tmp_path: Path) -> None:
    tasks = [
        _promotion_task(tmp_path, "public_mtts:favorita_0001", expected_uplift=1.5),
        _promotion_task(tmp_path, "public_mtts:favorita_0002", expected_uplift=1.5),
    ]
    results = [
        {
            "task_id": "public_mtts:favorita_0001",
            "source": "public_mtts",
            "run_status": "failed",
            "run_error": "timeout",
            "duration_s": 300.0,
            "timeout_s": 300,
            "stdout": "read benchmark_input/public_mtts_favorita_0001/observations.csv",
            "stderr": "",
            "timeout_diagnostics": {
                "classification": "timeout_with_observable_trajectory",
                "last_observable_phase": "agent_tool_loop",
            },
        },
        {
            "task_id": "public_mtts:favorita_0002",
            "source": "public_mtts",
            "run_status": "ok",
            "run_error": "",
            "duration_s": 42.0,
            "timeout_s": 300,
            "stdout": "",
            "stderr": "",
        },
    ]
    scores = [
        {
            "task_id": "public_mtts:favorita_0001",
            "status": "fail",
            "reason": "runner failed: timeout",
        },
        {
            "task_id": "public_mtts:favorita_0002",
            "status": "fail",
            "reason": "numeric path missing: answer.uplift_ratio",
            "failure_type": "numeric_mismatch",
        },
    ]

    candidates = build_candidates(
        tasks=tasks,
        results=results,
        scores=scores,
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert [row["task_id"] for row in candidates] == [
        "public_mtts:favorita_0001",
        "public_mtts:favorita_0002",
    ]
    assert {row["harness_clean"] for row in candidates} == {True}
    assert {row["gold_recomputed_from_bounded_input"] for row in candidates} == {True}
    assert (
        candidates[0]["failure_attribution"]
        == "agent_framework_timeout_with_observable_trajectory"
    )
    assert candidates[1]["failure_attribution"] == "agent_framework_numeric_mismatch"
    assert candidates[1]["score_failure_type"] == "numeric_mismatch"
    assert candidates[0]["budget_timeout_diagnostic_candidate"] is True
    assert candidates[0]["hard_task_candidate"] is False
    assert candidates[0]["skill_optimization_candidate"] is False
    assert candidates[1]["budget_timeout_diagnostic_candidate"] is False
    assert candidates[1]["hard_task_candidate"] is True
    assert candidates[1]["skill_optimization_candidate"] is True


def test_build_candidates_does_not_promote_unobserved_timeout(tmp_path: Path) -> None:
    task = _promotion_task(
        tmp_path, "public_mtts:favorita_unobserved", expected_uplift=1.5
    )
    result = {
        "task_id": task["task_id"],
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
        "timeout_diagnostics": {
            "classification": "timeout_without_observable_trajectory",
            "last_observable_phase": "initial_model_response_pending",
        },
    }
    score = {
        "task_id": task["task_id"],
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidate = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=1,
    )[0]

    assert candidate["harness_clean"] is True
    assert candidate["hard_task_candidate"] is False
    assert candidate["skill_optimization_candidate"] is False
    assert candidate["budget_timeout_diagnostic_candidate"] is False
    assert (
        candidate["failure_attribution"]
        == "inconclusive_timeout_without_observable_trajectory"
    )


def test_build_candidates_keeps_legacy_timeout_unclassified(tmp_path: Path) -> None:
    task = _promotion_task(
        tmp_path, "public_mtts:favorita_legacy_timeout", expected_uplift=1.5
    )
    result = {
        "task_id": task["task_id"],
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
    }
    score = {
        "task_id": task["task_id"],
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidate = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=1,
    )[0]

    assert candidate["failure_attribution"] == "inconclusive_timeout_unclassified"
    assert candidate["hard_task_candidate"] is False
    assert candidate["budget_timeout_diagnostic_candidate"] is False


def test_build_candidates_keeps_unknown_timeout_classification_unclassified(
    tmp_path: Path,
) -> None:
    task = _promotion_task(
        tmp_path, "public_mtts:favorita_future_timeout", expected_uplift=1.5
    )
    result = {
        "task_id": task["task_id"],
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
        "timeout_diagnostics": {"classification": "future_timeout_class"},
    }
    score = {
        "task_id": task["task_id"],
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidate = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=1,
    )[0]

    assert candidate["failure_attribution"] == "inconclusive_timeout_unclassified"
    assert candidate["hard_task_candidate"] is False
    assert candidate["budget_timeout_diagnostic_candidate"] is False


def test_build_candidates_classifies_missing_final_answer_separately(tmp_path: Path) -> None:
    task = _promotion_task(tmp_path, "public_mtts:favorita_0005", expected_uplift=1.5)
    result = {
        "task_id": "public_mtts:favorita_0005",
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "missing_final_answer",
        "duration_s": 180.0,
        "timeout_s": 300,
        "stdout": "I completed the tool steps but couldn't produce a final answer.",
        "stderr": "",
    }
    score = {
        "task_id": "public_mtts:favorita_0005",
        "status": "fail",
        "reason": "runner failed: missing_final_answer",
    }

    candidates = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert candidates[0]["failure_attribution"] == "agent_framework_missing_final_answer"
    assert candidates[0]["harness_clean"] is True
    assert candidates[0]["hard_task_candidate"] is True


def test_build_candidates_counts_slow_success_as_hard_candidate(tmp_path: Path) -> None:
    task = _promotion_task(tmp_path, "public_mtts:favorita_0004", expected_uplift=1.5)
    result = {
        "task_id": "public_mtts:favorita_0004",
        "source": "public_mtts",
        "run_status": "ok",
        "run_error": "",
        "duration_s": 240.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
    }
    score = {
        "task_id": "public_mtts:favorita_0004",
        "status": "pass",
        "reason": "raw JSON structured specs matched",
    }

    candidates = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert candidates[0]["failure_attribution"] == "agent_framework_slow_success_after_data_access"
    assert candidates[0]["hard_task_candidate"] is True
    assert candidates[0]["score"] == "pass"


def test_build_candidates_flags_non_recomputable_gold(tmp_path: Path) -> None:
    task = _promotion_task(tmp_path, "public_mtts:favorita_0003", expected_uplift=9.0)
    result = {
        "task_id": "public_mtts:favorita_0003",
        "source": "public_mtts",
        "run_status": "failed",
        "run_error": "timeout",
        "duration_s": 300.0,
        "timeout_s": 300,
        "stdout": "",
        "stderr": "",
    }
    score = {
        "task_id": "public_mtts:favorita_0003",
        "status": "fail",
        "reason": "runner failed: timeout",
    }

    candidates = build_candidates(
        tasks=[task],
        results=[result],
        scores=[score],
        baseline_config="config.json",
        parallel_workers=3,
    )

    assert candidates[0]["gold_recomputed_from_bounded_input"] is False
    assert candidates[0]["harness_clean"] is False
    assert candidates[0]["failure_attribution"] == "harness_gold_recompute_failed"
