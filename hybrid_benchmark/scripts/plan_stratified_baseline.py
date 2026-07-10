from __future__ import annotations

import argparse
import json
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.stratified_baseline import (
    build_plan_markdown,
    build_stratified_plan,
)


def _split_csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--pool",
        type=Path,
        default=Path("outputs/benchmark_pool/agent_tasks.jsonl"),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path("outputs/benchmark_pool/stratified_baseline"),
    )
    parser.add_argument("--per-source", type=int, default=10)
    parser.add_argument("--include-sources")
    parser.add_argument("--exclude-sources")
    parser.add_argument(
        "--include-headline-ineligible",
        action="store_true",
        help="Include headline-ineligible tasks for auxiliary analysis.",
    )
    args = parser.parse_args()

    plan = build_stratified_plan(
        read_jsonl(args.pool),
        per_source=args.per_source,
        include_sources=_split_csv(args.include_sources),
        exclude_sources=_split_csv(args.exclude_sources),
        include_headline_ineligible=args.include_headline_ineligible,
    )

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "baseline_ids.txt").write_text(
        "\n".join(plan["selected_ids"]) + "\n",
        encoding="utf-8",
    )
    (args.out_dir / "baseline_manifest.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (args.out_dir / "baseline_plan.md").write_text(
        build_plan_markdown(plan),
        encoding="utf-8",
    )
    print(f"wrote stratified baseline plan to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
