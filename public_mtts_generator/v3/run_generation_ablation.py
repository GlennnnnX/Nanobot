from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .fingerprints import composition_fingerprint, instantiated_program_fingerprint
from .fixtures import manual_recruit_holiday_cascade_program
from .llm.client import (
    OpenAICompatibleStructuredClient,
    StructuredCall,
    StructuredCallError,
)
from .llm.codex_client import CodexSubscriptionStructuredClient
from .llm.prompts import critic_messages, proposer_messages, repair_messages
from .llm.schema import critic_tool_schema, task_program_tool_schema
from .models import ProgramValidationError, TaskProgramIR
from .profiles import build_recruit_dataset_profile, build_recruit_llm_profile
from .render import materialize_episode_rows
from .semantics import SemanticValidationError, validate_executable_program
from .source_views import prepare_recruit_analysis_views, source_paths_from_view_manifest
from .validate import ValidatedEpisode, find_valid_episodes


RUN_PROTOCOL = "generator_v3_llm_acquisition_v2"
StructuredClient = OpenAICompatibleStructuredClient | CodexSubscriptionStructuredClient


def run_smoke(args: argparse.Namespace) -> dict[str, Any]:
    dirty_status = _git_value(["status", "--short"])
    if dirty_status:
        raise RuntimeError(
            "Generator v3 measured smoke requires a clean git worktree"
        )
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_dir = output_dir / "program_artifacts"
    artifact_dir.mkdir(exist_ok=True)
    profile = build_recruit_dataset_profile(
        args.source_root.resolve(),
        source_manifest_path=(
            args.source_manifest.resolve() if args.source_manifest else None
        ),
    )
    view_root = output_dir / "inputs" / "recruit"
    view_manifest = prepare_recruit_analysis_views(
        args.source_root.resolve(), view_root
    )
    source_paths = source_paths_from_view_manifest(view_root)
    llm_profile = build_recruit_llm_profile(
        profile,
        source_paths,
        view_manifest=view_manifest,
    )
    client = _build_structured_client(args)
    relative_source_paths = {
        role: str(path.relative_to(output_dir)) for role, path in source_paths.items()
    }

    manifest_path = output_dir / "generation_manifest.json"
    manifest = _initial_manifest(
        args,
        profile,
        llm_profile,
        view_manifest,
        client=client,
    )
    if manifest_path.exists():
        existing = _read_json(manifest_path)
        _assert_resume_compatible(existing, manifest)
        if existing.get("run_status") == "completed":
            return _verify_completed_run(output_dir, existing)
        manifest = existing
    else:
        _write_json(manifest_path, manifest)
    _write_json(output_dir / "dataset_profile.json", profile)
    _write_json(output_dir / "llm_profile.json", llm_profile)

    control_program = manual_recruit_holiday_cascade_program()
    validation_cache: dict[
        str, tuple[list[ValidatedEpisode], list[dict[str, Any]]]
    ] = {}
    control_episodes, control_rejections = _find_valid_episodes_cached(
        control_program,
        profile["contexts"],
        source_paths,
        episode_limit=2,
        cache=validation_cache,
    )
    _write_json(
        artifact_dir / "control_manual_pipeline.json",
        _branch_artifact(
            control_program,
            [],
            control_episodes,
            control_rejections,
            arm="C3_manual_pipeline_control",
            slot=-1,
            required_episode_count=2,
        ),
    )
    if len(control_episodes) < 2:
        raise RuntimeError("manual pipeline control did not yield two valid episodes")
    control_agent_rows: list[dict[str, Any]] = []
    control_gold_rows: list[dict[str, Any]] = []
    for episode in control_episodes:
        agent, gold = materialize_episode_rows(
            control_program,
            episode,
            relative_source_paths=relative_source_paths,
            view_manifest=view_manifest,
            arm="C3_manual_pipeline_control",
            proposal_slot=-1,
        )
        control_agent_rows.append(agent)
        control_gold_rows.append(gold)
    _write_jsonl(output_dir / "control_agent_tasks.jsonl", control_agent_rows)
    _write_jsonl(output_dir / "control_gold_key.jsonl", control_gold_rows)

    slots: list[dict[str, Any]] = []
    agent_rows: list[dict[str, Any]] = []
    gold_rows: list[dict[str, Any]] = []
    seen_task_ids: set[str] = set()
    for batch_index in range(args.proposal_count):
        slot = args.proposal_slot_offset + batch_index
        try:
            slot_record, slot_episodes = _run_slot(
                slot=slot,
                profile=profile,
                llm_profile=llm_profile,
                client=client,
                artifact_dir=artifact_dir,
                calls_path=output_dir / "llm_calls.jsonl",
                source_paths=source_paths,
                episode_limit=args.episodes_per_program,
                max_repair_rounds=args.max_repair_rounds,
                validation_cache=validation_cache,
            )
        except StructuredCallError as exc:
            slot_record = _provider_failure_slot(
                slot=slot,
                error=exc,
                artifact_dir=artifact_dir,
                profile=profile,
                source_paths=source_paths,
                episode_limit=args.episodes_per_program,
                validation_cache=validation_cache,
            )
            _write_json(artifact_dir / f"slot_{slot:02d}.json", slot_record)
            slot_episodes = []
        slots.append(slot_record)
        print(
            f"slot {batch_index + 1}/{args.proposal_count} (absolute={slot}): "
            f"l0={slot_record['l0']['status']} "
            f"critic={slot_record.get('critic', {}).get('decision', 'missing')} "
            f"l1={slot_record['l1']['status']} "
            f"episodes={len(slot_record['l1'].get('accepted_contexts', []))}",
            flush=True,
        )
        if slot_record.get("stop_current_run_after_provider_failure"):
            break
        program_payload = slot_record.get("l1", {}).get("program")
        if program_payload is None:
            continue
        program, errors = _parse_program(program_payload)
        if program is None or errors:
            continue
        for episode in slot_episodes:
            agent, gold = materialize_episode_rows(
                program,
                episode,
                relative_source_paths=relative_source_paths,
                view_manifest=view_manifest,
                arm="L1_llm_critics_repair",
                proposal_slot=slot,
            )
            if agent["task_id"] in seen_task_ids:
                continue
            seen_task_ids.add(agent["task_id"])
            agent_rows.append(agent)
            gold_rows.append(gold)
    _write_jsonl(output_dir / "agent_tasks.jsonl", agent_rows)
    _write_jsonl(output_dir / "gold_key.jsonl", gold_rows)
    summary = _summarize(slots, agent_rows, control_episodes)
    _write_json(output_dir / "generation_summary.json", summary)
    if summary["provider_failure_programs"] == 0:
        manifest["run_status"] = "completed"
        manifest["completed_at_unix"] = time.time()
    else:
        manifest["run_status"] = "retryable_provider_failure"
        manifest.pop("completed_at_unix", None)
    manifest["summary_sha256"] = _sha256_json(summary)
    manifest["agent_tasks_sha256"] = _sha256_file(output_dir / "agent_tasks.jsonl")
    manifest["gold_key_sha256"] = _sha256_file(output_dir / "gold_key.jsonl")
    manifest["control_agent_tasks_sha256"] = _sha256_file(
        output_dir / "control_agent_tasks.jsonl"
    )
    manifest["control_gold_key_sha256"] = _sha256_file(
        output_dir / "control_gold_key.jsonl"
    )
    manifest["dataset_profile_file_sha256"] = _sha256_file(
        output_dir / "dataset_profile.json"
    )
    manifest["llm_profile_file_sha256"] = _sha256_file(
        output_dir / "llm_profile.json"
    )
    calls_path = output_dir / "llm_calls.jsonl"
    manifest["llm_calls_sha256"] = (
        _sha256_file(calls_path) if calls_path.exists() else None
    )
    artifact_hashes = {
        path.name: _sha256_file(path)
        for path in sorted(artifact_dir.glob("*.json"))
    }
    manifest["program_artifact_hashes"] = artifact_hashes
    manifest["program_artifacts_sha256"] = _sha256_json(artifact_hashes)
    manifest["result_interpretation"] = {
        "hardness_attempts": 1,
        "label": "screened_hardness",
        "stable_hard_claim_allowed": False,
    }
    _write_json(manifest_path, manifest)
    return summary


def _run_slot(
    *,
    slot: int,
    profile: dict[str, Any],
    llm_profile: dict[str, Any],
    client: StructuredClient,
    artifact_dir: Path,
    calls_path: Path,
    source_paths: dict[str, Path],
    episode_limit: int,
    max_repair_rounds: int,
    validation_cache: dict[
        str, tuple[list[ValidatedEpisode], list[dict[str, Any]]]
    ],
) -> tuple[dict[str, Any], list[ValidatedEpisode]]:
    slot_path = artifact_dir / f"slot_{slot:02d}.json"
    if slot_path.exists():
        cached = _read_json(slot_path)
        cached_status = cached.get("l1", {}).get("status")
        if cached_status != "provider_failure":
            if cached_status != "provisional_verified":
                return cached, []
            payload = cached.get("l1", {}).get("program")
            program, errors = _parse_program(payload) if isinstance(payload, dict) else (None, [])
            episodes = (
                _episodes_from_artifact(
                    cached.get("l1", {}),
                    program,
                    source_paths,
                    validation_cache,
                    required_count=episode_limit,
                )
                if program is not None and not errors
                else []
            )
            return cached, episodes

    proposal_payload_path = artifact_dir / f"slot_{slot:02d}_proposal.json"
    if proposal_payload_path.exists():
        raw_payload = _read_json(proposal_payload_path)
    else:
        proposal_messages_payload = proposer_messages(llm_profile, slot)
        proposal_call = client.call(
            messages=proposal_messages_payload,
            function_name="submit_task_program",
            function_description="Submit one closed Generator v3 TaskProgramIR.",
            parameters_schema=task_program_tool_schema(),
            temperature=0.2,
            max_tokens=6000,
        )
        _append_call(
            calls_path,
            proposal_call,
            kind="proposal",
            slot=slot,
            messages=proposal_messages_payload,
            parent_sha256=None,
        )
        raw_payload = proposal_call.arguments
        _write_json(proposal_payload_path, raw_payload)
    raw_program, raw_errors = _parse_program(raw_payload)
    l0_episodes: list[ValidatedEpisode] = []
    l0_rejections: list[dict[str, Any]] = []
    if raw_program is not None and not raw_errors:
        l0_episodes, l0_rejections = _find_valid_episodes_cached(
            raw_program,
            profile["contexts"],
            source_paths,
            episode_limit=episode_limit,
            cache=validation_cache,
        )
    l0 = _branch_artifact(
        raw_program,
        raw_errors,
        l0_episodes,
        l0_rejections,
        arm="L0_llm_ir_raw",
        slot=slot,
        required_episode_count=episode_limit,
        raw_payload=raw_payload,
    )

    critic_payload_path = artifact_dir / f"slot_{slot:02d}_critic.json"
    if critic_payload_path.exists():
        critic = _read_json(critic_payload_path)
    else:
        critic_prompt = critic_messages(
            raw_payload,
            llm_profile=llm_profile,
            local_errors=raw_errors,
            slot=slot,
        )
        critic_call = client.call(
            messages=critic_prompt,
            function_name="submit_critic_findings",
            function_description="Submit semantic, shortcut, and verification findings for one proposal.",
            parameters_schema=critic_tool_schema(),
            temperature=0.0,
            max_tokens=2400,
        )
        _append_call(
            calls_path,
            critic_call,
            kind="critic",
            slot=slot,
            messages=critic_prompt,
            parent_sha256=_sha256_json(raw_payload),
        )
        critic = critic_call.arguments
        _write_json(critic_payload_path, critic)

    critic, critic_contract_errors = _validate_critic_payload(critic, raw_payload)

    current_payload = raw_payload
    current_program = raw_program
    current_errors = list(raw_errors)
    repair_history: list[dict[str, Any]] = []
    critic_requires_repair = critic.get("decision") != "accept"
    needs_repair = bool(current_errors) or critic_requires_repair
    repair_round = 0
    while repair_round < max_repair_rounds:
        execution_rejections: list[dict[str, Any]] = []
        accepted: list[ValidatedEpisode] = []
        if current_program is not None and not current_errors:
            accepted, execution_rejections = _find_valid_episodes_cached(
                current_program,
                profile["contexts"],
                source_paths,
                episode_limit=episode_limit,
                cache=validation_cache,
            )
            if len(accepted) >= episode_limit and not (
                critic_requires_repair and repair_round == 0
            ):
                break
            if len(accepted) < episode_limit:
                current_errors = _execution_error_codes(execution_rejections)
                needs_repair = True
        if not needs_repair:
            break
        repair_round += 1
        repair_payload_path = artifact_dir / f"slot_{slot:02d}_repair_{repair_round}.json"
        if repair_payload_path.exists():
            current_payload = _read_json(repair_payload_path)
            current_program, current_errors = _parse_program(current_payload)
            repair_history.append(
                {
                    "round": repair_round,
                    "payload_sha256": _sha256_json(current_payload),
                    "local_errors": current_errors,
                    "resumed": True,
                }
            )
            needs_repair = bool(current_errors)
            continue
        prompt = repair_messages(
            current_payload,
            llm_profile=llm_profile,
            slot=slot,
            local_errors=current_errors,
            critic=critic,
        )
        call = client.call(
            messages=prompt,
            function_name="submit_repaired_task_program",
            function_description="Submit one complete repaired Generator v3 TaskProgramIR.",
            parameters_schema=task_program_tool_schema(),
            temperature=0.1,
            max_tokens=6000,
        )
        _append_call(
            calls_path,
            call,
            kind=f"repair_{repair_round}",
            slot=slot,
            messages=prompt,
            parent_sha256=_sha256_json(current_payload),
        )
        current_payload = call.arguments
        _write_json(repair_payload_path, current_payload)
        current_program, current_errors = _parse_program(current_payload)
        repair_history.append(
            {
                "round": repair_round,
                "payload_sha256": _sha256_json(current_payload),
                "local_errors": current_errors,
            }
        )
        needs_repair = bool(current_errors)

    l1_episodes: list[ValidatedEpisode] = []
    l1_rejections: list[dict[str, Any]] = []
    if current_program is not None and not current_errors:
        l1_episodes, l1_rejections = _find_valid_episodes_cached(
            current_program,
            profile["contexts"],
            source_paths,
            episode_limit=episode_limit,
            cache=validation_cache,
        )
        if len(l1_episodes) < episode_limit:
            current_errors = _execution_error_codes(l1_rejections)
    l1 = _branch_artifact(
        current_program,
        current_errors,
        l1_episodes,
        l1_rejections,
        arm="L1_llm_critics_repair",
        slot=slot,
        required_episode_count=episode_limit,
        raw_payload=current_payload,
    )
    record = {
        "proposal_slot": slot,
        "l0": l0,
        "critic": critic,
        "critic_contract_errors": critic_contract_errors,
        "repair_history": repair_history,
        "l1": l1,
    }
    _write_json(slot_path, record)
    return (
        record,
        l1_episodes if l1["status"] == "provisional_verified" else [],
    )


def _parse_program(payload: dict[str, Any]) -> tuple[TaskProgramIR | None, list[str]]:
    try:
        program = TaskProgramIR.from_dict(payload)
        validate_executable_program(program, require_frozen_context=True)
        return program, []
    except (ProgramValidationError, SemanticValidationError) as exc:
        return None, list(exc.errors)
    except (KeyError, TypeError, ValueError) as exc:
        return None, [f"{type(exc).__name__}:{str(exc)[:1000]}"]


def _branch_artifact(
    program: TaskProgramIR | None,
    errors: list[str],
    episodes: list[ValidatedEpisode],
    rejections: list[dict[str, Any]],
    *,
    arm: str,
    slot: int,
    required_episode_count: int,
    raw_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = program.to_dict() if program is not None else raw_payload
    artifact: dict[str, Any] = {
        "arm": arm,
        "proposal_slot": slot,
        "status": (
            "provisional_verified"
            if len(episodes) >= required_episode_count
            else "rejected"
        ),
        "validation_level": (
            "dual_backend_node_agreement_plus_order_metamorphic_plus_source_deletion_answer_change_or_rejection"
            if len(episodes) >= required_episode_count
            else "rejected_before_provisional_verification"
        ),
        "program": payload,
        "local_errors": errors,
        "accepted_contexts": [episode.context for episode in episodes],
        "context_rejections": rejections,
    }
    if program is not None:
        artifact["program_sha256"] = instantiated_program_fingerprint(program)
        artifact["composition_sha256"] = composition_fingerprint(program)
    if episodes:
        artifact["episode_validation"] = [
            {
                "context": episode.context,
                "answer": episode.result.answer,
                "checkpoints": episode.result.checkpoints,
                "candidate_count": episode.result.candidate_count,
                "node_relation_hashes": episode.result.relation_hashes,
                "metamorphic_variants": list(episode.metamorphic_variants),
                "necessity_checks": list(episode.necessity_checks),
            }
            for episode in episodes
        ]
    return artifact


def _provider_failure_slot(
    *,
    slot: int,
    error: StructuredCallError,
    artifact_dir: Path,
    profile: dict[str, Any],
    source_paths: dict[str, Path],
    episode_limit: int,
    validation_cache: dict[
        str, tuple[list[ValidatedEpisode], list[dict[str, Any]]]
    ],
) -> dict[str, Any]:
    proposal_path = artifact_dir / f"slot_{slot:02d}_proposal.json"
    critic_path = artifact_dir / f"slot_{slot:02d}_critic.json"
    failure_phase = (
        "proposal"
        if not proposal_path.exists()
        else "critic"
        if not critic_path.exists()
        else "repair"
    )
    error_text = str(error)[:1000]
    raw_payload = _read_json(proposal_path) if proposal_path.exists() else None
    raw_program: TaskProgramIR | None = None
    raw_errors = [f"provider_failure:{str(error)[:1000]}"]
    episodes: list[ValidatedEpisode] = []
    rejections: list[dict[str, Any]] = []
    if raw_payload is not None:
        raw_program, parse_errors = _parse_program(raw_payload)
        raw_errors = parse_errors
        if raw_program is not None and not raw_errors:
            episodes, rejections = _find_valid_episodes_cached(
                raw_program,
                profile["contexts"],
                source_paths,
                episode_limit=episode_limit,
                cache=validation_cache,
            )
    if raw_payload is None:
        l0 = {
            "arm": "L0_llm_ir_raw",
            "proposal_slot": slot,
            "status": "provider_failure",
            "validation_level": "not_run",
            "program": None,
            "local_errors": [f"provider_failure:{failure_phase}:{error_text}"],
            "accepted_contexts": [],
            "context_rejections": [],
        }
    else:
        l0 = _branch_artifact(
            raw_program,
            raw_errors,
            episodes,
            rejections,
            arm="L0_llm_ir_raw",
            slot=slot,
            required_episode_count=episode_limit,
            raw_payload=raw_payload,
        )
    return {
        "proposal_slot": slot,
        "provider_failure_phase": failure_phase,
        "stop_current_run_after_provider_failure": "AccountQuotaExceeded" in error_text,
        "l0": l0,
        "critic": {"decision": "missing", "findings": []},
        "repair_history": [],
        "l1": {
            "arm": "L1_llm_critics_repair",
            "proposal_slot": slot,
            "status": "provider_failure",
            "validation_level": "not_run",
            "program": None,
            "local_errors": [
                f"provider_failure:{failure_phase}:{error_text}"
            ],
            "accepted_contexts": [],
            "context_rejections": [],
        },
    }


def _episodes_from_artifact(
    artifact: dict[str, Any],
    program: TaskProgramIR,
    source_paths: dict[str, Path],
    validation_cache: dict[
        str, tuple[list[ValidatedEpisode], list[dict[str, Any]]]
    ],
    *,
    required_count: int,
) -> list[ValidatedEpisode]:
    # Re-execute instead of trusting serialized answers when materializing gold.
    serialized_contexts = artifact.get("accepted_contexts", [])
    serialized_validation = artifact.get("episode_validation", [])
    if (
        not isinstance(serialized_contexts, list)
        or not isinstance(serialized_validation, list)
        or len(serialized_contexts) != required_count
        or len(serialized_validation) != required_count
    ):
        raise RuntimeError("resume_episode_count_drift")
    observed_program_hash = instantiated_program_fingerprint(program)
    if artifact.get("program_sha256") != observed_program_hash:
        raise RuntimeError("resume_program_fingerprint_drift")
    accepted, _ = _find_valid_episodes_cached(
        program,
        serialized_contexts,
        source_paths,
        episode_limit=required_count,
        cache=validation_cache,
    )
    if len(accepted) != required_count:
        raise RuntimeError("resume_episode_revalidation_failed")
    expected_by_context = {
        _json(item["context"]): item for item in serialized_validation
    }
    serialized_context_keys = {_json(item) for item in serialized_contexts}
    if (
        len(expected_by_context) != required_count
        or len(serialized_context_keys) != required_count
        or set(expected_by_context) != serialized_context_keys
    ):
        raise RuntimeError("resume_episode_context_drift")
    for episode in accepted:
        expected = expected_by_context.get(_json(episode.context))
        if expected is None:
            raise RuntimeError("resume_episode_context_drift")
        if (
            expected.get("answer") != episode.result.answer
            or expected.get("checkpoints") != episode.result.checkpoints
            or expected.get("candidate_count") != episode.result.candidate_count
            or expected.get("node_relation_hashes") != episode.result.relation_hashes
        ):
            raise RuntimeError("resume_episode_gold_drift")
    return accepted


def _find_valid_episodes_cached(
    program: TaskProgramIR,
    contexts: list[dict[str, Any]],
    source_paths: dict[str, Path],
    *,
    episode_limit: int,
    cache: dict[str, tuple[list[ValidatedEpisode], list[dict[str, Any]]]],
) -> tuple[list[ValidatedEpisode], list[dict[str, Any]]]:
    key = _sha256_json(
        {
            "program": program.to_dict(),
            "contexts": contexts,
            "source_paths": {role: str(path.resolve()) for role, path in source_paths.items()},
            "episode_limit": episode_limit,
        }
    )
    if key not in cache:
        cache[key] = find_valid_episodes(
            program,
            contexts,
            source_paths,
            episode_limit=episode_limit,
        )
    return cache[key]


def _validate_critic_payload(
    payload: dict[str, Any], proposal: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    expected_id = str(proposal.get("program_id", ""))
    errors: list[str] = []
    if not isinstance(payload, dict):
        payload = {}
        errors.append("critic_not_object")
    unexpected_top_keys = set(payload) - {"proposal_id", "decision", "findings"}
    if unexpected_top_keys:
        errors.append("critic_unexpected_top_level_keys")
    if payload.get("proposal_id") != expected_id:
        errors.append("critic_proposal_id_mismatch")
    decision = payload.get("decision")
    if decision not in {"accept", "repair", "reject"}:
        errors.append("critic_invalid_decision")
    raw_findings = payload.get("findings")
    if not isinstance(raw_findings, list):
        raw_findings = []
        errors.append("critic_findings_not_array")
    valid_findings: list[dict[str, Any]] = []
    roles: set[str] = set()
    has_error = False
    for index, finding in enumerate(raw_findings):
        if not isinstance(finding, dict):
            errors.append(f"critic_finding_{index}_not_object")
            continue
        role = finding.get("critic_role")
        severity = finding.get("severity")
        unexpected_keys = set(finding) - {
            "critic_role",
            "code",
            "node_id",
            "severity",
            "message",
        }
        if unexpected_keys:
            errors.append(f"critic_finding_{index}_unexpected_keys")
            continue
        if role not in {"semantic", "shortcut", "verification"}:
            errors.append(f"critic_finding_{index}_invalid_role")
            continue
        if severity not in {"warning", "error"}:
            errors.append(f"critic_finding_{index}_invalid_severity")
            continue
        if (
            not isinstance(finding.get("code"), str)
            or not finding["code"].strip()
            or not isinstance(finding.get("message"), str)
            or not finding["message"].strip()
        ):
            errors.append(f"critic_finding_{index}_invalid_text")
            continue
        node_id = finding.get("node_id")
        if node_id is not None and (
            not isinstance(node_id, str) or not node_id.strip()
        ):
            errors.append(f"critic_finding_{index}_invalid_node_id")
            continue
        roles.add(role)
        has_error = has_error or severity == "error"
        normalized_finding = {
            "critic_role": role,
            "code": finding["code"],
            "severity": severity,
            "message": finding["message"],
        }
        if node_id is not None:
            normalized_finding["node_id"] = node_id
        valid_findings.append(normalized_finding)
    for role in ("semantic", "shortcut", "verification"):
        if role not in roles:
            errors.append(f"critic_missing_{role}_finding")
    if has_error and decision == "accept":
        errors.append("critic_accepts_error_finding")
    if errors:
        valid_findings.append(
            {
                "critic_role": "verification",
                "code": "critic_contract_invalid",
                "severity": "error",
                "message": ";".join(errors),
            }
        )
        return {
            "proposal_id": expected_id,
            "decision": "repair",
            "findings": valid_findings,
        }, errors
    return {
        "proposal_id": expected_id,
        "decision": decision,
        "findings": valid_findings,
    }, []


def _execution_error_codes(rejections: list[dict[str, Any]]) -> list[str]:
    if not rejections:
        return ["no_two_gold_valid_contexts"]
    codes: list[str] = []
    for rejection in rejections[:8]:
        message = str(rejection.get("error", "")).lower()
        if "dual_backend_mismatch" in message:
            details = message.partition("dual_backend_mismatch:")[2].split(",")
            mismatch_codes = []
            if any(item.startswith("node_relation:") for item in details):
                mismatch_codes.append("dual_backend_node_relation_mismatch")
            if "candidate_count" in details:
                mismatch_codes.append("dual_backend_candidate_count_mismatch")
            if "answer" in details:
                mismatch_codes.append("dual_backend_answer_mismatch")
            if "checkpoints" in details:
                mismatch_codes.append("dual_backend_checkpoint_mismatch")
            if not mismatch_codes:
                mismatch_codes.append("dual_backend_unspecified_mismatch")
            for code in mismatch_codes:
                if code not in codes:
                    codes.append(code)
            continue
        detail_code = _allowlisted_execution_detail(message)
        if detail_code and detail_code not in codes:
            codes.append(detail_code)
        if "candidate contract" in message or "no eligible" in message:
            code = "insufficient_eligible_candidates"
        elif "zero_policy" in message or "non-finite" in message:
            code = "invalid_numeric_domain"
        elif "metamorphic" in message:
            code = "metamorphic_invariance_failed"
        elif "necessary" in message or "necessity" in message:
            code = "source_answer_influence_failed"
        elif "missing column" in message or "missing columns" in message:
            code = "declared_column_lineage_error"
        elif rejection.get("error_type") == "DuplicateSemanticEpisode":
            code = "duplicate_semantic_episode_across_contexts"
        else:
            error_type = str(rejection.get("error_type", "ExecutionError"))
            code = "execution_rejected_" + "".join(
                character.lower() if character.isalnum() else "_"
                for character in error_type
            ).strip("_")
        if code not in codes:
            codes.append(code)
    return codes


def _allowlisted_execution_detail(message: str) -> str | None:
    patterns = (
        ("relation is missing columns:", "missing_relation_columns"),
        ("relation is missing column:", "missing_relation_columns"),
        ("candidate finite field is invalid:", "invalid_candidate_finite_field"),
        (
            "binding relation must contain exactly one row:",
            "binding_relation_not_singleton",
        ),
    )
    for marker, code in patterns:
        if marker not in message:
            continue
        raw = message.partition(marker)[2].strip()
        detail = "".join(
            character if character.isalnum() or character in "_,-" else "_"
            for character in raw[:160]
        ).strip("_")
        return f"{code}:{detail}" if detail else code
    return None


def _summarize(
    slots: list[dict[str, Any]],
    agent_rows: list[dict[str, Any]],
    control_episodes: list[ValidatedEpisode],
) -> dict[str, Any]:
    def count(arm: str, status: str) -> int:
        return sum(slot[arm]["status"] == status for slot in slots)

    l0_compositions = {
        slot["l0"].get("composition_sha256")
        for slot in slots
        if slot["l0"].get("composition_sha256")
    }
    l1_compositions = {
        slot["l1"].get("composition_sha256")
        for slot in slots
        if slot["l1"].get("composition_sha256")
    }
    return {
        "protocol": RUN_PROTOCOL,
        "proposal_count": len(slots),
        "manual_pipeline_control_valid_episodes": len(control_episodes),
        "l0_provisional_verified_programs": count("l0", "provisional_verified"),
        "l1_provisional_verified_programs": count("l1", "provisional_verified"),
        "l0_unique_executable_compositions": len(l0_compositions),
        "l1_unique_executable_compositions": len(l1_compositions),
        "materialized_l1_gold_tasks": len(agent_rows),
        "critic_decisions": {
            decision: sum(slot.get("critic", {}).get("decision") == decision for slot in slots)
            for decision in ("accept", "repair", "reject")
        },
        "critic_contract_invalid_programs": sum(
            bool(slot.get("critic_contract_errors")) for slot in slots
        ),
        "provider_failure_programs": count("l1", "provider_failure"),
        "directional_plumbing_pass": (
            len(slots) == 10
            and count("l1", "provider_failure") == 0
            and count("l1", "provisional_verified") >= 1
            and len(agent_rows) >= 2
        ),
        "formal_engineering_smoke_pass": False,
        "remaining_formal_gates": [
            "blind_human_semantic_audit",
            "runner_up_and_margin_audit",
            "scorer_mutation_suite_per_program",
            "independent_raw_to_view_verification",
        ],
        "hardness_label": "not_run_yet",
        "stable_hard_claim_allowed": False,
    }


def _initial_manifest(
    args: argparse.Namespace,
    profile: dict[str, Any],
    llm_profile: dict[str, Any],
    view_manifest: dict[str, Any],
    *,
    client: StructuredClient,
) -> dict[str, Any]:
    repository_root = Path(__file__).resolve().parents[2]
    implementation_files = {
        str(path.relative_to(Path(__file__).resolve().parents[2])): _sha256_file(path)
        for path in sorted(Path(__file__).resolve().parent.rglob("*.py"))
    }
    task_views_path = repository_root / "hybrid_benchmark" / "task_views.py"
    implementation_files[str(task_views_path.relative_to(repository_root))] = (
        _sha256_file(task_views_path)
    )
    client_metadata = client.manifest_metadata()
    return {
        "protocol": RUN_PROTOCOL,
        "created_at_unix": time.time(),
        "git_sha": _git_value(["rev-parse", "HEAD"]),
        "git_status_sha256": hashlib.sha256(
            _git_value(["status", "--short"]).encode("utf-8")
        ).hexdigest(),
        "implementation_files": implementation_files,
        "implementation_sha256": _sha256_json(implementation_files),
        "prompt_module_sha256": _sha256_file(
            Path(__file__).resolve().parent / "llm" / "prompts.py"
        ),
        "tool_schemas_sha256": _sha256_json(
            {
                "task_program": task_program_tool_schema(),
                "critic": critic_tool_schema(),
            }
        ),
        "dataset_profile_sha256": profile["profile_sha256"],
        "llm_profile_sha256": llm_profile["llm_profile_sha256"],
        "source_binding": profile["source_binding"],
        "view_manifest": view_manifest,
        **client_metadata,
        "llm_timeout_seconds": args.llm_timeout_seconds,
        "runtime": {
            "python": sys.version.split()[0],
            "pandas": _package_version("pandas"),
            "duckdb": _package_version("duckdb"),
        },
        "external_data_boundary": {
            "approval_recorded_by_operator": True,
            "approval_evidence": "required_cli_assertion",
            "approved_provider": args.approved_external_provider,
            "approval_scope_id": args.external_transfer_approval_id,
            "sent": [
                "logical_role_schemas",
                "aggregate_statistics",
                "logical_join_rates",
                "synthetic_logical_rows",
                "raw_to_logical_provenance",
                "content_hashes",
                "frozen_context_domain",
                "ir_operator_contract",
                "model_generated_ir_for_critic_and_repair",
                "sanitized_local_validation_codes",
                "critic_findings_for_repair",
            ],
            "not_sent": [
                "real_rows",
                "gold",
                "agent_trajectories",
                "secrets",
                "absolute_paths",
            ],
        },
        "proposal_count": args.proposal_count,
        "proposal_slot_offset": args.proposal_slot_offset,
        "max_repair_rounds": args.max_repair_rounds,
        "episodes_per_program": args.episodes_per_program,
        "profile_prompt_policy": "synthetic_schema_examples_v1",
        "context_selection_policy": "canonical_hash",
        "baseline_attempts_per_task": 1,
        "stable_hard_claim_allowed": False,
    }


def _assert_resume_compatible(existing: dict[str, Any], current: dict[str, Any]) -> None:
    immutable = (
        "protocol",
        "git_sha",
        "git_status_sha256",
        "implementation_sha256",
        "dataset_profile_sha256",
        "llm_profile_sha256",
        "source_binding",
        "view_manifest",
        "provider",
        "provider_endpoint_sha256",
        "model",
        "prompt_module_sha256",
        "tool_schemas_sha256",
        "structured_client_policy_version",
        "request_controls_sha256",
        "llm_timeout_seconds",
        "llm_max_attempts",
        "runtime",
        "external_data_boundary",
        "proposal_count",
        "proposal_slot_offset",
        "max_repair_rounds",
        "episodes_per_program",
    )
    codex_keys = {
        "codex_cli_path",
        "codex_cli_sha256",
        "codex_cli_version",
        "codex_reasoning_effort",
        "codex_auth_mode",
    }
    immutable = (*immutable, *sorted(set(current) & codex_keys))
    drift = [key for key in immutable if existing.get(key) != current.get(key)]
    if drift:
        raise ValueError("cannot resume drifted v3 smoke: " + ",".join(drift))


def _verify_completed_run(
    output_dir: Path, manifest: dict[str, Any]
) -> dict[str, Any]:
    required_files = {
        "generation_summary.json": "summary_sha256",
        "agent_tasks.jsonl": "agent_tasks_sha256",
        "gold_key.jsonl": "gold_key_sha256",
        "control_agent_tasks.jsonl": "control_agent_tasks_sha256",
        "control_gold_key.jsonl": "control_gold_key_sha256",
        "dataset_profile.json": "dataset_profile_file_sha256",
        "llm_profile.json": "llm_profile_file_sha256",
    }
    for filename, manifest_key in required_files.items():
        path = output_dir / filename
        if not path.is_file() or _sha256_file(path) != manifest.get(manifest_key):
            raise RuntimeError(f"completed_v3_artifact_drift:{filename}")
    calls_path = output_dir / "llm_calls.jsonl"
    expected_calls_hash = manifest.get("llm_calls_sha256")
    if expected_calls_hash is not None and (
        not calls_path.is_file() or _sha256_file(calls_path) != expected_calls_hash
    ):
        raise RuntimeError("completed_v3_artifact_drift:llm_calls.jsonl")
    artifact_hashes = manifest.get("program_artifact_hashes")
    if not isinstance(artifact_hashes, dict):
        raise RuntimeError("completed_v3_artifact_drift:program_artifact_hashes")
    observed_artifact_hashes = {
        path.name: _sha256_file(path)
        for path in sorted((output_dir / "program_artifacts").glob("*.json"))
    }
    if observed_artifact_hashes != artifact_hashes:
        raise RuntimeError("completed_v3_artifact_drift:program_artifacts")
    summary = _read_json(output_dir / "generation_summary.json")
    if _sha256_json(summary) != manifest.get("summary_sha256"):
        raise RuntimeError("completed_v3_artifact_drift:generation_summary.json")
    return summary


def _append_call(
    path: Path,
    call: StructuredCall,
    *,
    kind: str,
    slot: int,
    messages: list[dict[str, str]],
    parent_sha256: str | None,
) -> None:
    row = {
        "kind": kind,
        "proposal_slot": slot,
        "parent_sha256": parent_sha256,
        "prompt_sha256": _sha256_json(messages),
        "request_sha256": call.request_sha256,
        "request_payload_sha256": call.request_sha256,
        "response_sha256": call.response_sha256,
        "arguments_sha256": _sha256_json(call.arguments),
        "model": call.model,
        "usage": call.usage,
        "attempts": call.attempts,
        "duration_seconds": call.duration_seconds,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(_json(row) + "\n")


def _git_value(arguments: list[str]) -> str:
    return subprocess.run(
        ["git", *arguments],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
    ).stdout.strip()


def _package_version(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "not-installed"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_json(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _json(value: Any, *, pretty: bool = False) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
    )


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json(value, pretty=True) + "\n", encoding="utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle, parse_constant=_reject_constant)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(_json(row) + "\n")


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--source-manifest", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--provider",
        choices=("codex_subscription", "dashscope", "volcengine"),
        default="volcengine",
    )
    parser.add_argument(
        "--approved-external-provider",
        choices=("codex_subscription", "dashscope", "volcengine"),
        required=True,
        help="Provider explicitly approved for the public profile transfer.",
    )
    parser.add_argument(
        "--external-transfer-approval-id",
        required=True,
        help="Non-secret operator record identifying the approval scope.",
    )
    parser.add_argument("--proposal-count", type=int, default=10)
    parser.add_argument("--proposal-slot-offset", type=int, default=0)
    parser.add_argument("--max-repair-rounds", type=int, default=2)
    parser.add_argument("--episodes-per-program", type=int, default=2)
    parser.add_argument("--llm-timeout-seconds", type=int, default=180)
    return parser


def _validate_args(args: argparse.Namespace) -> None:
    if args.proposal_count < 1:
        raise ValueError("--proposal-count must be positive")
    if args.proposal_slot_offset < 0:
        raise ValueError("--proposal-slot-offset must be non-negative")
    if args.episodes_per_program < 2:
        raise ValueError("engineering smoke requires at least two episodes per program")
    if args.max_repair_rounds < 1:
        raise ValueError("engineering smoke requires at least one repair round")
    if args.approved_external_provider != args.provider:
        raise ValueError(
            "--approved-external-provider must exactly match --provider"
        )
    if not args.external_transfer_approval_id.strip():
        raise ValueError("--external-transfer-approval-id must be non-empty")


def _build_structured_client(args: argparse.Namespace) -> StructuredClient:
    if args.provider == "codex_subscription":
        return CodexSubscriptionStructuredClient(
            timeout_seconds=args.llm_timeout_seconds,
        )
    return OpenAICompatibleStructuredClient(
        provider=args.provider,
        timeout_seconds=args.llm_timeout_seconds,
    )


def main() -> int:
    args = _build_parser().parse_args()
    _validate_args(args)
    summary = run_smoke(args)
    print(_json(summary, pretty=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
