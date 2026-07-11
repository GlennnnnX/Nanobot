from __future__ import annotations

from typing import Any

from public_mtts_generator.v2.static.contracts import OperatorMetadata
from public_mtts_generator.v2.static.validation import validate_static_output_schema


DATASET_REGISTRY: dict[str, Any] = {}
OPERATOR_REGISTRY: dict[str, OperatorMetadata] = {}


def register_dataset(name: str, adapter: Any) -> None:
    if not isinstance(name, str) or not name:
        raise ValueError("dataset name must be a non-empty string")
    if name in DATASET_REGISTRY:
        raise ValueError(f"duplicate dataset: {name}")
    DATASET_REGISTRY[name] = adapter


def _validate_operator(metadata: OperatorMetadata) -> None:
    if metadata.dataset not in DATASET_REGISTRY:
        raise ValueError(f"{metadata.family}: unknown dataset: {metadata.dataset}")
    roles = metadata.required_table_roles
    if len(roles) < 3:
        raise ValueError(f"{metadata.family}: requires at least three table roles")
    if (
        any(not isinstance(role, str) or not role for role in roles)
        or len(set(roles)) != len(roles)
    ):
        raise ValueError(
            f"{metadata.family}: requires unique non-empty table roles"
        )
    role_set = set(roles)
    seen_edges: set[tuple[tuple[str, str], tuple[str, ...]]] = set()
    substantive_edges: set[tuple[tuple[str, str], tuple[str, ...]]] = set()
    for edge in metadata.join_edges:
        if edge.left_role not in role_set or edge.right_role not in role_set:
            raise ValueError(
                f"{metadata.family}: join edge references unknown table role"
            )
        if edge.left_role == edge.right_role:
            raise ValueError(f"{metadata.family}: self join edges are not allowed")
        if not edge.keys or any(
            not isinstance(key, str) or not key for key in edge.keys
        ):
            raise ValueError(
                f"{metadata.family}: join edges require non-empty keys"
            )
        edge_identity = (
            tuple(sorted((edge.left_role, edge.right_role))),
            tuple(sorted(edge.keys)),
        )
        if edge_identity in seen_edges:
            raise ValueError(f"{metadata.family}: duplicate join edge")
        seen_edges.add(edge_identity)
        if edge.substantive:
            substantive_edges.add(edge_identity)
    if len(substantive_edges) < 2:
        raise ValueError(f"{metadata.family}: requires at least two substantive joins")
    if not metadata.temporal_axes:
        raise ValueError(f"{metadata.family}: requires at least one temporal axis")
    if not metadata.checkpoint_names:
        raise ValueError(f"{metadata.family}: requires at least one checkpoint")
    if len(metadata.operator_dag) < 6:
        raise ValueError(f"{metadata.family}: operator DAG depth must be at least six")
    validate_static_output_schema(metadata.output_schema, owner=metadata.family)


def register_operator(metadata: OperatorMetadata) -> None:
    if metadata.family in OPERATOR_REGISTRY:
        raise ValueError(f"duplicate operator family: {metadata.family}")
    _validate_operator(metadata)
    OPERATOR_REGISTRY[metadata.family] = metadata
