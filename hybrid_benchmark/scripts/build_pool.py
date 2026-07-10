from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.adapters.bird_interact_adapter import BirdInteractAdapter
from hybrid_benchmark.adapters.exathlon_adapter import ExathlonAdapter
from hybrid_benchmark.adapters.petshop_adapter import PetShopAdapter
from hybrid_benchmark.adapters.private_telecom_adapter import PrivateTelecomAdapter
from hybrid_benchmark.adapters.public_mtts_adapter import PublicMttsAdapter
from hybrid_benchmark.adapters.tablebench_adapter import TableBenchAdapter
from hybrid_benchmark.adapters.timeseries_exam_adapter import TimeSeriesExamAdapter
from hybrid_benchmark.adapters.ts_skill_adapter import TsSkillAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.models import AdapterResult
from hybrid_benchmark.registry import load_registry
from hybrid_benchmark.reporting_policy import (
    effective_task_policy,
    normalize_registry_policy,
)
from hybrid_benchmark.summary import build_summary_markdown
from hybrid_benchmark.task_views import to_agent_task, to_gold_key
from hybrid_benchmark.validation import merge_tasks, validate_tasks


ADAPTERS = {
    "ts_skill": TsSkillAdapter,
    "timeseries_exam": TimeSeriesExamAdapter,
    "tablebench": TableBenchAdapter,
    "bird_interact": BirdInteractAdapter,
    "exathlon": ExathlonAdapter,
    "petshop": PetShopAdapter,
    "public_mtts": PublicMttsAdapter,
    "private_telecom": PrivateTelecomAdapter,
}


def _relative_or_absolute(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def build_pool(
    *,
    root: Path,
    registry_path: Path,
    strict_sources: bool = False,
    canonical_dir: Path | None = None,
    pool_path: Path | None = None,
    agent_tasks_path: Path | None = None,
    gold_key_path: Path | None = None,
    summary_path: Path | None = None,
    validation_report_path: Path | None = None,
) -> dict[str, Any]:
    registry = load_registry(registry_path)
    canonical_dir = canonical_dir or root / "outputs/benchmark_pool/canonical"
    pool_path = pool_path or root / "outputs/benchmark_pool/benchmark_pool.jsonl"
    agent_tasks_path = agent_tasks_path or root / "outputs/benchmark_pool/agent_tasks.jsonl"
    gold_key_path = gold_key_path or root / "outputs/benchmark_pool/gold_key.jsonl"
    summary_path = summary_path or root / "outputs/benchmark_pool/benchmark_pool_summary.md"
    validation_report_path = validation_report_path or root / "outputs/benchmark_pool/validation_report.json"
    adapter_results: list[AdapterResult] = []
    skipped_sources: dict[str, str] = {}
    canonical_paths: dict[str, str] = {}
    groups: list[list[dict[str, Any]]] = []

    for source_name, config in registry["sources"].items():
        if not config.get("enabled", False):
            continue
        base_reporting, family_reporting = normalize_registry_policy(
            source_name,
            config,
        )
        adapter_cls = ADAPTERS.get(source_name)
        if adapter_cls is None:
            skipped_sources[source_name] = "no adapter registered"
            if strict_sources and source_name != "private_telecom":
                raise FileNotFoundError(f"{source_name}: no adapter registered")
            continue
        result = adapter_cls().load(root=root, source_name=source_name, config=config)
        adapter_results.append(result)
        if result.skipped:
            skipped_sources[source_name] = result.skip_reason or "skipped"
            if strict_sources and source_name != "private_telecom":
                raise FileNotFoundError(f"{source_name}: {skipped_sources[source_name]}")
            continue
        for task in result.tasks:
            task["reporting"] = effective_task_policy(
                source_name,
                task,
                base_reporting,
                family_reporting,
            )
        failures = validate_tasks(result.tasks, base_dir=root)
        if failures:
            raise ValueError(json.dumps(failures, ensure_ascii=False, indent=2))
        canonical_path = canonical_dir / f"{source_name}.jsonl"
        write_jsonl(canonical_path, result.tasks)
        canonical_paths[source_name] = _relative_or_absolute(canonical_path, root)
        groups.append(result.tasks)

    merged = merge_tasks(groups)
    write_jsonl(pool_path, merged)
    write_jsonl(agent_tasks_path, [to_agent_task(task) for task in merged])
    write_jsonl(gold_key_path, [to_gold_key(task) for task in merged])
    summary = build_summary_markdown(
        source_counts={
            result.source: len(result.tasks)
            for result in adapter_results
            if not result.skipped
        },
        skipped_sources=skipped_sources,
        tasks=merged,
        canonical_paths=canonical_paths,
        pool_path=_relative_or_absolute(pool_path, root),
    )
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary, encoding="utf-8")
    validation_report_path.parent.mkdir(parents=True, exist_ok=True)
    validation_report = {
        "validation_status": "ok",
        "total_tasks": len(merged),
        "skipped_sources": skipped_sources,
        "canonical_paths": canonical_paths,
        "pool_path": _relative_or_absolute(pool_path, root),
        "agent_tasks_path": _relative_or_absolute(agent_tasks_path, root),
        "gold_key_path": _relative_or_absolute(gold_key_path, root),
        "summary_path": _relative_or_absolute(summary_path, root),
        "validation_report_path": _relative_or_absolute(validation_report_path, root),
    }
    validation_report_path.write_text(
        json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "validation_status": "ok",
        "total_tasks": len(merged),
        "pool_path": str(pool_path),
        "agent_tasks_path": str(agent_tasks_path),
        "gold_key_path": str(gold_key_path),
        "summary_path": str(summary_path),
        "validation_report_path": str(validation_report_path),
        "canonical_paths": canonical_paths,
        "skipped_sources": skipped_sources,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--registry",
        type=Path,
        default=Path("hybrid_benchmark/configs/source_registry.yaml"),
    )
    parser.add_argument("--strict-sources", action="store_true")
    parser.add_argument(
        "--canonical-dir",
        type=Path,
        default=Path("outputs/benchmark_pool/canonical"),
        help="Directory for per-source canonical JSONL files.",
    )
    parser.add_argument(
        "--pool",
        type=Path,
        default=Path("outputs/benchmark_pool/benchmark_pool.jsonl"),
        help="Merged benchmark pool JSONL path.",
    )
    parser.add_argument(
        "--agent-tasks",
        type=Path,
        default=Path("outputs/benchmark_pool/agent_tasks.jsonl"),
        help="Gold-free agent task JSONL path.",
    )
    parser.add_argument(
        "--gold-key",
        type=Path,
        default=Path("outputs/benchmark_pool/gold_key.jsonl"),
        help="Evaluator-only gold key JSONL path.",
    )
    parser.add_argument(
        "--summary",
        type=Path,
        default=Path("outputs/benchmark_pool/benchmark_pool_summary.md"),
        help="Benchmark pool summary markdown path.",
    )
    parser.add_argument(
        "--validation-report",
        type=Path,
        default=Path("outputs/benchmark_pool/validation_report.json"),
        help="Validation report JSON path.",
    )
    args = parser.parse_args()
    root = args.root.resolve()
    result = build_pool(
        root=root,
        registry_path=(root / args.registry).resolve() if not args.registry.is_absolute() else args.registry,
        strict_sources=args.strict_sources,
        canonical_dir=(root / args.canonical_dir).resolve()
        if not args.canonical_dir.is_absolute()
        else args.canonical_dir,
        pool_path=(root / args.pool).resolve() if not args.pool.is_absolute() else args.pool,
        agent_tasks_path=(root / args.agent_tasks).resolve()
        if not args.agent_tasks.is_absolute()
        else args.agent_tasks,
        gold_key_path=(root / args.gold_key).resolve()
        if not args.gold_key.is_absolute()
        else args.gold_key,
        summary_path=(root / args.summary).resolve()
        if not args.summary.is_absolute()
        else args.summary,
        validation_report_path=(root / args.validation_report).resolve()
        if not args.validation_report.is_absolute()
        else args.validation_report,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
