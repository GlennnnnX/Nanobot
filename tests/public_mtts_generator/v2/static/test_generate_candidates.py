from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
import public_mtts_generator.v2.static.generate_candidates as generate_candidates
from public_mtts_generator.v2.static.datasets.walmart import (
    WALMART_OFFICIAL_COMPONENT_SHA256,
    WALMART_RAW_SHA256,
)
from public_mtts_generator.v2.static.artifacts import build_static_task_artifacts
from public_mtts_generator.v2.static.generate_candidates import (
    _assert_missing_roles,
    _assert_scorer_contract,
    _parse_args,
    _registered_runtimes,
    _resolve_family_targets,
    _source_hashes,
    generate_static_candidates,
)
from public_mtts_generator.v2.static.pipeline import (
    build_default_runtimes,
    semantic_episode_key,
    semantic_group_id,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
)
from tests.public_mtts_generator.v2.static.test_walmart import (
    _trust_fixture,
    _write_walmart_oracle_bundle,
    _write_walmart_fixture,
)
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match


def _scorer_fixture() -> tuple[dict[str, object], dict[str, object]]:
    schema = {
        "type": "object",
        "required": ["entity_id", "event_date", "score"],
        "properties": {
            "entity_id": {"type": "string"},
            "event_date": {"type": "string"},
            "score": {"type": "number"},
        },
        "additionalProperties": False,
    }
    agent = {
        "task_id": "fixture-task",
        "source": "public_mtts",
        "source_item_id": "fixture",
        "split": "static_pending_audit",
        "track": "business_multi_table_ts",
        "question": "Return the result.",
        "input_files": [],
        "input_context": {},
        "metrics": ["exact", "numeric"],
        "answer_contract": "raw_json",
        "expected_output_schema": schema,
        "output_mode": "raw_json",
        "reporting": {"headline_eligible": False},
    }
    gold = {
        "task_id": "fixture-task",
        "gold_answer": {
            "exact_answers": [
                {"path": "entity_id", "expected": "e1", "name": "entity_id"},
                {
                    "path": "event_date",
                    "expected": "2020-01-01",
                    "name": "event_date",
                },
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
            "temporal": {"windows": []},
        },
        "gold_evidence": [],
        "gold_program": {
            "full_oracle_answer": {
                "entity_id": "e1",
                "event_date": "2020-01-01",
                "score": 1.25,
            }
        },
        "validation": {},
        "provenance": {},
        "scoring": {},
    }
    return agent, gold


def _missing_roots(tmp_path: Path) -> dict[str, Path]:
    return {
        "recruit": tmp_path / "missing-recruit",
        "bdg2": tmp_path / "missing-bdg2",
        "rel_stack": tmp_path / "missing-rel-stack",
        "walmart": tmp_path / "missing-walmart",
    }


def _default_runtimes(tmp_path: Path):
    return build_default_runtimes(
        {
            "recruit": tmp_path / "recruit",
            "bdg2": tmp_path / "bdg2",
            "rel_stack": tmp_path / "rel-stack",
            "walmart": tmp_path / "walmart",
        }
    )


@pytest.mark.parametrize("order", ["default", "reversed", "rotated"])
def test_registered_runtimes_uses_each_dataset_adapter_identity_in_any_order(
    tmp_path: Path,
    order: str,
) -> None:
    runtimes = _default_runtimes(tmp_path)
    if order == "reversed":
        ordered = tuple(reversed(runtimes))
    elif order == "rotated":
        ordered = (*runtimes[3:], *runtimes[:3])
    else:
        ordered = runtimes
    expected_adapters = {
        runtime.metadata.dataset: runtime.adapter for runtime in runtimes
    }

    with _registered_runtimes(ordered):
        assert set(DATASET_REGISTRY) == {
            "recruit",
            "bdg2",
            "rel_stack",
            "walmart",
        }
        for dataset, adapter in expected_adapters.items():
            assert DATASET_REGISTRY[dataset] is adapter


def test_registered_runtimes_rejects_conflicting_dataset_adapters(
    tmp_path: Path,
) -> None:
    runtimes = list(_default_runtimes(tmp_path))
    runtimes[1] = replace(runtimes[1], adapter=object())

    with pytest.raises(ValueError, match="multiple adapters"):
        with _registered_runtimes(runtimes):
            pytest.fail("conflicting runtime adapters were accepted")


@pytest.mark.parametrize("missing", ["recruit", "bdg2", "rel_stack", "walmart"])
def test_registered_runtimes_rejects_any_missing_dataset(
    tmp_path: Path,
    missing: str,
) -> None:
    runtimes = tuple(
        runtime
        for runtime in _default_runtimes(tmp_path)
        if runtime.metadata.dataset != missing
    )

    with pytest.raises(ValueError, match="exactly"):
        with _registered_runtimes(runtimes):
            pytest.fail("missing runtime dataset was accepted")


def test_registered_runtimes_rejects_unknown_dataset(tmp_path: Path) -> None:
    runtimes = _default_runtimes(tmp_path)
    unknown = replace(
        runtimes[0],
        metadata=replace(runtimes[0].metadata, dataset="unknown"),
    )

    with pytest.raises(ValueError, match="exactly"):
        with _registered_runtimes((*runtimes, unknown)):
            pytest.fail("unknown runtime dataset was accepted")


def test_registered_runtimes_restores_registries_after_normal_exit(
    tmp_path: Path,
) -> None:
    before_datasets = dict(DATASET_REGISTRY)
    before_operators = dict(OPERATOR_REGISTRY)
    old_dataset = object()
    old_operator = object()
    expected_datasets = {**before_datasets, "fixture_existing": old_dataset}
    expected_operators = {**before_operators, "fixture_existing": old_operator}
    DATASET_REGISTRY.update(expected_datasets)
    OPERATOR_REGISTRY.update(expected_operators)

    try:
        with _registered_runtimes(_default_runtimes(tmp_path)):
            assert "fixture_existing" not in DATASET_REGISTRY
            assert "fixture_existing" not in OPERATOR_REGISTRY

        assert DATASET_REGISTRY == expected_datasets
        assert OPERATOR_REGISTRY == expected_operators
    finally:
        DATASET_REGISTRY.clear()
        DATASET_REGISTRY.update(before_datasets)
        OPERATOR_REGISTRY.clear()
        OPERATOR_REGISTRY.update(before_operators)


def test_registered_runtimes_restores_registries_after_registration_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before_datasets = dict(DATASET_REGISTRY)
    before_operators = dict(OPERATOR_REGISTRY)
    old_dataset = object()
    old_operator = object()
    expected_datasets = {**before_datasets, "fixture_existing": old_dataset}
    expected_operators = {**before_operators, "fixture_existing": old_operator}
    DATASET_REGISTRY.update(expected_datasets)
    OPERATOR_REGISTRY.update(expected_operators)

    def fail_registration(_adapter: object) -> None:
        raise ValueError("fixture registration conflict")

    try:
        monkeypatch.setattr(
            generate_candidates,
            "register_walmart",
            fail_registration,
        )
        with pytest.raises(ValueError, match="registration conflict"):
            with _registered_runtimes(_default_runtimes(tmp_path)):
                pytest.fail("registration conflict was accepted")

        assert DATASET_REGISTRY == expected_datasets
        assert OPERATOR_REGISTRY == expected_operators
    finally:
        DATASET_REGISTRY.clear()
        DATASET_REGISTRY.update(before_datasets)
        OPERATOR_REGISTRY.clear()
        OPERATOR_REGISTRY.update(before_operators)


def test_walmart_source_hashes_include_path_qualified_files_and_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    walmart_root = _write_walmart_fixture(tmp_path / "walmart-package")
    _trust_fixture(monkeypatch, walmart_root)
    runtimes = build_default_runtimes(
        {
            "recruit": tmp_path / "recruit",
            "bdg2": tmp_path / "bdg2",
            "rel_stack": tmp_path / "rel-stack",
            "walmart": walmart_root,
        }
    )
    walmart_runtime = next(
        runtime for runtime in runtimes if runtime.metadata.dataset == "walmart"
    )

    hashes = _source_hashes((walmart_runtime,))

    assert set(hashes) == {"walmart"}
    assert set(hashes["walmart"]) == {
        "source_manifest.json",
        *(f"archive/{name}" for name in WALMART_OFFICIAL_COMPONENT_SHA256),
        *(f"raw/{name}" for name in WALMART_RAW_SHA256),
    }


def test_preflight_failure_removes_atomic_staging_directory(
    tmp_path: Path,
) -> None:
    output_root = tmp_path / "nested" / "static-output"

    with pytest.raises(FileNotFoundError):
        generate_static_candidates(
            dataset_roots=_missing_roots(tmp_path),
            output_root=output_root,
            per_operator=1,
        )

    assert not output_root.exists()
    assert list(output_root.parent.glob(f".{output_root.name}.tmp-*")) == []


def test_existing_output_is_never_reused(tmp_path: Path) -> None:
    output_root = tmp_path / "existing"
    output_root.mkdir()

    with pytest.raises(FileExistsError, match="already exists"):
        generate_static_candidates(
            dataset_roots=_missing_roots(tmp_path),
            output_root=output_root,
            per_operator=1,
        )


def test_cli_rejects_duplicate_dataset_root_names(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        _parse_args(
            [
                "--dataset-root",
                f"recruit={tmp_path / 'a'}",
                "--dataset-root",
                f"recruit={tmp_path / 'b'}",
                "--output-root",
                str(tmp_path / "output"),
            ]
        )


def test_family_targets_override_only_named_families(tmp_path: Path) -> None:
    runtimes = _default_runtimes(tmp_path)
    overridden = runtimes[0].family

    targets = _resolve_family_targets(
        runtimes,
        per_operator=5,
        overrides={overridden: 9},
    )

    assert targets[overridden] == 9
    assert all(
        count == 5 for family, count in targets.items() if family != overridden
    )


def test_family_targets_reject_unknown_or_nonpositive_values(tmp_path: Path) -> None:
    runtimes = _default_runtimes(tmp_path)
    with pytest.raises(ValueError, match="unknown family target"):
        _resolve_family_targets(
            runtimes,
            per_operator=5,
            overrides={"unknown-family": 1},
        )
    with pytest.raises(ValueError, match="positive integers"):
        _resolve_family_targets(
            runtimes,
            per_operator=5,
            overrides={runtimes[0].family: 0},
        )


def test_cli_rejects_duplicate_family_targets(tmp_path: Path) -> None:
    dataset_args = [
        item
        for name in ("recruit", "bdg2", "rel_stack", "walmart")
        for item in ("--dataset-root", f"{name}={tmp_path / name}")
    ]
    with pytest.raises(SystemExit):
        _parse_args(
            [
                *dataset_args,
                "--family-target",
                "fixture=4",
                "--family-target",
                "fixture=5",
                "--output-root",
                str(tmp_path / "output"),
            ]
        )


def test_scorer_contract_accepts_gold_and_rejects_four_mutations() -> None:
    agent, gold = _scorer_fixture()

    assert _assert_scorer_contract([agent], [gold]) == (1, 4)


def test_walmart_store22_artifact_scorer_and_table_necessity_contract(
    tmp_path: Path,
) -> None:
    runtimes = _default_runtimes(tmp_path)
    runtime = next(
        runtime for runtime in runtimes if runtime.metadata.dataset == "walmart"
    )
    bundle = _write_walmart_oracle_bundle(tmp_path / "walmart-store22")

    primary = runtime.executors.primary(runtime.family, bundle)
    oracle = runtime.executors.oracle(runtime.family, bundle)
    assert_oracle_runs_match(primary, oracle)
    assert primary == oracle

    with _registered_runtimes(runtimes):
        agent, gold = build_static_task_artifacts(
            metadata=runtime.metadata,
            bundle=bundle,
            bundle_rel_dir=Path("task_data/walmart/base"),
            question=runtime.question_builder(runtime.family, bundle.context),
            primary_run=primary,
            oracle_run=oracle,
            source_hashes={"fixture": "f" * 64},
            semantic_group_id=semantic_group_id(
                runtime.metadata,
                bundle.context,
            ),
            semantic_episode_key=semantic_episode_key(
                runtime.metadata,
                primary,
            ),
            variant_kind="base",
        )

    assert agent["expected_output_schema"] == {
        "type": "object",
        "required": ["event_date", "store", "dept", "delayed_rebound"],
        "properties": {
            "event_date": {"type": "string"},
            "store": {"type": "integer"},
            "dept": {"type": "integer"},
            "delayed_rebound": {"type": "number"},
        },
        "additionalProperties": False,
    }
    assert gold["gold_program"]["full_oracle_answer"] == primary.full_answer
    checkpoints = gold["gold_program"]["checkpoints"]
    assert list(checkpoints) == list(runtime.metadata.checkpoint_names)
    assert checkpoints == {
        name: primary.full_answer[name] for name in runtime.metadata.checkpoint_names
    }
    assert len(checkpoints) == 15

    agent_path = tmp_path / "agent-tasks.jsonl"
    gold_path = tmp_path / "gold-key.jsonl"
    write_jsonl(agent_path, [agent])
    write_jsonl(gold_path, [gold])
    reloaded_agent = read_jsonl(agent_path)[0]
    reloaded_gold = read_jsonl(gold_path)[0]
    reloaded_checkpoints = reloaded_gold["gold_program"]["checkpoints"]
    assert reloaded_agent == agent
    assert reloaded_checkpoints == checkpoints
    assert len(reloaded_checkpoints) == 15
    for field in (
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage2_winner_key",
        "stage2_runner_up_key",
    ):
        assert reloaded_checkpoints[field][1] == primary.full_answer[field][1]
    for field in ("date_t0", "date_t7", "date_t14", "date_t21"):
        assert (
            reloaded_checkpoints["stage2_winner_inputs"][field]
            == (primary.full_answer["stage2_winner_inputs"][field])
        )
    assert (
        reloaded_checkpoints["stage_relations_sha256"]
        == (primary.full_answer["stage_relations_sha256"])
    )
    assert (
        reloaded_checkpoints["candidate_relation_sha256"]
        == (primary.full_answer["candidate_relation_sha256"])
    )

    serialized_agent = json.dumps(agent, sort_keys=True)
    assert "gold_program" not in serialized_agent
    assert "full_oracle_answer" not in serialized_agent
    for checkpoint_name in runtime.metadata.checkpoint_names:
        assert checkpoint_name not in serialized_agent
    for relation_hash in (
        *primary.full_answer["stage_relations_sha256"].values(),
        primary.full_answer["candidate_relation_sha256"],
    ):
        assert relation_hash not in serialized_agent

    assert _assert_scorer_contract([agent], [gold]) == (1, 4)
    assert (
        _assert_missing_roles(
            runtime,
            bundle,
            scratch_root=tmp_path / "missing-roles",
        )
        == 3
    )
