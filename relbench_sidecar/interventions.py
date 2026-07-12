from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from relbench_sidecar.prepare import PreparedTask


PROFILE_NAMES: tuple[str, ...] = (
    "baseline",
    "relbench_contract_guard_v1",
    "relbench_stop_submit_v1",
    "relbench_contract_stop_v1",
    "relbench_circuit_temporal_reasoning_v1",
)


@dataclass(frozen=True)
class InterventionProfile:
    name: str
    skill_cards: tuple[str, ...]
    contract_guard: bool
    stop_submit: bool
    reasoning_guidance: bool = False
    allowed_tasks: tuple[str, ...] | None = None

    def require_task(self, task_name: str) -> None:
        if self.allowed_tasks is not None and task_name not in self.allowed_tasks:
            raise ValueError(
                f"RelBench profile {self.name} does not support task {task_name}"
            )


_PROFILES = {
    "baseline": InterventionProfile("baseline", (), False, False),
    "relbench_contract_guard_v1": InterventionProfile(
        "relbench_contract_guard_v1",
        ("relbench_contract_guard_v1",),
        True,
        False,
    ),
    "relbench_stop_submit_v1": InterventionProfile(
        "relbench_stop_submit_v1",
        ("relbench_stop_submit_v1",),
        False,
        True,
    ),
    "relbench_contract_stop_v1": InterventionProfile(
        "relbench_contract_stop_v1",
        ("relbench_contract_guard_v1", "relbench_stop_submit_v1"),
        True,
        True,
    ),
    "relbench_circuit_temporal_reasoning_v1": InterventionProfile(
        "relbench_circuit_temporal_reasoning_v1",
        (
            "relbench_contract_guard_v1",
            "relbench_circuit_temporal_reasoning_v1",
        ),
        True,
        False,
        reasoning_guidance=True,
        allowed_tasks=("driver-circuit-compete",),
    ),
}


def get_profile(name: str) -> InterventionProfile:
    try:
        return _PROFILES[name]
    except KeyError as exc:
        raise ValueError(f"unsupported RelBench profile: {name}") from exc


_PREFLIGHT_SCRIPT = """\
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


class SnapshotProvider:
    def __init__(self, *, tables, time_columns, max_seed_time=None):
        self._tables = {name: frame.copy() for name, frame in tables.items()}
        self._time_columns = dict(time_columns)
        self._max_seed_time = (
            None if max_seed_time is None else pd.Timestamp(max_seed_time)
        )

    @property
    def table_names(self):
        return tuple(sorted(self._tables))

    @property
    def max_seed_time(self):
        return self._max_seed_time

    def bounded(self, max_seed_time):
        bound = pd.Timestamp(max_seed_time)
        if self._max_seed_time is not None and bound > self._max_seed_time:
            raise ValueError("cannot widen SnapshotProvider max_seed_time")
        return SnapshotProvider(
            tables=self.at(bound),
            time_columns=self._time_columns,
            max_seed_time=bound,
        )

    def at(self, seed_time):
        timestamp = pd.Timestamp(seed_time)
        if self._max_seed_time is not None and timestamp > self._max_seed_time:
            raise ValueError("seed_time exceeds SnapshotProvider max_seed_time")
        snapshot = {}
        for name, frame in self._tables.items():
            time_col = self._time_columns.get(name)
            if time_col is None:
                snapshot[name] = frame.copy()
            else:
                values = pd.to_datetime(frame[time_col])
                snapshot[name] = frame.loc[values <= timestamp].copy()
        return snapshot


def _load_provider(schema):
    tables = {}
    time_columns = {}
    for name, table_schema in schema.items():
        frame = pd.read_parquet(Path("development_database") / f"{name}.parquet")
        columns = table_schema.get("columns", [])
        tables[name] = frame.loc[:, [column for column in columns if column in frame]]
        time_columns[name] = table_schema.get("time_col")
    return SnapshotProvider(tables=tables, time_columns=time_columns)


def _load_submission():
    path = Path("submission.py")
    spec = importlib.util.spec_from_file_location("submission", path)
    if spec is None or spec.loader is None:
        raise ImportError("could not load submission.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    fit = getattr(module, "fit", None)
    predict = getattr(module, "predict", None)
    if not callable(fit) or not callable(predict):
        raise TypeError("submission.py must define callable fit and predict")
    return fit, predict


def _validate(predictions, contract, rows, num_destination_nodes):
    values = np.asarray(predictions)
    kind = contract["kind"]
    if kind in {"float_vector", "probability_vector"}:
        if values.ndim != 1:
            raise ValueError("predictions must be one-dimensional")
        if len(values) != rows:
            raise ValueError(
                f"prediction length mismatch: expected {rows}, got {len(values)}"
            )
        if not np.issubdtype(values.dtype, np.number) or not np.isfinite(values).all():
            raise ValueError("predictions must be finite numeric values")
        values = values.astype(float)
        minimum = contract.get("minimum")
        maximum = contract.get("maximum")
        if minimum is not None and (values < minimum).any():
            raise ValueError("probabilities must be in [0, 1]")
        if maximum is not None and (values > maximum).any():
            raise ValueError("probabilities must be in [0, 1]")
        return
    if kind == "topk_ids":
        expected = (rows, int(contract.get("width") or 0))
        if values.shape != expected:
            raise ValueError(
                f"prediction shape mismatch: expected {expected}, got {values.shape}"
            )
        if not np.issubdtype(values.dtype, np.integer):
            raise ValueError("link predictions must contain integer ids")
        if num_destination_nodes is None:
            raise ValueError("num_destination_nodes is required")
        if (values < 0).any() or (values >= num_destination_nodes).any():
            raise ValueError("link prediction id out of range")
        if any(len(set(row.tolist())) != len(row) for row in values):
            raise ValueError("link prediction ids must be unique within each row")
        return
    raise ValueError(f"unsupported prediction contract: {kind}")


def main():
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            task_spec = json.loads(Path("task_spec.json").read_text(encoding="utf-8"))
            schema = json.loads(Path("schema.json").read_text(encoding="utf-8"))
            preflight = json.loads(
                Path("preflight_contract.json").read_text(encoding="utf-8")
            )
            train_table = pd.read_parquet("train_table.parquet")
            validation = pd.read_parquet("validation_queries.parquet").reset_index(
                drop=True
            )
            time_col = task_spec["time_col"]
            training_bound = pd.to_datetime(train_table[time_col]).max()
            provider = _load_provider(schema)
            fit, predict = _load_submission()
            model = fit(provider.bounded(training_bound), train_table, task_spec)
            seed_times = pd.to_datetime(validation[time_col])
            first_seed_time = seed_times.min()
            query_table = validation.loc[
                seed_times == first_seed_time
            ].reset_index(drop=True)
            predictions = predict(
                model,
                provider.at(first_seed_time),
                query_table,
                task_spec,
            )
            _validate(
                predictions,
                preflight["prediction_contract"],
                len(query_table),
                preflight["num_destination_nodes"],
            )
    except BaseException as exc:
        message = f"{type(exc).__name__}: {exc}".replace("\\n", " ")[:500]
        print(message, file=sys.stderr)
        return 1
    print("PREFLIGHT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
"""


def write_contract_preflight(workspace: Path, prepared: PreparedTask) -> None:
    contract = prepared.definition.agent_spec()["prediction_contract"]
    (workspace / "preflight_contract.json").write_text(
        json.dumps(
            {
                "prediction_contract": contract,
                "num_destination_nodes": prepared.num_destination_nodes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (workspace / "submission_preflight.py").write_text(
        _PREFLIGHT_SCRIPT,
        encoding="utf-8",
    )
