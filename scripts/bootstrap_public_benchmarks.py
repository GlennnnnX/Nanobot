from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Any

PETSHOP_REPO_URL = "https://github.com/amazon-science/petshop-root-cause-analysis"


@dataclass
class CommandResult:
    name: str
    command: list[str]
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def command_text(self) -> str:
        return " ".join(shlex.quote(part) for part in self.command)


Runner = Callable[[str, list[str]], CommandResult]


def _run_command(name: str, command: list[str], *, cwd: Path) -> CommandResult:
    proc = subprocess.run(
        command,
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=False,
    )
    return CommandResult(
        name=name,
        command=command,
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


def _command_summary(result: CommandResult) -> dict[str, Any]:
    return {
        "name": result.name,
        "command": result.command,
        "command_text": result.command_text,
        "returncode": result.returncode,
        "ok": result.ok,
        "stderr_tail": result.stderr.strip()[-1000:],
    }


def _run_or_raise(
    name: str,
    command: list[str],
    *,
    cwd: Path,
    runner: Callable[..., CommandResult],
) -> CommandResult:
    result = runner(name, command, cwd=cwd)
    print(f"[{name}] {result.command_text}")
    if not result.ok:
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"{name} failed with exit code {result.returncode}")
    return result


def _default_plan_dir(repo_root: Path, per_source: int) -> Path:
    return repo_root / f"outputs/benchmark_pool/public{per_source * 5}_baseline_plan"


def run_bootstrap(
    *,
    repo_root: Path,
    python_bin: str = sys.executable,
    sample_limit: int | None = None,
    per_source: int = 10,
    petshop_repo: Path | None = None,
    skip_petshop: bool = False,
    plan_dir: Path | None = None,
    runner: Callable[..., CommandResult] = _run_command,
) -> dict[str, Any]:
    repo_root = repo_root.resolve()
    plan_dir = (plan_dir or _default_plan_dir(repo_root, per_source)).resolve()
    commands: list[CommandResult] = []

    resolved_petshop_repo: Path | None = None
    if not skip_petshop:
        resolved_petshop_repo = (
            petshop_repo.resolve()
            if petshop_repo
            else repo_root / "data/external/petshop-root-cause-analysis"
        )
        if not (resolved_petshop_repo / "dataset").exists():
            resolved_petshop_repo.parent.mkdir(parents=True, exist_ok=True)
            commands.append(
                _run_or_raise(
                    "clone PetShop",
                    [
                        "git",
                        "clone",
                        "--depth",
                        "1",
                        PETSHOP_REPO_URL,
                        str(resolved_petshop_repo),
                    ],
                    cwd=repo_root,
                    runner=runner,
                )
            )

    ingest_command = [
        python_bin,
        "-m",
        "hybrid_benchmark.scripts.ingest_public_sources",
        "--root",
        str(repo_root),
    ]
    if sample_limit is not None:
        ingest_command.extend(["--sample-limit", str(sample_limit)])
    if resolved_petshop_repo is not None:
        ingest_command.extend(["--petshop-repo", str(resolved_petshop_repo)])
    commands.append(_run_or_raise("ingest public sources", ingest_command, cwd=repo_root, runner=runner))

    commands.append(
        _run_or_raise(
            "build benchmark pool",
            [
                python_bin,
                "-m",
                "hybrid_benchmark.scripts.build_pool",
                "--root",
                str(repo_root),
            ],
            cwd=repo_root,
            runner=runner,
        )
    )

    commands.append(
        _run_or_raise(
            "plan stratified baseline",
            [
                python_bin,
                "-m",
                "hybrid_benchmark.scripts.plan_stratified_baseline",
                "--pool",
                str(repo_root / "outputs/benchmark_pool/benchmark_pool.jsonl"),
                "--out-dir",
                str(plan_dir),
                "--per-source",
                str(per_source),
            ],
            cwd=repo_root,
            runner=runner,
        )
    )

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": all(result.ok for result in commands),
        "repo_root": str(repo_root),
        "sample_limit": sample_limit,
        "per_source": per_source,
        "petshop_repo": str(resolved_petshop_repo) if resolved_petshop_repo else None,
        "plan_dir": str(plan_dir),
        "pool_path": str(repo_root / "outputs/benchmark_pool/benchmark_pool.jsonl"),
        "commands": [_command_summary(result) for result in commands],
    }
    manifest_path = repo_root / "outputs/benchmark_pool/public_bootstrap_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote bootstrap manifest to {manifest_path}")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Download public benchmark sources, build the pool, and plan a public baseline slice."
    )
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--python-bin", default=sys.executable)
    parser.add_argument("--sample-limit", type=int)
    parser.add_argument("--per-source", type=int, default=10)
    parser.add_argument("--petshop-repo", type=Path)
    parser.add_argument("--skip-petshop", action="store_true")
    parser.add_argument("--plan-dir", type=Path)
    args = parser.parse_args()

    run_bootstrap(
        repo_root=args.root,
        python_bin=args.python_bin,
        sample_limit=args.sample_limit,
        per_source=args.per_source,
        petshop_repo=args.petshop_repo,
        skip_petshop=args.skip_petshop,
        plan_dir=args.plan_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
