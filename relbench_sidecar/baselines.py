from __future__ import annotations

import numpy as np
import pandas as pd

from relbench_sidecar.prepare import PreparedTask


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
