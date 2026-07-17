from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from evaluation.scoring.json_utils import strict_json_loads
from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl

from .p2_hybrid import _final_status, _validate_human_audit


CALIBRATION_VERSION = "p2_hybrid_repeat_calibration_v1"
AGREEMENT_THRESHOLD = 0.9


def compare_repeats(
    first_scores: list[dict[str, Any]],
    second_scores: list[dict[str, Any]],
    human_labels: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    first = _index(first_scores, "first scores")
    second = _index(second_scores, "second scores")
    labels = _index(human_labels, "human labels")
    if set(first) != set(second) or set(first) != set(labels):
        raise ValueError("repeat scores and human labels must have identical task sets")

    rows: list[dict[str, Any]] = []
    for raw_label in human_labels:
        task_id = str(raw_label["task_id"])
        label = _validate_human_audit(raw_label, task_id)
        first_row = first[task_id]
        second_row = second[task_id]
        first_det = first_row.get("deterministic", {}).get("status")
        second_det = second_row.get("deterministic", {}).get("status")
        if first_det != second_det:
            raise ValueError(f"repeat deterministic status mismatch: {task_id}")
        if (first_det == "pass") != (label["strict_contract"] == "pass"):
            raise ValueError(f"deterministic status disagrees with audit: {task_id}")
        if second_row.get("human_audit") != label:
            raise ValueError(f"second score does not bind human audit label: {task_id}")

        first_semantic = first_row.get("semantic_judge")
        second_semantic = second_row.get("semantic_judge")
        if (first_semantic is None) != (second_semantic is None):
            raise ValueError(f"repeat semantic availability mismatch: {task_id}")
        first_triage = (
            bool(first_semantic["source_blind_triage_pass"])
            if first_semantic is not None
            else None
        )
        second_triage = (
            bool(second_semantic["source_blind_triage_pass"])
            if second_semantic is not None
            else None
        )
        first_status = (
            _final_status(
                source_blind_passed=bool(first_triage), human_audit=label
            )[0]
            if first_semantic is not None
            else str(first_row["status"])
        )
        second_status = str(second_row["status"])
        rows.append(
            {
                "exact_final_status_agree": first_status == second_status,
                "first_derived_final_status": first_status,
                "first_source_blind_triage_pass": first_triage,
                "pass_boolean_agree": (first_status == "pass")
                == (second_status == "pass"),
                "second_final_status": second_status,
                "second_source_blind_triage_pass": second_triage,
                "task_id": task_id,
                "triage_agree": (
                    first_triage == second_triage
                    if first_triage is not None
                    else None
                ),
            }
        )

    triage_rows = [row for row in rows if row["triage_agree"] is not None]
    exact_count = sum(row["exact_final_status_agree"] for row in rows)
    pass_count = sum(row["pass_boolean_agree"] for row in rows)
    triage_count = sum(row["triage_agree"] for row in triage_rows)
    exact_rate = exact_count / len(rows)
    pass_rate = pass_count / len(rows)
    aggregate = {
        "agreement_threshold": AGREEMENT_THRESHOLD,
        "calibration_gate": (
            "pass"
            if exact_rate >= AGREEMENT_THRESHOLD
            and pass_rate >= AGREEMENT_THRESHOLD
            else "fail"
        ),
        "exact_final_status_agreement": {
            "count": exact_count,
            "denominator": len(rows),
            "rate": exact_rate,
        },
        "first_derived_pass_count": sum(
            row["first_derived_final_status"] == "pass" for row in rows
        ),
        "pass_boolean_agreement": {
            "count": pass_count,
            "denominator": len(rows),
            "rate": pass_rate,
        },
        "second_pass_count": sum(
            row["second_final_status"] == "pass" for row in rows
        ),
        "task_count": len(rows),
        "triage_agreement": {
            "count": triage_count,
            "denominator": len(triage_rows),
            "rate": triage_count / len(triage_rows) if triage_rows else None,
        },
    }
    return rows, aggregate


def _index(rows: list[dict[str, Any]], side: str) -> dict[str, dict[str, Any]]:
    indexed = {str(row.get("task_id") or ""): row for row in rows}
    if "" in indexed or len(indexed) != len(rows):
        raise ValueError(f"{side} require unique non-empty task_id")
    return indexed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--first-scores", type=Path, required=True)
    parser.add_argument("--first-evaluation-manifest", type=Path, required=True)
    parser.add_argument("--second-scores", type=Path, required=True)
    parser.add_argument("--second-evaluation-manifest", type=Path, required=True)
    parser.add_argument("--human-audit-labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--calibration-manifest", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.calibration_manifest.exists():
        raise FileExistsError("repeat calibration outputs must not already exist")

    first_manifest = strict_json_loads(
        args.first_evaluation_manifest.read_text(encoding="utf-8")
    )
    second_manifest = strict_json_loads(
        args.second_evaluation_manifest.read_text(encoding="utf-8")
    )
    for path, manifest, side in (
        (args.first_scores, first_manifest, "first"),
        (args.second_scores, second_manifest, "second"),
    ):
        if manifest.get("scores_sha256") != sha256_file(path):
            raise ValueError(f"{side} scores hash does not match evaluation manifest")
    if first_manifest.get("selected_task_ids") != second_manifest.get(
        "selected_task_ids"
    ):
        raise ValueError("repeat evaluation task order mismatch")
    if first_manifest.get("evaluator_contract_sha256") != second_manifest.get(
        "evaluator_contract_sha256"
    ):
        raise ValueError("repeat evaluator contract mismatch")
    expected_label_hash = second_manifest.get("human_audit", {}).get("labels_sha256")
    if expected_label_hash != sha256_file(args.human_audit_labels):
        raise ValueError("human labels hash does not match second evaluation manifest")

    rows, aggregate = compare_repeats(
        read_jsonl(args.first_scores),
        read_jsonl(args.second_scores),
        read_jsonl(args.human_audit_labels),
    )
    selected = list(first_manifest["selected_task_ids"])
    indexed = {row["task_id"]: row for row in rows}
    write_jsonl(args.out, [indexed[task_id] for task_id in selected])
    payload = {
        "aggregate": aggregate,
        "calibration_rows_sha256": sha256_file(args.out),
        "calibration_tool_sha256": sha256_file(Path(__file__)),
        "calibration_version": CALIBRATION_VERSION,
        "evaluator_contract_sha256": first_manifest["evaluator_contract_sha256"],
        "first_evaluation_identity_sha256": first_manifest["identity_sha256"],
        "first_evaluation_manifest_sha256": sha256_file(
            args.first_evaluation_manifest
        ),
        "first_scores_sha256": sha256_file(args.first_scores),
        "human_audit_labels_sha256": sha256_file(args.human_audit_labels),
        "second_evaluation_identity_sha256": second_manifest["identity_sha256"],
        "second_evaluation_manifest_sha256": sha256_file(
            args.second_evaluation_manifest
        ),
        "second_scores_sha256": sha256_file(args.second_scores),
        "selected_task_ids": selected,
    }
    payload["identity_sha256"] = canonical_sha256(payload)
    args.calibration_manifest.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(aggregate, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
