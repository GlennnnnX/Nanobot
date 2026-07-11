# RelBench Sidecar Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** Build and run a standalone RelBench Sidecar that asks Nanobot to author submission.py for three native rel-f1 validation tasks, evaluates predictions with RelBench 2.1.2, and reports reproducible framework and stable-hard evidence.

**Architecture:** relbench_sidecar remains independent from hybrid_benchmark. It loads official RelBench task objects in an evaluator process, exposes point-in-time database snapshots through a small submission API, runs Nanobot-authored code in a child process without gold labels or the real RelBench cache path, then computes official validation metrics and deterministic history baselines.

**Tech Stack:** Python 3.11+, relbench==2.1.2 core package, pandas, NumPy, PyArrow, DuckDB, scikit-learn, Pooch, pytest, Nanobot CLI.

## Global Constraints

- Do not import from or modify hybrid_benchmark.
- Support only dataset rel-f1 and tasks driver-position, driver-dnf, and driver-circuit-compete.
- Pin relbench==2.1.2; do not install relbench[full], PyTorch Geometric, or PyTorch Frame.
- Use the complete validation split and the official RelBench task.evaluate(predictions, validation_target_table) contract.
- Keep validation labels, future rows, evaluator row-order ledger, baseline predictions, and the real RelBench cache path outside Nanobot workspaces.
- The no-skill prompt may document APIs and paths but must not suggest F1 features, joins, aggregations, model classes, or shortcuts.
- Use fresh workspaces and fresh submission.py files for independent attempts.
- Label results scope=full_validation, protocol=nanobot_relbench_sidecar_v1, leaderboard_comparable=false.
- Do not assign numeric scores to invalid attempts.
- Pre-register the stable-hard margin at +0.02 over each deterministic baseline primary metric.
- Keep data/, outputs/, runtime environments, caches, and Nanobot workspaces ignored.
- Update the root README.md whenever the user-visible CLI, workflow, outputs, or failure taxonomy changes.

## File Map

- Create relbench_sidecar/__init__.py: package version and public package boundary.
- Create relbench_sidecar/catalog.py: immutable rel-f1 task allowlist and prediction contracts.
- Create relbench_sidecar/prepare.py: RelBench loading, label-masked views, schema extraction, and point-in-time snapshots.
- Create relbench_sidecar/submission_api.py: submission loading, child execution, row-order restoration, and prediction validation.
- Create relbench_sidecar/baselines.py: deterministic history predictions for the three tasks.
- Create relbench_sidecar/evaluator.py: official task evaluation and baseline evaluation.
- Create relbench_sidecar/reporting.py: hashes, immutable run manifests, statuses, hardness gates, hard cases, and Markdown reports.
- Create relbench_sidecar/runner.py: label-safe workspace staging and Nanobot authoring.
- Create relbench_sidecar/cli.py: prepare, pilot, and report orchestration.
- Create relbench_sidecar/requirements.txt: pinned Sidecar dependency.
- Create tests/relbench_sidecar/: offline unit and synthetic integration tests.
- Modify README.md: Chinese Sidecar setup, CLI, output, score-scope, and methodology boundary.

---

### Task 1: Package Boundary and Exact Task Catalog

**Files:**
- Create: relbench_sidecar/__init__.py
- Create: relbench_sidecar/catalog.py
- Create: relbench_sidecar/requirements.txt
- Create: tests/relbench_sidecar/test_catalog.py

Approved execution decision: keep tests/relbench_sidecar as a non-package directory. Creating tests/relbench_sidecar/__init__.py shadows the production relbench_sidecar package under this repository's pytest import mode.

**Interfaces:**
- Produces: PredictionContract and TaskDefinition dataclasses.
- Produces: TASKS: Mapping[str, TaskDefinition].
- Produces: get_task_definition(name: str) -> TaskDefinition.
- Consumes: nothing from later tasks.

- [ ] **Step 1: Write the failing catalog tests**

~~~python
from relbench_sidecar.catalog import TASKS, get_task_definition


def test_catalog_contains_only_approved_rel_f1_tasks() -> None:
    assert set(TASKS) == {
        "driver-position",
        "driver-dnf",
        "driver-circuit-compete",
    }


def test_catalog_pins_official_prediction_contracts() -> None:
    regression = get_task_definition("driver-position")
    binary = get_task_definition("driver-dnf")
    link = get_task_definition("driver-circuit-compete")

    assert regression.task_type == "regression"
    assert regression.primary_metric == "r2"
    assert regression.contract.kind == "float_vector"
    assert binary.primary_metric == "roc_auc"
    assert binary.contract.minimum == 0.0
    assert binary.contract.maximum == 1.0
    assert link.primary_metric == "link_prediction_map"
    assert link.contract.kind == "topk_ids"
    assert link.contract.width == 10


def test_unknown_task_is_rejected() -> None:
    try:
        get_task_definition("driver-top3")
    except ValueError as exc:
        assert str(exc) == "unsupported rel-f1 task: driver-top3"
    else:
        raise AssertionError("expected ValueError")
~~~

- [ ] **Step 2: Run the tests and verify the import fails**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_catalog.py -q
~~~

Expected: collection fails with ModuleNotFoundError: No module named 'relbench_sidecar'.

- [ ] **Step 3: Implement the minimal immutable catalog**

Create relbench_sidecar/__init__.py:

~~~python
"""Standalone RelBench execution path for Nanobot."""

__version__ = "0.1.0"
~~~

Create relbench_sidecar/catalog.py:

~~~python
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
~~~

Create relbench_sidecar/requirements.txt:

~~~text
relbench==2.1.2
~~~

- [ ] **Step 4: Run the catalog tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_catalog.py -q
~~~

Expected: 3 passed.

- [ ] **Step 5: Verify the package does not import hybrid_benchmark**

Run:

~~~bash
rg -n "hybrid_benchmark" relbench_sidecar tests/relbench_sidecar
~~~

Expected: no output.

- [ ] **Step 6: Commit the catalog**

~~~bash
git add relbench_sidecar/__init__.py relbench_sidecar/catalog.py relbench_sidecar/requirements.txt tests/relbench_sidecar
git commit -m "feat: define RelBench sidecar task catalog"
~~~

---

### Task 2: Point-in-Time Snapshots and Label-Safe Prepared Tasks

**Files:**
- Create: relbench_sidecar/prepare.py
- Create: tests/relbench_sidecar/test_prepare.py

**Interfaces:**
- Consumes: TaskDefinition from relbench_sidecar.catalog.
- Produces: SnapshotProvider.at(seed_time: object) -> dict[str, pandas.DataFrame].
- Produces: PreparedTask dataclass.
- Produces: load_prepared_task(definition: TaskDefinition, cache_dir: Path, download: bool = True) -> PreparedTask.
- Produces: write_agent_bundle(*, definition: TaskDefinition, provider: SnapshotProvider, train_table: pandas.DataFrame, validation_input: pandas.DataFrame, schema: dict[str, dict[str, object]], validation_cutoff: pandas.Timestamp, workspace: Path) -> None. The explicit gold-free arguments prevent the writer from receiving PreparedTask.validation_target_table.

- [ ] **Step 1: Write failing snapshot and masking tests**

~~~python
from pathlib import Path

import pandas as pd

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import (
    SnapshotProvider,
    make_label_masked_view,
    write_agent_bundle,
)


def test_snapshot_provider_excludes_future_rows_and_keeps_static_rows() -> None:
    provider = SnapshotProvider(
        tables={
            "events": pd.DataFrame(
                {
                    "date": pd.to_datetime(["2020-01-01", "2020-02-01"]),
                    "value": [1, 999],
                }
            ),
            "drivers": pd.DataFrame({"driverId": [1, 2]}),
        },
        time_columns={"events": "date", "drivers": None},
    )

    snapshot = provider.at(pd.Timestamp("2020-01-15"))

    assert snapshot["events"]["value"].tolist() == [1]
    assert snapshot["drivers"]["driverId"].tolist() == [1, 2]


def test_label_masked_view_keeps_only_time_and_entity_columns() -> None:
    definition = get_task_definition("driver-dnf")
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2020-01-01"]),
            "driverId": [7],
            "did_not_finish": [1],
        }
    )

    masked = make_label_masked_view(frame, definition)

    assert list(masked.columns) == ["date", "driverId"]
    assert "did_not_finish" not in masked


def test_agent_bundle_never_writes_validation_labels(tmp_path: Path) -> None:
    definition = get_task_definition("driver-position")
    train = pd.DataFrame({"date": [pd.Timestamp("2019-01-01")], "driverId": [1], "position": [4.0]})
    val_input = pd.DataFrame({"date": [pd.Timestamp("2020-01-01")], "driverId": [1]})
    provider = SnapshotProvider(
        tables={"drivers": pd.DataFrame({"driverId": [1]})},
        time_columns={"drivers": None},
    )

    write_agent_bundle(
        definition=definition,
        provider=provider,
        train_table=train,
        validation_input=val_input,
        schema={"drivers": {"time_col": None}},
        validation_cutoff=pd.Timestamp("2020-01-01"),
        workspace=tmp_path,
    )

    assert (tmp_path / "train_table.parquet").exists()
    assert (tmp_path / "validation_queries.parquet").exists()
    written = pd.read_parquet(tmp_path / "validation_queries.parquet")
    assert "position" not in written
    assert not any("gold" in path.name.lower() for path in tmp_path.rglob("*"))
~~~

- [ ] **Step 2: Run the tests and verify prepare.py is missing**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_prepare.py -q
~~~

Expected: collection fails because relbench_sidecar.prepare does not exist.

- [ ] **Step 3: Implement SnapshotProvider, PreparedTask, and masked views**

Create relbench_sidecar/prepare.py with these exact public types and functions:

~~~python
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

from relbench_sidecar.catalog import TaskDefinition


class SnapshotProvider:
    def __init__(
        self,
        *,
        tables: Mapping[str, pd.DataFrame],
        time_columns: Mapping[str, str | None],
    ) -> None:
        self._tables = {name: frame.copy() for name, frame in tables.items()}
        self._time_columns = dict(time_columns)

    @property
    def table_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tables))

    def at(self, seed_time: object) -> dict[str, pd.DataFrame]:
        timestamp = pd.Timestamp(seed_time)
        snapshot: dict[str, pd.DataFrame] = {}
        for name, frame in self._tables.items():
            time_col = self._time_columns.get(name)
            if time_col is None:
                snapshot[name] = frame.copy()
            else:
                values = pd.to_datetime(frame[time_col])
                snapshot[name] = frame.loc[values <= timestamp].copy()
        return snapshot


@dataclass
class PreparedTask:
    definition: TaskDefinition
    task: Any
    provider: SnapshotProvider
    train_table: pd.DataFrame
    validation_input: pd.DataFrame
    validation_target_table: Any
    schema: dict[str, dict[str, object]]
    validation_cutoff: pd.Timestamp
    row_order: np.ndarray
    num_destination_nodes: int | None


def make_label_masked_view(
    frame: pd.DataFrame,
    definition: TaskDefinition,
) -> pd.DataFrame:
    columns = [definition.time_col, definition.entity_col]
    return frame.loc[:, columns].reset_index(drop=True).copy()


def _database_parts(database: Any) -> tuple[dict[str, pd.DataFrame], dict[str, str | None], dict[str, dict[str, object]]]:
    tables: dict[str, pd.DataFrame] = {}
    time_columns: dict[str, str | None] = {}
    schema: dict[str, dict[str, object]] = {}
    for name, table in database.table_dict.items():
        tables[name] = table.df.copy()
        time_columns[name] = table.time_col
        schema[name] = {
            "columns": list(table.df.columns),
            "time_col": table.time_col,
            "pkey_col": table.pkey_col,
            "foreign_keys": dict(table.fkey_col_to_pkey_table),
        }
    return tables, time_columns, schema


def load_prepared_task(
    definition: TaskDefinition,
    cache_dir: Path,
    download: bool = True,
) -> PreparedTask:
    os.environ["RELBENCH_CACHE_DIR"] = str(cache_dir.resolve())
    from relbench.tasks import get_task

    task = get_task(definition.dataset_name, definition.task_name, download=download)
    database = task.dataset.get_db()
    tables, time_columns, schema = _database_parts(database)
    train_table = task.get_table("train", mask_input_cols=False)
    validation_target = task.get_table("val", mask_input_cols=False)
    validation_input = make_label_masked_view(validation_target.df, definition)
    row_order = np.arange(len(validation_input), dtype=np.int64)
    num_destination_nodes = (
        task.num_dst_nodes if definition.task_type == "link_prediction" else None
    )
    return PreparedTask(
        definition=definition,
        task=task,
        provider=SnapshotProvider(tables=tables, time_columns=time_columns),
        train_table=train_table.df.copy(),
        validation_input=validation_input,
        validation_target_table=validation_target,
        schema=schema,
        validation_cutoff=pd.Timestamp(task.dataset.val_timestamp),
        row_order=row_order,
        num_destination_nodes=num_destination_nodes,
    )


def write_agent_bundle(
    *,
    definition: TaskDefinition,
    provider: SnapshotProvider,
    train_table: pd.DataFrame,
    validation_input: pd.DataFrame,
    schema: dict[str, dict[str, object]],
    validation_cutoff: pd.Timestamp,
    workspace: Path,
) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "task_spec.json").write_text(
        json.dumps(definition.agent_spec(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (workspace / "schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    train_table.to_parquet(workspace / "train_table.parquet", index=False)
    validation_input.to_parquet(workspace / "validation_queries.parquet", index=False)
    database_dir = workspace / "development_database"
    database_dir.mkdir(exist_ok=True)
    for name, frame in provider.at(validation_cutoff).items():
        frame.to_parquet(database_dir / f"{name}.parquet", index=False)
~~~

- [ ] **Step 4: Add a loader test with a fake RelBench task**

Use this complete offline fake:

~~~python
import sys
from types import ModuleType, SimpleNamespace


class FakeRelTable:
    def __init__(
        self,
        frame,
        *,
        time_col=None,
        pkey_col=None,
        foreign_keys=None,
    ):
        self.df = frame
        self.time_col = time_col
        self.pkey_col = pkey_col
        self.fkey_col_to_pkey_table = foreign_keys or {}


def test_load_prepared_task_uses_masked_validation_view(monkeypatch, tmp_path) -> None:
    from relbench_sidecar.catalog import get_task_definition
    from relbench_sidecar.prepare import load_prepared_task

    results = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2019-01-01", "2020-01-01"]),
                "driverId": [1, 1],
            }
        ),
        time_col="date",
        foreign_keys={"driverId": "drivers"},
    )
    drivers = FakeRelTable(
        pd.DataFrame({"driverId": [1]}),
        pkey_col="driverId",
    )
    database = SimpleNamespace(table_dict={"results": results, "drivers": drivers})
    train = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2019-01-01"]),
                "driverId": [1],
                "position": [4.0],
            }
        )
    )
    validation = FakeRelTable(
        pd.DataFrame(
            {
                "date": pd.to_datetime(["2020-01-01", "2020-03-01"]),
                "driverId": [1, 1],
                "position": [3.0, 5.0],
            }
        )
    )
    dataset = SimpleNamespace(
        val_timestamp=pd.Timestamp("2020-01-01"),
        get_db=lambda: database,
    )
    task = SimpleNamespace(
        dataset=dataset,
        get_table=lambda split, mask_input_cols=False: (
            train if split == "train" else validation
        ),
    )
    relbench_module = ModuleType("relbench")
    tasks_module = ModuleType("relbench.tasks")
    tasks_module.get_task = lambda dataset_name, task_name, download: task
    monkeypatch.setitem(sys.modules, "relbench", relbench_module)
    monkeypatch.setitem(sys.modules, "relbench.tasks", tasks_module)

    prepared = load_prepared_task(
        get_task_definition("driver-position"),
        tmp_path / "cache",
        download=False,
    )

assert prepared.definition.task_name == "driver-position"
assert prepared.validation_input.columns.tolist() == ["date", "driverId"]
assert prepared.row_order.tolist() == list(range(len(prepared.validation_input)))
assert prepared.validation_target_table.df["position"].tolist() == [3.0, 5.0]
~~~

- [ ] **Step 5: Run the preparation tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_prepare.py -q
~~~

Expected: all tests pass.

- [ ] **Step 6: Commit preparation**

~~~bash
git add relbench_sidecar/prepare.py tests/relbench_sidecar/test_prepare.py
git commit -m "feat: prepare point-in-time RelBench task views"
~~~

---

### Task 3: Submission API, Controlled Execution, and Prediction Contracts

**Files:**
- Create: relbench_sidecar/submission_api.py
- Create: tests/relbench_sidecar/test_submission_api.py

**Interfaces:**
- Consumes: TaskDefinition and SnapshotProvider.
- Produces: SubmissionExecutionInput and SubmissionExecutionResult dataclasses.
- Produces: validate_prediction_batch(predictions, definition, rows, num_destination_nodes) -> numpy.ndarray.
- Produces: execute_submission(submission_path, execution_input, timeout_s, predictions_path) -> SubmissionExecutionResult.

- [ ] **Step 1: Write failing prediction validation tests**

~~~python
import numpy as np
import pytest

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.submission_api import validate_prediction_batch


def test_regression_requires_finite_vector() -> None:
    definition = get_task_definition("driver-position")
    assert validate_prediction_batch(
        np.array([3.5, 4.0]),
        definition,
        rows=2,
        num_destination_nodes=None,
    ).tolist() == [3.5, 4.0]
    with pytest.raises(ValueError, match="finite"):
        validate_prediction_batch(
            np.array([3.5, np.nan]),
            definition,
            rows=2,
            num_destination_nodes=None,
        )


def test_binary_requires_probabilities() -> None:
    definition = get_task_definition("driver-dnf")
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        validate_prediction_batch(
            np.array([0.2, 1.1]),
            definition,
            rows=2,
            num_destination_nodes=None,
        )


def test_link_requires_unique_in_range_top_ten() -> None:
    definition = get_task_definition("driver-circuit-compete")
    valid = np.vstack([np.arange(10), np.arange(10, 20)])
    assert validate_prediction_batch(
        valid,
        definition,
        rows=2,
        num_destination_nodes=20,
    ).shape == (2, 10)
    duplicate = valid.copy()
    duplicate[0, 1] = duplicate[0, 0]
    with pytest.raises(ValueError, match="unique"):
        validate_prediction_batch(
            duplicate,
            definition,
            rows=2,
            num_destination_nodes=20,
        )
~~~

- [ ] **Step 2: Run the tests and verify submission_api.py is missing**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_submission_api.py -q
~~~

Expected: collection failure for relbench_sidecar.submission_api.

- [ ] **Step 3: Implement prediction validation**

Create these exact public definitions in relbench_sidecar/submission_api.py:

~~~python
from __future__ import annotations

import importlib.util
import multiprocessing
import os
import time
from queue import Empty
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from relbench_sidecar.catalog import TaskDefinition
from relbench_sidecar.prepare import SnapshotProvider


@dataclass
class SubmissionExecutionInput:
    definition: TaskDefinition
    provider: SnapshotProvider
    train_table: pd.DataFrame
    validation_input: pd.DataFrame
    num_destination_nodes: int | None
    agent_cache_dir: Path


@dataclass(frozen=True)
class SubmissionExecutionResult:
    status: str
    duration_s: float
    error: str
    predictions_path: str


def validate_prediction_batch(
    predictions: Any,
    definition: TaskDefinition,
    *,
    rows: int,
    num_destination_nodes: int | None,
) -> np.ndarray:
    values = np.asarray(predictions)
    contract = definition.contract
    if contract.kind in {"float_vector", "probability_vector"}:
        values = values.reshape(-1)
        if len(values) != rows:
            raise ValueError(f"prediction length mismatch: expected {rows}, got {len(values)}")
        if not np.issubdtype(values.dtype, np.number) or not np.isfinite(values).all():
            raise ValueError("predictions must be finite numeric values")
        values = values.astype(float)
        if contract.minimum is not None and (values < contract.minimum).any():
            raise ValueError("probabilities must be in [0, 1]")
        if contract.maximum is not None and (values > contract.maximum).any():
            raise ValueError("probabilities must be in [0, 1]")
        return values
    if contract.kind == "topk_ids":
        expected = (rows, int(contract.width or 0))
        if values.shape != expected:
            raise ValueError(f"prediction shape mismatch: expected {expected}, got {values.shape}")
        if not np.issubdtype(values.dtype, np.integer):
            raise ValueError("link predictions must contain integer ids")
        if num_destination_nodes is None:
            raise ValueError("num_destination_nodes is required")
        if (values < 0).any() or (values >= num_destination_nodes).any():
            raise ValueError("link prediction id out of range")
        if any(len(set(row.tolist())) != len(row) for row in values):
            raise ValueError("link prediction ids must be unique within each row")
        return values.astype(np.int64)
    raise ValueError(f"unsupported prediction contract: {contract.kind}")
~~~

- [ ] **Step 4: Add execution tests for row order, missing functions, and timeout**

Use this valid fake submission and execution input:

~~~python
from pathlib import Path

import pandas as pd

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.prepare import SnapshotProvider
from relbench_sidecar.submission_api import (
    SubmissionExecutionInput,
    execute_submission,
)


VALID_SUBMISSION = """
import os
from pathlib import Path

def fit(train_db, train_table, task_spec):
    assert Path(os.environ["RELBENCH_CACHE_DIR"]).name == "agent_cache"
    for name in (
        "VOLCENGINE_API_KEY",
        "OPENAI_API_KEY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
    ):
        assert name not in os.environ
    return None

def predict(model, db_snapshot, query_table, task_spec):
    return query_table["driverId"].astype(float).tolist()
"""


def execution_input(tmp_path: Path) -> SubmissionExecutionInput:
    return SubmissionExecutionInput(
        definition=get_task_definition("driver-position"),
        provider=SnapshotProvider(
            tables={
                "events": pd.DataFrame(
                    {
                        "date": pd.to_datetime(["2020-01-01", "2020-02-01"]),
                        "driverId": [1, 2],
                    }
                )
            },
            time_columns={"events": "date"},
        ),
        train_table=pd.DataFrame(
            {
                "date": [pd.Timestamp("2019-01-01")],
                "driverId": [1],
                "position": [4.0],
            }
        ),
        validation_input=pd.DataFrame(
            {
                "date": pd.to_datetime(["2020-02-01", "2020-01-01"]),
                "driverId": [2, 1],
            }
        ),
        num_destination_nodes=None,
        agent_cache_dir=tmp_path / "agent_cache",
    )


def test_execute_submission_restores_original_row_order(tmp_path: Path) -> None:
    submission = tmp_path / "submission.py"
    submission.write_text(VALID_SUBMISSION, encoding="utf-8")
    predictions = tmp_path / "predictions.npy"

    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=predictions,
    )

    assert result.status == "prediction_ready"
    assert np.load(predictions).tolist() == [2.0, 1.0]


def test_missing_predict_is_import_error(tmp_path: Path) -> None:
    submission = tmp_path / "submission.py"
    submission.write_text("def fit(*args): return None\n", encoding="utf-8")
    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=5,
        predictions_path=tmp_path / "predictions.npy",
    )
    assert result.status == "submission_import_error"


def test_predict_timeout_is_classified(tmp_path: Path) -> None:
    submission = tmp_path / "submission.py"
    submission.write_text(
        "def fit(*args): return None\n"
        "def predict(*args):\n"
        "    import time\n"
        "    time.sleep(5)\n",
        encoding="utf-8",
    )
    result = execute_submission(
        submission,
        execution_input(tmp_path),
        timeout_s=0.1,
        predictions_path=tmp_path / "predictions.npy",
    )
    assert result.status == "prediction_timeout"
~~~

The fake submission embedded above implements:

~~~python
def fit(train_db, train_table, task_spec):
    return None


def predict(model, db_snapshot, query_table, task_spec):
    return query_table["driverId"].astype(float).tolist()
~~~

- [ ] **Step 5: Implement controlled child execution**

Add this worker/parent structure below validate_prediction_batch:

~~~python
_SENSITIVE_ENV = {
    "VOLCENGINE_API_KEY",
    "OPENAI_API_KEY",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
}


def _load_submission(path: Path):
    spec = importlib.util.spec_from_file_location("relbench_submission", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load submission: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "fit", None)):
        raise ImportError("submission.py must define callable fit")
    if not callable(getattr(module, "predict", None)):
        raise ImportError("submission.py must define callable predict")
    return module


def _worker(
    submission_path: Path,
    execution_input: SubmissionExecutionInput,
    predictions_path: Path,
    queue,
) -> None:
    for name in _SENSITIVE_ENV:
        os.environ.pop(name, None)
    execution_input.agent_cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ["RELBENCH_CACHE_DIR"] = str(
        execution_input.agent_cache_dir.resolve()
    )
    try:
        module = _load_submission(submission_path)
    except Exception as exc:
        queue.put(("submission_import_error", f"{type(exc).__name__}: {exc}"))
        return
    try:
        model = module.fit(
            execution_input.provider,
            execution_input.train_table.copy(),
            execution_input.definition.agent_spec(),
        )
        validation = execution_input.validation_input.reset_index(drop=True)
        width = execution_input.definition.contract.width
        if width is None:
            final = np.empty(len(validation), dtype=float)
        else:
            final = np.empty((len(validation), width), dtype=np.int64)
        groups = validation.groupby(
            execution_input.definition.time_col,
            sort=True,
        ).groups
        for seed_time, positions_index in groups.items():
            positions = np.asarray(list(positions_index), dtype=np.int64)
            query = validation.iloc[positions].reset_index(drop=True)
            batch = module.predict(
                model,
                execution_input.provider.at(seed_time),
                query,
                execution_input.definition.agent_spec(),
            )
            checked = validate_prediction_batch(
                batch,
                execution_input.definition,
                rows=len(query),
                num_destination_nodes=execution_input.num_destination_nodes,
            )
            final[positions] = checked
        predictions_path.parent.mkdir(parents=True, exist_ok=True)
        np.save(predictions_path, final)
    except Exception as exc:
        queue.put(("prediction_contract_error", f"{type(exc).__name__}: {exc}"))
        return
    queue.put(("prediction_ready", ""))


def execute_submission(
    submission_path: Path,
    execution_input: SubmissionExecutionInput,
    *,
    timeout_s: float,
    predictions_path: Path,
) -> SubmissionExecutionResult:
    started = time.monotonic()
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    process = context.Process(
        target=_worker,
        args=(submission_path, execution_input, predictions_path, queue),
    )
    process.start()
    process.join(timeout_s)
    if process.is_alive():
        process.terminate()
        process.join()
        return SubmissionExecutionResult(
            status="prediction_timeout",
            duration_s=round(time.monotonic() - started, 4),
            error=f"prediction timeout after {timeout_s}s",
            predictions_path="",
        )
    try:
        status, error = queue.get(timeout=1)
    except Empty:
        status, error = (
            "prediction_contract_error",
            f"submission child exited with code {process.exitcode}",
        )
    return SubmissionExecutionResult(
        status=status,
        duration_s=round(time.monotonic() - started, 4),
        error=error,
        predictions_path=str(predictions_path) if status == "prediction_ready" else "",
    )
~~~

- [ ] **Step 6: Run submission tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_submission_api.py -q
~~~

Expected: all tests pass, including spawn-based tests.

- [ ] **Step 7: Commit submission execution**

~~~bash
git add relbench_sidecar/submission_api.py tests/relbench_sidecar/test_submission_api.py
git commit -m "feat: execute RelBench submissions safely"
~~~

---

### Task 4: Deterministic Baselines and Official Evaluation

**Files:**
- Create: relbench_sidecar/baselines.py
- Create: relbench_sidecar/evaluator.py
- Create: tests/relbench_sidecar/test_baselines.py
- Create: tests/relbench_sidecar/test_evaluator.py

**Interfaces:**
- Consumes: PreparedTask and TaskDefinition.
- Produces: build_baseline_predictions(prepared: PreparedTask) -> numpy.ndarray.
- Produces: evaluate_predictions(prepared: PreparedTask, predictions: numpy.ndarray) -> dict[str, float].
- Produces: evaluate_baseline(prepared: PreparedTask) -> tuple[numpy.ndarray, dict[str, float]].

- [ ] **Step 1: Write failing deterministic baseline tests**

~~~python
import numpy as np
import pandas as pd

from relbench_sidecar.baselines import (
    entity_mean_predictions,
    recommendation_history_predictions,
)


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
~~~

- [ ] **Step 2: Run baseline tests and verify baselines.py is missing**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_baselines.py -q
~~~

Expected: collection failure.

- [ ] **Step 3: Implement the three baselines**

Implement:

~~~python
def entity_mean_predictions(
    train_table: pd.DataFrame,
    query_table: pd.DataFrame,
    *,
    entity_col: str,
    target_col: str,
) -> np.ndarray:
    means = train_table.groupby(entity_col)[target_col].mean()
    fallback = float(train_table[target_col].mean())
    return query_table[entity_col].map(means).fillna(fallback).to_numpy(dtype=float)


def recommendation_history_predictions(
    train_table: pd.DataFrame,
    query_table: pd.DataFrame,
    *,
    time_col: str,
    entity_col: str,
    target_col: str,
    num_destination_nodes: int,
    width: int,
) -> np.ndarray:
    exploded = (
        train_table[[time_col, entity_col, target_col]]
        .explode(target_col)
        .dropna(subset=[target_col])
        .copy()
    )
    exploded[target_col] = exploded[target_col].astype(int)
    per_entity = (
        exploded.groupby([entity_col, target_col], as_index=False)
        .agg(count=(target_col, "size"), latest=(time_col, "max"))
        .sort_values(
            [entity_col, "count", "latest", target_col],
            ascending=[True, False, False, True],
        )
    )
    global_order = (
        exploded.groupby(target_col, as_index=False)
        .agg(count=(target_col, "size"), latest=(time_col, "max"))
        .sort_values(
            ["count", "latest", target_col],
            ascending=[False, False, True],
        )[target_col]
        .tolist()
    )
    by_entity = {
        entity: group[target_col].tolist()
        for entity, group in per_entity.groupby(entity_col, sort=False)
    }
    rows: list[list[int]] = []
    for entity in query_table[entity_col]:
        selected: list[int] = []
        for candidate in [
            *by_entity.get(entity, []),
            *global_order,
            *range(num_destination_nodes),
        ]:
            candidate = int(candidate)
            if candidate not in selected:
                selected.append(candidate)
            if len(selected) == width:
                break
        if len(selected) != width:
            raise ValueError(
                f"cannot build {width} unique destination ids from "
                f"{num_destination_nodes} nodes"
            )
        rows.append(selected)
    return np.asarray(rows, dtype=np.int64)


def build_baseline_predictions(prepared: PreparedTask) -> np.ndarray:
    definition = prepared.definition
    if definition.task_name in {"driver-position", "driver-dnf"}:
        return entity_mean_predictions(
            prepared.train_table,
            prepared.validation_input,
            entity_col=definition.entity_col,
            target_col=definition.target_col,
        )
    if definition.task_name == "driver-circuit-compete":
        if prepared.num_destination_nodes is None:
            raise ValueError("num_destination_nodes is required")
        return recommendation_history_predictions(
            prepared.train_table,
            prepared.validation_input,
            time_col=definition.time_col,
            entity_col=definition.entity_col,
            target_col=definition.target_col,
            num_destination_nodes=prepared.num_destination_nodes,
            width=int(definition.contract.width or 0),
        )
    raise ValueError(f"unsupported baseline task: {definition.task_name}")
~~~

- [ ] **Step 4: Write failing evaluator tests with a fake official task**

~~~python
import numpy as np
import pandas as pd
from types import SimpleNamespace

from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.evaluator import evaluate_predictions


class FakeTask:
    def __init__(self) -> None:
        self.calls = []

    def evaluate(self, predictions, target_table):
        self.calls.append((predictions.copy(), target_table))
        return {"r2": 0.25, "mae": 1.5, "rmse": 2.0}


def test_evaluator_calls_official_task_with_validation_target() -> None:
    fake = FakeTask()
    target_table = object()
    prepared = SimpleNamespace(
        definition=get_task_definition("driver-position"),
        task=fake,
        validation_input=pd.DataFrame({"driverId": [1, 2]}),
        validation_target_table=target_table,
        num_destination_nodes=None,
    )
    observed = evaluate_predictions(prepared, np.array([3.0, 4.0]))
    assert observed == {"r2": 0.25, "mae": 1.5, "rmse": 2.0}
    assert fake.calls[0][1] is target_table
~~~

Also assert missing expected metric raises evaluation_error as ValueError, and non-finite metric values are rejected.

- [ ] **Step 5: Implement official evaluation wrappers**

~~~python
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
~~~

- [ ] **Step 6: Run baseline and evaluator tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_baselines.py tests/relbench_sidecar/test_evaluator.py -q
~~~

Expected: all tests pass.

- [ ] **Step 7: Commit evaluation**

~~~bash
git add relbench_sidecar/baselines.py relbench_sidecar/evaluator.py tests/relbench_sidecar/test_baselines.py tests/relbench_sidecar/test_evaluator.py
git commit -m "feat: score RelBench tasks and history baselines"
~~~

---

### Task 5: Run Lineage, Failure Statuses, Hardness Gates, and Reports

**Files:**
- Create: relbench_sidecar/reporting.py
- Create: tests/relbench_sidecar/test_reporting.py

**Interfaces:**
- Consumes: task definitions, attempt JSON artifacts, predictions, and baseline scores.
- Produces: sha256_file(path: Path) -> str.
- Produces: create_run_manifest(...) -> dict[str, object].
- Produces: validate_resume_manifest(existing, expected) -> None.
- Produces: classify_task(attempts, baseline_score, primary_metric, margin=0.02) -> str.
- Produces: extract_hard_cases(...) -> list[dict[str, object]].
- Produces: write_report(run_dir: Path, ...) -> None.

- [ ] **Step 1: Write failing manifest and hardness tests**

~~~python
import pytest

from relbench_sidecar.reporting import classify_task, validate_resume_manifest


def test_reasoning_hard_requires_three_scored_attempts_and_two_near_baseline() -> None:
    attempts = [
        {"status": "scored", "scores": {"roc_auc": 0.51}},
        {"status": "scored", "scores": {"roc_auc": 0.52}},
        {"status": "scored", "scores": {"roc_auc": 0.80}},
    ]
    assert classify_task(
        attempts,
        baseline_score=0.50,
        primary_metric="roc_auc",
        margin=0.02,
    ) == "stable_reasoning_hard"


def test_framework_failure_requires_two_repeat_failures() -> None:
    attempts = [
        {"status": "missing_submission", "scores": {}},
        {"status": "prediction_contract_error", "scores": {}},
        {"status": "scored", "scores": {"r2": 0.2}},
    ]
    assert classify_task(
        attempts,
        baseline_score=0.0,
        primary_metric="r2",
        margin=0.02,
    ) == "stable_framework_failure"


def test_resume_rejects_immutable_manifest_drift() -> None:
    existing = {"dataset": "rel-f1", "split": "val", "nanobot_config_hash": "a"}
    expected = {"dataset": "rel-f1", "split": "val", "nanobot_config_hash": "b"}
    with pytest.raises(ValueError, match="nanobot_config_hash"):
        validate_resume_manifest(existing, expected)
~~~

- [ ] **Step 2: Run reporting tests and verify reporting.py is missing**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_reporting.py -q
~~~

Expected: collection failure.

- [ ] **Step 3: Implement exact status sets and hardness gate**

~~~python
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
~~~

- [ ] **Step 4: Implement hashes and immutable manifests**

~~~python
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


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
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": git_commit,
        "git_dirty": git_dirty,
        "python_version": python_version,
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
        "skill_profile": "baseline",
        "skill_cards": [],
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
            handle.write(
                json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
            )
~~~

- [ ] **Step 5: Add exact persistent hard-case tests and implementation**

Use three focused helpers and dispatch by task type:

~~~python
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


def _regression_failures(
    target: np.ndarray,
    baseline: np.ndarray,
    attempts: list[np.ndarray],
) -> list[int]:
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
    return _persistent_keys(selected)


def _binary_failures(
    target: np.ndarray,
    attempts: list[np.ndarray],
) -> list[int]:
    selected = [
        {
            index
            for index, (label, probability) in enumerate(
                zip(target, predictions)
            )
            if (label == 0 and probability >= 0.8)
            or (label == 1 and probability <= 0.2)
        }
        for predictions in attempts
    ]
    return _persistent_keys(selected)


def _link_failures(
    target_lists: list[list[int]],
    attempts: list[np.ndarray],
) -> list[int]:
    selected = [
        {
            index
            for index, (truth, predicted) in enumerate(
                zip(target_lists, predictions)
            )
            if not set(truth).intersection(predicted.tolist())
        }
        for predictions in attempts
    ]
    return _persistent_keys(selected)
~~~

Tests provide three prediction arrays and assert that a row occurring only once is excluded while a row occurring twice is emitted. extract_hard_cases uses these helpers and returns sorted dictionaries containing task, entity_id, seed_time, error_type, attempt_count, and a prediction_summary truncated to 200 characters. It ignores every attempt whose status is not scored.

- [ ] **Step 6: Implement deterministic output writers**

Implement write_report with this fixed skeleton:

~~~python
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
    lines = [
        "# RelBench Sidecar Summary",
        "",
        f"- dataset={manifest['dataset']}",
        f"- split={manifest['split']}",
        "- scope=full_validation",
        f"- protocol={manifest['protocol']}",
        "- leaderboard_comparable=false",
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
            f"| {task_name} | {baseline:.6f} | {len(attempts)} | "
            f"{classification} |"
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
~~~

- [ ] **Step 7: Run reporting tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_reporting.py -q
~~~

Expected: all tests pass.

- [ ] **Step 8: Commit reporting**

~~~bash
git add relbench_sidecar/reporting.py tests/relbench_sidecar/test_reporting.py
git commit -m "feat: report reproducible RelBench hardness"
~~~

---

### Task 6: Generic Nanobot Authoring Runner

**Files:**
- Create: relbench_sidecar/runner.py
- Create: tests/relbench_sidecar/test_runner.py

**Interfaces:**
- Consumes: PreparedTask, write_agent_bundle, and TaskDefinition.
- Produces: AgentResult dataclass.
- Produces: build_agent_prompt(definition: TaskDefinition) -> str.
- Produces: run_nanobot_authoring(...) -> AgentResult.

- [ ] **Step 1: Write failing prompt-boundary tests**

~~~python
from relbench_sidecar.catalog import get_task_definition
from relbench_sidecar.runner import build_agent_prompt


def test_prompt_contains_contract_but_no_f1_solution_hints() -> None:
    prompt = build_agent_prompt(get_task_definition("driver-position"))
    assert "submission.py" in prompt
    assert "def fit(train_db, train_table, task_spec)" in prompt
    assert "def predict(model, db_snapshot, query_table, task_spec)" in prompt
    assert "Final answer:" in prompt
    forbidden = [
        "positionOrder",
        "groupby",
        "historical mean",
        "RandomForest",
        "GradientBoosting",
        "join results",
    ]
    assert all(term not in prompt for term in forbidden)
~~~

- [ ] **Step 2: Write failing process classification tests**

Use a fake command_runner that receives cmd, cwd, env, text, capture_output, and timeout. In its success case it writes workspace/submission.py before returning subprocess.CompletedProcess(cmd, 0, "ok", ""). Add four tests:

~~~python
assert authored.status == "authored"
assert missing.status == "missing_submission"
assert timed_out.status == "agent_timeout"
assert nonzero.status == "agent_error"
assert {
    "status",
    "returncode",
    "duration_s",
    "stdout",
    "stderr",
    "timeout_s",
    "session_id",
    "submission_path",
} == set(authored.to_dict())
~~~

- [ ] **Step 3: Implement the generic prompt**

Implement:

~~~python
def build_agent_prompt(definition: TaskDefinition) -> str:
    contract = definition.agent_spec()["prediction_contract"]
    return "\n".join(
        [
            "You are implementing a native relational prediction submission.",
            f"Dataset: {definition.dataset_name}",
            f"Task: {definition.task_name}",
            f"Task type: {definition.task_type}",
            f"Official metrics: {', '.join(definition.metrics)}",
            f"Prediction contract: {json.dumps(contract, sort_keys=True)}",
            "Visible inputs:",
            "- task_spec.json",
            "- schema.json",
            "- train_table.parquet",
            "- validation_queries.parquet",
            "- development_database/*.parquet",
            "Create submission.py in the workspace root with exactly:",
            "def fit(train_db, train_table, task_spec):",
            "    ...",
            "def predict(model, db_snapshot, query_table, task_spec):",
            "    ...",
            "The runtime calls predict once per seed time and concatenates results.",
            "Do not use network access or download packages/data.",
            "Do not read files outside this workspace.",
            "Do not call the RelBench evaluator.",
            "End your response with: Final answer: submission.py created",
        ]
    )
~~~

The forbidden-string test from Step 1 is the regression guard against model recommendations, feature formulas, join sequences, task-generating SQL, baselines, and gold statistics.

- [ ] **Step 4: Implement label-safe workspace staging and Nanobot invocation**

~~~python
@dataclass(frozen=True)
class AgentResult:
    status: str
    returncode: int
    duration_s: float
    stdout: str
    stderr: str
    timeout_s: int
    session_id: str
    submission_path: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def run_nanobot_authoring(
    *,
    prepared: PreparedTask,
    config_path: Path,
    workspace: Path,
    attempt: int,
    timeout_s: int,
    command_runner=subprocess.run,
) -> AgentResult:
    if workspace.exists() and any(workspace.iterdir()):
        raise ValueError(f"agent workspace is not empty: {workspace}")
    write_agent_bundle(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        schema=prepared.schema,
        validation_cutoff=prepared.validation_cutoff,
        workspace=workspace,
    )
    api_text = (
        "# Submission API\n\n"
        "def fit(train_db, train_table, task_spec)\n\n"
        "def predict(model, db_snapshot, query_table, task_spec)\n"
    )
    (workspace / "SUBMISSION_API.md").write_text(api_text, encoding="utf-8")
    agent_cache = workspace / "agent_cache"
    agent_cache.mkdir(exist_ok=True)
    prompt = build_agent_prompt(prepared.definition)
    session_id = (
        f"relbench:{prepared.definition.task_name}:attempt-{attempt}"
    )
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        session_id,
        "--logs",
        "--no-markdown",
        "-m",
        prompt,
    ]
    env = os.environ.copy()
    env["RELBENCH_CACHE_DIR"] = str(agent_cache.resolve())
    started = time.monotonic()
    try:
        process = command_runner(
            cmd,
            cwd=workspace,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout_s,
        )
        returncode = int(process.returncode)
        stdout = str(process.stdout or "")
        stderr = str(process.stderr or "")
        status = "authored" if returncode == 0 else "agent_error"
    except subprocess.TimeoutExpired as exc:
        returncode = 124
        stdout = str(exc.stdout or "")
        stderr = str(exc.stderr or f"timeout after {timeout_s}s")
        status = "agent_timeout"
    submission = workspace / "submission.py"
    if status == "authored" and not submission.is_file():
        status = "missing_submission"
    return AgentResult(
        status=status,
        returncode=returncode,
        duration_s=round(time.monotonic() - started, 4),
        stdout=stdout,
        stderr=stderr,
        timeout_s=timeout_s,
        session_id=session_id,
        submission_path=str(submission) if submission.is_file() else "",
    )
~~~

The gold-leak test sets the parent RELBENCH_CACHE_DIR to a sentinel real-cache path before calling run_nanobot_authoring, then verifies the child env points to workspace/agent_cache and the sentinel string is absent from every workspace file. Do not add an evaluator-cache parameter to the production API.

- [ ] **Step 5: Add a gold-leak workspace test**

Recursively inspect every file written by staging. Assert:

- target column is absent from validation_queries.parquet;
- no file name contains gold;
- task_spec.json contains no baseline or validation target values;
- the real evaluator cache path string is absent from all text files.

- [ ] **Step 6: Run runner tests**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar/test_runner.py -q
~~~

Expected: all tests pass.

- [ ] **Step 7: Commit the runner**

~~~bash
git add relbench_sidecar/runner.py tests/relbench_sidecar/test_runner.py
git commit -m "feat: author RelBench submissions with Nanobot"
~~~

---

### Task 7: CLI Orchestration, Resume, and Offline End-to-End Flow

**Files:**
- Create: relbench_sidecar/cli.py
- Create: tests/relbench_sidecar/test_cli.py
- Create: tests/relbench_sidecar/test_integration.py

**Interfaces:**
- Consumes every public interface from Tasks 1-6.
- Produces: main(argv: list[str] | None = None) -> int.
- Produces: prepare, pilot, and report subcommands.
- Produces the exact output layout from the approved design.

- [ ] **Step 1: Write failing CLI parser tests**

~~~python
from relbench_sidecar.cli import build_parser


def test_pilot_defaults_are_preregistered() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "pilot",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ]
    )
    assert args.dataset == "rel-f1"
    assert args.tasks == "driver-position,driver-dnf,driver-circuit-compete"
    assert args.split == "val"
    assert args.attempts == 1
    assert args.agent_timeout_s == 900
    assert args.prediction_timeout_s == 300
~~~

- [ ] **Step 2: Implement the parser and dependency injection seam**

build_parser defines:

- prepare --dataset --cache-dir;
- pilot --dataset --tasks --split --attempts --nanobot-config --run-id --cache-dir --output-root --workspace-root --agent-timeout-s --prediction-timeout-s --resume;
- report --run-dir --cache-dir.

Reject dataset other than rel-f1, split other than val, attempts below 1, duplicate tasks, and tasks outside TASKS.

Define PilotDependencies with callables:

~~~python
@dataclass(frozen=True)
class PilotDependencies:
    load_prepared_task: Callable[..., PreparedTask]
    run_nanobot_authoring: Callable[..., AgentResult]
    execute_submission: Callable[..., SubmissionExecutionResult]
~~~

run_pilot(args, dependencies) is used by tests; main uses production dependencies.

- [ ] **Step 3: Write the failing synthetic end-to-end test**

Use a fake PreparedTask and a fake authoring runner that writes this valid submission.py:

~~~python
def fit(train_db, train_table, task_spec):
    return float(train_table[task_spec["target_col"]].mean())


def predict(model, db_snapshot, query_table, task_spec):
    return [model] * len(query_table)
~~~

Run one regression attempt through run_pilot and assert:

~~~python
assert (run_dir / "run_manifest.json").exists()
assert (run_dir / "baseline_scores.json").exists()
assert (run_dir / "attempts/driver-position/attempt_1/submission.py").exists()
assert (run_dir / "attempts/driver-position/attempt_1/agent_result.json").exists()
assert (run_dir / "attempts/driver-position/attempt_1/predictions.npy").exists()
assert (run_dir / "attempts/driver-position/attempt_1/scores.json").exists()
assert (run_dir / "hard_cases.jsonl").exists()
assert (run_dir / "summary.md").exists()
assert "leaderboard_comparable=false" in (run_dir / "summary.md").read_text()
~~~

- [ ] **Step 4: Implement prepare and pilot orchestration**

prepare:

1. creates cache dir;
2. loads all three tasks with download=True;
3. writes prepare_manifest.json containing RelBench version, task row counts, and cache hashes;
4. prints the manifest path and returns 0;
5. on failure writes setup_error.json and returns 1.

pilot:

1. resolves and validates task names and config path;
2. loads PreparedTask objects before agent calls;
3. computes row-order hashes and installed evaluator source hashes;
4. creates or validates run_manifest.json;
5. computes and writes deterministic baseline predictions/scores once per task;
6. for each task and missing attempt, creates a fresh workspace;
7. runs Nanobot authoring and writes agent_result.json;
8. copies submission.py into the attempt artifact dir only when authored;
9. runs controlled submission execution;
10. writes prediction_contract.json;
11. evaluates only status=scored arrays and writes scores.json;
12. preserves completed task artifacts after later failures;
13. regenerates hard_cases.jsonl and summary.md after each attempt;
14. returns non-zero only for run-level setup/manifest drift, not for an individual agent failure.

report reads existing artifacts, validates manifest and hashes, then calls write_report without invoking Nanobot or changing the +0.02 gate.

- [ ] **Step 5: Add resume and partial-failure tests**

Test:

- --resume skips an attempt with valid artifact hashes;
- changed Nanobot config hash raises run manifest drift;
- a missing_submission for one task does not remove a scored sibling task;
- partial predictions are absent and scores.json contains status plus an empty scores object;
- setup_error writes no synthetic attempt directories;
- report performs zero agent calls.

- [ ] **Step 6: Run the complete offline Sidecar suite**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar -q
~~~

Expected: all Sidecar tests pass without network or RelBench download.

- [ ] **Step 7: Confirm the package boundary**

Run:

~~~bash
rg -n "hybrid_benchmark" relbench_sidecar tests/relbench_sidecar
~~~

Expected: no output.

- [ ] **Step 8: Commit CLI integration**

~~~bash
git add relbench_sidecar/cli.py tests/relbench_sidecar/test_cli.py tests/relbench_sidecar/test_integration.py
git commit -m "feat: orchestrate RelBench sidecar pilots"
~~~

---

### Task 8: Documentation, Full Verification, and Real rel-f1 Pilot

**Files:**
- Modify: README.md
- Verify: all relbench_sidecar files and tests
- Generate ignored artifacts under data/relbench_sidecar and outputs/relbench_sidecar

**Interfaces:**
- Consumes: completed CLI.
- Produces: documented operator workflow and real no-skill pilot evidence.
- Produces no tracked result artifact; generated benchmark data and outputs remain ignored.

- [ ] **Step 1: Add the Chinese README section**

Add a RelBench Sidecar section adjacent to the public benchmark documentation. It must contain:

- why RelBench is independent from hybrid_benchmark;
- relbench==2.1.2 core dependency and no relbench[full];
- supported task table and primary metrics;
- prepare, one-attempt pilot, three-attempt resume, and report commands copied exactly from the design;
- output layout;
- failure taxonomy;
- baseline-vs-intervention boundary;
- scope=full_validation, protocol=nanobot_relbench_sidecar_v1, leaderboard_comparable=false;
- data/cache/output ignore policy.

- [ ] **Step 2: Run focused tests and formatting**

Run:

~~~bash
python3 -m pytest tests/relbench_sidecar -q
python3 -m ruff format --check relbench_sidecar tests/relbench_sidecar
python3 -m ruff check relbench_sidecar tests/relbench_sidecar
git diff --check
~~~

Expected: all commands pass.

- [ ] **Step 3: Run the full repository baseline**

Use the existing read-only openpyxl overlay:

~~~bash
python3 -c "import sys, pytest; sys.path.append('/Users/glenxin/Desktop/Nanobot/nanobot/.venv/lib/python3.11/site-packages'); raise SystemExit(pytest.main(['-q']))"
~~~

Expected: the original 179 tests plus all new Sidecar tests pass.

- [ ] **Step 4: Commit implementation and README**

~~~bash
git add README.md relbench_sidecar tests/relbench_sidecar
git commit -m "docs: document RelBench sidecar workflow"
~~~

- [ ] **Step 5: Create the ignored pinned runtime**

Run:

~~~bash
uv venv data/relbench_sidecar/.venv --python 3.11
uv pip install --python data/relbench_sidecar/.venv/bin/python -r relbench_sidecar/requirements.txt pytest ruff
~~~

Expected: relbench 2.1.2 installs without relbench.modeling dependencies.

Verify:

~~~bash
data/relbench_sidecar/.venv/bin/python -c "import relbench; from importlib.metadata import version; assert version('relbench') == '2.1.2'; print(version('relbench'))"
~~~

Expected output: 2.1.2.

- [ ] **Step 6: Download and hash-verify rel-f1**

Run with network access:

~~~bash
RELBENCH_CACHE_DIR=data/relbench_sidecar/cache/relbench \
  data/relbench_sidecar/.venv/bin/python -m relbench_sidecar.cli prepare \
  --dataset rel-f1 \
  --cache-dir data/relbench_sidecar/cache/relbench
~~~

Expected: prepare_manifest.json reports all three tasks, non-zero validation row counts, and cache hashes.

- [ ] **Step 7: Run one real no-skill attempt per task**

Run from the interactive shell environment so Nanobot receives the configured provider variables:

~~~bash
PATH="$PWD/data/relbench_sidecar/.venv/bin:$PATH" \
RELBENCH_CACHE_DIR=data/relbench_sidecar/cache/relbench \
  data/relbench_sidecar/.venv/bin/python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-position,driver-dnf,driver-circuit-compete \
  --split val \
  --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_f1_pilot \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
~~~

Expected: each task has one attempt artifact with exactly one documented status. Provider/network failures are rerun only after distinguishing environment failure from benchmark failure.

- [ ] **Step 8: Audit submissions before repeat expansion**

For every authored submission.py:

- inspect the Nanobot trajectory and code;
- verify no F1-specific hint was injected by the Sidecar prompt;
- verify no validation target/cache path was present in the workspace;
- verify the code uses only label-safe inputs and the provided snapshots;
- record leakage audit result in the run summary.

If the harness exposed gold or future rows, fix the official Sidecar path, add a regression test, create a fresh run id, and discard the affected scores.

- [ ] **Step 9: Expand repeat-eligible tasks to three attempts**

Run:

~~~bash
PATH="$PWD/data/relbench_sidecar/.venv/bin:$PATH" \
RELBENCH_CACHE_DIR=data/relbench_sidecar/cache/relbench \
  data/relbench_sidecar/.venv/bin/python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-position,driver-dnf,driver-circuit-compete \
  --split val \
  --attempts 3 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_f1_pilot \
  --resume
~~~

Expected: scored and repeat-eligible agent/submission failures have three independent attempts. setup_error and evaluation_error require a fresh corrected run instead.

- [ ] **Step 10: Verify the final evidence**

Inspect:

~~~bash
data/relbench_sidecar/.venv/bin/python -m relbench_sidecar.cli report \
  --run-dir outputs/relbench_sidecar/relbench_f1_pilot \
  --cache-dir data/relbench_sidecar/cache/relbench
git status --short
~~~

Acceptance:

- summary.md reports baseline and all official metrics without synthetic scores;
- each task is classified as stable_reasoning_hard, stable_framework_failure, not_stably_hard, inconclusive, or insufficient_repeats;
- hard_cases.jsonl contains only persistent scored-row failures;
- the report explicitly says leaderboard_comparable=false;
- data/ and outputs/ remain ignored;
- the tracked worktree is clean.

---

## Plan Self-Review Checklist

- [x] Every Goal, Non-Goal, runtime constraint, task contract, isolation rule, failure status, baseline, hardness gate, output, CLI, test, documentation requirement, and acceptance criterion in the approved spec maps to a task above.
- [x] No step changes hybrid_benchmark.
- [x] No test requires network except the explicitly marked real prepare/pilot steps.
- [x] Type names and function signatures are identical across producing and consuming tasks.
- [x] Every implementation task starts from a failing test and ends with a focused commit.
- [x] The final real pilot actually runs all three approved tasks and does not claim leaderboard comparability.
