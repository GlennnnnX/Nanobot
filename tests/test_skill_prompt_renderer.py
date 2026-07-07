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


def test_public_mtts_v1_profile_renders_reusable_cards_without_task_answers() -> None:
    prompt = render_skill_prompt("public_mtts_v1")

    assert "## multitable_join_plan" in prompt
    assert "## public_mtts_exact_answer_paths" in prompt
    assert "## final_raw_json_guard" in prompt
    assert "answer.delta" in prompt
    assert "answer.parent_delta" in prompt
    assert "answer.event_vs_baseline_delta" in prompt
    assert "## output_contract" not in prompt
    assert "## schema_grounding" not in prompt
    assert "## temporal_alignment" not in prompt
    assert "Final answer:" in prompt
    assert "full100_001_0001" not in prompt
    assert "public_mtts:m5_recipe" not in prompt
    assert "gold_answer" not in prompt
