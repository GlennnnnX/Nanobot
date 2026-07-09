from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from skills.render_skill_prompt import render_skill_prompt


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
