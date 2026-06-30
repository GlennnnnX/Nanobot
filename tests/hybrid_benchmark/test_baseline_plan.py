from __future__ import annotations

import json
import sys
from pathlib import Path

from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.scripts.plan_stratified_baseline import main
from hybrid_benchmark.stratified_baseline import build_stratified_plan


def _task(source: str, index: int) -> dict:
    track_by_source = {
        "timeseries_exam": "ts_exam",
        "tablebench": "table_protocol",
        "bird_interact": "interactive_db",
        "exathlon": "industrial_diagnosis",
        "petshop": "industrial_diagnosis",
        "ts_skill": "controlled_ts_skill",
        "private_telecom": "private_telecom",
    }
    return {
        "task_id": f"{source}:{index}",
        "source": source,
        "source_item_id": str(index),
        "split": "test",
        "track": track_by_source[source],
        "question": "fixture",
        "input_files": [],
        "input_context": {},
        "gold_answer": {},
        "gold_evidence": [],
        "gold_program": None,
        "skill_tags": [],
        "failure_modes": [],
        "metrics": [],
        "answer_contract": "free_form",
        "validation": {},
        "provenance": {"source_path": "fixture", "license_note": "fixture"},
    }


def test_build_stratified_plan_excludes_private_and_ts_skill_by_default() -> None:
    tasks = [
        _task("ts_skill", 1),
        _task("timeseries_exam", 1),
        _task("private_telecom", 1),
        _task("timeseries_exam", 2),
        _task("timeseries_exam", 3),
        _task("tablebench", 1),
        _task("tablebench", 2),
        _task("petshop", 1),
    ]

    plan = build_stratified_plan(tasks, per_source=2)

    assert plan["selected_ids"] == [
        "timeseries_exam:1",
        "timeseries_exam:2",
        "tablebench:1",
        "tablebench:2",
        "petshop:1",
    ]
    assert plan["source_counts"] == {"petshop": 1, "tablebench": 2, "timeseries_exam": 2}
    assert plan["excluded_sources"] == ["private_telecom", "ts_skill"]
    assert plan["target_per_source"] == 2


def test_plan_stratified_baseline_cli_writes_reproducible_artifacts(
    monkeypatch, tmp_path: Path, capsys
) -> None:
    pool_path = tmp_path / "pool.jsonl"
    out_dir = tmp_path / "baseline"
    write_jsonl(
        pool_path,
        [
            _task("timeseries_exam", 1),
            _task("timeseries_exam", 2),
            _task("tablebench", 1),
            _task("private_telecom", 1),
            _task("ts_skill", 1),
        ],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "plan_stratified_baseline.py",
            "--pool",
            str(pool_path),
            "--out-dir",
            str(out_dir),
            "--per-source",
            "1",
        ],
    )

    assert main() == 0

    ids = (out_dir / "baseline_ids.txt").read_text(encoding="utf-8").splitlines()
    manifest = json.loads((out_dir / "baseline_manifest.json").read_text(encoding="utf-8"))
    markdown = (out_dir / "baseline_plan.md").read_text(encoding="utf-8")
    assert ids == ["timeseries_exam:1", "tablebench:1"]
    assert manifest["selected_ids"] == ids
    assert manifest["source_counts"] == {"tablebench": 1, "timeseries_exam": 1}
    assert "private_telecom" in manifest["excluded_sources"]
    assert "# Stratified Baseline Plan" in markdown
    assert "private_telecom" not in "\n".join(ids)
    assert "wrote stratified baseline plan" in capsys.readouterr().out
