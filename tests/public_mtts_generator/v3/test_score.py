from __future__ import annotations

import json
from pathlib import Path

from public_mtts_generator.v3.score import score_files, score_result, summary


def _gold() -> dict:
    return {
        "task_id": "t1",
        "gold_answer": {"store_id": "s1", "event_date": "2020-01-02", "value": 1.25},
        "scoring": {
            "fields": {
                "store_id": {"value_type": "string", "absolute_tolerance": 0},
                "event_date": {"value_type": "date", "absolute_tolerance": 0},
                "value": {"value_type": "number", "absolute_tolerance": 1e-6},
            }
        },
    }


def test_score_separates_reasoning_error_from_runner_and_parse_noise() -> None:
    correct = score_result(
        {
            "run_status": "ok",
            "returncode": 0,
            "final_answer": '{"store_id":"s1","event_date":"2020-01-02","value":1.25}',
        },
        _gold(),
    )
    wrong = score_result(
        {
            "run_status": "ok",
            "returncode": 0,
            "final_answer": '{"store_id":"s1","event_date":"2020-01-02","value":2.0}',
        },
        _gold(),
    )
    parse = score_result(
        {"run_status": "ok", "returncode": 0, "final_answer": "not json"},
        _gold(),
    )
    runner = score_result(
        {"run_status": "timeout", "returncode": 124, "run_error": "timeout"},
        _gold(),
    )

    assert correct["strict_pass"] is True
    assert wrong["screened_hardness"] == "reasoning_error"
    assert parse["screened_hardness"] == "not_established"
    assert runner["failure_types"] == ["runner_invalid", "missing_final_answer"]
    observed = summary([correct, wrong, parse, runner])
    assert observed["strict_pass"] == 1
    assert observed["screened_reasoning_errors"] == 1
    assert observed["invalid_or_control_failures"] == 2


def test_score_rejects_nonfinite_and_schema_drift() -> None:
    observed = score_result(
        {
            "run_status": "ok",
            "returncode": 0,
            "final_answer": '{"store_id":"s1","event_date":"bad","value":NaN,"extra":1}',
        },
        _gold(),
    )
    assert observed["components"]["parse"]["status"] == "fail"
    assert observed["screened_hardness"] == "not_established"


def test_score_treats_wrong_json_type_as_schema_not_reasoning() -> None:
    observed = score_result(
        {
            "run_status": "ok",
            "returncode": 0,
            "final_answer": (
                '{"store_id":1,"event_date":"2020-01-02","value":1.25}'
            ),
        },
        _gold(),
    )

    assert observed["components"]["schema"]["status"] == "fail"
    assert observed["components"]["answer"]["status"] == "pass"
    assert observed["failure_types"] == ["type_mismatch"]
    assert observed["screened_hardness"] == "not_established"


def test_score_files_can_select_one_task_without_missing_row_noise(
    tmp_path: Path,
) -> None:
    result_path = tmp_path / "results.jsonl"
    gold_path = tmp_path / "gold.jsonl"
    result_path.write_text(
        json.dumps(
            {
                "task_id": "t1",
                "run_status": "ok",
                "returncode": 0,
                "final_answer": (
                    '{"store_id":"s1","event_date":"2020-01-02","value":2.0}'
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    other = _gold() | {"task_id": "t2"}
    gold_path.write_text(
        "\n".join(json.dumps(row) for row in (_gold(), other)) + "\n",
        encoding="utf-8",
    )

    scores = score_files(result_path, gold_path, selected_ids={"t1"})

    assert [score["task_id"] for score in scores] == ["t1"]
    assert scores[0]["screened_hardness"] == "reasoning_error"
