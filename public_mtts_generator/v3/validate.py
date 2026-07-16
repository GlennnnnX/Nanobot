from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from .backends.common import ExecutionResult, canonical_relation_payload
from .backends.duckdb_backend import execute_program_duckdb
from .backends.pandas_backend import execute_program_pandas
from .models import TaskProgramIR
from .semantics import parameter_values


class GoldValidationError(ValueError):
    pass


@dataclass(frozen=True)
class ValidatedEpisode:
    context: dict[str, Any]
    result: ExecutionResult
    metamorphic_variants: tuple[dict[str, Any], ...]
    necessity_checks: tuple[dict[str, Any], ...]
    ranking_checks: tuple[dict[str, Any], ...] = ()


def execution_context(raw_context: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "window_start": raw_context["window_start"],
        "window_end": raw_context["window_end"],
        "genre": raw_context.get("genre", raw_context.get("air_genre_name")),
    }


def execute_dual_oracle(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    source_paths: Mapping[str, Path],
) -> ExecutionResult:
    resolved = execution_context(context)
    pandas_result = execute_program_pandas(program, resolved, source_paths)
    duckdb_result = execute_program_duckdb(program, resolved, dict(source_paths))
    mismatches: list[str] = []
    if pandas_result.relation_hashes != duckdb_result.relation_hashes:
        for node_id in sorted(
            set(pandas_result.relation_hashes) | set(duckdb_result.relation_hashes)
        ):
            if pandas_result.relation_hashes.get(
                node_id
            ) != duckdb_result.relation_hashes.get(node_id):
                mismatches.append(f"node_relation:{node_id}")
    if pandas_result.candidate_count != duckdb_result.candidate_count:
        mismatches.append("candidate_count")
    if not _bound_values_equal(pandas_result.answer, duckdb_result.answer):
        mismatches.append("answer")
    if not _bound_values_equal(pandas_result.checkpoints, duckdb_result.checkpoints):
        mismatches.append("checkpoints")
    if mismatches:
        raise GoldValidationError("dual_backend_mismatch:" + ",".join(mismatches))
    return pandas_result


def _bound_values_equal(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    """Compare bound scalars with the same 12-decimal policy as node hashes."""

    return canonical_relation_payload([left]) == canonical_relation_payload([right])


def validate_episode(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    source_paths: Mapping[str, Path],
) -> ValidatedEpisode:
    baseline = execute_dual_oracle(program, context, source_paths)
    ranking_checks = _validate_select_top_total_order(program, context, baseline)
    variants = _validate_order_variants(program, context, source_paths, baseline)
    necessity = _validate_source_necessity(program, context, source_paths, baseline)
    return ValidatedEpisode(
        context=execution_context(context),
        result=baseline,
        metamorphic_variants=tuple(variants),
        necessity_checks=tuple(necessity),
        ranking_checks=tuple(ranking_checks),
    )


def _validate_select_top_total_order(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    baseline: ExecutionResult,
) -> list[dict[str, Any]]:
    """Reject an episode when a selected row is not unique under its full rank key."""

    records: list[dict[str, Any]] = []
    resolved_context = execution_context(context)
    for node in program.nodes:
        if node.op != "SELECT_TOP":
            continue
        if len(node.inputs) != 1 or node.inputs[0].kind != "node":
            raise GoldValidationError(f"select_top_input_not_auditable:{node.node_id}")
        values = parameter_values(node, resolved_context)
        sort_fields: list[str] = []
        for field in [*values["score_fields"], *values["tie_break_fields"]]:
            if field not in sort_fields:
                sort_fields.append(field)
        input_relation = baseline.relations.get(node.inputs[0].ref)
        selected_relation = baseline.relations.get(node.node_id)
        if input_relation is None or selected_relation is None:
            raise GoldValidationError(f"select_top_relation_missing:{node.node_id}")
        try:
            input_key_payload = canonical_relation_payload(
                input_relation.loc[:, sort_fields]
            )
            selected_key_payload = canonical_relation_payload(
                selected_relation.loc[:, sort_fields]
            )
        except (AttributeError, KeyError) as exc:
            raise GoldValidationError(
                f"select_top_rank_field_missing:{node.node_id}"
            ) from exc
        selected_rows = selected_key_payload["rows"]
        if len(selected_rows) != 1:
            raise GoldValidationError(
                f"select_top_selected_count:{node.node_id}:{len(selected_rows)}"
            )
        top_tie_count = sum(
            row == selected_rows[0] for row in input_key_payload["rows"]
        )
        if top_tie_count != 1:
            raise GoldValidationError(
                f"select_top_not_total:{node.node_id}:{top_tie_count}"
            )
        records.append(
            {
                "node_id": node.node_id,
                "rank_fields": sort_fields,
                "top_tie_count": top_tie_count,
                "status": "pass",
            }
        )
    return records


def find_valid_episodes(
    program: TaskProgramIR,
    contexts: list[dict[str, Any]],
    source_paths: Mapping[str, Path],
    *,
    episode_limit: int = 2,
) -> tuple[list[ValidatedEpisode], list[dict[str, Any]]]:
    ordered = sorted(contexts, key=lambda item: str(item.get("context_sha256", "")))
    max_contexts = min(program.context_search.max_contexts, len(ordered))
    accepted: list[ValidatedEpisode] = []
    rejections: list[dict[str, Any]] = []
    semantic_episode_signatures: set[str] = set()
    for raw_context in ordered[:max_contexts]:
        context = execution_context(raw_context)
        try:
            episode = validate_episode(program, context, source_paths)
        except GoldValidationError as exc:
            rejections.append(
                {
                    "context": context,
                    "failure_domain": "verification",
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:1000],
                }
            )
            return [], rejections
        except (TypeError, ValueError) as exc:
            rejections.append(
                {
                    "context": context,
                    "failure_domain": "candidate",
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:1000],
                }
            )
            continue
        signature = _semantic_episode_signature(program, episode)
        if signature in semantic_episode_signatures:
            rejections.append(
                {
                    "context": context,
                    "failure_domain": "candidate",
                    "error_type": "DuplicateSemanticEpisode",
                    "error": "candidate/final relations and visible answer duplicate an earlier context",
                }
            )
            continue
        semantic_episode_signatures.add(signature)
        accepted.append(episode)
        if len(accepted) >= episode_limit:
            break
    return accepted, rejections


def _validate_order_variants(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    source_paths: Mapping[str, Path],
    baseline: ExecutionResult,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    variants = (
        ("reverse_rows", True, False),
        ("reverse_rows_and_columns", True, True),
    )
    for variant_name, reverse_rows, reverse_columns in variants:
        with tempfile.TemporaryDirectory(prefix="mtts-v3-metamorphic-") as raw_tmp:
            variant_paths: dict[str, Path] = {}
            for role in (source.role for source in program.source_roles):
                frame = pd.read_csv(source_paths[role])
                if reverse_rows:
                    frame = frame.iloc[::-1].reset_index(drop=True)
                if reverse_columns:
                    frame = frame.loc[:, list(reversed(frame.columns))]
                target = Path(raw_tmp) / f"{role}.csv"
                frame.to_csv(target, index=False)
                variant_paths[role] = target
            result = execute_dual_oracle(program, context, variant_paths)
            if result.relation_hashes != baseline.relation_hashes:
                raise GoldValidationError(
                    f"metamorphic_relation_mismatch:{variant_name}"
                )
            if (
                result.answer != baseline.answer
                or result.checkpoints != baseline.checkpoints
            ):
                raise GoldValidationError(f"metamorphic_answer_mismatch:{variant_name}")
            records.append(
                {
                    "variant": variant_name,
                    "status": "pass",
                    "answer": result.answer,
                    "node_relation_hashes": result.relation_hashes,
                }
            )
    return records


def _validate_source_necessity(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    source_paths: Mapping[str, Path],
    baseline: ExecutionResult,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for role in (source.role for source in program.source_roles):
        with tempfile.TemporaryDirectory(prefix="mtts-v3-necessity-") as raw_tmp:
            empty = Path(raw_tmp) / f"empty_{role}.csv"
            pd.read_csv(source_paths[role], nrows=0).to_csv(empty, index=False)
            perturbed = dict(source_paths)
            perturbed[role] = empty
            outcomes: dict[str, str] = {}
            sensitive_by_backend: dict[str, bool] = {}
            changed_answers: dict[str, dict[str, Any]] = {}
            for backend, executor in (
                ("pandas", execute_program_pandas),
                ("duckdb", execute_program_duckdb),
            ):
                try:
                    observed = executor(
                        program,
                        execution_context(context),
                        perturbed,
                    )
                    if observed.answer != baseline.answer:
                        sensitive_by_backend[backend] = True
                        changed_answers[backend] = observed.answer
                        outcomes[backend] = "visible_answer_changed"
                    else:
                        sensitive_by_backend[backend] = False
                        outcomes[backend] = "unchanged"
                except ValueError as exc:
                    sensitive_by_backend[backend] = True
                    outcomes[backend] = f"rejected:{type(exc).__name__}"
            insensitive = [
                backend
                for backend, sensitive in sensitive_by_backend.items()
                if not sensitive
            ]
            if insensitive:
                raise GoldValidationError(
                    f"source_not_instance_necessary:{role}:{','.join(insensitive)}"
                )
            outcome_classes = {
                "rejected" if value.startswith("rejected:") else value
                for value in outcomes.values()
            }
            if len(outcome_classes) != 1:
                raise GoldValidationError(f"necessity_backend_outcome_mismatch:{role}")
            if (
                changed_answers
                and len(
                    {
                        json.dumps(answer, sort_keys=True, allow_nan=False)
                        for answer in changed_answers.values()
                    }
                )
                != 1
            ):
                raise GoldValidationError(f"necessity_backend_answer_mismatch:{role}")
            records.append(
                {
                    "source_role": role,
                    "transformation": "replace_with_empty_same_schema_relation",
                    "status": "pass",
                    "backend_outcomes": outcomes,
                }
            )
    return records


def _semantic_episode_signature(
    program: TaskProgramIR, episode: ValidatedEpisode
) -> str:
    payload = {
        "answer": episode.result.answer,
        "candidate_relation_sha256": episode.result.relation_hashes[
            program.candidate_contract.node_id
        ],
        "final_relation_sha256": episode.result.relation_hashes[
            program.ranking.node_id
        ],
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validation_summary(episode: ValidatedEpisode) -> dict[str, Any]:
    return {
        "dual_backend_node_agreement": True,
        "candidate_count": episode.result.candidate_count,
        "select_top_total_order": list(episode.ranking_checks),
        "metamorphic_variants": list(episode.metamorphic_variants),
        "source_necessity": list(episode.necessity_checks),
    }


__all__ = [
    "GoldValidationError",
    "ValidatedEpisode",
    "execute_dual_oracle",
    "execution_context",
    "find_valid_episodes",
    "validate_episode",
    "validation_summary",
]
