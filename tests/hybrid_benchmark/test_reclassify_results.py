from hybrid_benchmark.scripts.reclassify_results import reclassify_rows


def test_reclassify_rows_accepts_final_answer_after_transient_error() -> None:
    rows = [
        {
            "final_answer": '{"decision":"complete"}',
            "returncode": 0,
            "run_error": "llm_error",
            "run_status": "failed",
            "stderr": "LLM transient error: Error calling LLM: Connection error.",
            "stdout": "Final answer present",
            "task_id": "task-1",
            "timed_out": False,
        }
    ]

    [row] = reclassify_rows(rows)

    assert row["run_status"] == "ok"
    assert row["run_error"] == ""
    assert row["run_classification"]["source_run_status"] == "failed"
    assert row["run_classification"]["source_run_error"] == "llm_error"


def test_reclassify_rows_keeps_unrecovered_llm_error_failed() -> None:
    rows = [
        {
            "final_answer": "",
            "returncode": 0,
            "run_error": "llm_error",
            "run_status": "failed",
            "stderr": "LLM returned error: Error calling LLM: Connection error.",
            "stdout": "Error calling LLM: Connection error.",
            "task_id": "task-1",
            "timed_out": False,
        }
    ]

    [row] = reclassify_rows(rows)

    assert row["run_status"] == "failed"
    assert row["run_error"] == "llm_error"
