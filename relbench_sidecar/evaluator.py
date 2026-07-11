from __future__ import annotations

import math

import numpy as np

from relbench_sidecar.baselines import build_baseline_predictions
from relbench_sidecar.prepare import PreparedTask
from relbench_sidecar.submission_api import validate_prediction_batch


def evaluate_predictions(
    prepared: PreparedTask,
    predictions: np.ndarray,
) -> dict[str, float]:
    checked = validate_prediction_batch(
        predictions,
        prepared.definition,
        rows=len(prepared.validation_input),
        num_destination_nodes=prepared.num_destination_nodes,
    )
    raw = prepared.task.evaluate(checked, prepared.validation_target_table)
    missing = set(prepared.definition.metrics) - set(raw)
    if missing:
        raise ValueError(f"official evaluator missing metrics: {sorted(missing)}")
    scores = {name: float(raw[name]) for name in prepared.definition.metrics}
    if not all(math.isfinite(value) for value in scores.values()):
        raise ValueError("official evaluator returned non-finite metrics")
    return scores


def evaluate_baseline(
    prepared: PreparedTask,
) -> tuple[np.ndarray, dict[str, float]]:
    predictions = build_baseline_predictions(prepared)
    return predictions, evaluate_predictions(prepared, predictions)
