from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class PredictionContract:
    kind: str
    width: int | None = None
    minimum: float | None = None
    maximum: float | None = None


@dataclass(frozen=True)
class TaskDefinition:
    dataset_name: str
    task_name: str
    task_type: str
    time_col: str
    target_col: str
    entity_col: str
    destination_col: str | None
    metrics: tuple[str, ...]
    primary_metric: str
    contract: PredictionContract

    def agent_spec(self) -> dict[str, object]:
        return {
            "dataset_name": self.dataset_name,
            "task_name": self.task_name,
            "task_type": self.task_type,
            "time_col": self.time_col,
            "target_col": self.target_col,
            "entity_col": self.entity_col,
            "destination_col": self.destination_col,
            "metrics": list(self.metrics),
            "primary_metric": self.primary_metric,
            "prediction_contract": {
                "kind": self.contract.kind,
                "width": self.contract.width,
                "minimum": self.contract.minimum,
                "maximum": self.contract.maximum,
            },
        }


TASKS: Mapping[str, TaskDefinition] = MappingProxyType(
    {
        "driver-position": TaskDefinition(
            dataset_name="rel-f1",
            task_name="driver-position",
            task_type="regression",
            time_col="date",
            target_col="position",
            entity_col="driverId",
            destination_col=None,
            metrics=("r2", "mae", "rmse"),
            primary_metric="r2",
            contract=PredictionContract(kind="float_vector"),
        ),
        "driver-dnf": TaskDefinition(
            dataset_name="rel-f1",
            task_name="driver-dnf",
            task_type="binary_classification",
            time_col="date",
            target_col="did_not_finish",
            entity_col="driverId",
            destination_col=None,
            metrics=("average_precision", "accuracy", "f1", "roc_auc"),
            primary_metric="roc_auc",
            contract=PredictionContract(
                kind="probability_vector",
                minimum=0.0,
                maximum=1.0,
            ),
        ),
        "driver-circuit-compete": TaskDefinition(
            dataset_name="rel-f1",
            task_name="driver-circuit-compete",
            task_type="link_prediction",
            time_col="date",
            target_col="circuitId",
            entity_col="driverId",
            destination_col="circuitId",
            metrics=(
                "link_prediction_precision",
                "link_prediction_recall",
                "link_prediction_map",
            ),
            primary_metric="link_prediction_map",
            contract=PredictionContract(kind="topk_ids", width=10),
        ),
    }
)


def get_task_definition(name: str) -> TaskDefinition:
    try:
        return TASKS[name]
    except KeyError as exc:
        raise ValueError(f"unsupported rel-f1 task: {name}") from exc
