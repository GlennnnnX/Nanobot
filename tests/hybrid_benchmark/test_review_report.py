from __future__ import annotations

import sys
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.review_report import build_review_report_html, load_session_rows
from hybrid_benchmark.scripts.build_review_report import main


def _task(task_id: str, *, gold_answer: str = "No") -> dict:
    return {
        "task_id": task_id,
        "source": "timeseries_exam",
        "track": "ts_exam",
        "question": "Are the two series from the same distribution?",
        "input_context": {"options": ["Yes", "No"]},
        "gold_answer": gold_answer,
        "gold_evidence": ["option: No"],
        "answer_contract": "free_form",
    }


def test_review_report_html_groups_results_scores_tasks_and_sessions() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "timeseries_exam:timeseries_exam_1",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 24.9,
                "stdout": "Reasoning\nFinal answer: No, they differ",
                "stderr": "",
            },
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "failed",
                "run_error": "missing_final_answer",
                "duration_s": 36.5,
                "stdout": "I completed the tool steps but couldn't produce a final answer.",
                "stderr": "",
            },
        ],
        scores=[
            {
                "task_id": "timeseries_exam:timeseries_exam_1",
                "status": "needs_review",
                "reason": "free-form heuristic review",
            },
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "status": "fail",
                "reason": "runner failed: missing_final_answer",
            },
        ],
        tasks=[
            _task("timeseries_exam:timeseries_exam_1"),
            _task("timeseries_exam:timeseries_exam_2", gold_answer="Decrease"),
        ],
        sessions_by_task_id={
            "timeseries_exam:timeseries_exam_2": [
                {"_type": "metadata", "key": "hybrid:timeseries_exam:timeseries_exam_2"},
                {"role": "user", "content": "Question:\nHow does amplitude change?"},
                {
                    "role": "assistant",
                    "content": "I completed the tool steps but couldn't produce a final answer.",
                },
            ]
        },
        summary_markdown="# Benchmark Run Summary\n\n## Run Status Counts\n",
        results_path="/tmp/results.jsonl",
        scores_path="/tmp/scores.jsonl",
        sessions_path="/tmp/sessions",
    )

    assert '<html lang="zh-CN">' in html
    assert "Nanobot Benchmark Review Report" in html
    assert "主语言为中文" not in html
    assert "不分析 hidden chain-of-thought" not in html
    assert "总览" in html
    assert "Run Status Counts" in html
    assert "Run Error Counts" in html
    assert "Score Counts" in html
    assert "missing_final_answer" in html
    assert "empty_final_response" in html
    assert "empty_content_length_exhausted" in html
    assert "content_correct_needs_review" in html
    assert "Model final answer" in html
    assert "No, they differ" in html
    assert "Trajectory" in html
    assert "assistant" in html
    assert "Question:" in html
    assert "&lt;" not in html


def test_review_report_html_escapes_visible_text() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "unsafe",
                "source": "x<script>",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 1,
                "stdout": "Final answer: <script>alert(1)</script>",
                "stderr": "",
            }
        ],
        scores=[{"task_id": "unsafe", "status": "needs_review", "reason": "<b>review</b>"}],
        tasks=[_task("unsafe", gold_answer="<gold>")],
        sessions_by_task_id={},
        summary_markdown="",
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        sessions_path=None,
    )

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;b&gt;review&lt;/b&gt;" in html
    assert "&lt;gold&gt;" in html


def test_review_report_prefers_result_final_answer_over_wrapped_stdout() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "timeseries_exam:timeseries_exam_3",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 2,
                "stdout": "Wrapper banner without final marker",
                "final_answer": "Decrease",
                "stderr": "",
            }
        ],
        scores=[
            {
                "task_id": "timeseries_exam:timeseries_exam_3",
                "status": "needs_review",
                "reason": "free-form heuristic review",
            }
        ],
        tasks=[
            {
                **_task("timeseries_exam:timeseries_exam_3", gold_answer="Decrease"),
                "input_context": {
                    "question_type": "multiple_choice",
                    "options": ["Increase", "Remain the same", "Decrease"],
                },
            }
        ],
        sessions_by_task_id={},
        summary_markdown="",
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        sessions_path=None,
    )

    assert "Wrapper banner without final marker" in html
    assert "未检测到 Final answer: 行" not in html
    assert '<span>taxonomy: <code>content_correct_needs_review</code></span>' in html


def test_review_report_uses_last_stdout_final_answer_marker() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "timeseries_exam:timeseries_exam_4",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 2,
                "stdout": "Final answer: Increase\nRetry\nFinal answer: Decrease",
                "stderr": "",
            }
        ],
        scores=[{"task_id": "timeseries_exam:timeseries_exam_4", "status": "pass", "reason": "ok"}],
        tasks=[
            {
                **_task("timeseries_exam:timeseries_exam_4", gold_answer="Decrease"),
                "input_context": {
                    "question_type": "multiple-choice",
                    "options": ["Increase", "Remain the same", "Decrease"],
                },
            }
        ],
        sessions_by_task_id={},
        summary_markdown="",
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        sessions_path=None,
    )

    assert '<span>taxonomy: <code>content_correct_needs_review</code></span>' in html
    assert "<pre>Decrease</pre>" in html


def test_review_report_marks_multiple_choice_option_mismatch_as_content_wrong() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 6.3,
                "stdout": "Reasoning\nFinal answer: Increase",
                "stderr": "",
            }
        ],
        scores=[
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "status": "needs_review",
                "reason": "free-form heuristic review",
            }
        ],
        tasks=[
            {
                **_task("timeseries_exam:timeseries_exam_2", gold_answer="Decrease"),
                "input_context": {
                    "question_type": "multiple-choice",
                    "options": ["Increase", "Remain the same", "Decrease"],
                },
            }
        ],
        sessions_by_task_id={},
        summary_markdown="",
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        sessions_path=None,
    )

    assert '<span>taxonomy: <code>content_wrong</code></span>' in html
    assert "content_correct_needs_review，需要人工确认后落库" not in html


def test_review_report_html_does_not_render_hidden_reasoning_fields() -> None:
    html = build_review_report_html(
        results=[
            {
                "task_id": "hidden",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 1,
                "stdout": "Final answer: OK",
                "stderr": "",
            }
        ],
        scores=[{"task_id": "hidden", "status": "pass", "reason": "ok"}],
        tasks=[_task("hidden")],
        sessions_by_task_id={
            "hidden": [
                {
                    "_type": "assistant_delta",
                    "reasoning_content": "private reasoning must not appear",
                    "content": "",
                    "timestamp": "2026-06-30T00:00:00",
                },
                {
                    "_type": "tool_call",
                    "tool_name": "python",
                    "reasoning_content": "also hidden",
                    "timestamp": "2026-06-30T00:00:01",
                },
            ]
        },
        summary_markdown="",
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        sessions_path=None,
    )

    assert "private reasoning must not appear" not in html
    assert "also hidden" not in html
    assert "assistant_delta" in html
    assert "tool_call" in html
    assert "tool_name" in html


def test_load_session_rows_maps_metadata_key_to_task_id(tmp_path: Path) -> None:
    session_path = tmp_path / "sessions" / "hybrid_timeseries_exam_timeseries_exam_2.jsonl"
    write_jsonl(
        session_path,
        [
            {
                "_type": "metadata",
                "key": "hybrid:timeseries_exam:timeseries_exam_2",
            },
            {"role": "assistant", "content": "visible output"},
        ],
    )

    sessions = load_session_rows(session_path.parent)

    assert sessions == {
        "timeseries_exam:timeseries_exam_2": [
            {"_type": "metadata", "key": "hybrid:timeseries_exam:timeseries_exam_2"},
            {"role": "assistant", "content": "visible output"},
        ]
    }


def test_build_review_report_cli_writes_html(monkeypatch, tmp_path: Path, capsys) -> None:
    results_path = tmp_path / "results.jsonl"
    scores_path = tmp_path / "scores.jsonl"
    pool_path = tmp_path / "pool.jsonl"
    summary_path = tmp_path / "summary.md"
    sessions_dir = tmp_path / "sessions"
    out_path = tmp_path / "review.html"
    write_jsonl(
        results_path,
        [
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "failed",
                "run_error": "missing_final_answer",
                "duration_s": 36.5,
                "stdout": "I completed the tool steps but couldn't produce a final answer.",
                "stderr": "",
            }
        ],
    )
    write_jsonl(
        scores_path,
        [
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "status": "fail",
                "reason": "runner failed: missing_final_answer",
            }
        ],
    )
    write_jsonl(pool_path, [_task("timeseries_exam:timeseries_exam_2")])
    summary_path.write_text("# Benchmark Run Summary\n", encoding="utf-8")
    write_jsonl(
        sessions_dir / "hybrid_timeseries_exam_timeseries_exam_2.jsonl",
        [
            {
                "_type": "metadata",
                "key": "hybrid:timeseries_exam:timeseries_exam_2",
            },
            {"role": "assistant", "content": "visible output"},
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_review_report.py",
            "--results",
            str(results_path),
            "--scores",
            str(scores_path),
            "--pool",
            str(pool_path),
            "--summary",
            str(summary_path),
            "--sessions",
            str(sessions_dir),
            "--out",
            str(out_path),
        ],
    )

    assert main() == 0

    html = out_path.read_text(encoding="utf-8")
    assert "Nanobot Benchmark Review Report" in html
    assert "missing_final_answer" in html
    assert "visible output" in html
    assert "wrote review report" in capsys.readouterr().out


def test_build_review_report_cli_requires_task_metadata(
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    results_path = tmp_path / "results.jsonl"
    scores_path = tmp_path / "scores.jsonl"
    out_path = tmp_path / "review.html"
    write_jsonl(
        results_path,
        [
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "source": "timeseries_exam",
                "track": "ts_exam",
                "run_status": "ok",
                "run_error": "",
                "duration_s": 6.3,
                "stdout": "Final answer: No",
                "stderr": "",
            }
        ],
    )
    write_jsonl(
        scores_path,
        [
            {
                "task_id": "timeseries_exam:timeseries_exam_2",
                "status": "needs_review",
                "reason": "free-form heuristic review",
            }
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "build_review_report.py",
            "--results",
            str(results_path),
            "--scores",
            str(scores_path),
            "--out",
            str(out_path),
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        main()

    assert exc_info.value.code == 2
    assert "--tasks or --pool" in capsys.readouterr().err
    assert not out_path.exists()
