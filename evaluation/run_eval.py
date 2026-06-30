from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluation.analysis.aggregate_results import aggregate_results
from evaluation.analysis.report_builder import build_summary_report
from evaluation.config import EvalConfig, dump_simple_yaml
from evaluation.io_utils import append_jsonl, load_jsonl, write_jsonl
from evaluation.nanobot_client import ClientPaths, build_client, case_id
from evaluation.scoring.answer_scorer import score_case


@dataclass(frozen=True)
class EvalRunResult:
    run_dir: Path
    output_count: int
    validation_count: int
    summary_path: Path


def _write_error_analysis(path: Path, outputs: list[dict[str, Any]], validations: list[dict[str, Any]]) -> None:
    output_by_id = {row["id"]: row for row in outputs}
    fields = [
        "id",
        "overall_status",
        "score",
        "track",
        "source",
        "task_family",
        "difficulty",
        "required_skills",
        "expected_failure_modes",
        "error_tags",
        "short_reason",
        "schema_pass",
        "abstention_pass",
        "boundary_iou_avg",
        "causal_overclaim",
        "wrong_denominator",
        "num_tool_calls",
        "latency_seconds",
        "finish_reason",
        "error",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in validations:
            output = output_by_id.get(row["id"], {})
            writer.writerow(
                {
                    "id": row.get("id"),
                    "overall_status": row.get("overall_status"),
                    "score": row.get("score"),
                    "track": row.get("track"),
                    "source": row.get("source"),
                    "task_family": row.get("task_family"),
                    "difficulty": row.get("difficulty"),
                    "required_skills": "|".join(map(str, row.get("required_skills", []))),
                    "expected_failure_modes": "|".join(map(str, row.get("expected_failure_modes", []))),
                    "error_tags": "|".join(row.get("error_tags", [])),
                    "short_reason": row.get("short_reason"),
                    "schema_pass": row.get("schema", {}).get("schema_pass"),
                    "abstention_pass": row.get("abstention", {}).get("abstention_pass"),
                    "boundary_iou_avg": row.get("temporal", {}).get("boundary_iou_avg"),
                    "causal_overclaim": row.get("evidence", {}).get("causal_overclaim"),
                    "wrong_denominator": row.get("evidence", {}).get("wrong_denominator"),
                    "num_tool_calls": output.get("num_tool_calls"),
                    "latency_seconds": output.get("latency_seconds"),
                    "finish_reason": output.get("finish_reason"),
                    "error": output.get("error"),
                }
            )


def run_evaluation(
    *,
    benchmark_path: Path,
    config_path: Path,
    run_id: str,
    output_root: Path = Path("outputs/eval_runs"),
    limit: int | None = None,
    overwrite: bool = False,
    force_mock: bool = False,
    resume: bool = False,
) -> EvalRunResult:
    repo_root = Path.cwd()
    run_dir = output_root / run_id
    if run_dir.exists() and not overwrite and not resume:
        raise FileExistsError(f"Run directory already exists: {run_dir}. Pass --overwrite to replace it.")
    if run_dir.exists() and overwrite:
        for child in run_dir.iterdir():
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                import shutil

                shutil.rmtree(child)
    run_dir.mkdir(parents=True, exist_ok=True)

    config = EvalConfig.load(config_path)
    workspace = Path(config.workspace_root.format(run_id=run_id))
    if not workspace.is_absolute():
        workspace = repo_root / workspace
    paths = ClientPaths(repo_root=repo_root, run_dir=run_dir, workspace=workspace)
    config_snapshot = config.snapshot()
    if force_mock:
        config_snapshot["client_mode_effective"] = "mock"
    (run_dir / "run_config.yaml").write_text(dump_simple_yaml(config_snapshot), encoding="utf-8")

    items = load_jsonl(benchmark_path, limit=limit)
    client = build_client(config, paths, force_mock=force_mock)

    output_path = run_dir / "model_outputs.jsonl"
    validation_path = run_dir / "validation_results.jsonl"
    if resume:
        outputs = load_jsonl(output_path) if output_path.exists() else []
        validations = load_jsonl(validation_path) if validation_path.exists() else []
    else:
        output_path.write_text("", encoding="utf-8")
        validation_path.write_text("", encoding="utf-8")
        outputs = []
        validations = []
    completed_ids = {str(row.get("id")) for row in validations}
    for index, item in enumerate(items, 1):
        if case_id(item) in completed_ids:
            continue
        print(f"[{index}/{len(items)}] {case_id(item)}")
        output = client.run_case(item, run_id)
        validation = score_case(item, output, config_snapshot)
        outputs.append(output)
        validations.append(validation)
        append_jsonl(output_path, output)
        append_jsonl(validation_path, validation)

    failed = [row for row in validations if row.get("overall_status") != "pass"]
    write_jsonl(run_dir / "failed_cases.jsonl", failed)
    _write_error_analysis(run_dir / "error_analysis.csv", outputs, validations)
    aggregate = aggregate_results(outputs, validations)
    report = build_summary_report(run_id, config_snapshot, aggregate)
    summary_path = run_dir / "summary_report.md"
    summary_path.write_text(report, encoding="utf-8")
    return EvalRunResult(
        run_dir=run_dir,
        output_count=len(outputs),
        validation_count=len(validations),
        summary_path=summary_path,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Nanobot industrial time-series evaluation.")
    parser.add_argument("--benchmark", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--output-root", type=Path, default=Path("outputs/eval_runs"))
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--resume", action="store_true", help="Continue an existing run directory by skipping completed ids.")
    parser.add_argument("--mock", action="store_true", help="Use deterministic mock client.")
    args = parser.parse_args()

    result = run_evaluation(
        benchmark_path=args.benchmark,
        config_path=args.config,
        run_id=args.run_id,
        output_root=args.output_root,
        limit=args.limit,
        overwrite=args.overwrite,
        force_mock=args.mock,
        resume=args.resume,
    )
    print(result.summary_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
