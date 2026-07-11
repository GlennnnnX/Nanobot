from __future__ import annotations

from typing import Any

from public_mtts_generator.v2.static.contracts import OperatorMetadata


DATASET_REGISTRY: dict[str, Any] = {}
OPERATOR_REGISTRY: dict[str, OperatorMetadata] = {}


def register_dataset(name: str, adapter: Any) -> None:
    if not isinstance(name, str) or not name:
        raise ValueError("dataset name must be a non-empty string")
    if name in DATASET_REGISTRY:
        raise ValueError(f"duplicate dataset: {name}")
    DATASET_REGISTRY[name] = adapter


def _validate_output_schema(metadata: OperatorMetadata) -> None:
    schema = metadata.output_schema
    properties = schema.get("properties")
    required = schema.get("required")
    if (
        schema.get("type") != "object"
        or not isinstance(properties, dict)
        or not isinstance(required, list)
        or set(required) != set(properties)
        or schema.get("additionalProperties") is not False
    ):
        raise ValueError(
            f"{metadata.family}: output schema must be a closed object with matching "
            "required fields"
        )
    if not 3 <= len(required) <= 5:
        raise ValueError(
            f"{metadata.family}: output schema must contain three to five fields"
        )


def _validate_operator(metadata: OperatorMetadata) -> None:
    if metadata.dataset not in DATASET_REGISTRY:
        raise ValueError(f"{metadata.family}: unknown dataset: {metadata.dataset}")
    if len(metadata.required_table_roles) < 3:
        raise ValueError(f"{metadata.family}: requires at least three table roles")
    substantive_join_count = sum(edge.substantive for edge in metadata.join_edges)
    if substantive_join_count < 2:
        raise ValueError(f"{metadata.family}: requires at least two substantive joins")
    if not metadata.temporal_axes:
        raise ValueError(f"{metadata.family}: requires at least one temporal axis")
    if not metadata.checkpoint_names:
        raise ValueError(f"{metadata.family}: requires at least one checkpoint")
    if len(metadata.operator_dag) < 6:
        raise ValueError(f"{metadata.family}: operator DAG depth must be at least six")
    _validate_output_schema(metadata)


def register_operator(metadata: OperatorMetadata) -> None:
    if metadata.family in OPERATOR_REGISTRY:
        raise ValueError(f"duplicate operator family: {metadata.family}")
    _validate_operator(metadata)
    OPERATOR_REGISTRY[metadata.family] = metadata
