from __future__ import annotations

import sys
from pathlib import Path

from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.result_summary import build_result_summary_markdown
from hybrid_benchmark.scripts.summarize_results import main


def test_result_summary_counts_run_and_score_status_by_source() -> None:
    markdown = build_result_summary_markdown(
        results=[
            {
                "task_id": "tablebench:t1",
                "source": "tablebench",
                "returncode": 0,
                "timed_out": False,
                "run_status": "ok",
                "run_error": "",
                "duration_s": 5.0,
                "reporting": {"headline_eligible": True, "exclusion_reason": ""},
            },
            {
                "task_id": "petshop:p1",
                "source": "petshop",
                "returncode": 0,
                "timed_out": False,
                "run_status": "failed",
                "run_error": "missing_final_answer",
                "duration_s": 40.0,
                "reporting": {
                    "headline_eligible": False,
                    "exclusion_reason": "native_petshop_evaluator_parity_unavailable",
                },
            },
        ],
        scores=[
            {
                "task_id": "tablebench:t1",
                "status": "needs_review",
                "reason": "free-form",
            },
            {
                "task_id": "petshop:p1",
                "status": "fail",
                "reason": "runner failed: missing_final_answer",
            },
        ],
        results_path="outputs/results.jsonl",
        scores_path="outputs/scores.jsonl",
        authoritative_tasks={
            "tablebench:t1": {
                "source": "tablebench",
                "track": "table_protocol",
                "reporting": {
                    "headline_eligible": True,
                    "exclusion_reason": "",
                },
            },
            "petshop:p1": {
                "source": "petshop",
                "track": "industrial_diagnosis",
                "reporting": {
                    "headline_eligible": False,
                    "exclusion_reason": ("native_petshop_evaluator_parity_unavailable"),
                },
            },
        },
        trust_status="manifest_bound",
    )

    assert "# Benchmark Run Summary" in markdown
    assert "- total_results: `2`" in markdown
    assert "- results: `outputs/results.jsonl`" in markdown
    assert "- scores: `outputs/scores.jsonl`" in markdown
    assert "| ok | 1 |" in markdown
    assert "| failed | 1 |" in markdown
    assert "| missing_final_answer | 1 |" in markdown
    assert "| needs_review | 1 |" in markdown
    assert "| fail | 1 |" in markdown
    assert "| tablebench | 1 | 1 | 0 | 0 | 1 | 0 |" in markdown
    assert "| petshop | 1 | 0 | 1 | 1 | 0 | 0 |" in markdown
    assert "## All-Source Run Matrix" in markdown
    assert "## Headline-Only Run Matrix" in markdown
    assert "- headline_total_results: `1`" in markdown
    assert "- headline_strict_pass: `0`" in markdown
    assert "- headline_strict_pass_rate: `0.0000`" in markdown
    assert "## Excluded From Headline" in markdown
    assert "native_petshop_evaluator_parity_unavailable" in markdown
    assert "`petshop:p1`" in markdown


def test_result_summary_missing_reporting_fails_closed() -> None:
    markdown = build_result_summary_markdown(
        results=[{"task_id": "legacy:1", "source": "tablebench", "run_status": "ok"}],
        scores=[{"task_id": "legacy:1", "status": "pass"}],
        results_path="results.jsonl",
        scores_path="scores.jsonl",
    )

    assert "- headline_total_results: `0`" in markdown
    assert "- headline_strict_pass_rate: `n/a`" in markdown
    assert "unmanifested_auxiliary_no_headline" in markdown
    assert "| tablebench | 1 | 1 | 0 | 0 | 0 | 1 |" in markdown


def test_result_summary_separates_timeout_observability_classes() -> None:
    results = [
        {
            "task_id": "fixture:visible",
            "source": "fixture",
            "run_status": "failed",
            "run_error": "timeout",
            "timeout_diagnostics": {
                "classification": "timeout_with_observable_trajectory",
                "last_observable_phase": "agent_tool_loop",
            },
        },
        {
            "task_id": "fixture:silent",
            "source": "fixture",
            "run_status": "failed",
            "run_error": "timeout",
            "timeout_diagnostics": {
                "classification": "timeout_without_observable_trajectory",
                "last_observable_phase": "initial_model_response_pending",
            },
        },
    ]
    scores = [
        {"task_id": result["task_id"], "status": "fail", "reason": "timeout"}
        for result in results
    ]
    tasks = {
        result["task_id"]: {
            "source": "fixture",
            "track": "fixture",
            "reporting": {
                "headline_eligible": False,
                "exclusion_reason": "diagnostic",
            },
        }
        for result in results
    }

    markdown = build_result_summary_markdown(
        results=results,
        scores=scores,
        results_path="results.jsonl",
        scores_path="scores.jsonl",
        authoritative_tasks=tasks,
    )

    assert "## All-Source Timeout Diagnostic Counts" in markdown
    assert "| timeout_with_observable_trajectory | 1 |" in markdown
    assert "| timeout_without_observable_trajectory | 1 |" in markdown
    assert "timeout_phase=`agent_tool_loop`" in markdown
    assert "timeout_phase=`initial_model_response_pending`" in markdown


def test_summarize_results_cli_writes_markdown(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    results_path = tmp_path / "results.jsonl"
    scores_path = tmp_path / "scores.jsonl"
    out_path = tmp_path / "summary.md"
    write_jsonl(
        results_path,
        [
            {
                "task_id": "tablebench:t1",
                "source": "tablebench",
                "returncode": 0,
                "timed_out": False,
                "run_status": "ok",
                "run_error": "",
                "duration_s": 5.0,
                "reporting": {"headline_eligible": True, "exclusion_reason": ""},
            }
        ],
    )
    write_jsonl(scores_path, [{"task_id": "tablebench:t1", "status": "needs_review"}])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "summarize_results.py",
            "--allow-unmanifested",
            "--results",
            str(results_path),
            "--scores",
            str(scores_path),
            "--out",
            str(out_path),
        ],
    )

    assert main() == 0

    assert "# Benchmark Run Summary" in out_path.read_text(encoding="utf-8")
    assert "wrote run summary" in capsys.readouterr().out


def test_result_summary_rejects_duplicate_or_nonmatching_scores() -> None:
    results = [{"task_id": "t1", "source": "fixture", "run_status": "ok"}]
    duplicate_scores = [
        {"task_id": "t1", "status": "pass"},
        {"task_id": "t1", "status": "fail"},
    ]

    try:
        build_result_summary_markdown(
            results=results,
            scores=duplicate_scores,
            results_path="results.jsonl",
            scores_path="scores.jsonl",
        )
    except ValueError as exc:
        assert "duplicate score task_id" in str(exc)
    else:
        raise AssertionError("duplicate scores must fail")
