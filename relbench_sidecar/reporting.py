from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from relbench_sidecar.catalog import TaskDefinition, get_task_definition


RUN_STATUSES = {"ready", "setup_error"}
ATTEMPT_STATUSES = {
    "agent_timeout",
    "agent_error",
    "missing_submission",
    "submission_import_error",
    "prediction_timeout",
    "prediction_contract_error",
    "evaluation_error",
    "scored",
}
FRAMEWORK_FAILURES = {
    "agent_timeout",
    "agent_error",
    "missing_submission",
    "submission_import_error",
    "prediction_timeout",
    "prediction_contract_error",
}
IMMUTABLE_MANIFEST_KEYS = {
    "git_commit",
    "git_dirty",
    "python_version",
    "sidecar_version",
    "sidecar_source_hashes",
    "dataset",
    "tasks",
    "split",
    "protocol",
    "relbench_version",
    "relbench_source_hashes",
    "cache_hashes",
    "row_order_hashes",
    "nanobot_config_hash",
    "skill_profile",
    "skill_cards",
    "agent_timeout_s",
    "prediction_timeout_s",
}


def classify_task(
    attempts: list[dict[str, object]],
    *,
    baseline_score: float,
    primary_metric: str,
    margin: float = 0.02,
) -> str:
    if len(attempts) != 3:
        return "insufficient_repeats"
    statuses = [str(row["status"]) for row in attempts]
    if sum(status in FRAMEWORK_FAILURES for status in statuses) >= 2:
        return "stable_framework_failure"
    if statuses != ["scored", "scored", "scored"]:
        return "inconclusive"
    below = sum(
        float(row["scores"][primary_metric]) <= baseline_score + margin
        for row in attempts
    )
    return "stable_reasoning_hard" if below >= 2 else "not_stably_hard"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_run_manifest(
    *,
    run_id: str,
    git_commit: str,
    git_dirty: bool,
    python_version: str,
    sidecar_version: str,
    sidecar_source_hashes: dict[str, str],
    relbench_version: str,
    relbench_source_hashes: dict[str, str],
    cache_hashes: dict[str, str],
    row_order_hashes: dict[str, str],
    tasks: list[str],
    nanobot_config_path: Path,
    agent_timeout_s: int,
    prediction_timeout_s: int,
    attempts: int,
    output_root: Path,
    workspace_root: Path,
    skill_profile: str = "baseline",
    skill_cards: tuple[str, ...] = (),
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "python_version": python_version,
        "sidecar_version": sidecar_version,
        "sidecar_source_hashes": dict(sorted(sidecar_source_hashes.items())),
        "relbench_version": relbench_version,
        "relbench_source_hashes": dict(sorted(relbench_source_hashes.items())),
        "cache_hashes": dict(sorted(cache_hashes.items())),
        "row_order_hashes": dict(sorted(row_order_hashes.items())),
        "dataset": "rel-f1",
        "tasks": sorted(tasks),
        "split": "val",
        "protocol": "nanobot_relbench_sidecar_v1",
        "leaderboard_comparable": False,
        "nanobot_config_path": str(nanobot_config_path),
        "nanobot_config_hash": sha256_file(nanobot_config_path),
        "skill_profile": skill_profile,
        "skill_cards": list(skill_cards),
        "agent_timeout_s": agent_timeout_s,
        "prediction_timeout_s": prediction_timeout_s,
        "attempts_requested": attempts,
        "output_root": str(output_root),
        "workspace_root": str(workspace_root),
        "run_status": "ready",
    }


def validate_resume_manifest(
    existing: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    for key in sorted(IMMUTABLE_MANIFEST_KEYS):
        if existing.get(key) != expected.get(key):
            raise ValueError(f"run manifest drift: {key}")


def _persistent_keys(
    keys_by_attempt: list[set[int]],
    *,
    minimum_attempts: int = 2,
) -> list[int]:
    counts: dict[int, int] = {}
    for keys in keys_by_attempt:
        for key in keys:
            counts[key] = counts.get(key, 0) + 1
    return sorted(key for key, count in counts.items() if count >= minimum_attempts)


def _regression_failure_sets(
    target: np.ndarray,
    baseline: np.ndarray,
    attempts: list[np.ndarray],
) -> list[set[int]]:
    baseline_residual = np.abs(target - baseline)
    selected: list[set[int]] = []
    for predictions in attempts:
        residual = np.abs(target - predictions)
        cutoff = float(np.quantile(residual, 0.90))
        selected.append(
            {
                index
                for index, value in enumerate(residual)
                if value >= cutoff and value > baseline_residual[index]
            }
        )
    return selected


def _regression_failures(
    target: np.ndarray,
    baseline: np.ndarray,
    attempts: list[np.ndarray],
) -> list[int]:
    return _persistent_keys(_regression_failure_sets(target, baseline, attempts))


def _binary_failure_sets(
    target: np.ndarray,
    attempts: list[np.ndarray],
) -> list[set[int]]:
    return [
        {
            index
            for index, (label, probability) in enumerate(zip(target, predictions))
            if (label == 0 and probability >= 0.8)
            or (label == 1 and probability <= 0.2)
        }
        for predictions in attempts
    ]


def _binary_failures(
    target: np.ndarray,
    attempts: list[np.ndarray],
) -> list[int]:
    return _persistent_keys(_binary_failure_sets(target, attempts))


def _link_failure_sets(
    target_lists: list[list[int]],
    attempts: list[np.ndarray],
) -> list[set[int]]:
    return [
        {
            index
            for index, (truth, predicted) in enumerate(zip(target_lists, predictions))
            if not set(truth).intersection(predicted.tolist())
        }
        for predictions in attempts
    ]


def _link_failures(
    target_lists: list[list[int]],
    attempts: list[np.ndarray],
) -> list[int]:
    return _persistent_keys(_link_failure_sets(target_lists, attempts))


def _json_scalar(value: object) -> object:
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, np.generic):
        return value.item()
    return value


def extract_hard_cases(
    *,
    definition: TaskDefinition,
    query_table: pd.DataFrame,
    target: np.ndarray | list[list[int]],
    baseline_predictions: np.ndarray,
    attempts: list[dict[str, Any]],
    predictions_by_attempt: dict[int, np.ndarray],
) -> list[dict[str, object]]:
    scored = [row for row in attempts if row["status"] == "scored"]
    predictions = [
        np.asarray(predictions_by_attempt[int(row["attempt"])]) for row in scored
    ]

    if definition.task_type == "regression":
        failure_sets = _regression_failure_sets(
            np.asarray(target),
            np.asarray(baseline_predictions),
            predictions,
        )
        keys = _regression_failures(
            np.asarray(target),
            np.asarray(baseline_predictions),
            predictions,
        )
        error_type = "regression_tail_worse_than_baseline"
    elif definition.task_type == "binary_classification":
        failure_sets = _binary_failure_sets(np.asarray(target), predictions)
        keys = _binary_failures(np.asarray(target), predictions)
        error_type = "high_confidence_binary_error"
    elif definition.task_type == "link_prediction":
        target_lists = [list(row) for row in target]
        failure_sets = _link_failure_sets(target_lists, predictions)
        keys = _link_failures(target_lists, predictions)
        error_type = "zero_hit_link_prediction"
    else:
        raise ValueError(f"unsupported hard-case task type: {definition.task_type}")

    rows: list[dict[str, object]] = []
    for index in keys:
        prediction_summary = json.dumps(
            [prediction[index].tolist() for prediction in predictions],
            ensure_ascii=False,
            separators=(",", ":"),
        )[:200]
        rows.append(
            {
                "task": definition.task_name,
                "entity_id": _json_scalar(
                    query_table.iloc[index][definition.entity_col]
                ),
                "seed_time": _json_scalar(query_table.iloc[index][definition.time_col]),
                "error_type": error_type,
                "attempt_count": sum(index in selected for selected in failure_sets),
                "prediction_summary": prediction_summary,
            }
        )
    return sorted(
        rows,
        key=lambda row: (
            str(row["task"]),
            str(row["seed_time"]),
            str(row["entity_id"]),
        ),
    )


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _read_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _delivery_metrics(run_dir: Path, manifest: dict[str, Any]) -> dict[str, str]:
    requested = int(manifest.get("attempts_requested", 0)) * len(manifest["tasks"])
    authored = 0
    contract_passed = 0
    scored = 0
    timed_out = 0
    salvaged = 0
    creation_times: list[float] = []
    ledger = manifest.get("attempt_artifact_hashes", {})
    for task_name in manifest["tasks"]:
        for attempt_text in sorted(ledger.get(task_name, {}), key=int):
            attempt_dir = run_dir / "attempts" / task_name / f"attempt_{attempt_text}"
            agent_result = _read_json_object(attempt_dir / "agent_result.json")
            is_authored = agent_result.get("status") == "authored"
            if is_authored:
                authored += 1
                created_after = agent_result.get("submission_created_after_s")
                if isinstance(created_after, (int, float)):
                    creation_times.append(float(created_after))
                contract = _read_json_object(attempt_dir / "prediction_contract.json")
                if contract.get("status") == "prediction_ready":
                    contract_passed += 1
            if agent_result.get("agent_timed_out") is True:
                timed_out += 1
            if agent_result.get("submission_salvaged") is True:
                salvaged += 1
            scores = _read_json_object(attempt_dir / "scores.json")
            if scores.get("status") == "scored":
                scored += 1

    def rate(numerator: int, denominator: int) -> str:
        return "n/a" if denominator == 0 else f"{numerator / denominator:.6f}"

    median_creation = (
        "n/a" if not creation_times else f"{float(np.median(creation_times)):.6f}"
    )
    return {
        "authored_rate": rate(authored, requested),
        "contract_pass_rate": rate(contract_passed, authored),
        "scored_attempt_rate": rate(scored, requested),
        "agent_timeout_rate": rate(timed_out, requested),
        "submission_salvage_rate": rate(salvaged, timed_out),
        "median_submission_created_after_s": median_creation,
    }


def write_report(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    baseline_scores: dict[str, dict[str, float]],
    attempts_by_task: dict[str, list[dict[str, Any]]],
    hard_cases: list[dict[str, object]],
) -> None:
    write_json(run_dir / "baseline_scores.json", baseline_scores)
    write_jsonl(
        run_dir / "hard_cases.jsonl",
        sorted(
            hard_cases,
            key=lambda row: (
                str(row["task"]),
                str(row["seed_time"]),
                str(row["entity_id"]),
            ),
        ),
    )
    delivery_metrics = _delivery_metrics(run_dir, manifest)
    lines = [
        "# RelBench Sidecar Summary",
        "",
        f"- dataset={manifest['dataset']}",
        f"- split={manifest['split']}",
        "- scope=full_validation",
        f"- protocol={manifest['protocol']}",
        "- leaderboard_comparable=false",
        "",
        "## Delivery Metrics",
        "",
        *[f"- {name}={value}" for name, value in delivery_metrics.items()],
        "",
        "## Task Results",
        "",
        "| task | baseline primary | attempts | classification |",
        "| --- | ---: | ---: | --- |",
    ]
    for task_name in manifest["tasks"]:
        definition = get_task_definition(task_name)
        attempts = attempts_by_task.get(task_name, [])
        baseline = baseline_scores[task_name][definition.primary_metric]
        classification = classify_task(
            attempts,
            baseline_score=baseline,
            primary_metric=definition.primary_metric,
        )
        lines.append(
            f"| {task_name} | {baseline:.6f} | {len(attempts)} | {classification} |"
        )
    lines.extend(["", "## Attempt Details", ""])
    for task_name in manifest["tasks"]:
        for attempt in attempts_by_task.get(task_name, []):
            lines.append(
                f"- {task_name} attempt={attempt['attempt']} "
                f"status={attempt['status']} scores={attempt.get('scores', {})}"
            )
    (run_dir / "summary.md").write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
    )
