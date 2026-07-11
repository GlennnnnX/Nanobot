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
        max_seed_time: object | None = None,
    ) -> None:
        self._tables = {name: frame.copy() for name, frame in tables.items()}
        self._time_columns = dict(time_columns)
        self._max_seed_time = (
            None if max_seed_time is None else pd.Timestamp(max_seed_time)
        )

    @property
    def table_names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tables))

    @property
    def max_seed_time(self) -> pd.Timestamp | None:
        return self._max_seed_time

    def bounded(self, max_seed_time: object) -> SnapshotProvider:
        bound = pd.Timestamp(max_seed_time)
        if self._max_seed_time is not None and bound > self._max_seed_time:
            raise ValueError("cannot widen SnapshotProvider max_seed_time")
        return SnapshotProvider(
            tables=self.at(bound),
            time_columns=self._time_columns,
            max_seed_time=bound,
        )

    def at(self, seed_time: object) -> dict[str, pd.DataFrame]:
        timestamp = pd.Timestamp(seed_time)
        if self._max_seed_time is not None and timestamp > self._max_seed_time:
            raise ValueError("seed_time exceeds SnapshotProvider max_seed_time")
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


def _database_parts(
    database: Any,
) -> tuple[
    dict[str, pd.DataFrame],
    dict[str, str | None],
    dict[str, dict[str, object]],
]:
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
