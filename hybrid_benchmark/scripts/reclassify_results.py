from __future__ import annotations

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import validate_result_rows
from hybrid_benchmark.runner import _classify_run
from evaluation.scoring.json_utils import strict_json_loads


CLASSIFICATION_CONTRACT = "nanobot_fatal_only_without_final_answer_v1"


def reclassify_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for source in rows:
        row = deepcopy(source)
        status, error = _classify_run(
            returncode=int(row.get("returncode", 0)),
            timed_out=bool(row.get("timed_out", False)),
            stdout=str(row.get("stdout") or ""),
            stderr=str(row.get("stderr") or ""),
            final_answer=str(row.get("final_answer") or ""),
        )
        row["run_classification"] = {
            "contract": CLASSIFICATION_CONTRACT,
            "source_run_error": str(source.get("run_error") or ""),
            "source_run_status": str(source.get("run_status") or ""),
        }
        row["run_status"] = status
        row["run_error"] = error
        normalized.append(row)
    return normalized


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--run-manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()

    for target in (args.out, args.manifest):
        if target.exists():
            raise FileExistsError(f"output already exists: {target}")

    run_manifest = strict_json_loads(args.run_manifest.read_text(encoding="utf-8"))
    source_rows = read_jsonl(args.results)
    validate_result_rows(source_rows, manifest=run_manifest, require_complete=True)
    normalized = reclassify_rows(source_rows)
    validate_result_rows(normalized, manifest=run_manifest, require_complete=True)
    write_jsonl(args.out, normalized)

    changes = [
        {
            "from_error": str(before.get("run_error") or ""),
            "from_status": str(before.get("run_status") or ""),
            "task_id": str(before["task_id"]),
            "to_error": str(after.get("run_error") or ""),
            "to_status": str(after.get("run_status") or ""),
        }
        for before, after in zip(source_rows, normalized, strict=True)
        if (before.get("run_status"), before.get("run_error"))
        != (after.get("run_status"), after.get("run_error"))
    ]
    repo_root = Path(__file__).resolve().parents[2]
    classifier_paths = (
        Path("hybrid_benchmark/runner.py"),
        Path("hybrid_benchmark/scripts/reclassify_results.py"),
    )
    payload = {
        "changes": changes,
        "classifier_files": [
            {"path": path.as_posix(), "sha256": sha256_file(repo_root / path)}
            for path in classifier_paths
        ],
        "classification_contract": CLASSIFICATION_CONTRACT,
        "classification_contract_sha256": canonical_sha256(
            {"contract": CLASSIFICATION_CONTRACT}
        ),
        "output_results_sha256": sha256_file(args.out),
        "run_manifest_identity_sha256": run_manifest["identity_sha256"],
        "run_manifest_sha256": sha256_file(args.run_manifest),
        "schema_version": "nanobot_result_reclassification_v1",
        "source_results_sha256": sha256_file(args.results),
        "task_count": len(normalized),
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {"changed": len(changes), "task_count": len(normalized)},
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
