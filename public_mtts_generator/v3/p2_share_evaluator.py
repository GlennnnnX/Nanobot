from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


JUDGE_REPLICATES = 3
JUDGE_MAX_TOKENS = 1800
JUDGE_PROMPT_VERSION = "p2_coherent_analysis_judge_v2"
HUMAN_AUDIT_PROTOCOL = "blind_source_csv_v1"
FACTUAL_STATUSES = {"verified", "partially_verified", "contradicted", "not_verifiable"}
SCORE_FIELDS = (
    "intent_alignment",
    "metric_operationality",
    "temporal_coherence",
    "evidence_support",
    "uncertainty_handling",
)
STRING_FIELDS = ("decision", "metric_definition", "temporal_scope")
LIST_FIELDS = {"evidence": (2, 6), "uncertainties": (1, 4)}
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
JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scores", "rationale"],
    "properties": {
        "scores": {
            "type": "object",
            "additionalProperties": False,
            "required": list(SCORE_FIELDS),
            "properties": {
                name: {"type": "integer", "minimum": 0, "maximum": 2}
                for name in SCORE_FIELDS
            },
        },
        "rationale": {"type": "string"},
    },
}
EVALUATOR_CONTRACT: dict[str, Any] = {
    "contract_version": "p2_hybrid_evaluator_contract_v2",
    "deterministic": {
        "output_mode": "raw_json",
        "required_string_fields": list(STRING_FIELDS),
        "required_list_fields": {
            name: {"minimum": bounds[0], "maximum": bounds[1]}
            for name, bounds in LIST_FIELDS.items()
        },
        "list_items": "non_empty_string",
    },
    "semantic_triage": {
        "prompt_version": JUDGE_PROMPT_VERSION,
        "dimensions": list(SCORE_FIELDS),
        "score_range": [0, 2],
        "minimum_total": 8,
        "minimum_each_dimension": 1,
        "minimum_evidence_support": 2,
        "replicates_per_answer": JUDGE_REPLICATES,
        "aggregation": "per_dimension_median_then_threshold",
        "final_pass_allowed_without_human_audit": False,
    },
    "human_audit": {
        "protocol": HUMAN_AUDIT_PROTOCOL,
        "score_fields": list(SCORE_FIELDS),
        "score_range": [0, 2],
        "minimum_total": 7,
        "minimum_each_dimension": 1,
        "factual_statuses": sorted(FACTUAL_STATUSES),
        "final_pass_factual_status": "verified",
    },
}
EVALUATOR_CONTRACT_SHA256 = hashlib.sha256(
    json.dumps(
        EVALUATOR_CONTRACT,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
).hexdigest()


def prepare(
    tasks: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    *,
    allow_subset: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    task_index = _index(tasks, "tasks")
    answer_index = _index(answers, "answers")
    if not set(answer_index).issubset(task_index):
        raise ValueError("answers contain unknown task_id")
    if not allow_subset and set(answer_index) != set(task_index):
        raise ValueError("answers must exactly match task set unless --allow-subset is used")

    deterministic: list[dict[str, Any]] = []
    requests: list[dict[str, Any]] = []
    for answer_row in answers:
        task_id = str(answer_row["task_id"])
        if set(answer_row) != {"task_id", "final_answer"}:
            raise ValueError(f"answer row fields are invalid: {task_id}")
        if not isinstance(answer_row["final_answer"], str):
            raise ValueError(f"final_answer must be a raw JSON string: {task_id}")
        task = task_index[task_id]
        _validate_task(task)
        checked = deterministic_check(answer_row["final_answer"])
        request_ids: list[str] = []
        if checked["status"] == "pass":
            for replicate in range(1, JUDGE_REPLICATES + 1):
                request = _judge_request(task, checked["parsed_analysis"], replicate)
                request_ids.append(request["request_id"])
                requests.append(request)
        deterministic.append(
            {
                **checked,
                "judge_request_ids": request_ids,
                "task_id": task_id,
            }
        )
    return deterministic, requests


def deterministic_check(final_answer: str) -> dict[str, Any]:
    issues: list[str] = []
    parsed: Any = None
    try:
        parsed = json.loads(final_answer, parse_constant=_reject_constant)
    except (TypeError, ValueError, json.JSONDecodeError):
        issues.append("schema_mismatch")
    if not isinstance(parsed, dict):
        if "schema_mismatch" not in issues:
            issues.append("schema_mismatch")
    elif set(parsed) != set(STRING_FIELDS) | set(LIST_FIELDS):
        issues.append("schema_mismatch")
    else:
        for field in STRING_FIELDS:
            if not isinstance(parsed[field], str) or not parsed[field].strip():
                issues.append(f"empty_{field}")
        for field, (minimum, maximum) in LIST_FIELDS.items():
            value = parsed[field]
            if not isinstance(value, list) or not minimum <= len(value) <= maximum:
                issues.append(f"{field}_count")
            elif any(not isinstance(item, str) or not item.strip() for item in value):
                issues.append(f"empty_{field}")
    return {
        "status": "pass" if not issues else "invalid_output",
        "failure_type": issues[0] if issues else None,
        "issues": issues,
        "parsed_analysis": parsed,
    }


def finalize(
    deterministic: list[dict[str, Any]],
    judge_responses: list[dict[str, Any]],
    human_audits: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    response_index = _index_by(judge_responses, "request_id", "judge responses")
    expected_requests = {
        request_id
        for row in deterministic
        for request_id in row.get("judge_request_ids", [])
    }
    if set(response_index) != expected_requests:
        raise ValueError("judge responses must exactly match prepared request_ids")
    audit_index = (
        _index(human_audits, "human audits") if human_audits is not None else {}
    )
    task_ids = {str(row["task_id"]) for row in deterministic}
    if human_audits is not None and set(audit_index) != task_ids:
        raise ValueError("human audits must exactly match evaluated task set")

    scores: list[dict[str, Any]] = []
    for row in deterministic:
        task_id = str(row["task_id"])
        audit = (
            _validate_human_audit(audit_index[task_id], task_id)
            if task_id in audit_index
            else None
        )
        deterministic_public = {
            key: value for key, value in row.items() if key != "parsed_analysis"
        }
        if audit and (audit["strict_contract"] == "pass") != (row["status"] == "pass"):
            raise ValueError(f"human strict_contract disagrees with check: {task_id}")
        if row["status"] != "pass":
            scores.append(
                {
                    "task_id": task_id,
                    "status": "fail",
                    "failure_type": row["failure_type"],
                    "deterministic": deterministic_public,
                    "semantic_judge": None,
                    "human_audit": audit,
                }
            )
            continue

        judgments = [
            _validate_judgment(response_index[request_id])
            for request_id in row["judge_request_ids"]
        ]
        median_scores = {
            name: sorted(judgment["scores"][name] for judgment in judgments)[1]
            for name in SCORE_FIELDS
        }
        total = sum(median_scores.values())
        failed_dimensions = [name for name, value in median_scores.items() if value < 1]
        triage_pass = (
            total >= 8
            and not failed_dimensions
            and median_scores["evidence_support"] >= 2
        )
        status, failure_type = _final_status(triage_pass, audit)
        scores.append(
            {
                "task_id": task_id,
                "status": status,
                "failure_type": failure_type,
                "deterministic": deterministic_public,
                "semantic_judge": {
                    "scores": median_scores,
                    "total_score": total,
                    "failed_dimensions": failed_dimensions,
                    "source_blind_triage_pass": triage_pass,
                    "aggregation": "per_dimension_median_then_threshold",
                    "replicates": judgments,
                },
                "human_audit": audit,
            }
        )
    return scores


def _judge_request(
    task: dict[str, Any], parsed_analysis: dict[str, Any], replicate: int
) -> dict[str, Any]:
    user_prompt = json.dumps(
        {
            "agent_visible_task": task["question"],
            "submitted_analysis": parsed_analysis,
        },
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
    )
    identity = {
        "contract_sha256": EVALUATOR_CONTRACT_SHA256,
        "replicate": replicate,
        "task_id": task["task_id"],
        "user_prompt": user_prompt,
    }
    return {
        "request_id": _canonical_sha256(identity),
        "task_id": task["task_id"],
        "replicate": replicate,
        "messages": [
            {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "function_name": "score_p2_analysis",
        "function_description": "Score coherence of the submitted intent-only analysis.",
        "response_schema": JUDGE_SCHEMA,
        "temperature": 0.0,
        "max_tokens": JUDGE_MAX_TOKENS,
    }


def _final_status(
    source_blind_passed: bool, audit: dict[str, Any] | None
) -> tuple[str, str | None]:
    if not source_blind_passed:
        return "fail", "semantic_coherence_failure"
    if audit is None:
        return "needs_review", "factual_evidence_unverified"
    if audit["factual_evidence_status"] == "contradicted":
        return "fail", "factual_evidence_contradicted"
    if audit["rubric_status"] == "fail":
        return "fail", "human_rubric_failure"
    if audit["factual_evidence_status"] == "verified":
        return "pass", None
    return "needs_review", "factual_evidence_not_verified"


def _validate_task(task: dict[str, Any]) -> None:
    required = {
        "task_id",
        "question",
        "input_files",
        "answer_contract",
        "expected_output_schema",
    }
    if set(task) != required:
        raise ValueError(f"task fields are invalid: {task.get('task_id', '')}")
    if task["answer_contract"] != "raw_json":
        raise ValueError(f"task answer contract is invalid: {task['task_id']}")


def _validate_judgment(value: dict[str, Any]) -> dict[str, Any]:
    allowed = {"request_id", "scores", "rationale", "model", "usage"}
    if not {"request_id", "scores", "rationale"}.issubset(value) or not set(value).issubset(allowed):
        raise ValueError("judge response fields are invalid")
    scores = value["scores"]
    if not isinstance(scores, dict) or set(scores) != set(SCORE_FIELDS):
        raise ValueError("judge score fields are invalid")
    if any(type(item) is not int or item < 0 or item > 2 for item in scores.values()):
        raise ValueError("judge scores must be integers from 0 to 2")
    if not isinstance(value["rationale"], str) or not value["rationale"].strip():
        raise ValueError("judge rationale must be non-empty")
    return {key: value[key] for key in value if key != "request_id"}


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
    if set(value) != required or value["task_id"] != task_id:
        raise ValueError(f"human audit fields or task_id are invalid: {task_id}")
    if value["strict_contract"] not in {"pass", "fail"}:
        raise ValueError(f"invalid strict_contract: {task_id}")
    scores = value["scores"]
    if not isinstance(scores, dict) or set(scores) != set(SCORE_FIELDS):
        raise ValueError(f"invalid human score fields: {task_id}")
    if any(type(score) is not int or score < 0 or score > 2 for score in scores.values()):
        raise ValueError(f"invalid human score value: {task_id}")
    if value["total"] != sum(scores.values()):
        raise ValueError(f"human score total mismatch: {task_id}")
    expected_rubric = "pass" if value["total"] >= 7 and min(scores.values()) >= 1 else "fail"
    if value["rubric_status"] != expected_rubric:
        raise ValueError(f"human rubric_status mismatch: {task_id}")
    if value["factual_evidence_status"] not in FACTUAL_STATUSES:
        raise ValueError(f"invalid factual status: {task_id}")
    if value["audit_protocol"] != HUMAN_AUDIT_PROTOCOL:
        raise ValueError(f"invalid audit protocol: {task_id}")
    if not isinstance(value["rationale"], str) or not value["rationale"].strip():
        raise ValueError(f"human rationale must be non-empty: {task_id}")
    checks = value["evidence_checks"]
    if not isinstance(checks, list) or not checks or any(
        not isinstance(item, str) or not item.strip() for item in checks
    ):
        raise ValueError(f"evidence_checks must be non-empty strings: {task_id}")
    return value


def _index(rows: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    return _index_by(rows, "task_id", label)


def _index_by(
    rows: list[dict[str, Any]], key: str, label: str
) -> dict[str, dict[str, Any]]:
    indexed = {str(row.get(key) or ""): row for row in rows}
    if "" in indexed or len(indexed) != len(rows):
        raise ValueError(f"{label} require unique non-empty {key}")
    return indexed


def _canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON constant: {value}")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line, parse_constant=_reject_constant)
        if not isinstance(value, dict):
            raise ValueError(f"JSONL row must be an object: {path}:{number}")
        rows.append(value)
    return rows


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline P2 share-bundle evaluator")
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--tasks", type=Path, required=True)
    prepare_parser.add_argument("--answers", type=Path, required=True)
    prepare_parser.add_argument("--deterministic-out", type=Path, required=True)
    prepare_parser.add_argument("--judge-requests", type=Path, required=True)
    prepare_parser.add_argument("--allow-subset", action="store_true")
    finalize_parser = subparsers.add_parser("finalize")
    finalize_parser.add_argument("--deterministic", type=Path, required=True)
    finalize_parser.add_argument("--judge-responses", type=Path, required=True)
    finalize_parser.add_argument("--human-audits", type=Path)
    finalize_parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "prepare":
        deterministic, requests = prepare(
            _read_jsonl(args.tasks),
            _read_jsonl(args.answers),
            allow_subset=args.allow_subset,
        )
        _write_jsonl(args.deterministic_out, deterministic)
        _write_jsonl(args.judge_requests, requests)
        print(f"prepared {len(deterministic)} answers and {len(requests)} judge requests")
        return 0

    scores = finalize(
        _read_jsonl(args.deterministic),
        _read_jsonl(args.judge_responses),
        _read_jsonl(args.human_audits) if args.human_audits else None,
    )
    _write_jsonl(args.out, scores)
    counts: dict[str, int] = {}
    for row in scores:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print(json.dumps(counts, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
