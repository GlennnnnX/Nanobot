from __future__ import annotations

from pathlib import Path

from hybrid_benchmark.adapters.bird_interact_adapter import BirdInteractAdapter
from hybrid_benchmark.adapters.exathlon_adapter import ExathlonAdapter
from hybrid_benchmark.adapters.petshop_adapter import PetShopAdapter
from hybrid_benchmark.adapters.tablebench_adapter import TableBenchAdapter
from hybrid_benchmark.adapters.timeseries_exam_adapter import TimeSeriesExamAdapter
from hybrid_benchmark.adapters.ts_skill_adapter import TsSkillAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.task_views import to_agent_task
from hybrid_benchmark.validation import validate_task


def write_source(root: Path, source: str, row: dict) -> dict:
    raw_dir = root / f"data/raw/{source}"
    write_jsonl(raw_dir / "tasks.jsonl", [row])
    return {"raw_path": f"data/raw/{source}", "split": "test", "license_note": "fixture"}


def write_source_rows(root: Path, source: str, rows: list[dict]) -> dict:
    raw_dir = root / f"data/raw/{source}"
    write_jsonl(raw_dir / "tasks.jsonl", rows)
    return {"raw_path": f"data/raw/{source}", "split": "test", "license_note": "fixture"}


def test_public_adapter_skips_existing_directory_without_tasks_jsonl(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data/raw/tablebench"
    raw_dir.mkdir(parents=True)
    config = {"raw_path": "data/raw/tablebench", "split": "test", "license_note": "fixture"}
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.skipped is True
    assert result.tasks == []
    assert result.skip_reason == f"source path not found: {raw_dir / 'tasks.jsonl'}"


def test_ts_skill_adapter_preserves_skill_label(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "ts_skill",
        {
            "id": "001",
            "question": "Find the cross-window change.",
            "answer": "increase",
            "skill": "SK3",
            "evidence": [{"window": "2026-01"}],
        },
    )
    result = TsSkillAdapter().load(root=tmp_path, source_name="ts_skill", config=config)
    assert result.tasks[0]["track"] == "controlled_ts_skill"
    assert result.tasks[0]["skill_tags"] == ["SK3"]


def test_timeseries_exam_adapter_maps_category(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "timeseries_exam",
        {"id": "001", "question": "Is this causal?", "answer": "no", "category": "causality"},
    )
    result = TimeSeriesExamAdapter().load(root=tmp_path, source_name="timeseries_exam", config=config)
    assert result.tasks[0]["track"] == "ts_exam"
    assert "causality" in result.tasks[0]["skill_tags"]


def test_public_adapter_preserves_explicit_empty_skill_tags_over_skills_alias(tmp_path: Path) -> None:
    config = write_source_rows(
        tmp_path,
        "timeseries_exam",
        [
            {
                "id": "001",
                "question": "Ignore alias skills.",
                "answer": "ok",
                "skill_tags": [],
                "skills": ["alias_skill"],
            },
            {
                "id": "002",
                "question": "Add canonical category.",
                "answer": "ok",
                "skill_tags": [],
                "skills": ["alias_skill"],
                "category": "causality",
            },
        ],
    )
    result = TimeSeriesExamAdapter().load(root=tmp_path, source_name="timeseries_exam", config=config)
    assert result.tasks[0]["skill_tags"] == []
    assert result.tasks[1]["skill_tags"] == ["causality"]


def test_tablebench_adapter_marks_table_protocol(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {"id": "001", "question": "Compute total.", "answer": "3", "category": "numerical_reasoning"},
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.tasks[0]["track"] == "table_protocol"
    assert validate_task(result.tasks[0], base_dir=tmp_path) == []


def test_public_adapter_preserves_zero_ids_and_scalar_input_files(tmp_path: Path) -> None:
    config = write_source_rows(
        tmp_path,
        "tablebench",
        [
            {
                "id": 0,
                "question": "Use zero id.",
                "answer": "ok",
                "input_files": "one.csv",
            },
            {
                "source_item_id": 0,
                "question": "Use zero source id.",
                "answer": "ok",
            },
        ],
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.tasks[0]["source_item_id"] == "0"
    assert result.tasks[0]["input_files"] == ["one.csv"]
    assert result.tasks[1]["source_item_id"] == "0"


def test_public_adapter_normalizes_scalar_metrics_and_failure_modes(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {
            "id": "001",
            "question": "Compute total.",
            "answer": "3",
            "metrics": "exact_match",
            "failure_modes": "F_scalar",
        },
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.tasks[0]["metrics"] == ["exact_match"]
    assert result.tasks[0]["failure_modes"] == ["F_scalar"]
    assert validate_task(result.tasks[0], base_dir=tmp_path) == []


def test_public_adapter_preserves_explicit_empty_metrics_and_failure_modes(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {
            "id": "001",
            "question": "Compute total.",
            "answer": "3",
            "metrics": [],
            "failure_modes": [],
        },
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.tasks[0]["metrics"] == []
    assert result.tasks[0]["failure_modes"] == []
    assert validate_task(result.tasks[0], base_dir=tmp_path) == []


def test_public_adapter_copies_gold_evidence_list(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "ts_skill",
        {
            "id": "001",
            "question": "Find the cross-window change.",
            "answer": "increase",
            "evidence": [{"window": "2026-01"}],
        },
    )
    result = TsSkillAdapter().load(root=tmp_path, source_name="ts_skill", config=config)
    task = result.tasks[0]
    task["provenance"]["original_row"]["evidence"].append({"window": "2026-02"})
    assert task["gold_evidence"] == [{"window": "2026-01"}]


def test_public_adapter_deep_copies_mutable_canonical_fields(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {
            "id": "001",
            "question": "Compute total.",
            "gold_answer": {"value": {"total": 3}},
            "gold_evidence": [{"window": {"start": "2026-01"}}],
            "gold_program": {"steps": [{"op": "sum"}]},
            "input_context": {"table": {"rows": [{"amount": 1}]}},
            "validation": {"checks": {"status": "ok"}},
        },
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    task = result.tasks[0]
    original_row = task["provenance"]["original_row"]

    task["gold_answer"]["value"]["total"] = 4
    task["gold_evidence"][0]["window"]["start"] = "2026-02"
    task["gold_program"]["steps"][0]["op"] = "avg"
    task["input_context"]["table"]["rows"][0]["amount"] = 2
    task["validation"]["checks"]["status"] = "changed"

    assert original_row["gold_answer"] == {"value": {"total": 3}}
    assert original_row["gold_evidence"] == [{"window": {"start": "2026-01"}}]
    assert original_row["gold_program"] == {"steps": [{"op": "sum"}]}
    assert original_row["input_context"] == {"table": {"rows": [{"amount": 1}]}}
    assert original_row["validation"] == {"checks": {"status": "ok"}}


def test_bird_interact_adapter_marks_external_evaluator(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "bird_interact",
        {"id": "001", "question": "Find customers.", "gold_sql": "select 1", "db_path": "demo.sqlite"},
    )
    result = BirdInteractAdapter().load(root=tmp_path, source_name="bird_interact", config=config)
    assert result.tasks[0]["track"] == "interactive_db"
    assert result.tasks[0]["input_context"] == {}
    assert result.tasks[0]["validation"]["external_evaluator_pending"] is True


def test_exathlon_adapter_uses_interval_contract(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "exathlon",
        {
            "id": "001",
            "question": "Find incident window.",
            "answer": "09:00-09:05",
            "root_cause_window": ["09:00", "09:05"],
        },
    )
    result = ExathlonAdapter().load(root=tmp_path, source_name="exathlon", config=config)
    assert result.tasks[0]["answer_contract"] == "interval"
    assert "root_cause_window" not in result.tasks[0]["input_context"]
    assert result.tasks[0]["gold_evidence"] == [
        {"field": "root_cause_window", "value": ["09:00", "09:05"]}
    ]


def test_petshop_adapter_uses_ranked_list_contract(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "petshop",
        {
            "id": "001",
            "question": "Rank drivers.",
            "answer": ["checkout", "db"],
            "driver_ranking": ["checkout", "db"],
        },
    )
    result = PetShopAdapter().load(root=tmp_path, source_name="petshop", config=config)
    assert result.tasks[0]["answer_contract"] == "ranked_list"
    assert "driver_ranking" not in result.tasks[0]["input_context"]
    assert result.tasks[0]["gold_evidence"] == [
        {"field": "driver_ranking", "value": ["checkout", "db"]}
    ]


def test_public_adapter_denylist_projects_only_source_public_context_and_files(
    tmp_path: Path,
) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {
            "id": "001",
            "question": "Compute total.",
            "answer": "3",
            "input_files": ["safe.csv", "target.json"],
            "input_context": {
                "table": {"columns": ["value"], "data": [[3]]},
                "oracle": {"answer": 3},
                "task_family": "hidden_family",
            },
        },
    )

    task = TableBenchAdapter().load(
        root=tmp_path,
        source_name="tablebench",
        config=config,
    ).tasks[0]
    agent_task = to_agent_task(task)

    assert task["input_context"] == {
        "table": {"columns": ["value"], "data": [[3]]}
    }
    assert task["input_files"] == ["safe.csv"]
    assert agent_task["input_context"] == task["input_context"]
