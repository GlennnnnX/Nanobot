from types import SimpleNamespace

import numpy as np
import pandas as pd

from relbench_sidecar.baselines import (
    build_baseline_predictions,
    entity_mean_predictions,
    recommendation_history_predictions,
)
from relbench_sidecar.catalog import get_task_definition


def test_entity_mean_uses_entity_history_then_global_fallback() -> None:
    train = pd.DataFrame({"driverId": [1, 1, 2], "position": [2.0, 4.0, 9.0]})
    query = pd.DataFrame({"driverId": [1, 3]})

    observed = entity_mean_predictions(
        train,
        query,
        entity_col="driverId",
        target_col="position",
    )

    assert observed.tolist() == [3.0, 5.0]


def test_recommendation_history_is_frequency_recency_id_deterministic() -> None:
    train = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01", "2020-02-01", "2020-03-01"]),
            "driverId": [1, 1, 2],
            "circuitId": [[3, 2], [3], [4]],
        }
    )
    query = pd.DataFrame({"driverId": [1]})

    observed = recommendation_history_predictions(
        train,
        query,
        time_col="date",
        entity_col="driverId",
        target_col="circuitId",
        num_destination_nodes=12,
        width=10,
    )

    assert observed.shape == (1, 10)
    assert observed[0, :3].tolist() == [3, 2, 4]
    assert len(set(observed[0].tolist())) == 10


def test_build_baseline_dispatches_regression_entity_mean() -> None:
    prepared = SimpleNamespace(
        definition=get_task_definition("driver-position"),
        train_table=pd.DataFrame({"driverId": [1, 1, 2], "position": [2.0, 4.0, 9.0]}),
        validation_input=pd.DataFrame({"driverId": [1, 3]}),
        num_destination_nodes=None,
    )

    observed = build_baseline_predictions(prepared)

    assert np.array_equal(observed, np.array([3.0, 5.0]))
