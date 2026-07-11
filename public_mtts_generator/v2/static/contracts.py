from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class JoinEdge:
    left_role: str
    right_role: str
    keys: tuple[str, ...]
    substantive: bool = True


@dataclass(frozen=True)
class TemporalAxis:
    role: str
    column: str
    grain: str
    timezone: str


@dataclass(frozen=True)
class DifficultyPolicy:
    minimum_candidate_count: int
    minimum_winner_margin: float
    minimum_entities: int
    minimum_windows: int


@dataclass(frozen=True)
class OperatorMetadata:
    family: str
    dataset: str
    version: str
    required_table_roles: tuple[str, ...]
    join_edges: tuple[JoinEdge, ...]
    temporal_axes: tuple[TemporalAxis, ...]
    operator_dag: tuple[str, ...]
    checkpoint_names: tuple[str, ...]
    output_schema: dict[str, Any]
    difficulty_policy: DifficultyPolicy
    date_shift_days: int


@dataclass(frozen=True)
class MaterializedBundle:
    context: dict[str, Any]
    table_roles: dict[str, str]
    diagnostics: dict[str, Any]
    bundle_dir: Path


@dataclass(frozen=True)
class OracleRun:
    full_answer: dict[str, Any]
    candidate_count: int
    winner_key: tuple[Any, ...]
    runner_up_key: tuple[Any, ...] | None
    winner_margin: float | None
    candidate_relation_sha256: str
