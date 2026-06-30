from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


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
