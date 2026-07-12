from __future__ import annotations

import json
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.scripts.ingest_public_sources import (
    download_ts_skill_assets,
    normalize_bird_interact_records,
    normalize_exathlon_records,
    normalize_petshop_issue,
    normalize_tablebench_records,
    normalize_timeseries_exam_records,
    normalize_ts_skill_records,
    write_tasks_jsonl,
)


def test_download_ts_skill_assets_fetches_missing_unique_h5_files(tmp_path: Path) -> None:
    existing = tmp_path / "ts/existing.h5"
    existing.parent.mkdir()
    existing.write_bytes(b"already here")
    downloads: list[tuple[str, str, Path]] = []

    def fake_downloader(repo: str, remote_path: str, target: Path) -> None:
        downloads.append((repo, remote_path, target))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"downloaded")

    manifest = download_ts_skill_assets(
        [
            {"ts_file": "missing.h5"},
            {"ts_file": "missing.h5"},
            {"ts_file": "existing.h5"},
            {"ts_file": ""},
            {},
        ],
        raw_dir=tmp_path,
        downloader=fake_downloader,
    )

    assert manifest == {
        "unique_assets": 2,
        "downloaded_assets": 1,
        "existing_assets": 1,
        "missing_asset_names": 2,
    }
    assert downloads == [
        (
            "Anonymous-Dataset-H/TS-Skill",
            "ts/missing.h5",
            tmp_path / "ts/missing.h5",
        )
    ]
    assert (tmp_path / "ts/missing.h5").read_bytes() == b"downloaded"


def test_normalize_ts_skill_records_keeps_skill_and_asset_path(tmp_path: Path) -> None:
    asset_path = tmp_path / "ts/example.h5"
    asset_path.parent.mkdir()
    asset_path.write_bytes(b"h5")
    rows = [
        {
            "ts_file": "example.h5",
            "question": "What is the trend?",
            "answer": "up",
            "sk_type": "SK1",
            "category": "Energy",
            "metric": "Load",
        }
    ]

    tasks = normalize_ts_skill_records(rows, raw_dir=tmp_path)

    assert tasks == [
        {
            "id": "example:1",
            "question": "What is the trend?",
            "answer": "up",
            "skill": "SK1",
            "category": "Energy",
            "input_files": [str(asset_path)],
            "input_context": {
                "category": "Energy",
                "metric": "Load",
                "ts_file": "example.h5",
            },
        }
    ]


def test_normalize_ts_skill_records_rejects_missing_asset(tmp_path: Path) -> None:
    with pytest.raises(
        FileNotFoundError,
        match=r"TS-Skill asset missing or empty: .*missing\.h5",
    ):
        normalize_ts_skill_records(
            [{"ts_file": "missing.h5", "question": "Trend?", "answer": "up"}],
            raw_dir=tmp_path,
        )


def test_normalize_ts_skill_records_rejects_empty_asset(tmp_path: Path) -> None:
    asset = tmp_path / "ts/empty.h5"
    asset.parent.mkdir()
    asset.write_bytes(b"")

    with pytest.raises(
        FileNotFoundError,
        match=r"TS-Skill asset missing or empty: .*empty\.h5",
    ):
        normalize_ts_skill_records(
            [{"ts_file": "empty.h5", "question": "Trend?", "answer": "up"}],
            raw_dir=tmp_path,
        )

def test_normalize_timeseries_exam_records_keeps_options_and_series() -> None:
    rows = [
        {
            "question": "Same distribution?",
            "options": ["No", "Yes"],
            "answer": "No",
            "question_type": "binary",
            "ts1": [1, 2],
            "ts2": [3, 4],
        }
    ]

    tasks = normalize_timeseries_exam_records(rows)

    assert tasks[0]["id"] == "timeseries_exam_1"
    assert tasks[0]["answer"] == "No"
    assert tasks[0]["category"] == "binary"
    assert tasks[0]["input_context"]["options"] == ["No", "Yes"]
    assert tasks[0]["input_context"]["ts1"] == [1, 2]


def test_normalize_tablebench_records_keeps_table_context() -> None:
    rows = [
        {
            "id": "abc",
            "qtype": "NumericalReasoning",
            "qsubtype": "Aggregation",
            "question": "Total?",
            "answer": "10",
            "table": {"columns": ["x"], "data": [["10"]]},
        }
    ]

    tasks = normalize_tablebench_records(rows)

    assert tasks[0]["id"] == "abc"
    assert tasks[0]["category"] == "NumericalReasoning"
    assert tasks[0]["template"] == "Aggregation"
    assert tasks[0]["input_context"]["table"]["columns"] == ["x"]


def test_normalize_tablebench_records_makes_duplicate_ids_unique() -> None:
    rows = [
        {"id": "abc", "question": "First?", "answer": "1", "table": {}},
        {"id": "abc", "question": "Second?", "answer": "2", "table": {}},
    ]

    tasks = normalize_tablebench_records(rows)

    assert [task["id"] for task in tasks] == ["abc", "abc:2"]


def test_normalize_bird_interact_records_keeps_goal_and_gold_sql() -> None:
    rows = [
        {
            "instance_id": "alien_1",
            "selected_database": "alien",
            "query": "Find signals.",
            "sol_sql": ["select 1"],
            "difficulty_tier": "Simple",
            "follow_up": {
                "query": "Now group by weather.",
                "sol_sql": "select hidden",
            },
            "sql_snippet": "select hidden too",
        }
    ]

    tasks = normalize_bird_interact_records(rows, raw_dir=Path("data/raw/bird_interact_mini"))

    assert tasks[0]["id"] == "alien_1"
    assert tasks[0]["goal"] == "Find signals."
    assert tasks[0]["gold_sql"] == ["select 1"]
    assert tasks[0]["category"] == "Simple"
    assert set(tasks[0]["input_context"]) == {"selected_database", "runner_contract"}
    assert tasks[0]["input_context"]["selected_database"] == "alien"
    assert "follow_up" not in tasks[0]["input_context"]
    assert "sol_sql" not in json.dumps(tasks[0]["input_context"], sort_keys=True)
    assert "sql_snippet" not in json.dumps(tasks[0]["input_context"], sort_keys=True)
    assert "do not search for a database file" in tasks[0]["input_context"]["runner_contract"]


def test_normalize_exathlon_records_builds_interval_task() -> None:
    rows = [
        {
            "trace_name": "2_1_100000_60",
            "trace_type": "bursty_input",
            "anomaly_type": "bursty_input",
            "anomaly_details": "",
            "root_cause_start": "1527535260.0",
            "root_cause_end": "1527536189.0",
            "extended_effect_end": "1527536250.0",
        }
    ]

    tasks = normalize_exathlon_records(rows)

    assert tasks[0]["id"] == "2_1_100000_60:1"
    assert tasks[0]["category"] == "bursty_input"
    assert tasks[0]["answer"]["root_cause_window"] == [1527535260.0, 1527536189.0]
    assert tasks[0]["root_cause_window"] == [1527535260.0, 1527536189.0]
    assert tasks[0]["effect_window"] == [1527536189.0, 1527536250.0]
    assert set(tasks[0]["input_context"]) == {
        "trace_name",
        "trace_type",
        "anomaly_type",
        "anomaly_details",
    }
    assert "root_cause_window" not in tasks[0]["input_context"]
    assert "effect_window" not in tasks[0]["input_context"]


def test_normalize_petshop_issue_builds_ranked_root_cause_task(tmp_path: Path) -> None:
    issue_dir = tmp_path / "high_traffic/test/issue_0"
    issue_dir.mkdir(parents=True)
    metrics = issue_dir / "metrics.csv"
    target = issue_dir / "target.json"
    graph = tmp_path / "high_traffic/graph.csv"
    metrics.write_text("unix_timestamp,node\n1,2\n", encoding="utf-8")
    target.write_text(
        json.dumps(
            {
                "target": {"node": "PetSite", "metric": "latency"},
                "root_cause": {"node": "LambdaA", "metric": None},
            }
        ),
        encoding="utf-8",
    )
    graph.write_text("node_a,node_b\n", encoding="utf-8")

    task = normalize_petshop_issue(issue_dir=issue_dir, scenario_root=tmp_path / "high_traffic")

    assert task["id"] == "high_traffic:test:issue_0"
    assert task["answer"] == ["LambdaA"]
    assert str(metrics) in task["input_files"]
    assert str(target) not in task["input_files"]
    assert str(graph) in task["input_files"]
    assert "root_cause" not in task["input_context"]
    assert task["input_context"]["target"] == {"node": "PetSite", "metric": "latency"}


def test_write_tasks_jsonl_round_trips(tmp_path: Path) -> None:
    out = tmp_path / "data/raw/ts_skill/tasks.jsonl"

    write_tasks_jsonl(out, [{"id": "1", "question": "Q", "answer": "A"}])

    assert read_jsonl(out) == [{"id": "1", "question": "Q", "answer": "A"}]
