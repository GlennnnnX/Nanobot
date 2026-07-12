"""Registry-driven static hard-task generation contracts."""

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    MaterializedBundle,
    OperatorMetadata,
    OracleRun,
    TemporalAxis,
)
from public_mtts_generator.v2.static.artifacts import build_static_task_artifacts
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)
from public_mtts_generator.v2.static.validation import (
    assert_oracle_runs_match,
    validate_static_output_schema,
)

__all__ = [
    "DATASET_REGISTRY",
    "OPERATOR_REGISTRY",
    "DifficultyPolicy",
    "JoinEdge",
    "MaterializedBundle",
    "OperatorMetadata",
    "OracleRun",
    "TemporalAxis",
    "assert_oracle_runs_match",
    "build_static_task_artifacts",
    "register_dataset",
    "register_operator",
    "validate_static_output_schema",
]
