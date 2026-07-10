from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.runner import build_prompt, expose_inputs, run_task_with_nanobot
from hybrid_benchmark.scripts.run_nanobot_pool import _read_existing_results, filter_tasks, main
from hybrid_benchmark.task_views import to_agent_task


def canonical_task(tmp_path: Path, task_id: str = "ts_skill:demo/001") -> dict:
    input_file = tmp_path / "input.csv"
    input_file.write_text("x,y\n1,2\n", encoding="utf-8")
    return {
        "task_id": task_id,
        "source": "ts_skill",
        "source_item_id": "001",
        "split": "test",
        "track": "controlled_ts_skill",
        "question": "What is y?",
        "input_files": [str(input_file)],
        "input_context": {"note": "fixture"},
        "gold_answer": {"value": 2},
        "gold_evidence": [],
        "gold_program": None,
        "skill_tags": ["SK1"],
        "failure_modes": [],
        "metrics": ["exact_match"],
        "answer_contract": "numeric",
        "validation": {},
        "provenance": {"source_path": "fixture", "license_note": "fixture"},
    }


def test_expose_inputs_copies_to_sanitized_task_directory(tmp_path: Path) -> None:
    task = canonical_task(tmp_path, task_id="ts_skill:demo/001")
    workspace = tmp_path / "workspace"

    exposed = expose_inputs(task, workspace)

    assert exposed == [Path("benchmark_input/ts_skill_demo_001/input.csv")]
    assert (workspace / exposed[0]).read_text(encoding="utf-8") == "x,y\n1,2\n"


def test_build_prompt_mentions_contract_context_question_and_paths(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    prompt = build_prompt(task, [Path("benchmark_input/ts_skill_demo_001/input.csv")])

    assert prompt.count("Answer contract:") == 1
    assert "Answer contract: numeric" in prompt
    assert "Task id: ts_skill:demo/001" in prompt
    assert "Source: ts_skill" in prompt
    assert "Track: controlled_ts_skill" in prompt
    assert "benchmark_input/ts_skill_demo_001/input.csv" in prompt
    assert "workspace/benchmark_input/ts_skill_demo_001/input.csv" not in prompt
    assert json.dumps(task["input_context"], ensure_ascii=False, sort_keys=True) in prompt
    assert "Question:\nWhat is y?" in prompt
    assert "Final answer:" in prompt
    assert "Intervention skill guidance:" not in prompt


def test_build_prompt_exposes_task_level_raw_json_schema_before_question(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    schema = {
        "type": "object",
        "required": ["answer"],
        "properties": {
            "answer": {
                "type": "object",
                "required": ["metric"],
                "properties": {"metric": {"type": "number"}},
                "additionalProperties": False,
            }
        },
        "additionalProperties": False,
    }
    task["answer_contract"] = "raw_json"
    task["expected_output_schema"] = schema
    task["input_context"] = {
        "note": "fixture",
        "expected_output_schema": {"type": "object", "required": ["wrong_schema"]},
    }

    prompt = build_prompt(task, [])
    serialized_schema = json.dumps(schema, ensure_ascii=False, sort_keys=True)

    assert f"Expected output JSON Schema:\n{serialized_schema}" in prompt
    assert prompt.index("Input context:") < prompt.index("Expected output JSON Schema:")
    assert prompt.index("Expected output JSON Schema:") < prompt.index("Question:")


def test_build_prompt_falls_back_from_empty_task_to_input_context_raw_json_schema(
    tmp_path: Path,
) -> None:
    task = canonical_task(tmp_path)
    schema = {
        "type": "object",
        "required": ["answer"],
        "properties": {"answer": {"type": "object"}},
    }
    task["answer_contract"] = "raw_json"
    task["expected_output_schema"] = {}
    task["input_context"] = {"expected_output_schema": schema}

    prompt = build_prompt(task, [])

    assert (
        f"Expected output JSON Schema:\n{json.dumps(schema, ensure_ascii=False, sort_keys=True)}"
        in prompt
    )


def test_build_prompt_omits_raw_json_schema_section_when_available_schemas_are_empty(
    tmp_path: Path,
) -> None:
    task = canonical_task(tmp_path)
    task["answer_contract"] = "raw_json"
    task["expected_output_schema"] = {}
    task["input_context"] = {"expected_output_schema": {}}

    prompt = build_prompt(task, [])

    assert "Expected output JSON Schema:" not in prompt


def test_build_prompt_includes_skill_guidance_when_requested(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    prompt = build_prompt(
        task,
        [Path("benchmark_input/ts_skill_demo_001/input.csv")],
        skill_prompt="Nanobot industrial diagnosis skill_profile: public_mtts_v1\n## final_raw_json_guard",
        skill_profile="public_mtts_v1",
    )

    assert "Intervention skill guidance:" in prompt
    assert "Skill profile: public_mtts_v1" in prompt
    assert "## final_raw_json_guard" in prompt


def test_build_prompt_does_not_direct_interval_tasks_to_context_windows(
    tmp_path: Path,
) -> None:
    task = canonical_task(tmp_path)
    task["answer_contract"] = "interval"
    task["input_context"] = {"root_cause_window": ["09:00", "09:05"]}

    prompt = build_prompt(task, [])

    assert "use the windows in the input context" not in prompt


def test_run_task_with_nanobot_uses_expected_command(monkeypatch, tmp_path: Path) -> None:
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="Reasoning\nFinal answer: OK\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:001"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    cmd = calls[0][0][0]
    assert cmd[:3] == ["nanobot", "agent", "--config"]
    assert cmd[3] == str(tmp_path / "config.json")
    assert cmd[4:8] == ["--workspace", str(tmp_path / "workspace"), "--session", "hybrid:ts_skill:001"]
    assert cmd[8:11] == ["--logs", "--no-markdown", "-m"]
    assert "Answer contract: numeric" in cmd[11]
    assert calls[0][1]["text"] is True
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1]["timeout"] == 10
    assert result["task_id"] == "ts_skill:001"
    assert result["source"] == "ts_skill"
    assert result["track"] == "controlled_ts_skill"
    assert result["returncode"] == 0
    assert result["stdout"] == "Reasoning\nFinal answer: OK"
    assert result["stderr"] == ""
    assert result["final_answer"] == "OK"
    assert result["final_answer_source"] == "stdout"
    assert result["runner_backend"] == "nanobot"
    assert result["run_status"] == "ok"
    assert result["run_error"] == ""
    assert result["prompt_metadata"]["answer_contract"] == "numeric"
    assert result["prompt_metadata"]["input_file_count"] == 1
    assert result["prompt_metadata"]["skill_profile"] == "baseline"
    assert result["prompt_metadata"]["skill_cards"] == []
    assert result["timeout_s"] == 10
    assert result["timed_out"] is False


def test_run_task_with_nanobot_prefers_session_final_answer(monkeypatch, tmp_path: Path) -> None:
    task = canonical_task(tmp_path, task_id="ts_skill:session-final")
    workspace = tmp_path / "workspace"

    def fake_run(*args, **kwargs):
        session_dir = workspace / "sessions"
        session_dir.mkdir(parents=True)
        (session_dir / "hybrid_ts_skill_session-final.jsonl").write_text(
            json.dumps({"role": "assistant", "content": "Draft\nFinal answer: session-ok"}) + "\n",
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="Wrapper banner\nFinal answer: stdout-wrong\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=task,
        config_path=tmp_path / "config.json",
        workspace=workspace,
        timeout_s=10,
    )

    assert result["run_status"] == "ok"
    assert result["final_answer"] == "session-ok"
    assert result["final_answer_source"] == "session"


def test_run_task_with_nanobot_returns_timeout_result(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=5, output="partial", stderr="slow")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:timeout"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=5,
    )

    assert result["returncode"] == 124
    assert result["stdout"] == "partial"
    assert result["stderr"] == "slow"
    assert result["timed_out"] is True
    assert result["timeout_s"] == 5
    assert result["run_status"] == "failed"
    assert result["run_error"] == "timeout"


def test_run_task_with_nanobot_marks_llm_errors_as_failed(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="Using config: config.json\nNB Nanobot\nError calling LLM: Connection error.\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:llm-error"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "llm_error"


def test_run_task_with_nanobot_marks_provider_quota_errors(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="🐈 nanobot\nError: {'code': 'AccountQuotaExceeded', 'message': 'quota exhausted'}\n",
            stderr="LLM transient error (attempt 1/3): error: {'code': 'accountquotaexceeded'}",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:quota"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "provider_quota_exceeded"


def test_run_task_with_nanobot_marks_billing_quota_text_as_provider_error(
    monkeypatch,
    tmp_path: Path,
) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout=(
                "The AI provider rejected the request because the API key is out of quota "
                "or the account is in arrears. Please top up / check the billing status."
            ),
            stderr="LLM returned error: account is in arrears",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:billing-quota"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "provider_quota_exceeded"


def test_run_task_with_nanobot_does_not_treat_answer_quota_text_as_provider_error(
    monkeypatch,
    tmp_path: Path,
) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="Final answer: The quota exceeded the forecast by 2 units.\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:quota-text"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["run_status"] == "ok"
    assert result["run_error"] == ""
    assert result["final_answer"] == "The quota exceeded the forecast by 2 units."


def test_run_task_with_nanobot_marks_missing_final_answer_as_failed(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="NB Nanobot\nI completed the tool steps but couldn't produce a final answer.\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:no-final-answer"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "missing_final_answer"


def test_run_task_with_nanobot_marks_empty_length_exhaustion(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="NB Nanobot\nI completed the tool steps but couldn't produce a final answer.\n",
            stderr="Empty response on turn 1: finish_reason=length completion_tokens=1024",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:length-exhausted"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "empty_content_length_exhausted"


def test_run_task_with_nanobot_marks_empty_final_response_with_retry_logs(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="NB Nanobot\nI completed the tool steps but couldn't produce a final answer.\n",
            stderr="Empty response on turn 1 after 2 retries; attempting finalization",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:empty-final"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "empty_final_response"


def test_run_task_with_nanobot_requires_final_answer_line(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="NB Nanobot\nThe answer is 42.\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:no-final-answer-line"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "failed"
    assert result["run_error"] == "missing_final_answer"


def test_run_task_with_nanobot_accepts_markdown_final_answer_label(monkeypatch, tmp_path: Path) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="NB Nanobot\n**Final answer:** 42\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:markdown-final-answer"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["returncode"] == 0
    assert result["run_status"] == "ok"
    assert result["run_error"] == ""


def test_filter_tasks_applies_ids_source_track_and_limit(tmp_path: Path) -> None:
    tasks = [
        canonical_task(tmp_path, task_id="ts_skill:001"),
        {**canonical_task(tmp_path, task_id="ts_skill:002"), "track": "ts_exam"},
        {**canonical_task(tmp_path, task_id="tablebench:001"), "source": "tablebench"},
    ]

    selected = filter_tasks(
        tasks,
        ids="ts_skill:001,tablebench:001",
        source="ts_skill",
        track="controlled_ts_skill",
        limit=1,
    )

    assert [task["task_id"] for task in selected] == ["ts_skill:001"]


def test_cli_writes_filtered_results(monkeypatch, tmp_path: Path, capsys) -> None:
    pool_path = tmp_path / "pool.jsonl"
    write_jsonl(
        pool_path,
        [
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:001")),
            to_agent_task(
                {**canonical_task(tmp_path, task_id="tablebench:001"), "source": "tablebench"}
            ),
        ],
    )
    out_path = tmp_path / "results.jsonl"

    def fake_run_task_with_nanobot(**kwargs):
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "returncode": 0,
            "duration_s": 0.01,
            "stdout": "OK",
            "stderr": "",
            "runner_backend": "nanobot",
            "prompt_metadata": {"answer_contract": kwargs["task"]["answer_contract"]},
        }

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
            "--source",
            "ts_skill",
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert [row["task_id"] for row in rows] == ["ts_skill:001"]
    assert "wrote 1 results" in capsys.readouterr().out


def test_cli_incremental_resume_skips_existing_results(monkeypatch, tmp_path: Path, capsys) -> None:
    pool_path = tmp_path / "pool.jsonl"
    write_jsonl(
        pool_path,
        [
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:001")),
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:002")),
        ],
    )
    out_path = tmp_path / "results.jsonl"
    write_jsonl(out_path, [{"task_id": "ts_skill:001", "run_status": "ok"}])
    called_task_ids: list[str] = []

    def fake_run_task_with_nanobot(**kwargs):
        called_task_ids.append(kwargs["task"]["task_id"])
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "returncode": 0,
            "duration_s": 0.01,
            "stdout": "Final answer: OK",
            "stderr": "",
            "final_answer": "OK",
            "final_answer_source": "stdout",
            "runner_backend": "nanobot",
            "run_status": "ok",
            "run_error": "",
            "prompt_metadata": {"answer_contract": kwargs["task"]["answer_contract"]},
        }

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
            "--incremental",
            "--resume",
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert called_task_ids == ["ts_skill:002"]
    assert [row["task_id"] for row in rows] == ["ts_skill:001", "ts_skill:002"]
    assert "1 resumed, 1 newly run" in capsys.readouterr().out


def test_cli_incremental_resume_repairs_trailing_partial_jsonl(
    monkeypatch,
    tmp_path: Path,
    capsys,
) -> None:
    pool_path = tmp_path / "pool.jsonl"
    write_jsonl(
        pool_path,
        [
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:001")),
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:002")),
        ],
    )
    out_path = tmp_path / "results.jsonl"
    out_path.write_text(
        json.dumps({"task_id": "ts_skill:001", "run_status": "ok"}) + "\n"
        '{"task_id": "ts_skill:partial"',
        encoding="utf-8",
    )
    called_task_ids: list[str] = []

    def fake_run_task_with_nanobot(**kwargs):
        called_task_ids.append(kwargs["task"]["task_id"])
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "returncode": 0,
            "duration_s": 0.01,
            "stdout": "Final answer: OK",
            "stderr": "",
            "final_answer": "OK",
            "final_answer_source": "stdout",
            "runner_backend": "nanobot",
            "run_status": "ok",
            "run_error": "",
            "prompt_metadata": {"answer_contract": kwargs["task"]["answer_contract"]},
        }

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
            "--incremental",
            "--resume",
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert called_task_ids == ["ts_skill:002"]
    assert [row["task_id"] for row in rows] == ["ts_skill:001", "ts_skill:002"]
    assert "1 resumed, 1 newly run" in capsys.readouterr().out


def test_read_existing_results_repairs_trailing_partial_utf8_row(tmp_path: Path) -> None:
    out_path = tmp_path / "results.jsonl"
    valid_line = b'{"task_id": "ts_skill:001", "run_status": "ok"}\n'
    partial_line = b'{"task_id": "ts_skill:partial", "text": "\xe4\xb8'
    out_path.write_bytes(valid_line + partial_line)

    rows = _read_existing_results(out_path, repair_trailing_partial=True)

    assert rows == [{"task_id": "ts_skill:001", "run_status": "ok"}]
    assert out_path.read_bytes() == valid_line


def test_read_existing_results_does_not_repair_non_finite_trailing_row(tmp_path: Path) -> None:
    out_path = tmp_path / "results.jsonl"
    original = b'{"task_id": "ts_skill:001"}\n{"value": NaN}'
    out_path.write_bytes(original)

    with pytest.raises(ValueError, match="non-finite"):
        _read_existing_results(out_path, repair_trailing_partial=True)

    assert out_path.read_bytes() == original


def test_cli_parallel_workers_use_per_task_workspaces(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "pool.jsonl"
    write_jsonl(
        pool_path,
        [
            to_agent_task(canonical_task(tmp_path, task_id="ts_skill:001")),
            to_agent_task(canonical_task(tmp_path, task_id="tablebench:002")),
        ],
    )
    out_path = tmp_path / "results.jsonl"
    used_workspaces: list[Path] = []

    def fake_run_task_with_nanobot(**kwargs):
        used_workspaces.append(kwargs["workspace"])
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "returncode": 0,
            "duration_s": 0.01,
            "stdout": "Final answer: OK",
            "stderr": "",
            "final_answer": "OK",
            "final_answer_source": "stdout",
            "runner_backend": "nanobot",
            "run_status": "ok",
            "run_error": "",
            "prompt_metadata": {"answer_contract": kwargs["task"]["answer_contract"]},
        }

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
            "--incremental",
            "--parallel-workers",
            "2",
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert {row["task_id"] for row in rows} == {"ts_skill:001", "tablebench:002"}
    assert set(used_workspaces) == {
        tmp_path / "workspace/parallel_workspaces/ts_skill_001",
        tmp_path / "workspace/parallel_workspaces/tablebench_002",
    }


def test_cli_forwards_skill_profile_and_cards(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "pool.jsonl"
    write_jsonl(
        pool_path,
        [to_agent_task(canonical_task(tmp_path, task_id="ts_skill:001"))],
    )
    out_path = tmp_path / "results.jsonl"
    forwarded: dict[str, object] = {}

    def fake_run_task_with_nanobot(**kwargs):
        forwarded.update(kwargs)
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "returncode": 0,
            "duration_s": 0.01,
            "stdout": "Final answer: OK",
            "stderr": "",
            "final_answer": "OK",
            "final_answer_source": "stdout",
            "runner_backend": "nanobot",
            "run_status": "ok",
            "run_error": "",
            "prompt_metadata": {"answer_contract": kwargs["task"]["answer_contract"]},
        }

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
            "--skill-profile",
            "public_mtts_v1",
            "--skill-card",
            "final_raw_json_guard",
        ],
    )

    assert main() == 0

    assert forwarded["skill_profile"] == "public_mtts_v1"
    assert forwarded["skill_cards"] == ["final_raw_json_guard"]
    assert "## final_raw_json_guard" in str(forwarded["skill_prompt"])


def test_cli_defaults_to_agent_tasks_pool(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "outputs/benchmark_pool/agent_tasks.jsonl"
    write_jsonl(
        pool_path,
        [to_agent_task(canonical_task(tmp_path, task_id="ts_skill:default"))],
    )
    out_path = tmp_path / "results.jsonl"
    called_task_ids: list[str] = []

    def fake_run_task_with_nanobot(**kwargs):
        called_task_ids.append(kwargs["task"]["task_id"])
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "run_status": "ok",
            "run_error": "",
        }

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(out_path),
        ],
    )

    assert main() == 0
    assert called_task_ids == ["ts_skill:default"]


def test_cli_rejects_combined_task_before_execution(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "combined.jsonl"
    write_jsonl(pool_path, [canonical_task(tmp_path, task_id="ts_skill:unsafe")])
    called = False

    def fake_run_task_with_nanobot(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("unsafe task must be rejected before execution")

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
        ],
    )

    with pytest.raises(ValueError, match=r"unsafe agent task ts_skill:unsafe.*gold_answer"):
        main()
    assert called is False


def test_cli_rejects_nested_oracle_before_execution(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "nested-unsafe.jsonl"
    unsafe_task = to_agent_task(canonical_task(tmp_path, task_id="ts_skill:nested-unsafe"))
    unsafe_task["input_context"] = {"rows": [{"oracle": {"gold_answer": 10}}]}
    write_jsonl(pool_path, [unsafe_task])
    called = False

    def fake_run_task_with_nanobot(**kwargs):
        nonlocal called
        called = True
        raise AssertionError("nested oracle must be rejected before execution")

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.run_nanobot_pool.run_task_with_nanobot",
        fake_run_task_with_nanobot,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_nanobot_pool.py",
            "--pool",
            str(pool_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
        ],
    )

    with pytest.raises(
        ValueError,
        match=re.escape("$.input_context.rows[0].oracle"),
    ):
        main()
    assert called is False


def test_run_nanobot_pool_script_direct_help_works() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "hybrid_benchmark/scripts/run_nanobot_pool.py"

    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "usage:" in result.stdout
