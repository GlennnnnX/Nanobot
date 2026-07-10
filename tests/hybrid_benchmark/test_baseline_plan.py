from __future__ import annotations

import json
import sys
from pathlib import Path

from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.scripts.plan_stratified_baseline import main
from hybrid_benchmark.stratified_baseline import build_stratified_plan


SOURCE_POLICIES = {
    "timeseries_exam": {"headline_eligible": True, "exclusion_reason": ""},
    "tablebench": {"headline_eligible": True, "exclusion_reason": ""},
    "bird_interact": {
        "headline_eligible": False,
        "exclusion_reason": "native_interactive_execution_evaluator_unavailable",
    },
    "exathlon": {
        "headline_eligible": False,
        "exclusion_reason": "native_exathlon_evaluator_parity_unavailable",
    },
    "petshop": {
        "headline_eligible": False,
        "exclusion_reason": "native_petshop_evaluator_parity_unavailable",
    },
    "ts_skill": {
        "headline_eligible": False,
        "exclusion_reason": "controlled_single_series_incomplete_local_assets_auxiliary_only",
    },
    "private_telecom": {
        "headline_eligible": False,
        "exclusion_reason": "private_source_not_external_public_headline",
    },
    "public_mtts": {
        "headline_eligible": False,
        "exclusion_reason": "legacy_v1_exact_crop_context_leakage",
    },
}


def _task(source: str, index: int, *, reporting: dict | None = None) -> dict:
    track_by_source = {
        "timeseries_exam": "ts_exam",
        "tablebench": "table_protocol",
        "bird_interact": "interactive_db",
        "exathlon": "industrial_diagnosis",
        "petshop": "industrial_diagnosis",
        "ts_skill": "controlled_ts_skill",
        "private_telecom": "private_telecom",
        "public_mtts": "business_multi_table_ts",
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
        "reporting": reporting if reporting is not None else SOURCE_POLICIES[source],
    }


def test_build_stratified_plan_defaults_to_headline_eligible_tasks() -> None:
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
    ]
    assert plan["source_counts"] == {"tablebench": 2, "timeseries_exam": 2}
    assert plan["excluded_sources"] == []
    assert plan["headline_excluded_counts"] == {
        "petshop": 1,
        "private_telecom": 1,
        "ts_skill": 1,
    }
    assert plan["headline_exclusion_reasons"] == {
        "petshop": ["native_petshop_evaluator_parity_unavailable"],
        "private_telecom": ["private_source_not_external_public_headline"],
        "ts_skill": ["controlled_single_series_incomplete_local_assets_auxiliary_only"],
    }
    assert plan["target_per_source"] == 2


def test_build_stratified_plan_auxiliary_opt_in_keeps_policy_visible() -> None:
    tasks = [
        _task("timeseries_exam", 1),
        _task("petshop", 1),
        _task("public_mtts", 1),
        _task("private_telecom", 1),
    ]

    plan = build_stratified_plan(
        tasks,
        per_source=2,
        include_headline_ineligible=True,
    )

    assert plan["selected_ids"] == [
        "timeseries_exam:1",
        "petshop:1",
        "public_mtts:1",
        "private_telecom:1",
    ]
    assert plan["selected_headline_ineligible_counts"] == {
        "petshop": 1,
        "public_mtts": 1,
        "private_telecom": 1,
    }


def test_explicit_source_include_still_requires_auxiliary_opt_in_and_exclude_wins() -> (
    None
):
    tasks = [_task("petshop", 1), _task("tablebench", 1)]

    included = build_stratified_plan(tasks, per_source=1, include_sources=["petshop"])
    excluded = build_stratified_plan(
        tasks,
        per_source=1,
        include_sources=["petshop"],
        exclude_sources=["petshop"],
    )

    assert included["selected_ids"] == []
    assert included["headline_excluded_counts"] == {"petshop": 1}
    assert excluded["selected_ids"] == []


def test_missing_policy_is_excluded_from_headline_by_default() -> None:
    task = _task("tablebench", 1)
    task.pop("reporting")

    plan = build_stratified_plan([task], per_source=1)

    assert plan["selected_ids"] == []
    assert plan["headline_exclusion_reasons"] == {
        "tablebench": ["reporting_policy_missing_or_invalid"]
    }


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
            _task("petshop", 1),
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
            "--include-headline-ineligible",
        ],
    )

    assert main() == 0

    ids = (out_dir / "baseline_ids.txt").read_text(encoding="utf-8").splitlines()
    manifest = json.loads(
        (out_dir / "baseline_manifest.json").read_text(encoding="utf-8")
    )
    markdown = (out_dir / "baseline_plan.md").read_text(encoding="utf-8")
    assert ids == [
        "timeseries_exam:1",
        "tablebench:1",
        "private_telecom:1",
        "ts_skill:1",
        "petshop:1",
    ]
    assert manifest["selected_ids"] == ids
    assert manifest["source_counts"] == {
        "petshop": 1,
        "private_telecom": 1,
        "tablebench": 1,
        "timeseries_exam": 1,
        "ts_skill": 1,
    }
    assert manifest["include_headline_ineligible"] is True
    assert manifest["selected_headline_ineligible_counts"] == {
        "petshop": 1,
        "private_telecom": 1,
        "ts_skill": 1,
    }
    assert manifest["excluded_sources"] == []
    assert "# Stratified Baseline Plan" in markdown
    assert "private_telecom" in "\n".join(ids)
    assert "AUXILIARY PLAN" in markdown
    assert "wrote stratified baseline plan" in capsys.readouterr().out
