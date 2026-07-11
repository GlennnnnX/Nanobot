from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    OperatorMetadata,
    TemporalAxis,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)


@pytest.fixture(autouse=True)
def isolated_registries() -> Iterator[None]:
    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    yield
    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()


def _schema(*fields: str) -> dict[str, object]:
    return {
        "type": "object",
        "required": list(fields),
        "properties": {field: {"type": "string"} for field in fields},
        "additionalProperties": False,
    }


def _metadata() -> OperatorMetadata:
    return OperatorMetadata(
        family="example_temporal_operator",
        dataset="example",
        version="1",
        required_table_roles=("events", "entities", "calendar"),
        join_edges=(
            JoinEdge("events", "entities", ("entity_id",)),
            JoinEdge("events", "calendar", ("event_date",)),
        ),
        temporal_axes=(TemporalAxis("events", "event_date", "day", "UTC"),),
        operator_dag=("read", "join", "window", "enumerate", "rank", "answer"),
        checkpoint_names=("selection", "arithmetic"),
        output_schema=_schema("entity_id", "event_date", "value"),
        difficulty_policy=DifficultyPolicy(20, 0.1, 5, 3),
        date_shift_days=364,
    )


def test_register_dataset_and_operator() -> None:
    adapter = object()
    register_dataset("example", adapter)
    metadata = _metadata()

    register_operator(metadata)

    assert DATASET_REGISTRY == {"example": adapter}
    assert OPERATOR_REGISTRY == {metadata.family: metadata}


def test_register_operator_rejects_duplicate_family() -> None:
    register_dataset("example", object())
    metadata = _metadata()
    register_operator(metadata)

    with pytest.raises(ValueError, match="duplicate operator family"):
        register_operator(metadata)


def test_register_operator_rejects_unknown_dataset() -> None:
    with pytest.raises(ValueError, match="unknown dataset"):
        register_operator(_metadata())


@pytest.mark.parametrize(
    ("metadata", "message"),
    [
        (
            replace(_metadata(), required_table_roles=("events", "calendar")),
            "at least three table roles",
        ),
        (
            replace(
                _metadata(),
                join_edges=(
                    JoinEdge("events", "entities", ("entity_id",)),
                    JoinEdge(
                        "entities",
                        "calendar",
                        ("label",),
                        substantive=False,
                    ),
                ),
            ),
            "at least two substantive joins",
        ),
        (replace(_metadata(), temporal_axes=()), "temporal axis"),
        (replace(_metadata(), checkpoint_names=()), "checkpoint"),
        (
            replace(
                _metadata(),
                operator_dag=("read", "join", "window", "rank", "answer"),
            ),
            "operator DAG depth",
        ),
        (
            replace(
                _metadata(),
                output_schema=_schema("a", "b", "c", "d", "e", "f"),
            ),
            "three to five fields",
        ),
    ],
)
def test_register_operator_rejects_invalid_metadata(
    metadata: OperatorMetadata,
    message: str,
) -> None:
    register_dataset("example", object())

    with pytest.raises(ValueError, match=message):
        register_operator(metadata)
