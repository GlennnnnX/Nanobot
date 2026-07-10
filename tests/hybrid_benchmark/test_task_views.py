from __future__ import annotations

import json
import re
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
    assert set(agent_schema["required"]) == {
        "task_id",
        "source",
        "source_item_id",
        "split",
        "track",
        "question",
        "input_files",
        "input_context",
        "metrics",
        "answer_contract",
    }
    assert agent_schema["additionalProperties"] is False
    assert agent_schema["properties"]["expected_output_schema"] == {"type": "object"}
    assert agent_schema["properties"]["reporting"] == {"type": "object"}
    assert set(gold_schema["properties"]) == GOLD_FIELDS
    assert gold_schema["additionalProperties"] is False
    assert gold_schema["properties"]["scoring"] == {"type": "object"}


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


@pytest.mark.parametrize(
    ("payload", "path"),
    [
        ({"gold_private": 10}, "$.input_context.nested[0].gold_private"),
        ({"validation": {}}, "$.input_context.nested[0].validation"),
        ({"failure_modes": []}, "$.input_context.nested[0].failure_modes"),
        (
            {"expected_failure_modes": []},
            "$.input_context.nested[0].expected_failure_modes",
        ),
        ({"required_skills": []}, "$.input_context.nested[0].required_skills"),
        ({"skill_tags": []}, "$.input_context.nested[0].skill_tags"),
        ({"scoring": {}}, "$.input_context.nested[0].scoring"),
        ({"required_tables": []}, "$.input_context.nested[0].required_tables"),
        ({"required_columns": []}, "$.input_context.nested[0].required_columns"),
        ({"task_family": "hidden"}, "$.input_context.nested[0].task_family"),
        ({"recipe": "hidden"}, "$.input_context.nested[0].recipe"),
        ({"recipe_family": "hidden"}, "$.input_context.nested[0].recipe_family"),
        ({"oracle": {}}, "$.input_context.nested[0].oracle"),
        ({"original_row": {}}, "$.input_context.nested[0].original_row"),
        ({"join_graph": []}, "$.input_context.nested[0].join_graph"),
        ({"task_metadata": {}}, "$.input_context.nested[0].task_metadata"),
    ],
)
def test_to_agent_task_rejects_forbidden_keys_at_any_depth(
    payload: dict,
    path: str,
) -> None:
    task = authoring_task()
    task["input_context"] = {"nested": [payload]}

    with pytest.raises(
        ValueError,
        match=rf"unsafe agent task source:001.*{re.escape(path)}",
    ):
        to_agent_task(task)


def test_assert_agent_safe_task_reports_nested_json_path() -> None:
    task = to_agent_task(authoring_task())
    task["reporting"] = {"audit": {"provenance": {"original_row": {"answer": 10}}}}

    with pytest.raises(
        ValueError,
        match=re.escape("$.reporting.audit.provenance.original_row"),
    ):
        assert_agent_safe_task(task)


def test_assert_agent_safe_task_rejects_missing_required_fields() -> None:
    task = to_agent_task(authoring_task())
    del task["question"]

    with pytest.raises(ValueError, match="missing required fields: question"):
        assert_agent_safe_task(task)


@pytest.mark.parametrize(
    ("field", "bad_value", "message"),
    [
        ("task_id", 1, "task_id must be a non-empty string"),
        ("source", 1, "source must be a string"),
        ("source_item_id", [], "source_item_id must be a string"),
        ("split", {}, "split must be a string"),
        ("track", 1, "track must be a string"),
        ("question", [], "question must be a string"),
        ("input_files", "fixture.csv", "input_files must be an array"),
        ("input_files", [1], "input_files items must be strings"),
        ("input_context", [], "input_context must be an object"),
        ("metrics", "numeric", "metrics must be an array"),
        ("metrics", [1], "metrics items must be strings"),
        ("answer_contract", [], "answer_contract must be a string"),
    ],
)
def test_assert_agent_safe_task_enforces_required_field_types(
    field: str,
    bad_value: object,
    message: str,
) -> None:
    task = to_agent_task(authoring_task())
    task[field] = bad_value

    with pytest.raises(ValueError, match=message):
        assert_agent_safe_task(task)


@pytest.mark.parametrize(
    ("field", "bad_value", "message"),
    [
        ("expected_output_schema", [], "expected_output_schema must be an object"),
        ("reporting", [], "reporting must be an object"),
        ("output_mode", {}, "output_mode must be a string"),
    ],
)
def test_assert_agent_safe_task_enforces_optional_field_types(
    field: str,
    bad_value: object,
    message: str,
) -> None:
    task = to_agent_task(authoring_task())
    task[field] = bad_value

    with pytest.raises(ValueError, match=message):
        assert_agent_safe_task(task)


@pytest.mark.parametrize("missing_field", ["gold_answer", "validation", "scoring"])
def test_gold_rows_require_all_fields(missing_field: str) -> None:
    agent = to_agent_task(authoring_task())
    gold = to_gold_key(authoring_task())
    del gold[missing_field]

    with pytest.raises(ValueError, match=rf"missing required fields: {missing_field}"):
        join_agent_gold([agent], [gold])


@pytest.mark.parametrize(
    ("field", "bad_value", "message"),
    [
        ("gold_evidence", {}, "gold_evidence must be an array"),
        ("validation", [], "validation must be an object"),
        ("provenance", [], "provenance must be an object"),
        ("scoring", [], "scoring must be an object"),
    ],
)
def test_gold_rows_enforce_field_types(
    field: str,
    bad_value: object,
    message: str,
) -> None:
    agent = to_agent_task(authoring_task())
    gold = to_gold_key(authoring_task())
    gold[field] = bad_value

    with pytest.raises(ValueError, match=message):
        join_agent_gold([agent], [gold])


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
            "--allow-unmanifested",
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
            "evaluation_trust": "unmanifested_auxiliary",
        }
    ]
    assert "wrote 1 scores" in capsys.readouterr().out


def test_evaluate_results_rejects_nonmatching_result_ids(
    monkeypatch, tmp_path: Path
) -> None:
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
            "--allow-unmanifested",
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


def test_evaluate_results_rejects_duplicate_result_ids(
    monkeypatch, tmp_path: Path
) -> None:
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
            "--allow-unmanifested",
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


def test_evaluate_results_legacy_pool_projects_before_evaluation(
    monkeypatch,
    tmp_path: Path,
) -> None:
    pool_path = tmp_path / "combined.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    write_jsonl(pool_path, [authoring_task()])
    write_jsonl(results_path, [{"task_id": "source:001", "stdout": "10"}])
    evaluated_tasks: list[dict] = []

    def fake_evaluate_one(task: dict, result: dict) -> dict:
        evaluated_tasks.append(task)
        return {"task_id": result["task_id"], "status": "pass", "reason": "fixture"}

    monkeypatch.setattr(
        "hybrid_benchmark.scripts.evaluate_results.evaluate_one",
        fake_evaluate_one,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--pool",
            str(pool_path),
            "--results",
            str(results_path),
            "--out",
            str(out_path),
        ],
    )

    assert evaluate_results_main() == 0
    assert len(evaluated_tasks) == 1
    assert set(evaluated_tasks[0]) == AGENT_FIELDS | GOLD_FIELDS
    assert "skill_tags" not in evaluated_tasks[0]
    assert "failure_modes" not in evaluated_tasks[0]
    assert "authoring_note" not in evaluated_tasks[0]


@pytest.mark.parametrize(
    ("pool_ids", "result_ids", "message"),
    [
        (
            ["source:001", "source:001"],
            ["source:001"],
            r"duplicate agent task_id: source:001",
        ),
        (
            ["source:001", "source:002"],
            ["source:001"],
            r"task/result task_id mismatch: missing results=source:002",
        ),
        (
            ["source:001"],
            ["source:unknown"],
            r"task/result task_id mismatch: missing results=source:001; unknown results=source:unknown",
        ),
        (
            ["source:001"],
            ["source:001", "source:001"],
            r"duplicate result task_id: source:001",
        ),
    ],
    ids=["duplicate-task", "missing-result", "unknown-result", "duplicate-result"],
)
def test_evaluate_results_legacy_pool_requires_exact_one_to_one_join(
    monkeypatch,
    tmp_path: Path,
    pool_ids: list[str],
    result_ids: list[str],
    message: str,
) -> None:
    pool_path = tmp_path / "combined.jsonl"
    results_path = tmp_path / "results.jsonl"
    write_jsonl(pool_path, [authoring_task(task_id) for task_id in pool_ids])
    write_jsonl(
        results_path,
        [{"task_id": task_id, "stdout": "10"} for task_id in result_ids],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--pool",
            str(pool_path),
            "--results",
            str(results_path),
            "--out",
            str(tmp_path / "scores.jsonl"),
        ],
    )

    with pytest.raises(ValueError, match=message):
        evaluate_results_main()


def test_evaluate_results_ids_filters_agent_and_gold_before_exact_join(
    monkeypatch,
    tmp_path: Path,
) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    first = authoring_task("source:001")
    second = authoring_task("source:002")
    write_jsonl(agent_tasks_path, [to_agent_task(first), to_agent_task(second)])
    write_jsonl(gold_key_path, [to_gold_key(second)])
    write_jsonl(results_path, [{"task_id": "source:002", "stdout": "10"}])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--agent-tasks",
            str(agent_tasks_path),
            "--gold-key",
            str(gold_key_path),
            "--results",
            str(results_path),
            "--ids",
            "source:002",
            "--out",
            str(out_path),
        ],
    )

    assert evaluate_results_main() == 0
    assert [row["task_id"] for row in read_jsonl(out_path)] == ["source:002"]


def test_evaluate_results_ids_does_not_hide_extra_results(
    monkeypatch,
    tmp_path: Path,
) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    first = authoring_task("source:001")
    second = authoring_task("source:002")
    write_jsonl(agent_tasks_path, [to_agent_task(first), to_agent_task(second)])
    write_jsonl(gold_key_path, [to_gold_key(first), to_gold_key(second)])
    write_jsonl(
        results_path,
        [
            {"task_id": "source:001", "stdout": "10"},
            {"task_id": "source:002", "stdout": "10"},
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--agent-tasks",
            str(agent_tasks_path),
            "--gold-key",
            str(gold_key_path),
            "--results",
            str(results_path),
            "--ids",
            "source:002",
            "--out",
            str(tmp_path / "scores.jsonl"),
        ],
    )

    with pytest.raises(
        ValueError,
        match=r"task/result task_id mismatch: unknown results=source:001",
    ):
        evaluate_results_main()


def test_evaluate_results_legacy_pool_honors_ids(monkeypatch, tmp_path: Path) -> None:
    pool_path = tmp_path / "combined.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    write_jsonl(pool_path, [authoring_task("source:001"), authoring_task("source:002")])
    write_jsonl(results_path, [{"task_id": "source:002", "stdout": "10"}])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--pool",
            str(pool_path),
            "--results",
            str(results_path),
            "--ids",
            "source:002",
            "--out",
            str(out_path),
        ],
    )

    assert evaluate_results_main() == 0
    assert [row["task_id"] for row in read_jsonl(out_path)] == ["source:002"]


def test_evaluate_results_rejects_unknown_requested_ids(
    monkeypatch, tmp_path: Path
) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    authoring = authoring_task()
    write_jsonl(agent_tasks_path, [to_agent_task(authoring)])
    write_jsonl(gold_key_path, [to_gold_key(authoring)])
    write_jsonl(results_path, [])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--agent-tasks",
            str(agent_tasks_path),
            "--gold-key",
            str(gold_key_path),
            "--results",
            str(results_path),
            "--ids",
            "source:missing",
            "--out",
            str(tmp_path / "scores.jsonl"),
        ],
    )

    with pytest.raises(ValueError, match=r"unknown --ids task_id: source:missing"):
        evaluate_results_main()


def test_evaluate_results_rejects_empty_requested_ids(
    monkeypatch, tmp_path: Path
) -> None:
    agent_tasks_path = tmp_path / "agent_tasks.jsonl"
    gold_key_path = tmp_path / "gold_key.jsonl"
    results_path = tmp_path / "results.jsonl"
    authoring = authoring_task()
    write_jsonl(agent_tasks_path, [to_agent_task(authoring)])
    write_jsonl(gold_key_path, [to_gold_key(authoring)])
    write_jsonl(results_path, [])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--agent-tasks",
            str(agent_tasks_path),
            "--gold-key",
            str(gold_key_path),
            "--results",
            str(results_path),
            "--ids",
            " , ",
            "--out",
            str(tmp_path / "scores.jsonl"),
        ],
    )

    with pytest.raises(ValueError, match=r"--ids must contain at least one task_id"):
        evaluate_results_main()
