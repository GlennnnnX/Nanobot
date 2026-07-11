from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.evaluator import evaluate_baseline, evaluate_predictions


class FakeTask:
    def __init__(self, scores: dict[str, float] | None = None) -> None:
        self.calls: list[tuple[np.ndarray, object]] = []
        self.scores = scores or {"r2": 0.25, "mae": 1.5, "rmse": 2.0}

    def evaluate(self, predictions, target_table):
        self.calls.append((predictions.copy(), target_table))
        return self.scores


def prepared_task(fake: FakeTask, target_table: object | None = None):
    return SimpleNamespace(
        definition=get_task_definition("driver-position"),
        task=fake,
        train_table=pd.DataFrame({"driverId": [1, 1, 2], "position": [2.0, 4.0, 9.0]}),
        validation_input=pd.DataFrame({"driverId": [1, 3]}),
        validation_target_table=target_table,
        num_destination_nodes=None,
    )


def test_evaluator_calls_official_task_with_validation_target() -> None:
    fake = FakeTask()
    target_table = object()
    prepared = prepared_task(fake, target_table)

    observed = evaluate_predictions(prepared, np.array([3.0, 4.0]))

    assert observed == {"r2": 0.25, "mae": 1.5, "rmse": 2.0}
    assert fake.calls[0][1] is target_table


def test_evaluator_rejects_missing_expected_metric() -> None:
    fake = FakeTask({"r2": 0.25, "mae": 1.5})

    with pytest.raises(ValueError, match="official evaluator missing metrics.*rmse"):
        evaluate_predictions(prepared_task(fake), np.array([3.0, 4.0]))


def test_evaluator_rejects_non_finite_metric() -> None:
    fake = FakeTask({"r2": np.nan, "mae": 1.5, "rmse": 2.0})

    with pytest.raises(ValueError, match="non-finite metrics"):
        evaluate_predictions(prepared_task(fake), np.array([3.0, 4.0]))


def test_evaluate_baseline_returns_predictions_and_official_scores() -> None:
    fake = FakeTask()

    predictions, scores = evaluate_baseline(prepared_task(fake))

    assert predictions.tolist() == [3.0, 5.0]
    assert scores == {"r2": 0.25, "mae": 1.5, "rmse": 2.0}
