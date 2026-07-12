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
    "roles",
    [
        ("events", "events", "calendar"),
        ("events", "entities", ""),
    ],
)
def test_register_operator_rejects_non_unique_or_empty_table_roles(
    roles: tuple[str, ...],
) -> None:
    register_dataset("example", object())

    with pytest.raises(ValueError, match="unique non-empty table roles"):
        register_operator(replace(_metadata(), required_table_roles=roles))


@pytest.mark.parametrize(
    ("edges", "message"),
    [
        (
            (
                JoinEdge("events", "entities", ("entity_id",)),
                JoinEdge("events", "entities", ("entity_id",)),
            ),
            "duplicate join edge",
        ),
        (
            (
                JoinEdge("missing", "entities", ("entity_id",)),
                JoinEdge("events", "calendar", ("event_date",)),
            ),
            "unknown table role",
        ),
        (
            (
                JoinEdge("events", "entities", ()),
                JoinEdge("events", "calendar", ("event_date",)),
            ),
            "non-empty keys",
        ),
        (
            (
                JoinEdge("events", "entities", ("",)),
                JoinEdge("events", "calendar", ("event_date",)),
            ),
            "non-empty keys",
        ),
        (
            (
                JoinEdge("events", "events", ("entity_id",)),
                JoinEdge("events", "calendar", ("event_date",)),
            ),
            "self join",
        ),
    ],
)
def test_register_operator_rejects_invalid_join_edges(
    edges: tuple[JoinEdge, ...],
    message: str,
) -> None:
    register_dataset("example", object())

    with pytest.raises(ValueError, match=message):
        register_operator(replace(_metadata(), join_edges=edges))


def test_register_operator_rejects_duplicate_required_schema_fields() -> None:
    register_dataset("example", object())
    schema = _schema("entity_id", "event_date", "value")
    schema["required"] = ["entity_id", "entity_id", "event_date", "value"]

    with pytest.raises(ValueError, match="unique string fields"):
        register_operator(replace(_metadata(), output_schema=schema))


def test_register_operator_rejects_schema_property_order_mismatch() -> None:
    register_dataset("example", object())
    schema = _schema("entity_id", "event_date", "value")
    properties = schema["properties"]
    assert isinstance(properties, dict)
    schema["properties"] = {
        "event_date": properties["event_date"],
        "entity_id": properties["entity_id"],
        "value": properties["value"],
    }

    with pytest.raises(
        ValueError, match="properties must match required fields in order"
    ):
        register_operator(replace(_metadata(), output_schema=schema))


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


def test_recovery_and_walmart_metadata_are_in_the_closed_production_maps() -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_RECOVERY_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.pipeline import (
        PRODUCTION_EXECUTORS,
        PRODUCTION_METADATA,
    )
    from public_mtts_generator.v2.static.operators.walmart import (
        WALMART_MARKDOWN_DELAYED_REBOUND,
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
    )

    assert PRODUCTION_METADATA[BDG2_WEATHER_SHOCK_RECOVERY] is (BDG2_RECOVERY_METADATA)
    assert PRODUCTION_METADATA[WALMART_MARKDOWN_DELAYED_REBOUND] is (
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA
    )
    assert set(PRODUCTION_METADATA) == set(PRODUCTION_EXECUTORS)
