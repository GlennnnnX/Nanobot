from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl

from .p2_hybrid import _validate_human_audit


CALIBRATION_VERSION = "p2_hybrid_posthoc_calibration_v1"
TRUST_STATUS = "posthoc_human_calibration_not_original_run_score"


def _audited_status(label: dict[str, Any]) -> tuple[str, str | None]:
    if label["strict_contract"] == "fail":
        return "fail", "strict_contract_failure"
    factual = label["factual_evidence_status"]
    if factual == "contradicted":
        return "fail", "factual_evidence_contradicted"
    if label["rubric_status"] == "fail":
        return "fail", "human_rubric_failure"
    if factual == "verified":
        return "pass", None
    return "needs_review", "factual_evidence_not_verified"


def calibrate(
    v1_scores: list[dict[str, Any]], human_labels: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    score_by_id = {row["task_id"]: row for row in v1_scores}
    label_by_id = {row["task_id"]: row for row in human_labels}
    if len(score_by_id) != len(v1_scores) or len(label_by_id) != len(human_labels):
        raise ValueError("scores and human labels require unique task_id")
    if set(score_by_id) != set(label_by_id):
        raise ValueError("v1 scores and human labels must have identical task sets")

    rows: list[dict[str, Any]] = []
    confusion = {"true_positive": 0, "false_positive": 0, "true_negative": 0, "false_negative": 0}
    audited_status_counts = {"pass": 0, "fail": 0, "needs_review": 0}
    for raw_label in human_labels:
        task_id = raw_label["task_id"]
        label = _validate_human_audit(raw_label, task_id)
        score = score_by_id[task_id]
        deterministic_pass = score.get("deterministic", {}).get("status") == "pass"
        if deterministic_pass != (label["strict_contract"] == "pass"):
            raise ValueError(f"v1 deterministic result disagrees with human label: {task_id}")
        audited_status, audited_failure = _audited_status(label)
        v1_pass = score.get("status") == "pass"
        audited_pass = audited_status == "pass"
        cell = (
            "true_positive"
            if v1_pass and audited_pass
            else "false_positive"
            if v1_pass
            else "false_negative"
            if audited_pass
            else "true_negative"
        )
        confusion[cell] += 1
        audited_status_counts[audited_status] += 1
        rows.append(
            {
                "task_id": task_id,
                "v1_status": score.get("status"),
                "v1_deterministic_status": score.get("deterministic", {}).get("status"),
                "human_rubric_status": label["rubric_status"],
                "factual_evidence_status": label["factual_evidence_status"],
                "audited_status": audited_status,
                "audited_failure_type": audited_failure,
                "confusion_cell": cell,
                "trust_status": TRUST_STATUS,
            }
        )
    predicted_passes = confusion["true_positive"] + confusion["false_positive"]
    precision = confusion["true_positive"] / predicted_passes if predicted_passes else None
    aggregate = {
        "task_count": len(rows),
        "v1_pass_count": predicted_passes,
        "audited_status_counts": audited_status_counts,
        "confusion": confusion,
        "v1_pass_precision": precision,
        "calibration_gate": "fail" if confusion["false_positive"] else "pass",
    }
    return rows, aggregate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--v1-scores", type=Path, required=True)
    parser.add_argument("--v1-evaluation-manifest", type=Path, required=True)
    parser.add_argument("--human-audit-labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--calibration-manifest", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.calibration_manifest.exists():
        raise FileExistsError("calibration outputs must not already exist")

    evaluation_manifest = json.loads(args.v1_evaluation_manifest.read_text(encoding="utf-8"))
    if evaluation_manifest.get("scores_sha256") != sha256_file(args.v1_scores):
        raise ValueError("v1 scores hash does not match evaluation manifest")
    rows, aggregate = calibrate(
        read_jsonl(args.v1_scores), read_jsonl(args.human_audit_labels)
    )
    selected_ids = list(evaluation_manifest.get("selected_task_ids", []))
    if {row["task_id"] for row in rows} != set(selected_ids):
        raise ValueError("calibration task set does not match v1 evaluation manifest")
    write_jsonl(args.out, rows)
    manifest = {
        "calibration_version": CALIBRATION_VERSION,
        "trust_status": TRUST_STATUS,
        "v1_evaluation_identity_sha256": evaluation_manifest["identity_sha256"],
        "v1_evaluation_manifest_sha256": sha256_file(args.v1_evaluation_manifest),
        "v1_scores_sha256": sha256_file(args.v1_scores),
        "human_audit_labels_sha256": sha256_file(args.human_audit_labels),
        "selected_task_ids": selected_ids,
        "calibration_rows_sha256": sha256_file(args.out),
        "aggregate": aggregate,
    }
    manifest["identity_sha256"] = canonical_sha256(manifest)
    args.calibration_manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    print(json.dumps(aggregate, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
