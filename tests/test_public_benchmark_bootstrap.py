from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from scripts.bootstrap_public_benchmarks import CommandResult, run_bootstrap


def _ok(name: str, command: list[str]) -> CommandResult:
    return CommandResult(name=name, command=command, returncode=0, stdout="", stderr="")


def test_bootstrap_clones_petshop_and_runs_public_pipeline(tmp_path: Path) -> None:
    commands: list[tuple[str, list[str]]] = []

    def fake_runner(name: str, command: list[str], *, cwd: Path) -> CommandResult:
        commands.append((name, command))
        if name == "clone PetShop":
            (tmp_path / "data/external/petshop-root-cause-analysis/dataset").mkdir(parents=True)
        return _ok(name, command)

    result = run_bootstrap(
        repo_root=tmp_path,
        python_bin="pythonX",
        sample_limit=5,
        per_source=10,
        runner=fake_runner,
    )

    petshop_repo = tmp_path / "data/external/petshop-root-cause-analysis"
    assert commands[0][0] == "clone PetShop"
    assert commands[0][1] == [
        "git",
        "clone",
        "--depth",
        "1",
        "https://github.com/amazon-science/petshop-root-cause-analysis",
        str(petshop_repo),
    ]
    assert commands[1][0] == "ingest public sources"
    assert commands[1][1] == [
        "pythonX",
        "-m",
        "hybrid_benchmark.scripts.ingest_public_sources",
        "--root",
        str(tmp_path),
        "--sample-limit",
        "5",
        "--petshop-repo",
        str(petshop_repo),
    ]
    assert commands[2][1] == [
        "pythonX",
        "-m",
        "hybrid_benchmark.scripts.build_pool",
        "--root",
        str(tmp_path),
    ]
    assert commands[3][1] == [
        "pythonX",
        "-m",
        "hybrid_benchmark.scripts.plan_stratified_baseline",
        "--pool",
        str(tmp_path / "outputs/benchmark_pool/benchmark_pool.jsonl"),
        "--out-dir",
        str(tmp_path / "outputs/benchmark_pool/public50_baseline_plan"),
        "--per-source",
        "10",
    ]
    assert result["ok"] is True
    assert result["plan_dir"] == str(tmp_path / "outputs/benchmark_pool/public50_baseline_plan")


def test_bootstrap_can_skip_petshop_clone(tmp_path: Path) -> None:
    commands: list[tuple[str, list[str]]] = []

    def fake_runner(name: str, command: list[str], *, cwd: Path) -> CommandResult:
        commands.append((name, command))
        return _ok(name, command)

    run_bootstrap(
        repo_root=tmp_path,
        python_bin="pythonX",
        skip_petshop=True,
        runner=fake_runner,
    )

    names = [name for name, _ in commands]
    ingest_command = commands[0][1]
    assert "clone PetShop" not in names
    assert "--petshop-repo" not in ingest_command


def test_bootstrap_script_help_works() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script_path = repo_root / "scripts/bootstrap_public_benchmarks.py"

    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Download public benchmark sources" in result.stdout


def test_shell_bootstrap_wrapper_does_not_require_unrelated_dependencies() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    script_text = (repo_root / "scripts/bootstrap_public_benchmarks.sh").read_text(encoding="utf-8")

    assert "import pandas, yaml" not in script_text
    assert "No Python interpreter was found" in script_text
