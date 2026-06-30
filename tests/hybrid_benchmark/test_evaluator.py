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


def test_raw_json_evaluator_accepts_parseable_json() -> None:
    task = {
        "task_id": "j2",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": '{"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


def test_raw_json_evaluator_accepts_final_answer_json() -> None:
    task = {
        "task_id": "j3",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": 'Reasoning\nFinal answer: {"a": 1}\n'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


def test_ranked_list_evaluator_top1() -> None:
    task = {
        "task_id": "r1",
        "answer_contract": "ranked_list",
        "gold_answer": ["checkout", "db"],
        "validation": {},
    }
    result = {"stdout": "1. checkout\n2. db"}

    assert evaluate_one(task, result)["status"] == "pass"


def test_interval_evaluator_matches_evidence_terms() -> None:
    task = {
        "task_id": "i1",
        "answer_contract": "interval",
        "gold_answer": {},
        "gold_evidence": ["2026-01-01", "2026-01-03"],
        "validation": {},
    }
    result = {"stdout": "The incident lasted from 2026-01-01 to 2026-01-03."}

    assert evaluate_one(task, result)["status"] == "pass"


def test_sql_evaluator_needs_review() -> None:
    task = {
        "task_id": "s1",
        "answer_contract": "sql",
        "gold_answer": "select 1",
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "select 1"})

    assert scored["status"] == "needs_review"
    assert "sql execution evaluator not wired" in scored["reason"]


def test_free_form_evaluator_needs_review() -> None:
    task = {
        "task_id": "f1",
        "answer_contract": "free_form",
        "gold_answer": "review manually",
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "review manually"})

    assert scored["status"] == "needs_review"
    assert "free-form" in scored["reason"]


def test_free_form_multiple_choice_evaluator_fails_wrong_option() -> None:
    task = {
        "task_id": "mc1",
        "answer_contract": "free_form",
        "gold_answer": "Decrease",
        "input_context": {
            "question_type": "multiple-choice",
            "options": ["Increase", "Remain the same", "Decrease"],
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "Reasoning\nFinal answer: Increase"})

    assert scored["status"] == "fail"
    assert scored["reason"] == "multiple-choice option mismatch"


def test_free_form_multiple_choice_evaluator_passes_correct_option() -> None:
    task = {
        "task_id": "mc2",
        "answer_contract": "free_form",
        "gold_answer": "Decrease",
        "input_context": {
            "question_type": "multiple-choice",
            "options": ["Increase", "Remain the same", "Decrease"],
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "Final answer: Decrease"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "multiple-choice option matched"


def test_evaluator_fails_runner_failures_before_contract_review() -> None:
    task = {
        "task_id": "f2",
        "answer_contract": "free_form",
        "gold_answer": "review manually",
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "stdout": "I completed the tool steps but couldn't produce a final answer.",
            "run_status": "failed",
            "run_error": "missing_final_answer",
        },
    )

    assert scored["status"] == "fail"
    assert "runner failed: missing_final_answer" in scored["reason"]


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
