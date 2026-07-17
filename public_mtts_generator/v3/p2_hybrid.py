from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Protocol

from evaluation.scoring.schema_validator import parse_answer, validate_output_schema
from hybrid_benchmark.experiment_manifest import (
    canonical_sha256,
    load_and_validate_manifest,
    sha256_file,
    verify_current_evaluator,
)
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.run_lineage import validate_result_rows
from hybrid_benchmark.task_views import join_agent_gold

from .llm.client import OpenAICompatibleStructuredClient, StructuredCall
from .p2_intent import SCORING_CONTRACT


JUDGE_PROMPT_VERSION = "p2_coherent_analysis_judge_v2"
JUDGE_MAX_ATTEMPTS = 3
JUDGE_MAX_TOKENS = 1800
JUDGE_REPLICATES = 3
JUDGE_SYSTEM_PROMPT = """You evaluate an intentionally under-specified business analysis.
Use only the agent-visible task and submitted JSON. Do not assume a hidden canonical plan or
unique exact answer. Score five dimensions from 0 to 2: intent_alignment, metric_operationality,
temporal_coherence, evidence_support, and uncertainty_handling. A 2 is clear and strong, 1 is
usable but incomplete, and 0 is absent, contradictory, or not operational. evidence_support
is 0 when the stated observations do not demonstrate the comparison or ranking in the decision.
It is 2 only when concrete candidate comparisons and internally consistent arithmetic support the
decision. You are source-blind and therefore cannot certify that dataset values, entity mappings,
eligibility, or the claimed winner are factually correct. A passing source-blind score is triage
for factual review, never final factual approval. Be strict and concise."""

MINIMUM_TOTAL = 8
MINIMUM_EVIDENCE_SUPPORT = 2
HUMAN_AUDIT_PROTOCOL = "blind_source_csv_v1"
FACTUAL_STATUSES = {"verified", "partially_verified", "contradicted", "not_verifiable"}
JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scores", "rationale"],
    "properties": {
        "scores": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "intent_alignment",
                "metric_operationality",
                "temporal_coherence",
                "evidence_support",
                "uncertainty_handling",
            ],
            "properties": {
                name: {"type": "integer", "minimum": 0, "maximum": 2}
                for name in (
                    "intent_alignment",
                    "metric_operationality",
                    "temporal_coherence",
                    "evidence_support",
                    "uncertainty_handling",
                )
            },
        },
        "rationale": {"type": "string"},
    },
}
HUMAN_SCORE_FIELDS = tuple(JUDGE_SCHEMA["properties"]["scores"]["required"])
DETERMINISTIC_STRING_FIELDS = ("decision", "metric_definition", "temporal_scope")
DETERMINISTIC_LIST_FIELDS = {
    "evidence": {"minimum": 2, "maximum": 6},
    "uncertainties": {"minimum": 1, "maximum": 4},
}
EVALUATOR_CONTRACT: dict[str, Any] = {
    "contract_version": "p2_hybrid_evaluator_contract_v2",
    "deterministic": {
        "output_mode": "raw_json",
        "required_string_fields": list(DETERMINISTIC_STRING_FIELDS),
        "required_list_fields": DETERMINISTIC_LIST_FIELDS,
        "list_items": "non_empty_string",
    },
    "semantic_triage": {
        "prompt_version": JUDGE_PROMPT_VERSION,
        "dimensions": list(HUMAN_SCORE_FIELDS),
        "score_range": [0, 2],
        "minimum_total": MINIMUM_TOTAL,
        "minimum_each_dimension": 1,
        "minimum_evidence_support": MINIMUM_EVIDENCE_SUPPORT,
        "replicates_per_answer": JUDGE_REPLICATES,
        "aggregation": "per_dimension_median_then_threshold",
        "final_pass_allowed_without_human_audit": False,
    },
    "human_audit": {
        "protocol": HUMAN_AUDIT_PROTOCOL,
        "score_fields": list(HUMAN_SCORE_FIELDS),
        "score_range": [0, 2],
        "minimum_total": 7,
        "minimum_each_dimension": 1,
        "factual_statuses": sorted(FACTUAL_STATUSES),
        "final_pass_factual_status": "verified",
    },
}
EVALUATOR_CONTRACT_SHA256 = canonical_sha256(EVALUATOR_CONTRACT)


class JudgeClient(Protocol):
    def call(self, **kwargs: Any) -> StructuredCall: ...

    def manifest_metadata(self) -> dict[str, Any]: ...


def deterministic_check(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    if result.get("run_status") != "ok":
        return {
            "status": "runner_failure",
            "failure_type": str(result.get("run_error") or "runner_failure"),
            "parsed": None,
            "schema": None,
        }
    answer = str(result.get("final_answer") or "")
    schema = validate_output_schema(
        answer,
        task.get("expected_output_schema"),
        output_mode="raw_json",
    )
    parsed = parse_answer(answer, output_mode="raw_json").value
    issues: list[str] = []
    if not schema["schema_pass"] or not isinstance(parsed, dict):
        issues.append("schema_mismatch")
    else:
        for field in DETERMINISTIC_STRING_FIELDS:
            if not str(parsed.get(field, "")).strip():
                issues.append(f"empty_{field}")
        evidence = parsed.get("evidence")
        uncertainties = parsed.get("uncertainties")
        evidence_bounds = DETERMINISTIC_LIST_FIELDS["evidence"]
        if not isinstance(evidence, list) or not (
            evidence_bounds["minimum"] <= len(evidence) <= evidence_bounds["maximum"]
        ):
            issues.append("evidence_count")
        elif any(not isinstance(item, str) or not item.strip() for item in evidence):
            issues.append("empty_evidence")
        uncertainty_bounds = DETERMINISTIC_LIST_FIELDS["uncertainties"]
        if not isinstance(uncertainties, list) or not (
            uncertainty_bounds["minimum"]
            <= len(uncertainties)
            <= uncertainty_bounds["maximum"]
        ):
            issues.append("uncertainty_count")
        elif any(
            not isinstance(item, str) or not item.strip() for item in uncertainties
        ):
            issues.append("empty_uncertainty")
    return {
        "status": "pass" if not issues else "invalid_output",
        "failure_type": issues[0] if issues else None,
        "issues": issues,
        "parsed": parsed,
        "schema": schema,
    }


def evaluate_one(
    task: dict[str, Any],
    result: dict[str, Any],
    *,
    client: JudgeClient,
    human_audit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deterministic = deterministic_check(task, result)
    audited = _validate_human_audit(human_audit, task["task_id"]) if human_audit else None
    if audited and (audited["strict_contract"] == "pass") != (
        deterministic["status"] == "pass"
    ):
        raise ValueError(
            f"human audit strict_contract disagrees with deterministic check: {task['task_id']}"
        )
    base = {
        "task_id": task["task_id"],
        "deterministic": {
            key: value for key, value in deterministic.items() if key != "parsed"
        },
        "human_audit": audited,
    }
    if deterministic["status"] != "pass":
        return {
            **base,
            "status": "fail",
            "failure_type": deterministic["failure_type"],
            "semantic_judge": None,
        }

    user_prompt = json.dumps(
        {
            "agent_visible_task": task["question"],
            "submitted_analysis": deterministic["parsed"],
        },
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
    )
    calls: list[StructuredCall] = []
    judgments: list[dict[str, Any]] = []
    for _ in range(JUDGE_REPLICATES):
        call = client.call(
            messages=[
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            function_name="score_p2_analysis",
            function_description="Score coherence of the submitted intent-only analysis.",
            parameters_schema=JUDGE_SCHEMA,
            temperature=0.0,
            max_tokens=JUDGE_MAX_TOKENS,
            max_attempts=JUDGE_MAX_ATTEMPTS,
        )
        calls.append(call)
        judgments.append(_validate_judgment(call.arguments))
    scores = {
        name: sorted(judgment["scores"][name] for judgment in judgments)[
            JUDGE_REPLICATES // 2
        ]
        for name in HUMAN_SCORE_FIELDS
    }
    total = sum(scores.values())
    failed_dimensions = [name for name, value in scores.items() if value < 1]
    source_blind_passed = (
        total >= MINIMUM_TOTAL
        and not failed_dimensions
        and scores["evidence_support"] >= MINIMUM_EVIDENCE_SUPPORT
    )
    status, failure_type = _final_status(
        source_blind_passed=source_blind_passed,
        human_audit=audited,
    )
    return {
        **base,
        "status": status,
        "failure_type": failure_type,
        "semantic_judge": {
            "scores": scores,
            "rationale": "Per-dimension median of three source-blind judgments.",
            "total_score": total,
            "failed_dimensions": failed_dimensions,
            "source_blind_triage_pass": source_blind_passed,
            "threshold": {
                "minimum_total": MINIMUM_TOTAL,
                "minimum_each_dimension": 1,
                "minimum_evidence_support": MINIMUM_EVIDENCE_SUPPORT,
            },
            "aggregation": "per_dimension_median_then_threshold",
            "replicates": [
                {
                    **judgment,
                    "request_sha256": call.request_sha256,
                    "response_sha256": call.response_sha256,
                    "model": call.model,
                    "usage": call.usage,
                    "attempts": call.attempts,
                    "duration_seconds": call.duration_seconds,
                }
                for judgment, call in zip(judgments, calls, strict=True)
            ],
            "request_sha256": canonical_sha256(
                [call.request_sha256 for call in calls]
            ),
            "response_sha256": canonical_sha256(
                [call.response_sha256 for call in calls]
            ),
            "model": calls[0].model,
            "usage": {"replicates": [call.usage for call in calls]},
            "attempts": sum(call.attempts for call in calls),
            "duration_seconds": round(
                sum(call.duration_seconds for call in calls), 6
            ),
        },
    }


def _final_status(
    *,
    source_blind_passed: bool,
    human_audit: dict[str, Any] | None,
) -> tuple[str, str | None]:
    if not source_blind_passed:
        return "fail", "semantic_coherence_failure"
    if human_audit is None:
        return "needs_review", "factual_evidence_unverified"
    factual = human_audit["factual_evidence_status"]
    if factual == "contradicted":
        return "fail", "factual_evidence_contradicted"
    if human_audit["rubric_status"] == "fail":
        return "fail", "human_rubric_failure"
    if factual == "verified":
        return "pass", None
    return "needs_review", "factual_evidence_not_verified"


def _validate_human_audit(value: dict[str, Any], task_id: str) -> dict[str, Any]:
    required = {
        "task_id",
        "strict_contract",
        "scores",
        "total",
        "rubric_status",
        "factual_evidence_status",
        "rationale",
        "evidence_checks",
        "audit_protocol",
    }
    if set(value) != required:
        raise ValueError(f"human audit fields are invalid: {task_id}")
    if value["task_id"] != task_id:
        raise ValueError(f"human audit task_id mismatch: {task_id}")
    if value["strict_contract"] not in {"pass", "fail"}:
        raise ValueError(f"invalid human strict_contract: {task_id}")
    if value["rubric_status"] not in {"pass", "fail"}:
        raise ValueError(f"invalid human rubric_status: {task_id}")
    if value["factual_evidence_status"] not in FACTUAL_STATUSES:
        raise ValueError(f"invalid factual_evidence_status: {task_id}")
    if value["audit_protocol"] != HUMAN_AUDIT_PROTOCOL:
        raise ValueError(f"invalid human audit_protocol: {task_id}")
    scores = value["scores"]
    if not isinstance(scores, dict) or set(scores) != set(HUMAN_SCORE_FIELDS):
        raise ValueError(f"invalid human score fields: {task_id}")
    if any(type(score) is not int or score < 0 or score > 2 for score in scores.values()):
        raise ValueError(f"invalid human score value: {task_id}")
    if value["total"] != sum(scores.values()):
        raise ValueError(f"human score total mismatch: {task_id}")
    expected_rubric = (
        "pass" if value["total"] >= 7 and min(scores.values()) >= 1 else "fail"
    )
    if value["rubric_status"] != expected_rubric:
        raise ValueError(f"human rubric_status disagrees with scores: {task_id}")
    if not isinstance(value["rationale"], str) or not value["rationale"].strip():
        raise ValueError(f"human rationale must be non-empty: {task_id}")
    checks = value["evidence_checks"]
    if not isinstance(checks, list) or not checks or any(
        not isinstance(item, str) or not item.strip() for item in checks
    ):
        raise ValueError(f"human evidence_checks must be non-empty strings: {task_id}")
    return value


def _validate_judgment(value: dict[str, Any]) -> dict[str, Any]:
    if set(value) != {"scores", "rationale"}:
        raise ValueError("judge output must contain only scores and rationale")
    scores = value["scores"]
    expected = set(JUDGE_SCHEMA["properties"]["scores"]["required"])
    if not isinstance(scores, dict) or set(scores) != expected:
        raise ValueError("judge scores have invalid fields")
    if any(type(item) is not int or item < 0 or item > 2 for item in scores.values()):
        raise ValueError("judge scores must be integers from 0 to 2")
    rationale = value["rationale"]
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("judge rationale must be non-empty")
    return {"scores": dict(scores), "rationale": rationale.strip()}


def _write_manifest(
    *,
    path: Path,
    run_manifest: dict[str, Any],
    agent_path: Path,
    gold_path: Path,
    results_path: Path,
    scores_path: Path,
    judge_metadata: dict[str, Any],
    human_audit_path: Path | None,
) -> dict[str, Any]:
    payload = {
        "evaluation_manifest_schema_version": "p2_hybrid_v4",
        "run_id": run_manifest["run_id"],
        "run_manifest_identity_sha256": run_manifest["identity_sha256"],
        "evaluator_sha256": run_manifest["evaluator_sha256"],
        "scoring_contract": SCORING_CONTRACT,
        "evaluator_contract": EVALUATOR_CONTRACT,
        "evaluator_contract_sha256": EVALUATOR_CONTRACT_SHA256,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "judge_system_prompt_sha256": hashlib.sha256(
            JUDGE_SYSTEM_PROMPT.encode()
        ).hexdigest(),
        "judge_call": {
            **judge_metadata,
            "max_attempts": JUDGE_MAX_ATTEMPTS,
            "max_tokens": JUDGE_MAX_TOKENS,
            "temperature": 0.0,
            "replicates_per_answer": JUDGE_REPLICATES,
            "aggregation": "per_dimension_median_then_threshold",
        },
        "selected_task_ids": list(run_manifest["selected_task_ids"]),
        "agent_tasks_sha256": sha256_file(agent_path),
        "gold_key_sha256": sha256_file(gold_path),
        "results_sha256": sha256_file(results_path),
        "scores_sha256": sha256_file(scores_path),
        "human_audit": (
            {
                "protocol": HUMAN_AUDIT_PROTOCOL,
                "labels_sha256": sha256_file(human_audit_path),
            }
            if human_audit_path
            else None
        ),
    }
    payload["identity_sha256"] = canonical_sha256(payload)
    if path.exists():
        raise FileExistsError(f"evaluation manifest already exists: {path}")
    path.write_text(
        json.dumps(
            payload, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True
        )
        + "\n",
        encoding="utf-8",
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-tasks", type=Path, required=True)
    parser.add_argument("--gold-key", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--evaluation-manifest", type=Path, required=True)
    parser.add_argument("--provider", choices=["dashscope"], default="dashscope")
    parser.add_argument("--human-audit-labels", type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(f"score output already exists: {args.out}")

    repo_root = Path(__file__).resolve().parents[2]
    run_manifest = load_and_validate_manifest(args.manifest)
    verify_current_evaluator(run_manifest, root=repo_root)
    agents = read_jsonl(args.agent_tasks)
    gold = read_jsonl(args.gold_key)
    tasks = join_agent_gold(agents, gold)
    if any(
        task.get("scoring", {}).get("contract") != SCORING_CONTRACT for task in tasks
    ):
        raise ValueError("all tasks must use the P2 hybrid scoring contract")
    results = read_jsonl(args.results)
    indexed_results = validate_result_rows(
        results,
        manifest=run_manifest,
        require_complete=True,
    )
    if [task["task_id"] for task in tasks] != list(run_manifest["selected_task_ids"]):
        raise ValueError("task order must exactly match run manifest selected_task_ids")

    human_audits: dict[str, dict[str, Any]] = {}
    if args.human_audit_labels:
        rows = read_jsonl(args.human_audit_labels)
        for row in rows:
            task_id = str(row.get("task_id") or "")
            if not task_id or task_id in human_audits:
                raise ValueError("human audit labels require unique non-empty task_id")
            human_audits[task_id] = row
        expected_ids = list(run_manifest["selected_task_ids"])
        if set(human_audits) != set(expected_ids):
            raise ValueError("human audit labels must exactly match selected_task_ids")

    client = OpenAICompatibleStructuredClient(provider=args.provider)
    scores: list[dict[str, Any]] = []
    for task in tasks:
        score = evaluate_one(
            task,
            indexed_results[task["task_id"]],
            client=client,
            human_audit=human_audits.get(task["task_id"]),
        )
        runtime = run_manifest["runtime_plan"]["by_task"][task["task_id"]]
        score.update(
            {
                "run_id": run_manifest["run_id"],
                "manifest_identity_sha256": run_manifest["identity_sha256"],
                "evaluator_sha256": run_manifest["evaluator_sha256"],
                "source": runtime["source"],
                "track": runtime["track"],
                "reporting": runtime["reporting"],
                "evaluation_trust": "manifest_bound_p2_hybrid",
            }
        )
        scores.append(score)
        print(f"evaluated {task['task_id']} status={score['status']}", flush=True)
    write_jsonl(args.out, scores)
    manifest = _write_manifest(
        path=args.evaluation_manifest,
        run_manifest=run_manifest,
        agent_path=args.agent_tasks,
        gold_path=args.gold_key,
        results_path=args.results,
        scores_path=args.out,
        judge_metadata=client.manifest_metadata(),
        human_audit_path=args.human_audit_labels,
    )
    print(f"wrote {len(scores)} scores; evaluation={manifest['identity_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
