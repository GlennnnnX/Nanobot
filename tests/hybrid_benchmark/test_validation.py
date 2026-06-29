from __future__ import annotations

from pathlib import Path

import pytest

from hybrid_benchmark.validation import merge_tasks, validate_task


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


def test_validate_rejects_missing_input_file(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["input_files"] = [str(tmp_path / "missing.csv")]
    errors = validate_task(task, base_dir=tmp_path)
    assert "input file does not exist" in errors[0]


def test_merge_rejects_duplicate_task_id(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    with pytest.raises(ValueError, match="duplicate task_id"):
        merge_tasks([[task], [dict(task)]])
