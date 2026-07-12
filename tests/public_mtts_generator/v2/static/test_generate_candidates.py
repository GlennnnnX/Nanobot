from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from public_mtts_generator.v2.static.generate_candidates import (
    _assert_scorer_contract,
    _parse_args,
    _registered_runtimes,
    generate_static_candidates,
)
from public_mtts_generator.v2.static.pipeline import build_default_runtimes
from public_mtts_generator.v2.static.registry import DATASET_REGISTRY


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
    }


def _default_runtimes(tmp_path: Path):
    return build_default_runtimes(
        {
            "recruit": tmp_path / "recruit",
            "bdg2": tmp_path / "bdg2",
            "rel_stack": tmp_path / "rel-stack",
        }
    )


def test_registered_runtimes_uses_each_dataset_adapter_identity(
    tmp_path: Path,
) -> None:
    runtimes = _default_runtimes(tmp_path)
    expected_adapters = {
        runtime.metadata.dataset: runtime.adapter
        for runtime in runtimes
    }

    with _registered_runtimes(runtimes):
        assert set(DATASET_REGISTRY) == {"recruit", "bdg2", "rel_stack"}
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


def test_registered_runtimes_rejects_missing_dataset(tmp_path: Path) -> None:
    runtimes = tuple(
        runtime
        for runtime in _default_runtimes(tmp_path)
        if runtime.metadata.dataset != "rel_stack"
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


def test_scorer_contract_accepts_gold_and_rejects_four_mutations() -> None:
    agent, gold = _scorer_fixture()

    assert _assert_scorer_contract([agent], [gold]) == (1, 4)
