from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from statistics import median
from typing import Any, Callable, Mapping, Sequence

from hybrid_benchmark.task_views import assert_agent_safe_task, assert_gold_safe_row

from .fingerprints import composition_fingerprint, instantiated_program_fingerprint
from .models import TaskProgramIR
from .render import answer_output_schema, render_compact_trace_question, render_question
from .semantic_render import (
    CompactRenderError,
    RENDER_CONTRACT,
    render_semantic_explicit,
)
from .semantic_compact import (
    RENDER_CONTRACT as SEMANTIC_COMPACT_RENDER_CONTRACT,
    render_semantic_compact,
)
from .business_contract import (
    RENDER_CONTRACT as BUSINESS_CONTRACT_RENDER_CONTRACT,
    render_business_contract,
)


RENDERER_VERSIONS = {
    "T_expanded": "expanded_trace_v1",
    "T_compact": "compact_trace_v1",
    "T_semantic_explicit": RENDER_CONTRACT,
    "S_semantic_compact": SEMANTIC_COMPACT_RENDER_CONTRACT,
    "P0_full_plan": RENDER_CONTRACT,
    "P0_5_constraints": SEMANTIC_COMPACT_RENDER_CONTRACT,
    "P1_business_contract": BUSINESS_CONTRACT_RENDER_CONTRACT,
}

_PAIR_RENDER_METADATA_KEYS = {
    "source_task_id",
    "paired_episode_id",
    "paired_gold_sha256",
    "render_arm",
    "rendering_version",
    "question_sha256",
    "task_variant_sha256",
}

_RENDERERS: dict[str, Callable[[TaskProgramIR, Mapping[str, Any]], str]] = {
    "T_expanded": render_question,
    "T_compact": render_compact_trace_question,
    "T_semantic_explicit": render_semantic_explicit,
    "S_semantic_compact": render_semantic_compact,
    "P0_full_plan": render_semantic_explicit,
    "P0_5_constraints": render_semantic_compact,
    "P1_business_contract": render_business_contract,
}


def render_for_arm(
    program: TaskProgramIR,
    context: Mapping[str, Any],
    *,
    render_arm: str,
) -> str:
    try:
        renderer = _RENDERERS[render_arm]
    except KeyError as exc:
        supported = ", ".join(sorted(_RENDERERS))
        raise ValueError(
            f"unsupported render arm {render_arm!r}; choose one of: {supported}"
        ) from exc
    return renderer(program, context)


def rerender_task_pair(
    agent_task: Mapping[str, Any],
    gold_row: Mapping[str, Any],
    *,
    render_arm: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create one paired rendering without recomputing or changing hidden gold."""
    source_agent = deepcopy(dict(agent_task))
    source_gold = deepcopy(dict(gold_row))
    assert_agent_safe_task(source_agent)
    assert_gold_safe_row(source_gold)
    if source_agent["task_id"] != source_gold["task_id"]:
        raise ValueError("source agent/gold task_id mismatch")
    source_task_id = source_agent["task_id"]

    gold_program = source_gold.get("gold_program")
    if not isinstance(gold_program, dict):
        raise ValueError("gold_program must be an object")
    program_payload = gold_program.get("task_program_ir")
    context = gold_program.get("context")
    if not isinstance(program_payload, dict) or not isinstance(context, dict):
        raise ValueError(
            "gold_program must contain task_program_ir and context objects"
        )
    program = TaskProgramIR.from_dict(program_payload)
    input_context = source_agent.get("input_context")
    if not isinstance(input_context, dict) or input_context.get("context") != context:
        raise ValueError("agent input context does not match gold program context")
    if source_agent.get("input_files") != source_gold.get("gold_evidence"):
        raise ValueError("agent input files do not match gold evidence")
    if source_agent.get("expected_output_schema") != answer_output_schema(
        program.answer_fields
    ):
        raise ValueError("agent output schema does not match program answer bindings")
    answer_names = {binding.name for binding in program.answer_fields}
    gold_answer = source_gold.get("gold_answer")
    scoring = source_gold.get("scoring")
    scoring_fields = scoring.get("fields") if isinstance(scoring, dict) else None
    if not isinstance(gold_answer, dict) or set(gold_answer) != answer_names:
        raise ValueError("gold answer fields do not match program answer bindings")
    if not isinstance(scoring_fields, dict) or set(scoring_fields) != answer_names:
        raise ValueError("scoring fields do not match program answer bindings")

    canonical_source_question = render_question(program, context)
    if source_agent["question"] != canonical_source_question:
        raise ValueError(
            "source task question is not the canonical T_expanded rendering"
        )

    provenance = source_gold.get("provenance")
    if isinstance(provenance, dict) and {
        "paired_episode_id",
        "render_arm",
        "task_variant_sha256",
    } & set(provenance):
        raise ValueError("source gold is already a paired rendering")
    episode_sha256 = (
        provenance.get("episode_sha256") if isinstance(provenance, dict) else None
    )
    if not _is_sha256(episode_sha256):
        raise ValueError("gold provenance must contain a valid episode_sha256")
    program_sha256 = instantiated_program_fingerprint(program)
    composition_sha256 = composition_fingerprint(program)
    if provenance.get("program_sha256") != program_sha256:
        raise ValueError("gold provenance program_sha256 mismatch")
    if provenance.get("composition_sha256") != composition_sha256:
        raise ValueError("gold provenance composition_sha256 mismatch")
    expected_source_id = f"public_mtts:v3exp:{episode_sha256[:24]}"
    if source_task_id != expected_source_id:
        raise ValueError("source task_id does not match episode_sha256")
    episode_hash_contract = provenance.get("episode_hash_contract")
    if episode_hash_contract is not None:
        if episode_hash_contract != "exposed_role_views_v2":
            raise ValueError("unsupported episode_hash_contract")
        expected_episode_sha256 = _canonical_sha256(
            {
                "program_sha256": program_sha256,
                "composition_sha256": composition_sha256,
                "context": context,
                "answer": source_gold["gold_answer"],
                "view_sha256": provenance.get("view_sha256"),
            }
        )
        if episode_sha256 != expected_episode_sha256:
            raise ValueError("gold episode_sha256 payload mismatch")

    gold_invariant_sha256 = _gold_invariant_sha256(source_gold)

    question = render_for_arm(program, context, render_arm=render_arm)
    question_sha256 = _text_sha256(question)
    rendering_version = RENDERER_VERSIONS[render_arm]
    variant_sha256 = _canonical_sha256(
        {
            "episode_sha256": episode_sha256,
            "question_sha256": question_sha256,
            "render_arm": render_arm,
            "rendering_version": rendering_version,
            "paired_gold_sha256": gold_invariant_sha256,
        }
    )
    paired_episode_id = f"public_mtts:v3episode:{episode_sha256[:24]}"

    agent = source_agent
    agent["question"] = question

    gold = source_gold
    gold["provenance"] = {
        **gold["provenance"],
        "source_task_id": source_task_id,
        "paired_episode_id": paired_episode_id,
        "paired_gold_sha256": gold_invariant_sha256,
        "render_arm": render_arm,
        "rendering_version": rendering_version,
        "question_sha256": question_sha256,
        "task_variant_sha256": variant_sha256,
    }

    assert_agent_safe_task(agent)
    assert_gold_safe_row(gold)
    if _gold_invariant_sha256(gold) != gold_invariant_sha256:
        raise AssertionError("rendering changed hidden gold")
    return agent, gold


def materialize_render_ablation(
    agent_tasks: Sequence[Mapping[str, Any]],
    gold_rows: Sequence[Mapping[str, Any]],
    *,
    render_arms: Sequence[str],
    source_task_ids: Sequence[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    if not render_arms:
        raise ValueError("at least one render arm is required")
    if len(set(render_arms)) != len(render_arms):
        raise ValueError("render arms must be unique")

    agents_by_id = _index_rows(agent_tasks, side="agent")
    gold_by_id = _index_rows(gold_rows, side="gold")
    if not agents_by_id:
        raise ValueError("source pool must contain at least one task")
    if set(agents_by_id) != set(gold_by_id):
        raise ValueError("agent/gold source task_id sets differ")
    if source_task_ids is not None:
        if not source_task_ids:
            raise ValueError("source_task_ids must not be empty")
        if len(set(source_task_ids)) != len(source_task_ids):
            raise ValueError("source_task_ids must be unique")
        missing = sorted(set(source_task_ids) - set(agents_by_id))
        if missing:
            raise ValueError(f"unknown source_task_ids: {','.join(missing)}")
        selected = set(source_task_ids)
        agents_by_id = {
            task_id: row for task_id, row in agents_by_id.items() if task_id in selected
        }
        gold_by_id = {
            task_id: row for task_id, row in gold_by_id.items() if task_id in selected
        }

    result: dict[str, list[dict[str, Any]]] = {arm: [] for arm in render_arms}
    result.update({f"{arm}:gold": [] for arm in render_arms})
    result["rejections"] = []
    for source_task_id in sorted(agents_by_id):
        rendered: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        for render_arm in render_arms:
            try:
                rendered[render_arm] = rerender_task_pair(
                    agents_by_id[source_task_id],
                    gold_by_id[source_task_id],
                    render_arm=render_arm,
                )
            except CompactRenderError as exc:
                result["rejections"].append(
                    {
                        "source_task_id": source_task_id,
                        "render_arm": render_arm,
                        "code": exc.code,
                        "detail": exc.detail,
                    }
                )
                break
        if len(rendered) != len(render_arms):
            continue
        for render_arm, (agent, gold) in rendered.items():
            result[render_arm].append(agent)
            result[f"{render_arm}:gold"].append(gold)

    if not result[render_arms[0]]:
        raise ValueError("no source task is renderable by every requested arm")

    _assert_paired_invariants(result, render_arms=render_arms)
    return result


def write_render_ablation(
    result: Mapping[str, list[dict[str, Any]]],
    *,
    render_arms: Sequence[str],
    output_dir: Path,
    source_agent_path: Path,
    source_gold_path: Path,
    source_task_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    if not render_arms:
        raise ValueError("at least one render arm is required")
    _assert_paired_invariants(result, render_arms=render_arms)
    source_task_count = _assert_source_partition(
        result,
        render_arms=render_arms,
        source_agent_path=source_agent_path,
        source_gold_path=source_gold_path,
        source_task_ids=source_task_ids,
    )
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("output directory must be absent or empty")
    output_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}
    arm_summary: dict[str, Any] = {}
    for render_arm in render_arms:
        suffix = render_arm.lower()
        agent_path = output_dir / f"agent_tasks.{suffix}.jsonl"
        gold_path = output_dir / f"gold_key.{suffix}.jsonl"
        _write_jsonl(agent_path, result[render_arm])
        _write_jsonl(gold_path, result[f"{render_arm}:gold"])
        files[agent_path.name] = _file_sha256(agent_path)
        files[gold_path.name] = _file_sha256(gold_path)
        lengths = [len(row["question"]) for row in result[render_arm]]
        arm_summary[render_arm] = {
            "rendering_version": RENDERER_VERSIONS[render_arm],
            "task_count": len(lengths),
            "question_chars": {
                "min": min(lengths),
                "median": median(lengths),
                "max": max(lengths),
            },
        }

    rejections = result.get("rejections", [])
    if rejections:
        rejection_path = output_dir / "render_rejections.jsonl"
        _write_jsonl(rejection_path, rejections)
        files[rejection_path.name] = _file_sha256(rejection_path)
    rejection_counts: dict[str, int] = {}
    for row in rejections:
        key = f"{row['render_arm']}:{row['code']}"
        rejection_counts[key] = rejection_counts.get(key, 0) + 1

    if "T_expanded" in arm_summary:
        expanded_median = arm_summary["T_expanded"]["question_chars"]["median"]
        for render_arm, summary in arm_summary.items():
            summary["median_reduction_vs_t_expanded"] = (
                0.0
                if expanded_median == 0
                else 1.0 - summary["question_chars"]["median"] / expanded_median
            )

    manifest = {
        "artifact_kind": "generator_v3_paired_render_ablation",
        "status": "paired_rendering_only_no_new_gold_or_hardness_claim",
        "gold_validity": "inherited_from_source_not_revalidated",
        "task_identity_shared_across_arms": True,
        "arms_must_run_as_separate_pools": True,
        "source": {
            "agent_tasks_sha256": _file_sha256(source_agent_path),
            "gold_key_sha256": _file_sha256(source_gold_path),
            "selected_agent_tasks_sha256": _rows_sha256(
                result[render_arms[0]], exclude_keys={"question"}
            ),
            "selected_gold_invariants_sha256": _canonical_sha256(
                [
                    _gold_invariant_sha256(row)
                    for row in result[f"{render_arms[0]}:gold"]
                ]
            ),
        },
        "selected_task_ids": [row["task_id"] for row in result[render_arms[0]]],
        "render_arms": arm_summary,
        "source_task_count": source_task_count,
        "paired_task_count": len(result[render_arms[0]]),
        "rejected_source_task_count": len(rejections),
        "rejection_counts": rejection_counts,
        "paired_gold_parity": True,
        "files": files,
    }
    manifest_path = output_dir / "render_ablation_manifest.json"
    _write_json(manifest_path, manifest)
    return manifest


def _assert_paired_invariants(
    result: Mapping[str, list[dict[str, Any]]], *, render_arms: Sequence[str]
) -> None:
    expected_episode_ids: list[str] | None = None
    expected_task_ids: list[str] | None = None
    expected_agent_payloads: list[dict[str, Any]] | None = None
    expected_base_provenance: list[dict[str, Any]] | None = None
    expected_gold_hashes: list[str] | None = None
    for render_arm in render_arms:
        if render_arm not in RENDERER_VERSIONS:
            raise AssertionError(f"unknown render arm: {render_arm}")
        if render_arm not in result or f"{render_arm}:gold" not in result:
            raise AssertionError(f"missing rows for {render_arm}")
        agents = result[render_arm]
        gold_rows = result[f"{render_arm}:gold"]
        if len(agents) != len(gold_rows):
            raise AssertionError(f"agent/gold count mismatch for {render_arm}")
        episode_ids: list[str] = []
        base_provenance: list[dict[str, Any]] = []
        gold_hashes: list[str] = []
        for agent, gold in zip(agents, gold_rows, strict=True):
            _assert_rendered_pair_integrity(agent, gold, render_arm=render_arm)
            provenance = gold["provenance"]
            episode_ids.append(provenance["paired_episode_id"])
            base_provenance.append(
                {
                    key: value
                    for key, value in provenance.items()
                    if key not in _PAIR_RENDER_METADATA_KEYS
                }
            )
            gold_hashes.append(_gold_invariant_sha256(gold))
        if expected_episode_ids is None:
            expected_episode_ids = episode_ids
        elif episode_ids != expected_episode_ids:
            raise AssertionError("paired episode order differs across render arms")
        task_ids = [row["task_id"] for row in agents]
        if len(task_ids) != len(set(task_ids)):
            raise AssertionError(f"duplicate task_id within {render_arm}")
        if expected_task_ids is None:
            expected_task_ids = task_ids
        elif task_ids != expected_task_ids:
            raise AssertionError("task identity differs across render arms")
        agent_payloads = [
            {key: value for key, value in row.items() if key != "question"}
            for row in agents
        ]
        if expected_agent_payloads is None:
            expected_agent_payloads = agent_payloads
        elif agent_payloads != expected_agent_payloads:
            raise AssertionError(
                "agent-visible fields other than question differ across arms"
            )
        if expected_base_provenance is None:
            expected_base_provenance = base_provenance
        elif base_provenance != expected_base_provenance:
            raise AssertionError("base gold provenance differs across render arms")
        if expected_gold_hashes is None:
            expected_gold_hashes = gold_hashes
        elif gold_hashes != expected_gold_hashes:
            raise AssertionError("actual hidden gold differs across render arms")

    for index in range(len(expected_episode_ids or [])):
        variant_hashes = {
            result[f"{arm}:gold"][index]["provenance"]["task_variant_sha256"]
            for arm in render_arms
        }
        if len(variant_hashes) != len(render_arms):
            raise AssertionError("task variant identity collides across render arms")

    rejections = result.get("rejections", [])
    if not isinstance(rejections, list):
        raise AssertionError("rejections must be a list")
    emitted_task_ids = set(expected_task_ids or [])
    rejected_task_ids: set[str] = set()
    for rejection in rejections:
        if not isinstance(rejection, dict):
            raise AssertionError("each rejection must be an object")
        source_task_id = rejection.get("source_task_id")
        if not isinstance(source_task_id, str) or not source_task_id:
            raise AssertionError("rejection source_task_id must be a non-empty string")
        if source_task_id in rejected_task_ids:
            raise AssertionError("duplicate rejected source_task_id")
        if source_task_id in emitted_task_ids:
            raise AssertionError("rejected source task was emitted in a render arm")
        if rejection.get("render_arm") not in render_arms:
            raise AssertionError("rejection references an unrequested render arm")
        if not isinstance(rejection.get("code"), str) or not rejection["code"]:
            raise AssertionError("rejection code must be a non-empty string")
        rejected_task_ids.add(source_task_id)


def _assert_rendered_pair_integrity(
    agent: Mapping[str, Any],
    gold: Mapping[str, Any],
    *,
    render_arm: str,
) -> None:
    assert_agent_safe_task(dict(agent))
    assert_gold_safe_row(dict(gold))
    if agent.get("task_id") != gold.get("task_id"):
        raise AssertionError(f"task_id mismatch for {render_arm}")
    question = agent.get("question")
    if not isinstance(question, str):
        raise AssertionError(f"question must be a string for {render_arm}")
    provenance = gold.get("provenance")
    gold_program = gold.get("gold_program")
    if not isinstance(provenance, dict) or not isinstance(gold_program, dict):
        raise AssertionError(
            f"missing paired provenance or gold program for {render_arm}"
        )
    if provenance.get("render_arm") != render_arm:
        raise AssertionError(f"render_arm metadata mismatch for {render_arm}")
    rendering_version = RENDERER_VERSIONS[render_arm]
    if provenance.get("rendering_version") != rendering_version:
        raise AssertionError(f"rendering_version mismatch for {render_arm}")

    program_payload = gold_program.get("task_program_ir")
    context = gold_program.get("context")
    if not isinstance(program_payload, dict) or not isinstance(context, dict):
        raise AssertionError(f"invalid gold program payload for {render_arm}")
    program = TaskProgramIR.from_dict(program_payload)
    input_context = agent.get("input_context")
    if not isinstance(input_context, dict) or input_context.get("context") != context:
        raise AssertionError(f"agent context mismatch for {render_arm}")
    if agent.get("input_files") != gold.get("gold_evidence"):
        raise AssertionError(f"input/evidence mismatch for {render_arm}")
    if agent.get("expected_output_schema") != answer_output_schema(
        program.answer_fields
    ):
        raise AssertionError(f"output schema mismatch for {render_arm}")
    answer_names = {binding.name for binding in program.answer_fields}
    scoring = gold.get("scoring")
    scoring_fields = scoring.get("fields") if isinstance(scoring, dict) else None
    if (
        not isinstance(gold.get("gold_answer"), dict)
        or set(gold["gold_answer"]) != answer_names
    ):
        raise AssertionError(f"gold answer fields mismatch for {render_arm}")
    if not isinstance(scoring_fields, dict) or set(scoring_fields) != answer_names:
        raise AssertionError(f"scoring fields mismatch for {render_arm}")

    program_sha256 = instantiated_program_fingerprint(program)
    composition_sha256 = composition_fingerprint(program)
    if provenance.get("program_sha256") != program_sha256:
        raise AssertionError(f"program_sha256 mismatch for {render_arm}")
    if provenance.get("composition_sha256") != composition_sha256:
        raise AssertionError(f"composition_sha256 mismatch for {render_arm}")
    expected_question = render_for_arm(program, context, render_arm=render_arm)
    if question != expected_question:
        raise AssertionError(f"question is not canonical for {render_arm}")
    question_sha256 = _text_sha256(question)
    if provenance.get("question_sha256") != question_sha256:
        raise AssertionError(f"question_sha256 mismatch for {render_arm}")

    paired_gold_sha256 = _gold_invariant_sha256(gold)
    if provenance.get("paired_gold_sha256") != paired_gold_sha256:
        raise AssertionError(f"paired_gold_sha256 mismatch for {render_arm}")
    episode_sha256 = provenance.get("episode_sha256")
    if not _is_sha256(episode_sha256):
        raise AssertionError(f"invalid episode_sha256 for {render_arm}")
    expected_source_id = f"public_mtts:v3exp:{episode_sha256[:24]}"
    if agent.get("task_id") != expected_source_id:
        raise AssertionError(f"task_id does not match episode_sha256 for {render_arm}")
    episode_hash_contract = provenance.get("episode_hash_contract")
    if episode_hash_contract is not None:
        if episode_hash_contract != "exposed_role_views_v2":
            raise AssertionError(f"unsupported episode hash contract for {render_arm}")
        expected_episode_sha256 = _canonical_sha256(
            {
                "program_sha256": program_sha256,
                "composition_sha256": composition_sha256,
                "context": context,
                "answer": gold["gold_answer"],
                "view_sha256": provenance.get("view_sha256"),
            }
        )
        if episode_sha256 != expected_episode_sha256:
            raise AssertionError(f"episode_sha256 payload mismatch for {render_arm}")
    expected_episode_id = f"public_mtts:v3episode:{episode_sha256[:24]}"
    if provenance.get("paired_episode_id") != expected_episode_id:
        raise AssertionError(f"paired_episode_id mismatch for {render_arm}")
    if provenance.get("source_task_id") != agent.get("task_id"):
        raise AssertionError(f"source_task_id mismatch for {render_arm}")
    expected_variant_sha256 = _canonical_sha256(
        {
            "episode_sha256": episode_sha256,
            "question_sha256": question_sha256,
            "render_arm": render_arm,
            "rendering_version": rendering_version,
            "paired_gold_sha256": paired_gold_sha256,
        }
    )
    if provenance.get("task_variant_sha256") != expected_variant_sha256:
        raise AssertionError(f"task_variant_sha256 mismatch for {render_arm}")


def _assert_source_partition(
    result: Mapping[str, list[dict[str, Any]]],
    *,
    render_arms: Sequence[str],
    source_agent_path: Path,
    source_gold_path: Path,
    source_task_ids: Sequence[str] | None,
) -> int:
    source_agents = _index_rows(_read_jsonl(source_agent_path), side="agent")
    source_gold = _index_rows(_read_jsonl(source_gold_path), side="gold")
    if source_task_ids is not None:
        selected = set(source_task_ids)
        if len(selected) != len(source_task_ids):
            raise AssertionError("source_task_ids must be unique")
        if not selected <= set(source_agents) or not selected <= set(source_gold):
            raise AssertionError("source_task_ids are not present in both source files")
        source_agents = {
            task_id: row for task_id, row in source_agents.items() if task_id in selected
        }
        source_gold = {
            task_id: row for task_id, row in source_gold.items() if task_id in selected
        }
    source_ids = set(source_agents)
    if source_ids != set(source_gold):
        raise AssertionError("source agent/gold task_id sets differ")

    emitted_ids = {row["task_id"] for row in result[render_arms[0]]}
    rejected_ids = {row["source_task_id"] for row in result.get("rejections", [])}
    if emitted_ids & rejected_ids:
        raise AssertionError("emitted and rejected source task ids overlap")
    if emitted_ids | rejected_ids != source_ids:
        raise AssertionError("emitted/rejected task ids do not partition source tasks")

    source_agent_payloads = {
        task_id: {key: value for key, value in row.items() if key != "question"}
        for task_id, row in source_agents.items()
    }
    for render_arm in render_arms:
        rendered_agents = _index_rows(result[render_arm], side="agent")
        rendered_gold = _index_rows(result[f"{render_arm}:gold"], side="gold")
        if set(rendered_agents) != emitted_ids or set(rendered_gold) != emitted_ids:
            raise AssertionError(f"rendered task ids differ for {render_arm}")
        for task_id in emitted_ids:
            rendered_agent_payload = {
                key: value
                for key, value in rendered_agents[task_id].items()
                if key != "question"
            }
            if rendered_agent_payload != source_agent_payloads[task_id]:
                raise AssertionError(
                    f"rendered agent payload differs from source for {render_arm}"
                )
            rendered_gold_row = rendered_gold[task_id]
            source_gold_row = source_gold[task_id]
            if _gold_invariant_sha256(rendered_gold_row) != _gold_invariant_sha256(
                source_gold_row
            ):
                raise AssertionError(
                    f"rendered hidden gold differs from source for {render_arm}"
                )
            rendered_base_provenance = {
                key: value
                for key, value in rendered_gold_row["provenance"].items()
                if key not in _PAIR_RENDER_METADATA_KEYS
            }
            if rendered_base_provenance != source_gold_row["provenance"]:
                raise AssertionError(
                    f"rendered provenance differs from source for {render_arm}"
                )
    return len(source_ids)


def _index_rows(
    rows: Sequence[Mapping[str, Any]], *, side: str
) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        copied = deepcopy(dict(row))
        if side == "agent":
            assert_agent_safe_task(copied)
        else:
            assert_gold_safe_row(copied)
        task_id = copied["task_id"]
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = copied
    return indexed


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _gold_invariant_sha256(gold: Mapping[str, Any]) -> str:
    return _canonical_sha256(
        {
            "gold_answer": gold["gold_answer"],
            "gold_evidence": gold["gold_evidence"],
            "gold_program": gold["gold_program"],
            "validation": gold["validation"],
            "scoring": gold["scoring"],
        }
    )


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _text_sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _rows_sha256(
    rows: Sequence[Mapping[str, Any]], *, exclude_keys: set[str] | None = None
) -> str:
    excluded = exclude_keys or set()
    content = "".join(
        json.dumps(
            {key: value for key, value in row.items() if key not in excluded},
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
        for row in rows
    )
    return _text_sha256(content)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            payload = json.loads(line, parse_constant=_reject_json_constant)
            if not isinstance(payload, dict):
                raise ValueError(f"{path}:{line_number} must contain a JSON object")
            rows.append(payload)
    return rows


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    content = "".join(
        json.dumps(
            row,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
        for row in rows
    )
    path.write_text(content, encoding="utf-8")


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant is forbidden: {value}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Materialize paired Generator v3 task-rendering arms without changing gold."
    )
    parser.add_argument("--agent-tasks", type=Path, required=True)
    parser.add_argument("--gold-key", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--render-arm",
        action="append",
        choices=sorted(RENDERER_VERSIONS),
        dest="render_arms",
        required=True,
    )
    parser.add_argument(
        "--task-id",
        action="append",
        dest="source_task_ids",
        help="Materialize only this source task ID; repeat to freeze a paired slice.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    agent_tasks = _read_jsonl(args.agent_tasks)
    gold_rows = _read_jsonl(args.gold_key)
    result = materialize_render_ablation(
        agent_tasks,
        gold_rows,
        render_arms=args.render_arms,
        source_task_ids=args.source_task_ids,
    )
    manifest = write_render_ablation(
        result,
        render_arms=args.render_arms,
        output_dir=args.output_dir,
        source_agent_path=args.agent_tasks,
        source_gold_path=args.gold_key,
        source_task_ids=args.source_task_ids,
    )
    print(json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "RENDERER_VERSIONS",
    "materialize_render_ablation",
    "render_for_arm",
    "rerender_task_pair",
    "write_render_ablation",
]
