from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    MaterializedBundle,
    OperatorMetadata,
    OracleRun,
    TemporalAxis,
)


def test_static_contracts_are_frozen_value_objects(tmp_path: Path) -> None:
    edge = JoinEdge("events", "entities", ("entity_id",))
    axis = TemporalAxis("events", "event_date", "day", "UTC")
    policy = DifficultyPolicy(20, 0.1, 5, 3)
    metadata = OperatorMetadata(
        family="example_family",
        dataset="example",
        version="1",
        required_table_roles=("events", "entities", "calendar"),
        join_edges=(
            edge,
            JoinEdge("events", "calendar", ("event_date",)),
        ),
        temporal_axes=(axis,),
        operator_dag=("read", "join", "window", "enumerate", "rank", "answer"),
        checkpoint_names=("selection", "arithmetic"),
        output_schema={
            "type": "object",
            "required": ["entity_id", "event_date", "value"],
            "properties": {
                "entity_id": {"type": "string"},
                "event_date": {"type": "string"},
                "value": {"type": "number"},
            },
            "additionalProperties": False,
        },
        difficulty_policy=policy,
        date_shift_days=364,
    )
    bundle = MaterializedBundle(
        context={"region": "north"},
        table_roles={"events": "events.csv"},
        diagnostics={"row_count": 10},
        bundle_dir=tmp_path,
    )
    run = OracleRun(
        full_answer={"entity_id": "e1", "value": 2.0},
        candidate_count=20,
        winner_key=("e1", "2020-01-01"),
        runner_up_key=("e2", "2020-01-01"),
        winner_margin=0.5,
        candidate_relation_sha256="a" * 64,
    )

    assert edge.substantive is True
    assert metadata.difficulty_policy is policy
    assert bundle.bundle_dir == tmp_path
    assert run.winner_key == ("e1", "2020-01-01")
    with pytest.raises(FrozenInstanceError):
        edge.left_role = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        metadata.family = "changed"  # type: ignore[misc]
