from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.scripts.evaluate_results import main
from hybrid_benchmark.evaluator import evaluate_one


def numeric_task() -> dict:
    return {
        "task_id": "n1",
        "answer_contract": "numeric",
        "gold_answer": {"value": 10},
        "validation": {"numeric_tolerance": 0.1},
    }


def test_numeric_evaluator_with_tolerance() -> None:
    result = {"stdout": "final answer: 10.05"}

    assert evaluate_one(numeric_task(), result)["status"] == "pass"


def test_raw_json_evaluator_rejects_prose() -> None:
    task = {
        "task_id": "j1",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": 'Here is JSON: {"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "fail"
    assert "not raw JSON" in scored["reason"]


def test_ranked_list_evaluator_top1() -> None:
    task = {
        "task_id": "r1",
        "answer_contract": "ranked_list",
        "gold_answer": ["checkout", "db"],
        "validation": {},
    }
    result = {"stdout": "1. checkout\n2. db"}

    assert evaluate_one(task, result)["status"] == "pass"


def test_cli_writes_matching_scores(monkeypatch, tmp_path: Path, capsys) -> None:
    pool_path = tmp_path / "pool.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    write_jsonl(
        pool_path,
        [
            numeric_task(),
            {
                "task_id": "missing-result",
                "answer_contract": "raw_json",
                "gold_answer": {},
                "validation": {},
            },
        ],
    )
    write_jsonl(
        results_path,
        [
            {"task_id": "n1", "stdout": "10.05"},
            {"task_id": "unknown", "stdout": "ignored"},
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--pool",
            str(pool_path),
            "--results",
            str(results_path),
            "--out",
            str(out_path),
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert [row["task_id"] for row in rows] == ["n1"]
    assert rows[0]["status"] == "pass"
    assert "wrote 1 scores" in capsys.readouterr().out


def test_evaluate_results_script_direct_help_works() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "hybrid_benchmark/scripts/evaluate_results.py"

    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "usage:" in result.stdout
