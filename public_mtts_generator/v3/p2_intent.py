from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from hybrid_benchmark.task_views import assert_agent_safe_task, assert_gold_safe_row

from .business_contract import business_objective
from .models import TaskProgramIR
from .semantic_render import _assert_no_internal_leakage


RENDER_CONTRACT = "intent_only_feasibility_v1"
SCORING_CONTRACT = "generator_v3_p2_hybrid_v1"
OUTPUT_FIELDS = (
    "decision",
    "metric_definition",
    "temporal_scope",
    "evidence",
    "uncertainties",
)
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": list(OUTPUT_FIELDS),
    "properties": {
        "decision": {"type": "string"},
        "metric_definition": {"type": "string"},
        "temporal_scope": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "uncertainties": {"type": "array", "items": {"type": "string"}},
    },
}


def render_intent_only(program: TaskProgramIR, context: Mapping[str, Any]) -> str:
    objective = business_objective(program, context)
    source_lines = []
    for source in program.source_roles:
        details = [f"columns {', '.join(source.required_columns)}"]
        if source.entity_keys:
            details.append(f"entity keys {', '.join(source.entity_keys)}")
        if source.temporal_axis is not None:
            details.append(
                f"time column {source.temporal_axis.column} at "
                f"{source.temporal_axis.grain} grain"
            )
        source_lines.append(f"- `{source.role}`: {'; '.join(details)}.")
    lines = [
        "Analyze the supplied Recruit Restaurant logical tables.",
        "",
        f"Business intent: {objective}",
        "",
        "Data catalog:",
        *source_lines,
        (
            f"Analysis window: `{context['window_start']}` inclusive through "
            f"`{context['window_end']}` exclusive."
        ),
        "",
        (
            "The business request intentionally does not prescribe a metric formula, "
            "eligibility rule, temporal anchor, join order, or ranking procedure. Choose "
            "and state a defensible analysis contract before applying it. Do not imply "
            "that an unstated definition is uniquely required."
        ),
        "",
        "Return exactly one raw JSON object with only these fields:",
        "- `decision`: the selected business case and concise conclusion.",
        "- `metric_definition`: an operational definition using catalog fields.",
        "- `temporal_scope`: explicit boundaries and temporal anchors.",
        "- `evidence`: 2–6 concrete observations supporting the decision.",
        "- `uncertainties`: 1–4 material assumptions or alternative definitions.",
        "",
        "Do not return Markdown or prose outside the JSON object.",
    ]
    text = "\n".join(lines)
    _assert_no_internal_leakage(program, text)
    return text


def materialize_p2_slice(
    agent_tasks: Sequence[Mapping[str, Any]],
    gold_rows: Sequence[Mapping[str, Any]],
    *,
    task_ids: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    agents = _index(agent_tasks, side="agent")
    gold = _index(gold_rows, side="gold")
    if set(agents) != set(gold):
        raise ValueError("source agent/gold task_id sets differ")
    if not task_ids or len(task_ids) != len(set(task_ids)):
        raise ValueError("task_ids must be a non-empty unique sequence")
    missing = sorted(set(task_ids) - set(agents))
    if missing:
        raise ValueError(f"unknown task_ids: {','.join(missing)}")

    derived_agents: list[dict[str, Any]] = []
    derived_gold: list[dict[str, Any]] = []
    for task_id in sorted(task_ids):
        agent = deepcopy(agents[task_id])
        gold_row = deepcopy(gold[task_id])
        program_payload = gold_row.get("gold_program", {}).get("task_program_ir")
        context = gold_row.get("gold_program", {}).get("context")
        if not isinstance(program_payload, dict) or not isinstance(context, dict):
            raise ValueError(f"invalid gold program for {task_id}")
        if agent.get("input_context", {}).get("context") != context:
            raise ValueError(f"agent/gold context mismatch for {task_id}")
        program = TaskProgramIR.from_dict(program_payload)
        question = render_intent_only(program, context)
        agent.update(
            {
                "question": question,
                "metrics": ["p2_hybrid_analysis"],
                "answer_contract": "raw_json",
                "expected_output_schema": deepcopy(OUTPUT_SCHEMA),
                "output_mode": "raw_json",
            }
        )
        source_scoring = deepcopy(gold_row["scoring"])
        provenance = deepcopy(gold_row["provenance"])
        provenance.update(
            {
                "p2_source_scoring_sha256": _canonical_sha256(source_scoring),
                "p2_render_contract": RENDER_CONTRACT,
                "p2_question_sha256": hashlib.sha256(question.encode()).hexdigest(),
            }
        )
        gold_row["provenance"] = provenance
        gold_row["scoring"] = {
            "contract": SCORING_CONTRACT,
            "reference_answer_role": "non_unique_reference_only",
            "required_output_fields": list(OUTPUT_FIELDS),
        }
        gold_row["validation"] = {
            **deepcopy(gold_row["validation"]),
            "p2_reference_not_unique": True,
        }
        assert_agent_safe_task(agent)
        assert_gold_safe_row(gold_row)
        derived_agents.append(agent)
        derived_gold.append(gold_row)
    return derived_agents, derived_gold


def write_p2_artifact(
    *,
    agents: list[dict[str, Any]],
    gold: list[dict[str, Any]],
    output_dir: Path,
    source_agent_path: Path,
    source_gold_path: Path,
    artifact_kind: str = "generator_v3_p2_intent_feasibility_pilot",
    status: str = "non_unique_reference_hybrid_evaluation_only",
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("output directory must be absent or empty")
    output_dir.mkdir(parents=True, exist_ok=True)
    agent_path = output_dir / "agent_tasks.p2_intent_only.jsonl"
    gold_path = output_dir / "gold_key.p2_intent_only.jsonl"
    _write_jsonl(agent_path, agents)
    _write_jsonl(gold_path, gold)
    manifest = {
        "artifact_kind": artifact_kind,
        "status": status,
        "render_contract": RENDER_CONTRACT,
        "scoring_contract": SCORING_CONTRACT,
        "selected_task_ids": [row["task_id"] for row in agents],
        "task_count": len(agents),
        "source": {
            "agent_tasks_sha256": _file_sha256(source_agent_path),
            "gold_key_sha256": _file_sha256(source_gold_path),
        },
        "files": {
            agent_path.name: _file_sha256(agent_path),
            gold_path.name: _file_sha256(gold_path),
        },
    }
    _write_json(output_dir / "p2_intent_manifest.json", manifest)
    return manifest


def _index(
    rows: Sequence[Mapping[str, Any]], *, side: str
) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row in rows:
        value = deepcopy(dict(row))
        (assert_agent_safe_task if side == "agent" else assert_gold_safe_row)(value)
        task_id = value["task_id"]
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = value
    return indexed


def _canonical_sha256(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(
            json.dumps(
                row,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent-tasks", type=Path, required=True)
    parser.add_argument("--gold-key", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--task-id", action="append", dest="task_ids", required=True)
    args = parser.parse_args()
    agents, gold = materialize_p2_slice(
        _read_jsonl(args.agent_tasks),
        _read_jsonl(args.gold_key),
        task_ids=args.task_ids,
    )
    manifest = write_p2_artifact(
        agents=agents,
        gold=gold,
        output_dir=args.output_dir,
        source_agent_path=args.agent_tasks,
        source_gold_path=args.gold_key,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
