from __future__ import annotations

import importlib.util
import multiprocessing
import os
import time
from dataclasses import dataclass
from pathlib import Path
from queue import Empty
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
        if values.ndim != 1:
            raise ValueError("predictions must be one-dimensional")
        if len(values) != rows:
            raise ValueError(
                f"prediction length mismatch: expected {rows}, got {len(values)}"
            )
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
        return values.astype(np.int64)
    raise ValueError(f"unsupported prediction contract: {contract.kind}")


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
    if any(execution_input.agent_cache_dir.iterdir()):
        queue.put(("prediction_contract_error", "agent cache directory must be empty"))
        return
    os.environ["RELBENCH_CACHE_DIR"] = str(execution_input.agent_cache_dir.resolve())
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
        predictions_path=(
            str(predictions_path) if status == "prediction_ready" else ""
        ),
    )
