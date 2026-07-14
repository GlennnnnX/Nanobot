#!/usr/bin/env python3
"""Verify a Public MTTS v2.1 runtime data bundle against the frozen manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--input-manifest", type=Path, required=True)
    parser.add_argument("--input-root", type=Path, required=True)
    args = parser.parse_args()

    tasks = read_jsonl(args.tasks)
    manifest = {row["task_id"]: row for row in read_jsonl(args.input_manifest)}
    root = args.input_root.expanduser().resolve()
    checked_files: dict[Path, str] = {}
    dataset_counts: dict[str, int] = {}

    for task in tasks:
        task_id = task["task_id"]
        if task_id not in manifest:
            raise SystemExit(f"input manifest missing task_id: {task_id}")
        entry = manifest[task_id]
        expected_by_path = {item["path"]: item for item in entry["files"]}
        declared = task.get("input_files") or []
        if set(declared) != set(expected_by_path):
            raise SystemExit(f"input path drift for task: {task_id}")
        for relative in declared:
            source = (root / relative).resolve()
            try:
                source.relative_to(root)
            except ValueError as exc:
                raise SystemExit(f"input path escapes root: {relative}") from exc
            if not source.is_file():
                raise SystemExit(f"missing input file: {source}")
            expected = expected_by_path[relative]
            expected_bytes = expected.get("bytes")
            if expected_bytes is not None and source.stat().st_size != expected_bytes:
                raise SystemExit(
                    f"size mismatch: {source} expected={expected_bytes} observed={source.stat().st_size}"
                )
            observed = checked_files.get(source)
            if observed is None:
                observed = sha256(source)
                checked_files[source] = observed
            if observed != expected["sha256"]:
                raise SystemExit(
                    f'sha256 mismatch: {source} expected={expected["sha256"]} observed={observed}'
                )
        dataset = entry["dataset"]
        dataset_counts[dataset] = dataset_counts.get(dataset, 0) + 1

    print(
        json.dumps(
            {
                "status": "ok",
                "task_count": len(tasks),
                "unique_file_count": len(checked_files),
                "dataset_task_counts": dict(sorted(dataset_counts.items())),
                "input_root": str(root),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
