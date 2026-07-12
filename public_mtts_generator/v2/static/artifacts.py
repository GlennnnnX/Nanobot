from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.task_views import to_agent_task, to_gold_key
from public_mtts_generator.v2.static.contracts import (
    MaterializedBundle,
    OperatorMetadata,
    OracleRun,
)
from public_mtts_generator.v2.static.registry import OPERATOR_REGISTRY
from public_mtts_generator.v2.static.validation import (
    assert_oracle_runs_match,
    validate_static_output_schema,
)


PROTOCOL = "static_v1"


def _assert_registered_metadata(metadata: OperatorMetadata) -> None:
    registered = OPERATOR_REGISTRY.get(metadata.family)
    if registered is None:
        raise ValueError(f"{metadata.family}: operator metadata is not registered")
    if registered is not metadata:
        raise ValueError(
            f"{metadata.family}: supplied metadata is not the exact registered "
            "operator metadata"
        )


def _visible_answer(
    full_answer: dict[str, Any],
    required: list[str],
) -> dict[str, Any]:
    missing = [field for field in required if field not in full_answer]
    if missing:
        raise ValueError(
            "full answer missing visible fields: " + ", ".join(missing)
        )
    return {field: deepcopy(full_answer[field]) for field in required}


def _scoring_specs(
    visible: dict[str, Any],
    properties: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    exact: list[dict[str, Any]] = []
    numeric: list[dict[str, Any]] = []
    windows: list[dict[str, Any]] = []
    for field, value in visible.items():
        field_type = properties[field].get("type")
        if (
            field_type == "object"
            and isinstance(value, dict)
            and set(value) == {"start", "end"}
        ):
            windows.append(
                {
                    "path": field,
                    "expected_start": value["start"],
                    "expected_end": value["end"],
                    "name": field,
                }
            )
        elif isinstance(value, bool):
            if field_type != "boolean":
                raise ValueError(f"{field}: boolean value does not match {field_type}")
            exact.append({"path": field, "expected": value, "name": field})
        elif field_type == "integer":
            if not isinstance(value, int):
                raise ValueError(f"{field}: integer schema requires an integer value")
            exact.append({"path": field, "expected": value, "name": field})
        elif field_type == "number":
            if not isinstance(value, (int, float)):
                raise ValueError(f"{field}: number schema requires a numeric value")
            numeric.append(
                {
                    "path": field,
                    "expected": value,
                    "name": field,
                    "relative_tolerance": 0.0,
                    "absolute_tolerance": 1e-6,
                }
            )
        elif field_type == "string" and isinstance(value, str):
            exact.append({"path": field, "expected": value, "name": field})
        else:
            raise ValueError(
                f"{field}: unsupported static scoring value for schema type {field_type}"
            )
    return {
        "exact_answers": exact,
        "numeric_answers": numeric,
        "temporal": {"windows": windows},
    }


def _table_metadata(
    metadata: OperatorMetadata,
    bundle: MaterializedBundle,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    expected_roles = metadata.required_table_roles
    if set(bundle.table_roles) != set(expected_roles):
        raise ValueError(
            f"{metadata.family}: table roles {sorted(bundle.table_roles)} do not match "
            f"{sorted(expected_roles)}"
        )
    ordered_roles = {role: bundle.table_roles[role] for role in expected_roles}
    tables: list[dict[str, str]] = []
    for role, filename in ordered_roles.items():
        path = bundle.bundle_dir / filename
        if not path.is_file():
            raise ValueError(f"{metadata.family}: missing materialized table: {filename}")
        tables.append(
            {
                "role": role,
                "name": filename,
                "sha256": sha256_file(path),
            }
        )
    return ordered_roles, tables


def build_static_task_artifacts(
    *,
    metadata: OperatorMetadata,
    bundle: MaterializedBundle,
    bundle_rel_dir: Path,
    question: str,
    primary_run: OracleRun,
    oracle_run: OracleRun,
    checkpoints: Mapping[str, Any] | None = None,
    source_hashes: dict[str, str],
    semantic_group_id: str,
    semantic_episode_key: str,
    variant_kind: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    assert_oracle_runs_match(primary_run, oracle_run)
    _assert_registered_metadata(metadata)
    applied_date_shift_days = (
        metadata.date_shift_days if variant_kind == "date_shift" else 0
    )
    required, properties = validate_static_output_schema(
        metadata.output_schema,
        owner=metadata.family,
    )
    visible = _visible_answer(primary_run.full_answer, required)
    scoring_specs = _scoring_specs(visible, properties)
    ordered_roles, tables = _table_metadata(metadata, bundle)
    missing_checkpoints = [
        name
        for name in metadata.checkpoint_names
        if name not in primary_run.full_answer
    ]
    if missing_checkpoints:
        raise ValueError(
            f"{metadata.family}: full answer missing checkpoints: "
            + ", ".join(missing_checkpoints)
        )
    ordered_checkpoints = {
        name: deepcopy(primary_run.full_answer[name])
        for name in metadata.checkpoint_names
    }
    if checkpoints is not None and set(checkpoints) != set(metadata.checkpoint_names):
        raise ValueError(
            f"{metadata.family}: checkpoint names do not match operator metadata"
        )
    if checkpoints is not None:
        supplied_checkpoints = {
            name: deepcopy(checkpoints[name]) for name in metadata.checkpoint_names
        }
        if canonical_sha256(supplied_checkpoints) != canonical_sha256(
            ordered_checkpoints
        ):
            raise ValueError(
                f"{metadata.family}: checkpoint values do not match verified full answer"
            )
    identity_payload = {
        "protocol": PROTOCOL,
        "family": metadata.family,
        "dataset": metadata.dataset,
        "operator_version": metadata.version,
        "question": question,
        "context": bundle.context,
        "table_roles": {
            row["role"]: {"name": row["name"], "sha256": row["sha256"]}
            for row in tables
        },
        "output_schema": metadata.output_schema,
        "full_answer": primary_run.full_answer,
        "candidate_count": primary_run.candidate_count,
        "winner_key": primary_run.winner_key,
        "runner_up_key": primary_run.runner_up_key,
        "winner_margin": primary_run.winner_margin,
        "candidate_relation_sha256": primary_run.candidate_relation_sha256,
        "operator_dag": metadata.operator_dag,
        "checkpoints": ordered_checkpoints,
        "semantic_group_id": semantic_group_id,
        "semantic_episode_key": semantic_episode_key,
        "variant_kind": variant_kind,
        "configured_date_shift_days": metadata.date_shift_days,
        "applied_date_shift_days": applied_date_shift_days,
    }
    identity_sha256 = canonical_sha256(identity_payload)
    opaque_id = identity_sha256[:24]
    table_names = list(dict.fromkeys(ordered_roles.values()))
    input_files = [(bundle_rel_dir / name).as_posix() for name in table_names]
    metrics = [
        name
        for name, present in (
            ("exact", bool(scoring_specs["exact_answers"])),
            ("numeric", bool(scoring_specs["numeric_answers"])),
            ("temporal", bool(scoring_specs["temporal"]["windows"])),
        )
        if present
    ]
    authoring = {
        "task_id": f"public_mtts:v2:static:{opaque_id}",
        "source": "public_mtts",
        "source_item_id": opaque_id,
        "split": "static_pending_audit",
        "track": "business_multi_table_ts",
        "question": question,
        "input_files": input_files,
        "input_context": {
            "protocol": PROTOCOL,
            "source_dataset": metadata.dataset,
            "fixed_context": deepcopy(bundle.context),
            "source_tables": tables,
        },
        "metrics": metrics,
        "answer_contract": "raw_json",
        "expected_output_schema": deepcopy(metadata.output_schema),
        "output_mode": "raw_json",
        "reporting": {
            "headline_eligible": False,
            "exclusion_reason": "static_pending_human_audit",
        },
        "gold_answer": scoring_specs,
        "gold_evidence": [],
        "gold_program": {
            "family": metadata.family,
            "operator_version": metadata.version,
            "full_oracle_answer": deepcopy(primary_run.full_answer),
            "candidate_count": primary_run.candidate_count,
            "winner_key": list(primary_run.winner_key),
            "runner_up_key": (
                list(primary_run.runner_up_key)
                if primary_run.runner_up_key is not None
                else None
            ),
            "winner_margin": primary_run.winner_margin,
            "candidate_relation_sha256": {
                "primary": primary_run.candidate_relation_sha256,
                "oracle": oracle_run.candidate_relation_sha256,
            },
            "operator_dag": list(metadata.operator_dag),
            "checkpoints": ordered_checkpoints,
            "table_roles": ordered_roles,
            "bundle_diagnostics": deepcopy(bundle.diagnostics),
        },
        "validation": {
            "dual_oracle_required": True,
            "oracle_agreement": {
                "primary_answer_sha256": canonical_sha256(primary_run.full_answer),
                "oracle_answer_sha256": canonical_sha256(oracle_run.full_answer),
                "primary_candidate_relation_sha256": (
                    primary_run.candidate_relation_sha256
                ),
                "oracle_candidate_relation_sha256": (
                    oracle_run.candidate_relation_sha256
                ),
            },
        },
        "provenance": {
            "protocol": PROTOCOL,
            "dataset": metadata.dataset,
            "family": metadata.family,
            "operator_version": metadata.version,
            "semantic_task_group_id": semantic_group_id,
            "semantic_episode_key": semantic_episode_key,
            "variant_kind": variant_kind,
            "configured_date_shift_days": metadata.date_shift_days,
            "date_shift_days": applied_date_shift_days,
            "source_hashes": deepcopy(source_hashes),
            "task_identity_sha256": identity_sha256,
        },
        "scoring": {
            "visible_answer_sha256": canonical_sha256(visible),
            "output_schema_sha256": canonical_sha256(metadata.output_schema),
        },
    }
    return to_agent_task(authoring), to_gold_key(authoring)
