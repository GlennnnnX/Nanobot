from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.runner import run_task_with_nanobot


def filter_tasks(
    tasks: list[dict[str, Any]],
    *,
    ids: str | None,
    source: str | None,
    track: str | None,
    limit: int | None,
) -> list[dict[str, Any]]:
    selected = tasks
    if ids:
        wanted = {item.strip() for item in ids.split(",") if item.strip()}
        selected = [task for task in selected if task["task_id"] in wanted]
    if source:
        selected = [task for task in selected if task["source"] == source]
    if track:
        selected = [task for task in selected if task["track"] == track]
    if limit is not None:
        selected = selected[:limit]
    return selected


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", type=Path, default=Path("data/pool/benchmark_pool.jsonl"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/nanobot_results.jsonl"))
    parser.add_argument("--ids")
    parser.add_argument("--source")
    parser.add_argument("--track")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout-s", type=int, default=300)
    args = parser.parse_args()

    tasks = filter_tasks(
        read_jsonl(args.pool),
        ids=args.ids,
        source=args.source,
        track=args.track,
        limit=args.limit,
    )
    results = [
        run_task_with_nanobot(
            task=task,
            config_path=args.config,
            workspace=args.workspace,
            timeout_s=args.timeout_s,
        )
        for task in tasks
    ]
    write_jsonl(args.out, results)
    print(f"wrote {len(results)} results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
