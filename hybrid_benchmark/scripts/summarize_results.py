from __future__ import annotations

import argparse
from pathlib import Path

if __package__ in {None, ""}:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hybrid_benchmark.io_utils import read_jsonl
from hybrid_benchmark.experiment_manifest import load_and_validate_manifest
from hybrid_benchmark.result_summary import build_result_summary_markdown
from hybrid_benchmark.run_lineage import validate_evaluation_manifest
from evaluation.scoring.json_utils import strict_json_loads


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--evaluation-manifest", type=Path)
    parser.add_argument("--allow-unmanifested", action="store_true")
    args = parser.parse_args()

    results = read_jsonl(args.results)
    scores = read_jsonl(args.scores)
    authoritative_tasks = None
    trust_status = "unmanifested_auxiliary"
    run_id = None
    manifest_identity = None
    evaluation_identity = None
    if args.allow_unmanifested:
        if args.manifest is not None or args.evaluation_manifest is not None:
            parser.error(
                "--allow-unmanifested cannot be combined with manifest arguments"
            )
    else:
        manifest_path = (
            args.manifest or args.results.parent / "experiment_manifest.json"
        )
        evaluation_path = (
            args.evaluation_manifest or args.scores.parent / "evaluation_manifest.json"
        )
        manifest = load_and_validate_manifest(manifest_path)
        raw_evaluation = strict_json_loads(evaluation_path.read_text(encoding="utf-8"))
        if not isinstance(raw_evaluation, dict):
            raise ValueError("evaluation manifest must contain one object")
        validate_evaluation_manifest(
            raw_evaluation,
            run_manifest=manifest,
            agent_tasks=None,
            gold_rows=None,
            results=results,
            scores=scores,
        )
        authoritative_tasks = manifest["runtime_plan"]["by_task"]
        trust_status = "manifest_bound"
        run_id = str(manifest["run_id"])
        manifest_identity = str(manifest["identity_sha256"])
        evaluation_identity = str(raw_evaluation["identity_sha256"])

    markdown = build_result_summary_markdown(
        results=results,
        scores=scores,
        results_path=str(args.results),
        scores_path=str(args.scores),
        authoritative_tasks=authoritative_tasks,
        trust_status=trust_status,
        run_id=run_id,
        manifest_identity_sha256=manifest_identity,
        evaluation_identity_sha256=evaluation_identity,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown, encoding="utf-8")
    print(f"wrote run summary to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
