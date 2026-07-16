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


JUDGE_PROMPT_VERSION = "p2_coherent_analysis_judge_v1"
JUDGE_MAX_ATTEMPTS = 3
JUDGE_MAX_TOKENS = 1800
JUDGE_SYSTEM_PROMPT = """You evaluate an intentionally under-specified business analysis.
Use only the agent-visible task and submitted JSON. Do not assume a hidden canonical plan or
unique exact answer. Score five dimensions from 0 to 2: intent_alignment, metric_operationality,
temporal_coherence, evidence_support, and uncertainty_handling. A 2 is clear and strong, 1 is
usable but incomplete, and 0 is absent, contradictory, or not operational. evidence_support
checks whether the stated observations logically support the decision; it does not independently
certify the underlying dataset values. Be strict, concise, and source-blind."""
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
        for field in ("decision", "metric_definition", "temporal_scope"):
            if not str(parsed.get(field, "")).strip():
                issues.append(f"empty_{field}")
        evidence = parsed.get("evidence")
        uncertainties = parsed.get("uncertainties")
        if not isinstance(evidence, list) or not 2 <= len(evidence) <= 6:
            issues.append("evidence_count")
        elif any(not isinstance(item, str) or not item.strip() for item in evidence):
            issues.append("empty_evidence")
        if not isinstance(uncertainties, list) or not 1 <= len(uncertainties) <= 4:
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
) -> dict[str, Any]:
    deterministic = deterministic_check(task, result)
    base = {
        "task_id": task["task_id"],
        "deterministic": {
            key: value for key, value in deterministic.items() if key != "parsed"
        },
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
    judgment = _validate_judgment(call.arguments)
    scores = judgment["scores"]
    total = sum(scores.values())
    failed_dimensions = [name for name, value in scores.items() if value < 1]
    passed = total >= 7 and not failed_dimensions
    return {
        **base,
        "status": "pass" if passed else "fail",
        "failure_type": None if passed else "semantic_coherence_failure",
        "semantic_judge": {
            **judgment,
            "total_score": total,
            "failed_dimensions": failed_dimensions,
            "threshold": {"minimum_total": 7, "minimum_each_dimension": 1},
            "request_sha256": call.request_sha256,
            "response_sha256": call.response_sha256,
            "model": call.model,
            "usage": call.usage,
            "attempts": call.attempts,
            "duration_seconds": call.duration_seconds,
        },
    }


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
) -> dict[str, Any]:
    payload = {
        "evaluation_manifest_schema_version": "p2_hybrid_v1",
        "run_id": run_manifest["run_id"],
        "run_manifest_identity_sha256": run_manifest["identity_sha256"],
        "evaluator_sha256": run_manifest["evaluator_sha256"],
        "scoring_contract": SCORING_CONTRACT,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
        "judge_system_prompt_sha256": hashlib.sha256(
            JUDGE_SYSTEM_PROMPT.encode()
        ).hexdigest(),
        "judge_call": {
            **judge_metadata,
            "max_attempts": JUDGE_MAX_ATTEMPTS,
            "max_tokens": JUDGE_MAX_TOKENS,
            "temperature": 0.0,
        },
        "selected_task_ids": list(run_manifest["selected_task_ids"]),
        "agent_tasks_sha256": sha256_file(agent_path),
        "gold_key_sha256": sha256_file(gold_path),
        "results_sha256": sha256_file(results_path),
        "scores_sha256": sha256_file(scores_path),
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

    client = OpenAICompatibleStructuredClient(provider=args.provider)
    scores: list[dict[str, Any]] = []
    for task in tasks:
        score = evaluate_one(task, indexed_results[task["task_id"]], client=client)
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
    )
    print(f"wrote {len(scores)} scores; evaluation={manifest['identity_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
