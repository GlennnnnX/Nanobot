from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from evaluation.scoring.json_utils import strict_json_loads
from evaluation.scoring.schema_validator import validate_output_schema
from public_mtts_generator.generate_tasks import _schema_for_answer
from skills.render_skill_prompt import render_skill_prompt
from skills.skill_registry import load_skill_card


def test_skill_prompt_renderer_help_does_not_require_ignored_nanobot_tree(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    shutil.copytree(
        repo_root / "skills",
        tmp_path / "skills",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    env = {**os.environ, "PYTHONPATH": str(tmp_path)}

    result = subprocess.run(
        [sys.executable, "-m", "skills.render_skill_prompt", "--help"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Render Nanobot evaluation skill cards" in result.stdout


def test_public_mtts_profiles_separate_general_schema_and_legacy_path_guidance() -> None:
    general = render_skill_prompt("public_mtts_general_v1")
    adapter = render_skill_prompt("raw_json_schema_adapter_v1")
    legacy = render_skill_prompt("public_mtts_legacy_exact_paths")

    assert "## multitable_join_plan" in general
    assert "## final_raw_json_guard" in general
    assert "## public_mtts_exact_answer_paths" not in general
    assert "answer.delta" not in general
    assert render_skill_prompt("public_mtts_v1") == general

    assert "## raw_json_schema_ledger" in adapter
    assert "visible JSON Schema" in adapter
    assert "## public_mtts_exact_answer_paths" not in adapter
    assert "answer.delta" not in adapter

    assert "## public_mtts_exact_answer_paths" in legacy
    assert "answer.delta" in legacy
    assert "answer.parent_delta" in legacy
    assert "answer.event_vs_baseline_delta" in legacy

    for prompt in (general, adapter):
        assert "M5" not in prompt
        assert "Favorita" not in prompt
        assert "full100_001_0001" not in prompt
        assert "public_mtts:m5_recipe" not in prompt
        assert "gold_answer" not in prompt

    general_lower = general.lower()
    for forbidden in (
        "promotion",
        "event",
        "price-lag",
        "sales per transaction",
        "store, item, family",
        "uplift_ratio",
        "normalized_rate",
        "treated_control_delta",
    ):
        assert forbidden not in general_lower

    for forbidden in ("store type", "holiday", "calendar date", "benchmark_input"):
        assert forbidden not in general_lower
    for forbidden_token in ("item", "family", "price"):
        assert re.search(rf"\b{forbidden_token}\b", general_lower) is None
    for required_term in ("entity grain", "parent group", "dimension attributes", "time key", "measure"):
        assert required_term in general_lower


def test_final_raw_json_guard_example_validates_against_visible_schema() -> None:
    card = load_skill_card("final_raw_json_guard")
    final_line = card["examples"][0]["final_line"]
    prefix = "Final answer: "
    assert final_line.startswith(prefix)

    payload = final_line.removeprefix(prefix)
    parsed = strict_json_loads(payload)
    assert parsed["evidence"] == [
        {"tables": ["fact.csv"], "columns": ["metric_value"]}
    ]

    result = validate_output_schema(
        payload,
        _schema_for_answer({"metric": 1.23}),
        output_mode="raw_json",
    )
    assert result["schema_pass"], result


def test_readme_documents_general_adapter_and_legacy_profiles() -> None:
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")

    assert "`public_mtts_general_v1`" in readme
    assert "`raw_json_schema_adapter_v1`" in readme
    assert "`public_mtts_legacy_exact_paths`" in readme

    profile_rows = [line for line in readme.splitlines() if line.startswith("| `")]
    general_row = next(line for line in profile_rows if "`public_mtts_general_v1`" in line)
    adapter_row = next(line for line in profile_rows if "`raw_json_schema_adapter_v1`" in line)
    legacy_row = next(line for line in profile_rows if "`public_mtts_legacy_exact_paths`" in line)
    assert "public_mtts_exact_answer_paths" not in general_row
    assert "raw_json_schema_ledger" in adapter_row
    assert "public_mtts_exact_answer_paths" in legacy_row


def test_hybrid_readme_documents_profile_aliases_and_run_options() -> None:
    readme = (
        Path(__file__).resolve().parents[1] / "hybrid_benchmark/README.md"
    ).read_text(encoding="utf-8")

    assert "`public_mtts_general_v1`" in readme
    assert "`raw_json_schema_adapter_v1`" in readme
    assert "`public_mtts_legacy_exact_paths`" in readme
    assert "`public_mtts_v1` 是 `public_mtts_general_v1` 的 alias" in readme
    assert "--skill-profile public_mtts_general_v1" in readme
    assert "--skill-profile raw_json_schema_adapter_v1" in readme
    assert "--skill-profile public_mtts_legacy_exact_paths" in readme
