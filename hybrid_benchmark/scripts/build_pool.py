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
from hybrid_benchmark.adapters.tablebench_adapter import TableBenchAdapter
from hybrid_benchmark.adapters.timeseries_exam_adapter import TimeSeriesExamAdapter
from hybrid_benchmark.adapters.ts_skill_adapter import TsSkillAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.models import AdapterResult
from hybrid_benchmark.registry import load_registry
from hybrid_benchmark.summary import build_summary_markdown
from hybrid_benchmark.validation import merge_tasks, validate_tasks


ADAPTERS = {
    "ts_skill": TsSkillAdapter,
    "timeseries_exam": TimeSeriesExamAdapter,
    "tablebench": TableBenchAdapter,
    "bird_interact": BirdInteractAdapter,
    "exathlon": ExathlonAdapter,
    "petshop": PetShopAdapter,
    "private_telecom": PrivateTelecomAdapter,
}


def build_pool(*, root: Path, registry_path: Path, strict_sources: bool = False) -> dict[str, Any]:
    registry = load_registry(registry_path)
    adapter_results: list[AdapterResult] = []
    skipped_sources: dict[str, str] = {}
    canonical_paths: dict[str, str] = {}
    groups: list[list[dict[str, Any]]] = []

    for source_name, config in registry["sources"].items():
        if not config.get("enabled", False):
            continue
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
        failures = validate_tasks(result.tasks, base_dir=root)
        if failures:
            raise ValueError(json.dumps(failures, ensure_ascii=False, indent=2))
        canonical_path = root / f"data/canonical/{source_name}.jsonl"
        write_jsonl(canonical_path, result.tasks)
        canonical_paths[source_name] = str(canonical_path.relative_to(root))
        groups.append(result.tasks)

    merged = merge_tasks(groups)
    pool_path = root / "data/pool/benchmark_pool.jsonl"
    write_jsonl(pool_path, merged)
    summary = build_summary_markdown(
        source_counts={
            result.source: len(result.tasks)
            for result in adapter_results
            if not result.skipped
        },
        skipped_sources=skipped_sources,
        tasks=merged,
        canonical_paths=canonical_paths,
        pool_path=str(pool_path.relative_to(root)),
    )
    summary_path = root / "outputs/benchmark_pool_summary.md"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary, encoding="utf-8")
    validation_report_path = root / "outputs/validation_report.json"
    validation_report = {
        "validation_status": "ok",
        "total_tasks": len(merged),
        "skipped_sources": skipped_sources,
        "canonical_paths": canonical_paths,
        "pool_path": str(pool_path.relative_to(root)),
        "summary_path": str(summary_path.relative_to(root)),
        "validation_report_path": str(validation_report_path.relative_to(root)),
    }
    validation_report_path.write_text(
        json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "validation_status": "ok",
        "total_tasks": len(merged),
        "pool_path": str(pool_path),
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
    args = parser.parse_args()
    result = build_pool(
        root=args.root.resolve(),
        registry_path=(args.root / args.registry).resolve(),
        strict_sources=args.strict_sources,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
