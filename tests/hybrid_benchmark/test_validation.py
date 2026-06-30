from __future__ import annotations

from pathlib import Path

import pytest

from hybrid_benchmark.validation import merge_tasks, validate_task, validate_tasks


def canonical_task(tmp_path: Path) -> dict:
    data_file = tmp_path / "input.csv"
    data_file.write_text("ts,value\n2026-01-01,1\n", encoding="utf-8")
    return {
        "task_id": "ts_skill:demo:001",
        "source": "ts_skill",
        "source_item_id": "001",
        "split": "test",
        "track": "controlled_ts_skill",
        "question": "What is the value?",
        "input_files": [str(data_file)],
        "input_context": {"table": "input.csv"},
        "gold_answer": {"value": 1},
        "gold_evidence": [{"file": str(data_file), "row": 2}],
        "gold_program": None,
        "skill_tags": ["SK1"],
        "failure_modes": ["F2_temporal_collapse"],
        "metrics": ["exact_match"],
        "answer_contract": "numeric",
        "validation": {"numeric_tolerance": 0.001},
        "provenance": {"source_path": "fixture", "license_note": "fixture"},
    }


def test_validate_accepts_canonical_task(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    errors = validate_task(task, base_dir=tmp_path)
    assert errors == []


def test_validate_rejects_unknown_track(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["track"] = "unknown_track"
    errors = validate_task(task, base_dir=tmp_path)
    assert "track must be one of" in errors[0]


def test_validate_rejects_non_string_track(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["track"] = ["bad"]
    errors = validate_task(task, base_dir=tmp_path)
    assert "track must be a string" in errors[0]


def test_validate_rejects_non_string_answer_contract(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["answer_contract"] = ["bad"]
    errors = validate_task(task, base_dir=tmp_path)
    assert "answer_contract must be a string" in errors[0]


def test_validate_rejects_basic_schema_type_mismatches(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["task_id"] = 123
    task["source"] = ["ts_skill"]
    task["source_item_id"] = 1
    task["split"] = None
    task["question"] = {"text": "What is the value?"}
    task["input_context"] = []
    task["gold_evidence"] = {"file": "input.csv"}

    errors = validate_task(task, base_dir=tmp_path)

    assert "task_id must be a string" in errors
    assert "source must be a string" in errors
    assert "source_item_id must be a string" in errors
    assert "split must be a string" in errors
    assert "question must be a string" in errors
    assert "input_context must be an object" in errors
    assert "gold_evidence must be a list" in errors


def test_validate_rejects_missing_input_file(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["input_files"] = [str(tmp_path / "missing.csv")]
    errors = validate_task(task, base_dir=tmp_path)
    assert "input file does not exist" in errors[0]


def test_validate_rejects_non_pathlike_input_file(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["input_files"] = [{"path": "x.csv"}]
    errors = validate_task(task, base_dir=tmp_path)
    assert "input file path must be a string or Path: {'path': 'x.csv'}" in errors[0]


def test_validate_tasks_aggregates_errors_by_task_id(tmp_path: Path) -> None:
    bad_track = canonical_task(tmp_path)
    bad_track["task_id"] = "bad-track"
    bad_track["track"] = ["bad"]
    bad_file = canonical_task(tmp_path)
    bad_file["task_id"] = "bad-file"
    bad_file["input_files"] = [tmp_path / "missing.csv"]

    failures = validate_tasks([bad_track, bad_file], base_dir=tmp_path)

    assert set(failures) == {"bad-track", "bad-file"}
    assert "track must be a string" in failures["bad-track"][0]
    assert "input file does not exist" in failures["bad-file"][0]


def test_merge_rejects_duplicate_task_id(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    with pytest.raises(ValueError, match="duplicate task_id"):
        merge_tasks([[task], [dict(task)]])
