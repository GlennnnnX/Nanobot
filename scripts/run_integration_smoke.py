from __future__ import annotations

import argparse
import csv
import json
import shlex
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from telecom_benchmark_generator.synthetic_data import write_synthetic_telecom_fixture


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


def _line_count(path: Path) -> int:
    if not path.exists() or not path.is_file():
        return 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        return sum(1 for line in handle if line.strip())


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _path_text(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _safe_tail(text: str, limit: int = 500) -> str:
    stripped = " ".join((text or "").strip().split())
    if not stripped:
        return ""
    return stripped[-limit:]


def _summarize_file(path: Path, output_root: Path) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "path": _path_text(path, output_root.parent),
        "exists": path.exists(),
        "line_count": _line_count(path),
        "columns_or_keys": "",
    }
    if not path.exists() or not path.is_file():
        return summary
    if path.suffix == ".csv":
        with path.open(encoding="utf-8", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
        summary["columns_or_keys"] = ", ".join(header[:12])
    elif path.suffix == ".json":
        payload = _read_json(path)
        summary["columns_or_keys"] = ", ".join(list(payload)[:12])
    elif path.suffix == ".jsonl":
        rows = _read_jsonl(path)
        if rows:
            summary["columns_or_keys"] = ", ".join(list(rows[0])[:12])
    return summary


def _module_inventory(repo_root: Path, output_root: Path) -> list[dict[str, str]]:
    checks = [
        ("benchmark pool builder", repo_root / "hybrid_benchmark", "present"),
        ("expected benchmarks/ module", repo_root / "benchmarks", "missing module"),
        ("evaluation harness", repo_root / "evaluation", "present"),
        ("telecom profiler", repo_root / "telecom_profiler", "present"),
        ("private telecom generator", repo_root / "telecom_benchmark_generator", "present"),
        ("skill cards", repo_root / "nanobot/skills", "present"),
        ("expected top-level skills/ module", repo_root / "skills", "missing module"),
        ("outputs root", output_root, "present"),
        ("root README", repo_root / "README.md", "missing module"),
        ("root pyproject", repo_root / "pyproject.toml", "missing module"),
        ("nanobot pyproject", repo_root / "nanobot/pyproject.toml", "present"),
        ("root requirements", repo_root / "requirements.txt", "missing module"),
    ]
    rows = []
    for name, path, missing_label in checks:
        exists = path.exists()
        status = "present" if exists else missing_label
        rows.append(
            {
                "module": name,
                "expected_path": _path_text(path, repo_root),
                "status": status,
            }
        )
    return rows


def _status_counts(validation_path: Path) -> dict[str, Any]:
    rows = _read_jsonl(validation_path)
    counts = Counter(row.get("overall_status", "unknown") for row in rows)
    schema_rows = [row for row in rows if row.get("schema")]
    schema_pass = sum(1 for row in schema_rows if row["schema"].get("schema_pass"))
    return {
        "total": len(rows),
        "pass": counts.get("pass", 0),
        "partial": counts.get("partial", 0),
        "fail": counts.get("fail", 0),
        "schema_pass_rate": schema_pass / len(schema_rows) if schema_rows else None,
    }


def _write_ablation_outputs(
    *,
    output_root: Path,
    profiles: list[tuple[str, Path, str]],
) -> list[dict[str, Any]]:
    out_dir = output_root / "skill_ablation"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for profile, validation_path, run_id in profiles:
        counts = _status_counts(validation_path)
        rows.append(
            {
                "profile": profile,
                "run_id": run_id,
                "cases": counts["total"],
                "pass": counts["pass"],
                "partial": counts["partial"],
                "fail": counts["fail"],
                "schema_pass_rate": counts["schema_pass_rate"],
                "validation_path": _path_text(validation_path, output_root.parent),
            }
        )

    csv_path = out_dir / "ablation_results.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "profile",
                "run_id",
                "cases",
                "pass",
                "partial",
                "fail",
                "schema_pass_rate",
                "validation_path",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    lines = [
        "# Skill Ablation Summary",
        "",
        "| profile | cases | pass | partial | fail | schema_pass_rate |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in rows:
        rate = row["schema_pass_rate"]
        rate_text = "n/a" if rate is None else f"{rate:.2%}"
        lines.append(
            f"| {row['profile']} | {row['cases']} | {row['pass']} | "
            f"{row['partial']} | {row['fail']} | {rate_text} |"
        )
    lines.append("")
    lines.append("Smoke ablation uses the deterministic mock client; no provider data is called.")
    (out_dir / "ablation_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


def _write_synthetic_smoke_benchmark(output_root: Path) -> Path:
    benchmark_dir = output_root / "integration/synthetic_smoke_benchmark"
    _write_jsonl(
        benchmark_dir / "tasks.jsonl",
        [
            {
                "id": "synthetic_smoke_001",
                "question": "Identify whether the synthetic KPI trend is up or down.",
                "answer": "up",
                "skill": "smoke_trend",
            },
            {
                "id": "synthetic_smoke_002",
                "question": "Return the synthetic anomaly label for the bounded smoke case.",
                "answer": "normal",
                "skill": "smoke_classification",
            },
        ],
    )
    return benchmark_dir


def _write_smoke_registry(output_root: Path) -> Path:
    registry_path = output_root / "integration/source_registry_smoke.json"
    registry = {
        "sources": {
            "ts_skill": {
                "enabled": True,
                "raw_path": "outputs/integration/synthetic_smoke_benchmark",
                "split": "smoke",
                "sample_limit": None,
                "license_note": "Synthetic smoke fixture generated by integration pipeline.",
                "reporting": {
                    "headline_eligible": False,
                    "exclusion_reason": "synthetic_smoke_fixture",
                },
            },
            "private_telecom": {
                "enabled": True,
                "raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl",
                "split": "custom",
                "sample_limit": None,
                "license_note": "Private telecom benchmark generated by upstream telecom generator.",
                "reporting": {
                    "headline_eligible": False,
                    "exclusion_reason": "private_smoke_fixture",
                },
            },
        }
    }
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return registry_path


def _write_report(
    *,
    repo_root: Path,
    output_root: Path,
    inventory: list[dict[str, str]],
    commands: list[CommandResult],
    key_files: list[Path],
    benchmark_pool_count: int,
    eval_counts: dict[str, Any],
    ablation_rows: list[dict[str, Any]],
) -> Path:
    report_dir = output_root / "integration"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / "integration_report.md"

    failures = [result for result in commands if not result.ok]
    key_file_rows = [_summarize_file(path, output_root) for path in key_files]
    schema_rate = eval_counts.get("schema_pass_rate")
    schema_text = "n/a" if schema_rate is None else f"{schema_rate:.2%}"
    ablation_success = bool(ablation_rows) and all(row["cases"] for row in ablation_rows)

    lines = [
        "# Integration Smoke Report",
        "",
        f"- generated_at_utc: `{datetime.now(timezone.utc).isoformat()}`",
        f"- repo_root: `{repo_root}`",
        f"- output_root: `{output_root}`",
        f"- benchmark_pool_count: `{benchmark_pool_count}`",
        f"- schema_pass_rate: `{schema_text}`",
        f"- skill_ablation_success: `{ablation_success}`",
        "",
        "## Module Inventory",
        "",
        "| module | expected path | status |",
        "| --- | --- | --- |",
    ]
    for row in inventory:
        lines.append(f"| {row['module']} | `{row['expected_path']}` | {row['status']} |")

    lines.extend(
        [
            "",
            "## CLI Results",
            "",
            "| step | status | exit_code | attempted command | error message |",
            "| --- | --- | ---: | --- | --- |",
        ]
    )
    for result in commands:
        status = "success" if result.ok else "failed"
        error = _safe_tail(result.stderr) if not result.ok else ""
        lines.append(
            f"| {result.name} | {status} | {result.returncode} | "
            f"`{result.command_text}` | {error or 'none'} |"
        )

    lines.extend(["", "## Failure / Fix Notes", ""])
    missing = [row for row in inventory if row["status"].startswith("missing")]
    if not failures and not missing:
        lines.append("- none")
    for result in failures:
        lines.append(
            f"- CLI failed: `{result.name}`; attempted `{result.command_text}`; "
            f"error: {_safe_tail(result.stderr) or 'no stderr'}; proposed fix: inspect the command output above and run the module-specific tests."
        )
    for row in missing:
        proposed = "Use the actual module path listed in Module Inventory or add a compatibility package."
        if row["module"] == "expected benchmarks/ module":
            proposed = "Current implementation lives in `hybrid_benchmark/`; add `benchmarks/` only if downstream callers require that name."
        elif row["module"] == "expected top-level skills/ module":
            proposed = "Current skill cards live in `nanobot/skills/`; `skills/` provides the compatibility CLI shim."
        elif row["module"] == "root pyproject":
            proposed = "Keep using module execution from repo root, or add root packaging metadata if this integration layer becomes distributable."
        elif row["module"] == "root requirements":
            proposed = "Document Python dependency setup or add a root requirements file for the integration harness."
        lines.append(
            f"- missing module: `{row['module']}`; expected path: `{row['expected_path']}`; "
            "attempted command: inventory check; error message: path not found; "
            f"proposed fix: {proposed}"
        )

    lines.extend(
        [
            "",
            "## Key Files",
            "",
            "| file | exists | lines | columns / top-level keys |",
            "| --- | --- | ---: | --- |",
        ]
    )
    for row in key_file_rows:
        lines.append(
            f"| `{row['path']}` | {row['exists']} | {row['line_count']} | "
            f"{row['columns_or_keys'] or 'n/a'} |"
        )

    lines.extend(
        [
            "",
            "## Evaluation Smoke",
            "",
            "| cases | pass | partial | fail | schema pass rate |",
            "| ---: | ---: | ---: | ---: | ---: |",
            (
                f"| {eval_counts['total']} | {eval_counts['pass']} | {eval_counts['partial']} | "
                f"{eval_counts['fail']} | {schema_text} |"
            ),
            "",
            "## Skill Ablation",
            "",
            "| profile | cases | pass | partial | fail | schema pass rate |",
            "| --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in ablation_rows:
        rate = row["schema_pass_rate"]
        rate_text = "n/a" if rate is None else f"{rate:.2%}"
        lines.append(
            f"| {row['profile']} | {row['cases']} | {row['pass']} | "
            f"{row['partial']} | {row['fail']} | {rate_text} |"
        )

    lines.extend(
        [
            "",
            "## Real Nanobot Eval Next Step",
            "",
            "Set provider environment for `nanobot/configs/volcengine.json`, then run:",
            "",
            "```bash",
            "python -m evaluation.run_eval \\",
            "  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \\",
            "  --config evaluation/configs/nanobot_force_json.yaml \\",
            "  --run-id real_nanobot_001 \\",
            "  --limit 20 \\",
            "  --overwrite",
            "```",
            "",
            "Remove `--mock`; keep `--limit` small first, then scale after checking `summary_report.md` and `failed_cases.jsonl`.",
            "",
            "## Failure Case Pack Next Step",
            "",
            "No dedicated failure-case-pack CLI exists yet. Use the generated `failed_cases.jsonl` as the source of truth:",
            "",
            "```bash",
            "mkdir -p outputs/failure_case_pack",
            "cp outputs/eval_runs/integration_smoke/failed_cases.jsonl outputs/failure_case_pack/integration_smoke_failed_cases.jsonl",
            "```",
            "",
            "Proposed fix: add `evaluation/build_failure_case_pack.py` to join failed cases with bounded metadata, redacted prompts, and validation tags.",
            "",
            "Data safety note: this report lists file names, line counts, column/key summaries, and aggregate stats only.",
        ]
    )

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def _clean_outputs(output_root: Path) -> None:
    targets = [
        output_root / "telecom_profile",
        output_root / "private_telecom_benchmark",
        output_root / "benchmark_pool",
        output_root / "eval_runs/integration_smoke",
        output_root / "eval_runs/skill_ablation_v0_baseline",
        output_root / "eval_runs/skill_ablation_v1_output_contract",
        output_root / "skill_ablation",
        output_root / "integration",
    ]
    for target in targets:
        if target.exists():
            shutil.rmtree(target)


def run_pipeline(
    *,
    repo_root: Path | None = None,
    output_root: Path | None = None,
    generator_questions: int = 24,
    eval_limit: int = 10,
    clean: bool = False,
) -> dict[str, Any]:
    repo_root = (repo_root or Path(__file__).resolve().parents[1]).resolve()
    output_root = output_root or repo_root / "outputs"
    output_root = output_root.resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    build_root = output_root.parent

    if clean:
        _clean_outputs(output_root)
    (output_root / "integration").mkdir(parents=True, exist_ok=True)

    synthetic_data = output_root / "integration/synthetic_telecom_data"
    write_synthetic_telecom_fixture(synthetic_data)
    synthetic_smoke_dir = _write_synthetic_smoke_benchmark(output_root)
    smoke_registry = _write_smoke_registry(output_root)

    profile_dir = output_root / "telecom_profile"
    private_dir = output_root / "private_telecom_benchmark"
    benchmark_dir = output_root / "benchmark_pool"
    pool_path = benchmark_dir / "benchmark_pool.jsonl"
    summary_path = benchmark_dir / "benchmark_pool_summary.md"
    validation_report_path = benchmark_dir / "validation_report.json"
    eval_root = output_root / "eval_runs"

    py = sys.executable
    commands: list[CommandResult] = []
    command_specs = [
        (
            "telecom profiler help",
            [py, "-m", "telecom_profiler.profile_tables", "--help"],
        ),
        (
            "private telecom generator help",
            [py, "-m", "telecom_benchmark_generator.generate_questions", "--help"],
        ),
        (
            "benchmark pool builder help",
            [py, "-m", "hybrid_benchmark.scripts.build_pool", "--help"],
        ),
        (
            "evaluation harness help",
            [py, "-m", "evaluation.run_eval", "--help"],
        ),
        (
            "skill card renderer help",
            [py, "-m", "skills.render_skill_prompt", "--help"],
        ),
        (
            "A telecom profiler smoke run",
            [
                py,
                "-m",
                "telecom_profiler.profile_tables",
                "--data-root",
                str(synthetic_data),
                "--output-dir",
                str(profile_dir),
                "--sample-rows",
                "5",
                "--max-files",
                "1000",
                "--scan-rows",
                "10000",
            ],
        ),
        (
            "B private telecom generator smoke run",
            [
                py,
                "-m",
                "telecom_benchmark_generator.generate_questions",
                "--profile-dir",
                str(profile_dir),
                "--data-root",
                str(synthetic_data),
                "--output-dir",
                str(private_dir),
                "--num-questions",
                str(generator_questions),
                "--seed",
                "42",
                "--mode",
                "explicit_tables",
            ],
        ),
        (
            "C benchmark pool builder",
            [
                py,
                "-m",
                "hybrid_benchmark.scripts.build_pool",
                "--root",
                str(build_root),
                "--registry",
                str(smoke_registry),
                "--canonical-dir",
                str(benchmark_dir / "canonical"),
                "--pool",
                str(pool_path),
                "--summary",
                str(summary_path),
                "--validation-report",
                str(validation_report_path),
            ],
        ),
        (
            "D evaluation harness smoke run",
            [
                py,
                "-m",
                "evaluation.run_eval",
                "--benchmark",
                str(pool_path),
                "--config",
                str(repo_root / "evaluation/configs/nanobot_force_json.yaml"),
                "--run-id",
                "integration_smoke",
                "--limit",
                str(eval_limit),
                "--output-root",
                str(eval_root),
                "--overwrite",
                "--mock",
            ],
        ),
        (
            "E skill ablation v0_baseline",
            [
                py,
                "-m",
                "evaluation.run_eval",
                "--benchmark",
                str(pool_path),
                "--config",
                str(repo_root / "evaluation/configs/nanobot_baseline.yaml"),
                "--run-id",
                "skill_ablation_v0_baseline",
                "--limit",
                str(eval_limit),
                "--output-root",
                str(eval_root),
                "--overwrite",
                "--mock",
            ],
        ),
        (
            "E skill ablation v1_output_contract",
            [
                py,
                "-m",
                "evaluation.run_eval",
                "--benchmark",
                str(pool_path),
                "--config",
                str(repo_root / "evaluation/configs/nanobot_force_json.yaml"),
                "--run-id",
                "skill_ablation_v1_output_contract",
                "--limit",
                str(eval_limit),
                "--output-root",
                str(eval_root),
                "--overwrite",
                "--mock",
            ],
        ),
    ]

    for name, command in command_specs:
        result = _run_command(name, command, cwd=repo_root)
        commands.append(result)
        if not result.ok:
            break

    ablation_rows: list[dict[str, Any]] = []
    if all(result.ok for result in commands):
        ablation_rows = _write_ablation_outputs(
            output_root=output_root,
            profiles=[
                (
                    "v0_baseline",
                    eval_root / "skill_ablation_v0_baseline/validation_results.jsonl",
                    "skill_ablation_v0_baseline",
                ),
                (
                    "v1_output_contract",
                    eval_root / "skill_ablation_v1_output_contract/validation_results.jsonl",
                    "skill_ablation_v1_output_contract",
                ),
            ],
        )

    inventory = _module_inventory(repo_root, output_root)
    key_files = [
        profile_dir / "metadata_catalog.jsonl",
        profile_dir / "metric_index.json",
        profile_dir / "join_graph.json",
        profile_dir / "hierarchy_index.json",
        profile_dir / "profile_report.md",
        private_dir / "private_telecom_benchmark.jsonl",
        private_dir / "generation_report.md",
        pool_path,
        summary_path,
        validation_report_path,
        eval_root / "integration_smoke/model_outputs.jsonl",
        eval_root / "integration_smoke/validation_results.jsonl",
        eval_root / "integration_smoke/error_analysis.csv",
        eval_root / "integration_smoke/summary_report.md",
        output_root / "skill_ablation/ablation_summary.md",
        output_root / "skill_ablation/ablation_results.csv",
        synthetic_smoke_dir / "tasks.jsonl",
        smoke_registry,
    ]
    pool_count = _line_count(pool_path)
    eval_counts = _status_counts(eval_root / "integration_smoke/validation_results.jsonl")
    report_path = _write_report(
        repo_root=repo_root,
        output_root=output_root,
        inventory=inventory,
        commands=commands,
        key_files=key_files,
        benchmark_pool_count=pool_count,
        eval_counts=eval_counts,
        ablation_rows=ablation_rows,
    )

    return {
        "ok": all(result.ok for result in commands),
        "integration_report": str(report_path),
        "benchmark_pool_count": pool_count,
        "schema_pass_rate": eval_counts.get("schema_pass_rate"),
        "command_results": [
            {"name": result.name, "returncode": result.returncode, "ok": result.ok}
            for result in commands
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the end-to-end integration smoke pipeline.")
    parser.add_argument("--output-root", type=Path, default=Path("outputs"))
    parser.add_argument("--generator-questions", type=int, default=24)
    parser.add_argument("--eval-limit", type=int, default=10)
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args(argv)
    result = run_pipeline(
        output_root=args.output_root,
        generator_questions=args.generator_questions,
        eval_limit=args.eval_limit,
        clean=args.clean,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
