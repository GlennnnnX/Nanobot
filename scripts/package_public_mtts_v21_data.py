#!/usr/bin/env python3
"""Assemble the exact Public MTTS v2.1 runtime data bundle from frozen outputs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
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
    parser.add_argument("--static-root", type=Path, required=True)
    parser.add_argument("--favorita-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument(
        "--hardlink",
        action="store_true",
        help="Hardlink instead of copying; only use for a local staging bundle.",
    )
    args = parser.parse_args()

    if args.output_root.exists():
        raise SystemExit(f"output root already exists: {args.output_root}")
    tasks = read_jsonl(args.tasks)
    manifest = {row["task_id"]: row for row in read_jsonl(args.input_manifest)}
    roots = (args.static_root.resolve(), args.favorita_root.resolve())
    staged = args.output_root.with_name(args.output_root.name + ".staging")
    if staged.exists():
        raise SystemExit(f"staging root already exists: {staged}")
    staged.mkdir(parents=True)

    copied: dict[str, dict] = {}
    try:
        for task in tasks:
            task_id = task["task_id"]
            entry = manifest[task_id]
            expected_by_path = {item["path"]: item for item in entry["files"]}
            for relative in task.get("input_files") or []:
                if relative in copied:
                    continue
                candidates = [root / relative for root in roots]
                sources = [path for path in candidates if path.is_file()]
                if len(sources) != 1:
                    raise SystemExit(
                        f"expected one frozen source for {relative}, found {len(sources)}"
                    )
                source = sources[0]
                expected = expected_by_path[relative]
                observed = sha256(source)
                if observed != expected["sha256"]:
                    raise SystemExit(
                        f'source sha256 mismatch: {source} expected={expected["sha256"]} observed={observed}'
                    )
                target = staged / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if args.hardlink:
                    os.link(source, target)
                else:
                    shutil.copy2(source, target)
                copied[relative] = {
                    "path": relative,
                    "bytes": target.stat().st_size,
                    "sha256": observed,
                }
        bundle_manifest = {
            "schema_version": "public_mtts_v21_runtime_data_v1",
            "task_count": len(tasks),
            "file_count": len(copied),
            "files": [copied[path] for path in sorted(copied)],
            "distribution_note": (
                "Contains Kaggle competition-derived materialized rows. "
                "Do not commit; share only through an approved internal channel."
            ),
        }
        (staged / "bundle_manifest.json").write_text(
            json.dumps(bundle_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        staged.rename(args.output_root)
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise

    print(
        json.dumps(
            {
                "status": "ok",
                "output_root": str(args.output_root),
                "task_count": len(tasks),
                "file_count": len(copied),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
