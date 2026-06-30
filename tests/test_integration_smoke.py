from __future__ import annotations

import json
import sys
from pathlib import Path


def test_integration_smoke_pipeline_writes_expected_outputs(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(repo_root))
    from scripts.run_integration_smoke import run_pipeline

    output_root = tmp_path / "outputs"
    result = run_pipeline(
        repo_root=repo_root,
        output_root=output_root,
        generator_questions=10,
        eval_limit=5,
        clean=True,
    )

    expected_files = [
        "telecom_profile/metadata_catalog.jsonl",
        "telecom_profile/metric_index.json",
        "telecom_profile/join_graph.json",
        "telecom_profile/hierarchy_index.json",
        "telecom_profile/profile_report.md",
        "private_telecom_benchmark/private_telecom_benchmark.jsonl",
        "private_telecom_benchmark/generation_report.md",
        "benchmark_pool/benchmark_pool.jsonl",
        "benchmark_pool/benchmark_pool_summary.md",
        "benchmark_pool/validation_report.json",
        "eval_runs/integration_smoke/model_outputs.jsonl",
        "eval_runs/integration_smoke/validation_results.jsonl",
        "eval_runs/integration_smoke/error_analysis.csv",
        "eval_runs/integration_smoke/summary_report.md",
        "skill_ablation/ablation_summary.md",
        "skill_ablation/ablation_results.csv",
        "integration/integration_report.md",
    ]
    for relative_path in expected_files:
        assert (output_root / relative_path).exists(), relative_path

    pool_rows = [
        json.loads(line)
        for line in (output_root / "benchmark_pool/benchmark_pool.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip()
    ]
    assert len(pool_rows) >= 10
    assert {row["source"] for row in pool_rows} >= {"ts_skill", "private_telecom"}
    assert result["benchmark_pool_count"] == len(pool_rows)
    assert result["schema_pass_rate"] is not None

    report = (output_root / "integration/integration_report.md").read_text(encoding="utf-8")
    assert "## Module Inventory" in report
    assert "benchmark_pool_count" in report
    assert "v0_baseline" in report
    assert "v1_output_contract" in report
