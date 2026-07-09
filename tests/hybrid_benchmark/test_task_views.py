from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.scripts.evaluate_results import main as evaluate_results_main
from hybrid_benchmark.task_views import (
    AGENT_FIELDS,
    GOLD_FIELDS,
    assert_agent_safe_task,
    join_agent_gold,
    to_agent_task,
    to_gold_key,
)


def authoring_task(task_id: str = "source:001") -> dict:
    return {
        "task_id": task_id,
        "source": "source",
        "source_item_id": task_id.rsplit(":", 1)[-1],
        "split": "test",
        "track": "business_multi_table_ts",
        "question": "What is the value?",
        "input_files": ["fixture.csv"],
        "input_context": {"note": "fixture"},
        "metrics": ["numeric"],
        "answer_contract": "numeric",
        "expected_output_schema": {"type": "number"},
        "output_mode": "raw_json",
        "reporting": {"include_evidence": True},
        "gold_answer": {"value": 10},
        "gold_evidence": [{"column": "value"}],
        "gold_program": "SELECT 10",
        "validation": {"numeric_tolerance": 0.1},
        "provenance": {"source_path": "fixture"},
        "scoring": {"method": "numeric"},
        "skill_tags": ["hidden_skill"],
        "failure_modes": ["hidden_failure"],
        "authoring_note": "not for either runtime artifact",
    }


def test_to_agent_task_uses_only_the_explicit_allowlist() -> None:
    agent_task = to_agent_task(authoring_task())

    assert set(agent_task) == AGENT_FIELDS
    assert not any(key.startswith("gold_") for key in agent_task)
    assert "validation" not in agent_task
    assert "failure_modes" not in agent_task
    assert "skill_tags" not in agent_task
    serialized = json.dumps(agent_task, sort_keys=True)
    assert "gold_answer" not in serialized
    assert "hidden_failure" not in serialized
    assert "hidden_skill" not in serialized


def test_to_gold_key_uses_only_evaluator_fields() -> None:
    gold_key = to_gold_key(authoring_task())

    assert set(gold_key) == GOLD_FIELDS
    assert gold_key["task_id"] == "source:001"
    assert gold_key["gold_answer"] == {"value": 10}
    assert "question" not in gold_key
    assert "skill_tags" not in gold_key
    assert "failure_modes" not in gold_key


def test_task_view_schemas_match_runtime_field_boundaries() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    agent_schema = json.loads(
        (repo_root / "hybrid_benchmark/schemas/agent_task_schema.json").read_text(
            encoding="utf-8"
        )
    )
    gold_schema = json.loads(
        (repo_root / "hybrid_benchmark/schemas/gold_key_schema.json").read_text(
            encoding="utf-8"
        )
    )

    assert set(agent_schema["properties"]) == AGENT_FIELDS
    assert agent_schema["additionalProperties"] is False
    assert set(gold_schema["properties"]) == GOLD_FIELDS
    assert gold_schema["additionalProperties"] is False


def test_join_agent_gold_is_one_to_one_and_preserves_agent_order() -> None:
    authoring_one = authoring_task("source:001")
    authoring_two = authoring_task("source:002")
    agent_one = to_agent_task(authoring_one)
    agent_two = to_agent_task(authoring_two)
    gold_one = to_gold_key(authoring_one)
    gold_two = to_gold_key(authoring_two)

    joined = join_agent_gold([agent_two, agent_one], [gold_one, gold_two])

    assert [row["task_id"] for row in joined] == ["source:002", "source:001"]
    assert joined[0] == {**agent_two, **gold_two}


@pytest.mark.parametrize("side", ["agent", "gold"])
def test_join_agent_gold_rejects_duplicate_ids(side: str) -> None:
    agent = to_agent_task(authoring_task())
    gold = to_gold_key(authoring_task())

    with pytest.raises(ValueError, match=rf"duplicate {side} task_id: source:001"):
        join_agent_gold(
            [agent, agent] if side == "agent" else [agent],
            [gold, gold] if side == "gold" else [gold],
        )


def test_join_agent_gold_rejects_missing_and_unknown_ids() -> None:
    agent_one = to_agent_task(authoring_task("source:001"))
    agent_two = to_agent_task(authoring_task("source:002"))
    gold_one = to_gold_key(authoring_task("source:001"))
    gold_three = to_gold_key(authoring_task("source:003"))

    with pytest.raises(
        ValueError,
        match=r"agent/gold task_id mismatch: missing gold=source:002; unknown gold=source:003",
    ):
        join_agent_gold([agent_one, agent_two], [gold_one, gold_three])


def test_join_agent_gold_rejects_rows_missing_task_id() -> None:
    with pytest.raises(ValueError, match="agent row 1 missing task_id"):
        join_agent_gold([{"source": "source"}], [])


def test_assert_agent_safe_task_rejects_combined_authoring_task() -> None:
    with pytest.raises(ValueError, match=r"unsafe agent task source:001.*gold_answer"):
        assert_agent_safe_task(authoring_task())


def test_evaluate_results_exact_joins_agent_gold_and_results(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    authoring = authoring_task()
    write_jsonl(agent_tasks_path, [to_agent_task(authoring)])
    write_jsonl(gold_key_path, [to_gold_key(authoring)])
    write_jsonl(results_path, [{"task_id": "source:001", "stdout": "10.05"}])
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
            "--out",
            str(out_path),
        ],
    )

    assert evaluate_results_main() == 0

    assert read_jsonl(out_path) == [
        {
            "task_id": "source:001",
            "status": "pass",
            "reason": "numeric within tolerance",
        }
    ]
    assert "wrote 1 scores" in capsys.readouterr().out


def test_evaluate_results_rejects_nonmatching_result_ids(monkeypatch, tmp_path: Path) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    authoring = authoring_task()
    write_jsonl(agent_tasks_path, [to_agent_task(authoring)])
    write_jsonl(gold_key_path, [to_gold_key(authoring)])
    write_jsonl(results_path, [{"task_id": "source:unknown", "stdout": "10"}])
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
            "--out",
            str(tmp_path / "scores.jsonl"),
        ],
    )

    with pytest.raises(
        ValueError,
        match=r"task/result task_id mismatch: missing results=source:001; unknown results=source:unknown",
    ):
        evaluate_results_main()


def test_evaluate_results_rejects_duplicate_result_ids(monkeypatch, tmp_path: Path) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    authoring = authoring_task()
    write_jsonl(agent_tasks_path, [to_agent_task(authoring)])
    write_jsonl(gold_key_path, [to_gold_key(authoring)])
    write_jsonl(
        results_path,
        [
            {"task_id": "source:001", "stdout": "10"},
            {"task_id": "source:001", "stdout": "10"},
        ],
    )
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
            "--out",
            str(tmp_path / "duplicate-scores.jsonl"),
        ],
    )

    with pytest.raises(ValueError, match="duplicate result task_id: source:001"):
        evaluate_results_main()
