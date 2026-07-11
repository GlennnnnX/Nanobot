from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
import json
from pathlib import Path
from typing import Any

import pytest

from hybrid_benchmark.experiment_manifest import sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.task_views import assert_agent_safe_task
from public_mtts_generator.v2.static.artifacts import build_static_task_artifacts
from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    MaterializedBundle,
    OperatorMetadata,
    OracleRun,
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


def _schema() -> dict[str, object]:
    window_schema = {
        "type": "object",
        "required": ["start", "end"],
        "properties": {
            "start": {"type": "string"},
            "end": {"type": "string"},
        },
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "required": ["entity_id", "window", "rank", "score", "is_aligned"],
        "properties": {
            "entity_id": {"type": "string"},
            "window": window_schema,
            "rank": {"type": "integer"},
            "score": {"type": "number"},
            "is_aligned": {"type": "boolean"},
        },
        "additionalProperties": False,
    }


def _metadata() -> OperatorMetadata:
    return OperatorMetadata(
        family="hidden_family_literal",
        dataset="example",
        version="1",
        required_table_roles=("events", "entities", "calendar"),
        join_edges=(
            JoinEdge("events", "entities", ("entity_id",)),
            JoinEdge("events", "calendar", ("event_date",)),
        ),
        temporal_axes=(TemporalAxis("events", "event_date", "day", "UTC"),),
        operator_dag=("read", "join", "window", "enumerate", "rank", "answer"),
        checkpoint_names=("checkpoint_secret_literal", "final_arithmetic"),
        output_schema=_schema(),
        difficulty_policy=DifficultyPolicy(20, 0.1, 5, 3),
        date_shift_days=364,
    )


def _bundle(tmp_path: Path) -> MaterializedBundle:
    bundle_dir = tmp_path / "bundle"
    bundle_dir.mkdir()
    for name, contents in {
        "events.csv": "entity_id,event_date,value\ne1,2020-01-01,1\n",
        "entities.csv": "entity_id,label\ne1,A\n",
        "calendar.csv": "event_date,weekday\n2020-01-01,3\n",
    }.items():
        (bundle_dir / name).write_text(contents, encoding="utf-8")
    return MaterializedBundle(
        context={"region": "north"},
        table_roles={
            "events": "events.csv",
            "entities": "entities.csv",
            "calendar": "calendar.csv",
        },
        diagnostics={"diagnostic_secret_literal": 17},
        bundle_dir=bundle_dir,
    )


def _run() -> OracleRun:
    return OracleRun(
        full_answer={
            "entity_id": "entity-a",
            "window": {"start": "2020-01-01", "end": "2020-01-07"},
            "rank": 1,
            "score": 1.25,
            "is_aligned": True,
            "hidden_arithmetic": 99.0,
            "checkpoint_secret_literal": {"selected": "entity-a"},
            "final_arithmetic": {"score": 1.25},
        },
        candidate_count=24,
        winner_key=("entity-a", "2020-01-01"),
        runner_up_key=("entity-b", "2020-01-01"),
        winner_margin=0.25,
        candidate_relation_sha256="a" * 64,
    )


def _checkpoints() -> dict[str, object]:
    return {
        "checkpoint_secret_literal": {"selected": "entity-a"},
        "final_arithmetic": {"score": 1.25},
    }


def _build(
    metadata: OperatorMetadata,
    bundle: MaterializedBundle,
    run: OracleRun,
    *,
    checkpoints: dict[str, object] | None = None,
    variant_kind: str = "base",
) -> tuple[dict[str, Any], dict[str, Any]]:
    return build_static_task_artifacts(
        metadata=metadata,
        bundle=bundle,
        bundle_rel_dir=Path("task_data/opaque"),
        question="Find the requested relational-temporal result.",
        primary_run=run,
        oracle_run=run,
        checkpoints=checkpoints,
        source_hashes={"fixture": "f" * 64},
        semantic_group_id="group_secret_literal",
        semantic_episode_key="episode_secret_literal",
        variant_kind=variant_kind,
    )


def test_build_static_task_artifacts_rejects_unregistered_metadata(
    tmp_path: Path,
) -> None:
    metadata = _metadata()

    with pytest.raises(ValueError, match="operator metadata is not registered"):
        _build(metadata, _bundle(tmp_path), _run())


def test_build_static_task_artifacts_rejects_equal_unregistered_metadata_copy(
    tmp_path: Path,
) -> None:
    registered = _metadata()
    register_dataset(registered.dataset, object())
    register_operator(registered)
    supplied = replace(registered)
    assert supplied == registered
    assert supplied is not registered

    with pytest.raises(ValueError, match="exact registered operator metadata"):
        _build(supplied, _bundle(tmp_path), _run())


def test_build_static_task_artifacts_is_agent_safe_and_gold_complete(
    tmp_path: Path,
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)
    bundle = _bundle(tmp_path)
    run = _run()
    checkpoints = _checkpoints()

    agent, gold = _build(metadata, bundle, run)

    assert_agent_safe_task(agent)
    assert agent["input_context"]["protocol"] == "static_v1"
    assert agent["expected_output_schema"] == metadata.output_schema
    assert agent["expected_output_schema"]["additionalProperties"] is False
    assert 3 <= len(agent["expected_output_schema"]["required"]) <= 5
    assert agent["input_files"] == [
        "task_data/opaque/events.csv",
        "task_data/opaque/entities.csv",
        "task_data/opaque/calendar.csv",
    ]
    assert agent["input_context"]["source_tables"][0]["sha256"] == sha256_file(
        bundle.bundle_dir / "events.csv"
    )

    serialized_agent = json.dumps(agent, sort_keys=True)
    for hidden_literal in (
        metadata.family,
        "gold_answer",
        "checkpoint_secret_literal",
        "diagnostic_secret_literal",
        "group_secret_literal",
        "episode_secret_literal",
        "candidate_count",
        "winner_margin",
        "candidate_relation_sha256",
    ):
        assert hidden_literal not in serialized_agent

    assert gold["gold_program"]["candidate_count"] == 24
    assert gold["gold_program"]["winner_key"] == ["entity-a", "2020-01-01"]
    assert gold["gold_program"]["runner_up_key"] == ["entity-b", "2020-01-01"]
    assert gold["gold_program"]["winner_margin"] == 0.25
    assert gold["gold_program"]["candidate_relation_sha256"] == {
        "primary": "a" * 64,
        "oracle": "a" * 64,
    }
    assert gold["gold_program"]["operator_dag"] == list(metadata.operator_dag)
    assert gold["gold_program"]["checkpoints"] == checkpoints
    assert gold["gold_program"]["bundle_diagnostics"] == bundle.diagnostics
    assert gold["provenance"]["protocol"] == "static_v1"
    assert gold["provenance"]["family"] == metadata.family
    assert gold["provenance"]["semantic_episode_key"] == (
        "episode_secret_literal"
    )
    assert gold["provenance"]["configured_date_shift_days"] == 364
    assert gold["provenance"]["date_shift_days"] == 0

    assert gold["gold_answer"] == {
        "exact_answers": [
            {"path": "entity_id", "expected": "entity-a", "name": "entity_id"},
            {"path": "rank", "expected": 1, "name": "rank"},
            {"path": "is_aligned", "expected": True, "name": "is_aligned"},
        ],
        "numeric_answers": [
            {
                "path": "score",
                "expected": 1.25,
                "name": "score",
                "relative_tolerance": 0.0,
                "absolute_tolerance": 1e-6,
            }
        ],
        "temporal": {
            "windows": [
                {
                    "path": "window",
                    "expected_start": "2020-01-01",
                    "expected_end": "2020-01-07",
                    "name": "window",
                }
            ]
        },
    }

    agent_path = tmp_path / "agent_tasks.jsonl"
    gold_path = tmp_path / "gold_key.jsonl"
    write_jsonl(agent_path, [agent])
    write_jsonl(gold_path, [gold])
    assert read_jsonl(agent_path) == [agent]
    assert read_jsonl(gold_path) == [gold]


def test_build_static_task_artifacts_accepts_exact_supplied_checkpoints(
    tmp_path: Path,
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)

    _, gold = _build(
        metadata,
        _bundle(tmp_path),
        _run(),
        checkpoints=_checkpoints(),
    )

    assert gold["gold_program"]["checkpoints"] == _checkpoints()


def test_build_static_task_artifacts_records_only_applied_date_shift(
    tmp_path: Path,
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)

    _, gold = _build(
        metadata,
        _bundle(tmp_path),
        _run(),
        variant_kind="date_shift",
    )

    assert gold["provenance"]["configured_date_shift_days"] == 364
    assert gold["provenance"]["date_shift_days"] == 364


@pytest.mark.parametrize(
    "checkpoints",
    [
        {"checkpoint_secret_literal": {"selected": "entity-a"}},
        {
            **_checkpoints(),
            "extra_checkpoint": {"score": 1.25},
        },
    ],
)
def test_build_static_task_artifacts_rejects_supplied_checkpoint_name_mismatch(
    tmp_path: Path,
    checkpoints: dict[str, object],
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)

    with pytest.raises(ValueError, match="checkpoint names"):
        _build(
            metadata,
            _bundle(tmp_path),
            _run(),
            checkpoints=checkpoints,
        )


def test_build_static_task_artifacts_rejects_supplied_checkpoint_value_mismatch(
    tmp_path: Path,
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)
    checkpoints = _checkpoints()
    checkpoints["checkpoint_secret_literal"] = {"selected": "entity-b"}

    with pytest.raises(ValueError, match="checkpoint values"):
        _build(
            metadata,
            _bundle(tmp_path),
            _run(),
            checkpoints=checkpoints,
        )


def test_build_static_task_artifacts_rejects_missing_verified_checkpoint(
    tmp_path: Path,
) -> None:
    metadata = _metadata()
    register_dataset(metadata.dataset, object())
    register_operator(metadata)
    run = _run()
    incomplete = replace(
        run,
        full_answer={
            key: value
            for key, value in run.full_answer.items()
            if key != "final_arithmetic"
        },
    )

    with pytest.raises(ValueError, match="full answer missing checkpoints"):
        _build(
            metadata,
            _bundle(tmp_path),
            incomplete,
            checkpoints=_checkpoints(),
        )
