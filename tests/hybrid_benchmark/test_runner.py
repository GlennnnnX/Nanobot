from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import stable_task_slug
from hybrid_benchmark.runner import (
    build_prompt,
    expose_inputs,
    materialize_task_inputs,
    plan_task_inputs,
    prepare_task_workspace,
    run_task_with_nanobot,
)
from hybrid_benchmark.scripts.run_nanobot_pool import (
    _read_existing_results,
    filter_tasks,
    main,
)
from hybrid_benchmark.task_views import to_agent_task, to_gold_key


def canonical_task(tmp_path: Path, task_id: str = "ts_skill:demo/001") -> dict:
    input_file = tmp_path / "input.csv"
    input_file.write_text("x,y\n1,2\n", encoding="utf-8")
    config_path = tmp_path / "config.json"
    if not config_path.exists():
        config_path.write_text(
            json.dumps(
                {
                    "agents": {
                        "defaults": {
                            "provider": "fixture-provider",
                            "model": "fixture-model",
                        }
                    },
                    "tools": {"restrictToWorkspace": True},
                }
            ),
            encoding="utf-8",
        )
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
        "reporting": {
            "headline_eligible": False,
            "exclusion_reason": "runner_fixture_auxiliary",
        },
        "validation": {},
        "provenance": {"source_path": "fixture", "license_note": "fixture"},
    }


def test_expose_inputs_copies_to_sanitized_task_directory(tmp_path: Path) -> None:
    task = canonical_task(tmp_path, task_id="ts_skill:demo/001")
    workspace = tmp_path / "workspace"

    exposed = expose_inputs(task, workspace)

    assert exposed == [Path("benchmark_input/ts_skill_demo_001/input.csv")]
    assert (workspace / exposed[0]).read_text(encoding="utf-8") == "x,y\n1,2\n"


def test_plan_task_inputs_is_read_only_and_resolves_relative_paths_from_input_root(
    tmp_path: Path,
) -> None:
    input_root = tmp_path / "bundle"
    source = input_root / "tables/input.csv"
    source.parent.mkdir(parents=True)
    source.write_text("x,y\n1,2\n", encoding="utf-8")
    task = canonical_task(tmp_path, task_id="ts_skill:relative")
    task["input_files"] = ["tables/input.csv"]
    workspace = tmp_path / "workspace"

    plan = plan_task_inputs(
        task,
        input_root=input_root,
        task_slug="relative--abc123",
    )

    assert not workspace.exists()
    assert plan[0]["source_path"] == source.resolve()
    assert plan[0]["declared_path"] == "tables/input.csv"
    assert plan[0]["exposed_path"] == Path("benchmark_input/relative--abc123/input.csv")
    assert len(plan[0]["sha256"]) == 64


def test_plan_task_inputs_rejects_escape_and_duplicate_target_basenames(
    tmp_path: Path,
) -> None:
    input_root = tmp_path / "bundle"
    for relative in ("a/input.csv", "b/input.csv"):
        path = input_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n1\n", encoding="utf-8")
    task = canonical_task(tmp_path, task_id="ts_skill:bad-inputs")

    task["input_files"] = ["../outside.csv"]
    with pytest.raises(ValueError, match="escapes input_root"):
        plan_task_inputs(task, input_root=input_root, task_slug="bad--1")

    task["input_files"] = ["a/input.csv", "b/input.csv"]
    with pytest.raises(ValueError, match="duplicate input basename"):
        plan_task_inputs(task, input_root=input_root, task_slug="bad--1")


def test_materialize_task_inputs_rechecks_source_and_target_hashes(
    tmp_path: Path,
) -> None:
    task = canonical_task(tmp_path, task_id="ts_skill:copy")
    plan = plan_task_inputs(task, input_root=tmp_path, task_slug="copy--abc")
    workspace = tmp_path / "workspace"

    exposed = materialize_task_inputs(input_plan=plan, workspace=workspace)

    assert exposed == [Path("benchmark_input/copy--abc/input.csv")]
    assert (workspace / exposed[0]).read_bytes() == (
        tmp_path / "input.csv"
    ).read_bytes()

    (tmp_path / "input.csv").write_text("drifted\n", encoding="utf-8")
    with pytest.raises(ValueError, match="source input drift"):
        materialize_task_inputs(input_plan=plan, workspace=tmp_path / "other")


def test_prepare_task_workspace_recreates_only_direct_non_symlink_child(
    tmp_path: Path,
) -> None:
    tasks_root = tmp_path / "runs/run/tasks"
    task_workspace = tasks_root / "task--abc"
    task_workspace.mkdir(parents=True)
    (task_workspace / "stale.txt").write_text("stale", encoding="utf-8")

    prepare_task_workspace(tasks_root=tasks_root, task_workspace=task_workspace)

    assert task_workspace.is_dir()
    assert not (task_workspace / "stale.txt").exists()

    with pytest.raises(ValueError, match="direct child"):
        prepare_task_workspace(
            tasks_root=tasks_root,
            task_workspace=tasks_root / "nested/task",
        )

    outside = tmp_path / "outside"
    outside.mkdir()
    link = tasks_root / "linked--task"
    link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        prepare_task_workspace(tasks_root=tasks_root, task_workspace=link)


def test_build_prompt_mentions_contract_context_question_and_paths(
    tmp_path: Path,
) -> None:
    task = canonical_task(tmp_path)
    prompt = build_prompt(task, [Path("benchmark_input/ts_skill_demo_001/input.csv")])

    assert prompt.count("Answer contract:") == 1
    assert "Answer contract: numeric" in prompt
    assert "Task id: ts_skill:demo/001" in prompt
    assert "Source: ts_skill" in prompt
    assert "Track: controlled_ts_skill" in prompt
    assert "benchmark_input/ts_skill_demo_001/input.csv" in prompt
    assert "workspace/benchmark_input/ts_skill_demo_001/input.csv" not in prompt
    assert (
        json.dumps(task["input_context"], ensure_ascii=False, sort_keys=True) in prompt
    )
    assert "Question:\nWhat is y?" in prompt
    assert "Final answer:" in prompt
    assert "Intervention skill guidance:" not in prompt


def test_build_prompt_exposes_task_level_raw_json_schema_before_question(
    tmp_path: Path,
) -> None:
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


def test_run_task_with_nanobot_uses_expected_command(
    monkeypatch, tmp_path: Path
) -> None:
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
    assert cmd[4:8] == [
        "--workspace",
        str(tmp_path / "workspace"),
        "--session",
        "hybrid:ts_skill:001",
    ]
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


def test_run_task_with_nanobot_uses_exact_prebuilt_prompt_and_session_contract(
    monkeypatch,
    tmp_path: Path,
) -> None:
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout="Final answer: OK\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    prompt = "exact prebuilt prompt"
    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:official"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
        prompt=prompt,
        exposed_input_paths=[Path("benchmark_input/task/input.csv")],
        session_id="hybrid:run-1:task--abc",
        session_file=Path("sessions/hybrid_run-1_task--abc.jsonl"),
    )

    cmd = calls[0][0][0]
    assert cmd[7] == "hybrid:run-1:task--abc"
    assert cmd[-1] == prompt
    assert (
        result["prompt_metadata"]["prompt_sha256"]
        == hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    )


def test_run_task_with_nanobot_prefers_session_final_answer(
    monkeypatch, tmp_path: Path
) -> None:
    task = canonical_task(tmp_path, task_id="ts_skill:session-final")
    workspace = tmp_path / "workspace"

    def fake_run(*args, **kwargs):
        session_dir = workspace / "sessions"
        session_dir.mkdir(parents=True)
        (session_dir / "hybrid_ts_skill_session-final.jsonl").write_text(
            json.dumps(
                {"role": "assistant", "content": "Draft\nFinal answer: session-ok"}
            )
            + "\n",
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


def test_run_task_with_nanobot_returns_timeout_result(
    monkeypatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "workspace"
    session = workspace / "sessions/hybrid_ts_skill_timeout.jsonl"

    def fake_run(*args, **kwargs):
        session.parent.mkdir(parents=True)
        write_jsonl(
            session,
            [
                {"_type": "metadata", "metadata": {"pending_user_turn": True}},
                {"role": "user", "content": args[0][-1]},
            ],
        )
        raise subprocess.TimeoutExpired(
            args[0], timeout=5, output="partial", stderr="slow"
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:timeout"),
        config_path=tmp_path / "config.json",
        workspace=workspace,
        timeout_s=5,
    )

    assert result["returncode"] == 124
    assert result["stdout"] == "partial"
    assert result["stderr"] == "slow"
    assert result["timed_out"] is True
    assert result["timeout_s"] == 5
    assert result["run_status"] == "failed"
    assert result["run_error"] == "timeout"
    assert result["timeout_diagnostics"] == {
        "classification": "timeout_without_observable_trajectory",
        "last_observable_phase": "initial_model_response_pending",
        "prompt_persisted": True,
        "checkpoint_phase": None,
        "checkpoint_iteration": None,
        "logged_tool_call_count": 0,
        "tool_call_type_counts": {},
        "repeated_tool_call_count": 0,
        "provider_transient_error_count": 0,
        "likely_timeout_attribution": "startup_or_initial_response_wait",
        "stdout_model_output_present": False,
        "session_assistant_row_count": 0,
        "session_tool_row_count": 0,
    }


def test_run_task_with_nanobot_reports_observable_tool_loop_timeout(
    monkeypatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "workspace"
    session = workspace / "sessions/hybrid_ts_skill_tool-loop.jsonl"

    def fake_run(*args, **kwargs):
        session.parent.mkdir(parents=True)
        write_jsonl(
            session,
            [
                {
                    "_type": "metadata",
                    "metadata": {
                        "runtime_checkpoint": {
                            "phase": "tools_completed",
                            "iteration": 12,
                        }
                    },
                },
                {"role": "user", "content": args[0][-1]},
            ],
        )
        raise subprocess.TimeoutExpired(
            args[0],
            timeout=5,
            output="working through the data",
            stderr="Tool call: grep({})\nTool call: exec({})",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:tool-loop"),
        config_path=tmp_path / "config.json",
        workspace=workspace,
        timeout_s=5,
    )

    assert result["run_error"] == "timeout"
    assert result["timeout_diagnostics"] == {
        "classification": "timeout_with_observable_trajectory",
        "last_observable_phase": "agent_tool_loop",
        "prompt_persisted": True,
        "checkpoint_phase": "tools_completed",
        "checkpoint_iteration": 12,
        "logged_tool_call_count": 2,
        "tool_call_type_counts": {"exec": 1, "grep": 1},
        "repeated_tool_call_count": 0,
        "provider_transient_error_count": 0,
        "likely_timeout_attribution": "long_running_agent_trajectory",
        "stdout_model_output_present": False,
        "session_assistant_row_count": 0,
        "session_tool_row_count": 0,
    }


def test_timeout_diagnostics_ignore_stale_session_trajectory(
    monkeypatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "workspace"
    session = workspace / "sessions/hybrid_ts_skill_stale.jsonl"
    session.parent.mkdir(parents=True)
    stale_rows = [
        {
            "_type": "metadata",
            "metadata": {
                "runtime_checkpoint": {"phase": "tools_completed", "iteration": 9}
            },
        },
        {"role": "user", "content": "old prompt"},
    ]
    write_jsonl(session, stale_rows)

    def fake_run(*args, **kwargs):
        write_jsonl(
            session,
            [
                *stale_rows,
                {"role": "assistant", "content": "restored old work"},
                {"role": "tool", "content": "restored old result"},
                {"role": "user", "content": args[0][-1]},
            ],
        )
        raise subprocess.TimeoutExpired(args[0], timeout=5, output="", stderr="slow")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:stale"),
        config_path=tmp_path / "config.json",
        workspace=workspace,
        timeout_s=5,
    )

    diagnostics = result["timeout_diagnostics"]
    assert diagnostics["classification"] == "timeout_without_observable_trajectory"
    assert diagnostics["last_observable_phase"] == "initial_model_response_pending"
    assert diagnostics["prompt_persisted"] is True
    assert diagnostics["checkpoint_phase"] is None
    assert diagnostics["session_assistant_row_count"] == 0
    assert diagnostics["session_tool_row_count"] == 0


def test_timeout_diagnostics_ignore_unchanged_identical_prompt_session(
    monkeypatch, tmp_path: Path
) -> None:
    workspace = tmp_path / "workspace"
    session_file = Path("sessions/repeated.jsonl")
    session = workspace / session_file
    session.parent.mkdir(parents=True)
    prompt = "identical prompt"
    write_jsonl(
        session,
        [
            {"_type": "metadata", "metadata": {}},
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": "old work"},
            {"role": "tool", "content": "old result"},
        ],
    )

    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], timeout=5, output="", stderr="slow")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:repeated"),
        config_path=tmp_path / "config.json",
        workspace=workspace,
        timeout_s=5,
        prompt=prompt,
        exposed_input_paths=[],
        session_id="hybrid:repeated",
        session_file=session_file,
    )

    diagnostics = result["timeout_diagnostics"]
    assert diagnostics["classification"] == "timeout_without_observable_trajectory"
    assert diagnostics["prompt_persisted"] is False
    assert diagnostics["session_assistant_row_count"] == 0
    assert diagnostics["session_tool_row_count"] == 0


def test_timeout_diagnostics_detect_partial_streamed_model_output(
    monkeypatch, tmp_path: Path
) -> None:
    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            args[0],
            timeout=5,
            output="Using config: config.json\n\nQA Auditor\nStill reasoning through joins",
            stderr="Processing message from cli:user",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    task = canonical_task(tmp_path, task_id="ts_skill:partial-stream")
    config_path = tmp_path / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    monkeypatch.setenv("TEST_BOT_NAME", "Auditor")
    monkeypatch.setenv("TEST_BOT_ICON", "QA")
    config["agents"]["defaults"].update(
        {"botName": "${TEST_BOT_NAME}", "botIcon": "${TEST_BOT_ICON}"}
    )
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_task_with_nanobot(
        task=task,
        config_path=config_path,
        workspace=tmp_path / "workspace",
        timeout_s=5,
    )

    diagnostics = result["timeout_diagnostics"]
    assert diagnostics["classification"] == "timeout_with_observable_trajectory"
    assert diagnostics["last_observable_phase"] == "model_stream_output"
    assert diagnostics["stdout_model_output_present"] is True


def test_timeout_diagnostics_flag_repeated_agent_loop_and_provider_retries(
    monkeypatch, tmp_path: Path
) -> None:
    def fake_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            args[0],
            timeout=5,
            output="Using config: config.json\n\nNB Nanobot\nStill checking candidates",
            stderr=(
                "Tool call: grep({\"pattern\": \"same\"})\n"
                "Tool call: grep({\"pattern\": \"same\"})\n"
                "Tool call: grep({\"pattern\": \"same\"})\n"
                "Tool call: grep({\"pattern\": \"same\"})\n"
                "LLM transient error (attempt 1/3), retrying: connection error\n"
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:mixed-timeout"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=5,
    )

    diagnostics = result["timeout_diagnostics"]
    assert diagnostics["classification"] == "timeout_with_observable_trajectory"
    assert diagnostics["tool_call_type_counts"] == {"grep": 4}
    assert diagnostics["repeated_tool_call_count"] == 3
    assert diagnostics["provider_transient_error_count"] == 1
    assert (
        diagnostics["likely_timeout_attribution"]
        == "mixed_agent_loop_and_provider_delay"
    )


def test_run_task_with_nanobot_marks_llm_errors_as_failed(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_accepts_answer_after_recovered_llm_error(
    monkeypatch, tmp_path: Path
) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout='Final answer: {"decision":"complete"}\n',
            stderr=(
                "LLM transient error (attempt 1/3), retrying in 1s: "
                "Error calling LLM: Connection error.\n"
                "LLM_EVENT event=request_completed finish_reason=stop\n"
            ),
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:recovered-llm-error"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["run_status"] == "ok"
    assert result["run_error"] == ""
    assert result["final_answer"] == '{"decision":"complete"}'


def test_run_task_with_nanobot_marks_provider_quota_errors(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_marks_missing_final_answer_as_failed(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_marks_empty_length_exhaustion(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_marks_empty_final_response_with_retry_logs(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_requires_final_answer_line(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_accepts_markdown_final_answer_label(
    monkeypatch, tmp_path: Path
) -> None:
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


def test_run_task_with_nanobot_unwraps_exact_json_final_answer_fence(
    monkeypatch, tmp_path: Path
) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(
            args=args[0],
            returncode=0,
            stdout=(
                "NB Nanobot\n**Final answer:** ```json\n"
                '{"decision":"store-1"}\n```\n'
            ),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = run_task_with_nanobot(
        task=canonical_task(tmp_path, task_id="ts_skill:fenced-json-final-answer"),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )

    assert result["run_status"] == "ok"
    assert result["final_answer"] == '{"decision":"store-1"}'
    assert result["final_answer_source"] == "stdout"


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
                {
                    **canonical_task(tmp_path, task_id="tablebench:001"),
                    "source": "tablebench",
                }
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


def test_manifest_bound_run_can_be_officially_evaluated(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from hybrid_benchmark.scripts.evaluate_results import main as evaluate_main

    authoring = canonical_task(tmp_path, task_id="ts_skill:official-eval")
    pool_path = tmp_path / "agent_tasks.jsonl"
    gold_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    scores_path = tmp_path / "scores.jsonl"
    manifest_path = tmp_path / "run_manifest.json"
    evaluation_manifest_path = tmp_path / "evaluation_manifest.json"
    write_jsonl(pool_path, [to_agent_task(authoring)])
    write_jsonl(gold_path, [to_gold_key(authoring)])

    def fake_run_task_with_nanobot(**kwargs):
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "stdout": "Final answer: 2",
            "final_answer": "2",
            "run_status": "ok",
            "run_error": "",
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
            str(results_path),
            "--run-id",
            "official-eval",
            "--manifest",
            str(manifest_path),
        ],
    )
    assert main() == 0

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--agent-tasks",
            str(pool_path),
            "--gold-key",
            str(gold_path),
            "--results",
            str(results_path),
            "--manifest",
            str(manifest_path),
            "--evaluation-manifest",
            str(evaluation_manifest_path),
            "--out",
            str(scores_path),
        ],
    )
    assert evaluate_main() == 0

    score = read_jsonl(scores_path)[0]
    assert score["status"] == "pass"
    assert score["run_id"] == "official-eval"
    assert score["evaluation_trust"] == "manifest_bound"
    assert (
        score["manifest_identity_sha256"]
        == read_jsonl(results_path)[0]["manifest_identity_sha256"]
    )
    assert evaluation_manifest_path.is_file()


def test_manifest_bound_subset_run_uses_selected_agent_and_gold_rows(
    monkeypatch,
    tmp_path: Path,
) -> None:
    from hybrid_benchmark.scripts.evaluate_results import main as evaluate_main

    first = canonical_task(tmp_path, task_id="ts_skill:subset-001")
    second = canonical_task(tmp_path, task_id="ts_skill:subset-002")
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    scores_path = tmp_path / "scores.jsonl"
    manifest_path = tmp_path / "run_manifest.json"
    evaluation_manifest_path = tmp_path / "evaluation_manifest.json"
    write_jsonl(agent_tasks_path, [to_agent_task(first), to_agent_task(second)])
    write_jsonl(gold_key_path, [to_gold_key(first), to_gold_key(second)])

    def fake_run_task_with_nanobot(**kwargs):
        return {
            "task_id": kwargs["task"]["task_id"],
            "source": kwargs["task"]["source"],
            "track": kwargs["task"]["track"],
            "stdout": "Final answer: 2",
            "final_answer": "2",
            "run_status": "ok",
            "run_error": "",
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
            str(agent_tasks_path),
            "--config",
            str(tmp_path / "config.json"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--out",
            str(results_path),
            "--run-id",
            "official-subset-eval",
            "--manifest",
            str(manifest_path),
            "--ids",
            "ts_skill:subset-002",
        ],
    )
    assert main() == 0

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--agent-tasks",
            str(agent_tasks_path),
            "--gold-key",
            str(gold_key_path),
            "--results",
            str(results_path),
            "--manifest",
            str(manifest_path),
            "--evaluation-manifest",
            str(evaluation_manifest_path),
            "--ids",
            "ts_skill:subset-002",
            "--out",
            str(scores_path),
        ],
    )

    assert evaluate_main() == 0
    assert [row["task_id"] for row in read_jsonl(scores_path)] == [
        "ts_skill:subset-002"
    ]


def test_cli_incremental_resume_skips_existing_results(
    monkeypatch, tmp_path: Path, capsys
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
    base_argv = [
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
    ]
    monkeypatch.setattr(sys, "argv", base_argv)
    assert main() == 0
    first_run = read_jsonl(out_path)
    write_jsonl(out_path, [first_run[0]])
    called_task_ids.clear()
    monkeypatch.setattr(sys, "argv", [*base_argv, "--resume"])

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
    base_argv = [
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
    ]
    monkeypatch.setattr(sys, "argv", base_argv)
    assert main() == 0
    first_run = read_jsonl(out_path)
    out_path.write_text(
        json.dumps(first_run[0], ensure_ascii=False) + "\n"
        '{"task_id": "ts_skill:partial"',
        encoding="utf-8",
    )
    called_task_ids.clear()
    monkeypatch.setattr(sys, "argv", [*base_argv, "--resume"])

    assert main() == 0

    rows = read_jsonl(out_path)
    assert called_task_ids == ["ts_skill:002"]
    assert [row["task_id"] for row in rows] == ["ts_skill:001", "ts_skill:002"]
    assert "1 resumed, 1 newly run" in capsys.readouterr().out


def test_read_existing_results_repairs_trailing_partial_utf8_row(
    tmp_path: Path,
) -> None:
    out_path = tmp_path / "results.jsonl"
    valid_line = b'{"task_id": "ts_skill:001", "run_status": "ok"}\n'
    partial_line = b'{"task_id": "ts_skill:partial", "text": "\xe4\xb8'
    out_path.write_bytes(valid_line + partial_line)

    rows = _read_existing_results(out_path, repair_trailing_partial=True)

    assert rows == [{"task_id": "ts_skill:001", "run_status": "ok"}]
    assert out_path.read_bytes() == valid_line


def test_read_existing_results_does_not_repair_non_finite_trailing_row(
    tmp_path: Path,
) -> None:
    out_path = tmp_path / "results.jsonl"
    original = b'{"task_id": "ts_skill:001"}\n{"value": NaN}'
    out_path.write_bytes(original)

    with pytest.raises(ValueError, match="non-finite"):
        _read_existing_results(out_path, repair_trailing_partial=True)

    assert out_path.read_bytes() == original


def test_cli_parallel_workers_use_per_task_workspaces(
    monkeypatch, tmp_path: Path
) -> None:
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
        tmp_path / "workspace/runs/results/tasks" / stable_task_slug("ts_skill:001"),
        tmp_path / "workspace/runs/results/tasks" / stable_task_slug("tablebench:002"),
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


def test_cli_rejects_combined_task_before_execution(
    monkeypatch, tmp_path: Path
) -> None:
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

    with pytest.raises(
        ValueError, match=r"unsafe agent task ts_skill:unsafe.*gold_answer"
    ):
        main()
    assert called is False


def test_cli_rejects_nested_oracle_before_execution(
    monkeypatch, tmp_path: Path
) -> None:
    pool_path = tmp_path / "nested-unsafe.jsonl"
    unsafe_task = to_agent_task(
        canonical_task(tmp_path, task_id="ts_skill:nested-unsafe")
    )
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
