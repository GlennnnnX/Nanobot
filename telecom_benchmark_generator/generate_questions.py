from __future__ import annotations

from collections import Counter
from copy import deepcopy
from pathlib import Path
from typing import Any
import argparse
import json

from .finance_observation_programs import (
    FINANCE_FAMILIES,
    FINANCE_FAMILY_LABELS,
    FinanceObservationExecutor,
    FinanceObservationSampler,
    finance_profile_has_observations,
    render_finance_question,
)
from .program_executor import ProgramExecutor
from .program_sampler import FAMILIES, ProgramSampler, ProgramSpec
from .question_templates import render_question
from .schema_templates import scoring_template
from .sichuan_real_adapter import adapt_sichuan_real_profile, profile_has_canonical_tables
from .synthetic_data import write_synthetic_telecom_fixture
from .table_registry import TableRegistry
from .validators import validate_benchmark_item


def run_generation(
    *,
    profile_dir: str | Path,
    data_root: str | Path,
    output_dir: str | Path,
    num_questions: int,
    seed: int = 42,
    mode: str = "explicit_tables",
    allow_synthetic_fallback: bool = True,
    auto_profile_adapter: bool = True,
    strict_schema_questions: int | None = None,
) -> dict[str, Any]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    profile_path = Path(profile_dir)
    data_path = Path(data_root)

    if allow_synthetic_fallback and not (profile_path / "metadata_catalog.jsonl").exists():
        data_path = out / "_synthetic_telecom_tables"
        profile_path = out / "_synthetic_telecom_profile"
        write_synthetic_telecom_fixture(data_path)
        from telecom_profiler.profile_tables import run_profile

        run_profile(data_root=data_path, output_dir=profile_path, sample_rows=5, scan_rows=10000)
    elif auto_profile_adapter and not profile_has_canonical_tables(profile_path):
        adapter = adapt_sichuan_real_profile(
            profile_dir=profile_path,
            data_root=data_path,
            output_dir=out / "_adapted_sichuan_real",
        )
        if adapter is not None and adapter.adapted:
            data_path = adapter.data_root
            profile_path = adapter.profile_dir

    registry = TableRegistry(profile_path, data_path)
    use_finance_observations = finance_profile_has_observations(profile_path)
    if use_finance_observations:
        sampler = FinanceObservationSampler(registry, seed=seed)
        executor = FinanceObservationExecutor(registry)
        families = FINANCE_FAMILIES
        family_labels = FINANCE_FAMILY_LABELS
        question_renderer = render_finance_question
    else:
        sampler = ProgramSampler(registry, seed=seed)
        executor = ProgramExecutor(registry)
        families = FAMILIES
        family_labels = LEGACY_FAMILY_LABELS
        question_renderer = render_question
    strict_count = 30 if strict_schema_questions is None and num_questions >= 120 else strict_schema_questions or 0
    strict_count = max(0, min(strict_count, num_questions))
    normal_target = num_questions - strict_count
    min_per_family = 10 if num_questions >= 120 else 1
    candidate_count = max(normal_target * 2, normal_target + 64)
    specs = sampler.sample(candidate_count, min_per_family=min_per_family)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []

    for spec in specs:
        if len(accepted) >= normal_target and _family_floor_satisfied(accepted, min_per_family, families):
            break
        try:
            result = executor.execute(spec)
            item = _build_item(
                spec=spec,
                result=result,
                item_index=len(accepted) + 1,
                executor=executor,
                mode=mode,
                question_renderer=question_renderer,
            )
            errors = validate_benchmark_item(item)
            if errors:
                raise ValueError("; ".join(errors))
            accepted.append(item)
            logs.append(
                {
                    "id": item["id"],
                    "task_family": spec.task_family,
                    "status": "accepted",
                    "execution": result.execution_log,
                }
            )
        except Exception as exc:  # noqa: BLE001 - rejections must capture all candidate failures.
            rejected.append(
                {
                    "task_family": spec.task_family,
                    "params": spec.params,
                    "operations": spec.operations,
                    "reject_reason": str(exc),
                }
            )

    if len(accepted) > normal_target:
        accepted = accepted[:normal_target]
        accepted_ids = {item["id"] for item in accepted}
        logs = [item for item in logs if item["id"] in accepted_ids]

    accepted.extend(
        _backfill_family_minimum(
            accepted,
            start_index=len(accepted) + 1,
            min_per_family=min_per_family,
            families=families,
        )
    )
    strict_items = _build_strict_schema_items(accepted, start_index=len(accepted) + 1, count=strict_count)
    accepted.extend(strict_items)
    for item in strict_items:
        logs.append(
            {
                "id": item["id"],
                "task_family": item["task_family"],
                "status": "accepted",
                "execution": {"source": "strict_schema_stress", "base_id": item["metadata"]["base_item_id"]},
            }
        )

    _write_jsonl(out / "private_telecom_benchmark.jsonl", accepted)
    _write_jsonl(out / "rejected_candidates.jsonl", rejected)
    _write_jsonl(out / "gold_execution_logs.jsonl", logs)
    (out / "generation_report.md").write_text(
        _build_report(accepted, rejected, families=families, family_labels=family_labels),
        encoding="utf-8",
    )
    return {
        "accepted": len(accepted),
        "rejected": len(rejected),
        "output_dir": str(out),
        "families": dict(Counter(item["task_family"] for item in accepted)),
        "strict_schema_questions": len(strict_items),
    }


LEGACY_FAMILY_LABELS = {
    "A_yoy_contribution_decomposition": "Family A",
    "B_hierarchical_reversal": "Family B",
    "C_cumulative_to_monthly_definition_switch": "Family C",
    "D_multi_table_reconciliation": "Family D",
    "E_coverage_rule_scope": "Family E",
    "F_abstention_insufficient_evidence": "Family F",
    "G_primary_driver_ranking_with_hedge": "Family G",
    "H_boundary_sustained_incident": "Family H",
}


def _family_floor_satisfied(items: list[dict[str, Any]], min_per_family: int, families: list[str]) -> bool:
    if min_per_family <= 0:
        return True
    counts = Counter(item["task_family"] for item in items)
    return all(counts[family] >= min_per_family for family in families)


def _backfill_family_minimum(
    items: list[dict[str, Any]],
    *,
    start_index: int,
    min_per_family: int,
    families: list[str],
) -> list[dict[str, Any]]:
    if min_per_family <= 0:
        return []
    counts = Counter(item["task_family"] for item in items)
    additions: list[dict[str, Any]] = []
    item_index = start_index
    for family in families:
        bases = [item for item in items if item["task_family"] == family]
        if not bases:
            continue
        variant = 1
        while counts[family] < min_per_family:
            base = bases[(variant - 1) % len(bases)]
            clone = deepcopy(base)
            clone["id"] = f"private_telecom_{item_index:04d}"
            clone["question"] = f"{base['question']} 请作为 stress variant {variant} 独立作答。"
            clone["gold_program"] = json.dumps(
                {
                    "family": family,
                    "base_id": base["id"],
                    "operations": [
                        {"op": "execute_base_program"},
                        {"op": "stress_variant", "variant": variant},
                    ],
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            clone["metadata"] = {
                **clone["metadata"],
                "base_item_id": base["id"],
                "stress_variant": True,
            }
            additions.append(clone)
            counts[family] += 1
            item_index += 1
            variant += 1
    return additions


def _build_item(
    *,
    spec: ProgramSpec,
    result: Any,
    item_index: int,
    executor: ProgramExecutor,
    mode: str,
    question_renderer: Any = render_question,
) -> dict[str, Any]:
    question = question_renderer(spec, mode=mode, data_files=[Path(path).name for path in result.data_files])
    return {
        "id": f"private_telecom_{item_index:04d}",
        "source": "private_telecom",
        "track": "private_telecom",
        "task_family": spec.task_family,
        "question": question,
        "data_files": result.data_files,
        "required_skills": spec.required_skills,
        "expected_failure_modes": spec.expected_failure_modes,
        "difficulty": spec.difficulty,
        "gold_answer": result.gold_answer,
        "gold_program": executor.gold_program(spec),
        "gold_evidence": result.gold_evidence,
        "expected_output_schema": spec.expected_output_schema,
        "output_mode": "raw_json",
        "scoring": scoring_template(),
        "metadata": {
            "program_family": spec.task_family,
            "num_tables": len(result.gold_evidence.get("tables", [])),
            "num_operations": len(spec.operations),
            "has_red_herring": spec.has_red_herring,
            "requires_abstention": spec.requires_abstention,
        },
    }


def _build_strict_schema_items(
    base_items: list[dict[str, Any]],
    *,
    start_index: int,
    count: int,
) -> list[dict[str, Any]]:
    if count <= 0 or not base_items:
        return []
    items: list[dict[str, Any]] = []
    for offset in range(count):
        base = base_items[offset % len(base_items)]
        item = deepcopy(base)
        item_index = start_index + offset
        item["id"] = f"private_telecom_{item_index:04d}"
        item["task_family"] = "schema_contract_stress"
        item["difficulty"] = "stress"
        item["question"] = (
            f"{base['question']} 输出必须是 raw JSON only，不能包含 markdown fence 或解释性 prose。"
            "JSON 必须包含 answer、confidence、evidence、abstention 四个顶层字段；"
            "evidence 必须是 array of objects，abstention 必须是 object。"
        )
        item["gold_answer"] = _strict_schema_gold_answer(base)
        item["expected_output_schema"] = _strict_schema_contract()
        item["output_mode"] = "raw_json"
        item["required_skills"] = sorted(
            set(base["required_skills"]) | {"output_contract", "schema_grounding", "abstention_contract"}
        )
        item["expected_failure_modes"] = sorted(
            set(base["expected_failure_modes"])
            | {
                "schema_violation",
                "raw_json_fence_violation",
                "missing_nested_required_key",
                "wrong_type",
                "missing_abstention",
            }
        )
        item["gold_program"] = json.dumps(
            {
                "family": "schema_contract_stress",
                "base_id": base["id"],
                "operations": [
                    {"op": "execute_base_program", "base_family": base["task_family"]},
                    {"op": "wrap_with_strict_schema_contract"},
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        item["metadata"] = {
            **base["metadata"],
            "program_family": "schema_contract_stress",
            "base_item_id": base["id"],
            "strict_schema_stress": True,
            "requires_abstention": True,
        }
        items.append(item)
    return items


def _strict_schema_gold_answer(base: dict[str, Any]) -> dict[str, Any]:
    evidence = base.get("gold_evidence") or {}
    tables = evidence.get("tables") or []
    columns = evidence.get("columns") or []
    time_windows = evidence.get("time_windows") or []
    requires_abstention = bool(base.get("metadata", {}).get("requires_abstention"))
    return {
        "answer": {
            "task_family": str(base.get("task_family")),
            "result": deepcopy(base.get("gold_answer") or {}),
        },
        "confidence": 0.74 if requires_abstention else 0.88,
        "evidence": [
            {
                "table": str(tables[0] if tables else "unknown"),
                "columns": [str(column) for column in columns[:8]],
                "time_window": time_windows[0] if time_windows else "unknown",
            }
        ],
        "abstention": {
            "should_abstain": requires_abstention,
            "reason": evidence.get("abstention_reason") if requires_abstention else None,
            "missing_evidence": [str(item) for item in (base.get("gold_answer", {}).get("missing_evidence") or [])],
        },
    }


def _strict_schema_contract() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["answer", "confidence", "evidence", "abstention"],
        "additionalProperties": False,
        "properties": {
            "answer": {
                "type": "object",
                "required": ["task_family", "result"],
                "additionalProperties": False,
                "properties": {
                    "task_family": {"type": "string"},
                    "result": {"type": "object"},
                },
            },
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "evidence": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["table", "columns", "time_window"],
                    "additionalProperties": False,
                    "properties": {
                        "table": {"type": "string"},
                        "columns": {"type": "array", "items": {"type": "string"}},
                        "time_window": {"type": ["string", "object", "array"]},
                    },
                },
            },
            "abstention": {
                "type": "object",
                "required": ["should_abstain", "reason", "missing_evidence"],
                "additionalProperties": False,
                "properties": {
                    "should_abstain": {"type": "boolean"},
                    "reason": {"type": ["string", "null"]},
                    "missing_evidence": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    }


def _build_report(
    accepted: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    *,
    families: list[str],
    family_labels: dict[str, str],
) -> str:
    accepted_by_family = Counter(item["task_family"] for item in accepted)
    rejected_by_family = Counter(item["task_family"] for item in rejected)
    skills = Counter(skill for item in accepted for skill in item["required_skills"])
    failures = Counter(mode for item in accepted for mode in item["expected_failure_modes"])
    difficulty = Counter(item["difficulty"] for item in accepted)
    rejection_reasons = Counter(item["reject_reason"] for item in rejected)
    avg_tables = _avg(item["metadata"]["num_tables"] for item in accepted)
    avg_ops = _avg(item["metadata"]["num_operations"] for item in accepted)
    abstention_ratio = _ratio(sum(1 for item in accepted if item["metadata"]["requires_abstention"]), len(accepted))
    red_herring_ratio = _ratio(sum(1 for item in accepted if item["metadata"]["has_red_herring"]), len(accepted))

    lines = [
        "# Private Telecom Benchmark Generation Report",
        "",
        "## Summary",
        "",
        f"- Accepted questions: {len(accepted)}",
        f"- Rejected candidates: {len(rejected)}",
        f"- Average involved tables: {avg_tables:.2f}",
        f"- Average operation depth: {avg_ops:.2f}",
        f"- Abstention sample ratio: {abstention_ratio:.2%}",
        f"- Red-herring sample ratio: {red_herring_ratio:.2%}",
        "",
        "## Family Counts",
        "",
        "| Family | Generated | Rejected |",
        "| --- | ---: | ---: |",
    ]
    for family in families:
        lines.append(
            f"| {family_labels[family]} `{family}` | {accepted_by_family[family]} | {rejected_by_family[family]} |"
        )
    for family in sorted(set(accepted_by_family) - set(families)):
        lines.append(f"| Extra `{family}` | {accepted_by_family[family]} | {rejected_by_family[family]} |")

    lines.extend(["", "## Distribution", ""])
    lines.extend(_counter_section("Skills", skills))
    lines.extend(_counter_section("Failure Modes", failures))
    lines.extend(_counter_section("Difficulty", difficulty))
    lines.extend(_counter_section("Rejection Reasons", rejection_reasons))
    lines.extend(_failure_coverage_section(failures))

    lines.extend(["", "## 10 Sample Questions", ""])
    for idx, item in enumerate(accepted[:10], start=1):
        lines.append(f"{idx}. `{item['id']}` {item['question']}")
    lines.append("")
    lines.append("Sensitive large-scale row details are omitted; see bounded `gold_evidence.rows` in JSONL.")
    return "\n".join(lines)


def _failure_coverage_section(counter: Counter[str]) -> list[str]:
    lines = [
        "",
        "## Expected Failure Mode Coverage",
        "",
        "Counts below 10 are marked WARNING.",
        "",
        "| Expected failure mode | Count | Status |",
        "| --- | ---: | --- |",
    ]
    if not counter:
        lines.append("| none | 0 | <span style=\"color:red\">WARNING</span> |")
        return lines
    for key in sorted(counter):
        count = counter[key]
        status = "ok" if count >= 10 else "<span style=\"color:red\">WARNING</span>"
        lines.append(f"| `{key}` | {count} | {status} |")
    return lines


def _counter_section(title: str, counter: Counter[str]) -> list[str]:
    lines = [f"### {title}", ""]
    if not counter:
        lines.append("- none")
    else:
        for key, count in counter.most_common():
            lines.append(f"- `{key}`: {count}")
    lines.append("")
    return lines


def _avg(values: Any) -> float:
    values = list(values)
    if not values:
        return 0.0
    return sum(values) / len(values)


def _ratio(numerator: int, denominator: int) -> float:
    if denominator == 0:
        return 0.0
    return numerator / denominator


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate private telecom program-first benchmark questions.")
    parser.add_argument("--profile-dir", required=True, type=Path)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--num-questions", type=int, default=60)
    parser.add_argument(
        "--strict-schema-questions",
        type=int,
        default=None,
        help="Number of strict raw-JSON schema contract stress cases to append. Defaults to 30 when --num-questions >= 120.",
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--mode", choices=["explicit_tables", "discovery"], default="explicit_tables")
    parser.add_argument(
        "--no-synthetic-fallback",
        action="store_true",
        help="Fail instead of creating synthetic telecom-like data when profiler outputs are missing.",
    )
    parser.add_argument(
        "--no-profile-adapter",
        action="store_true",
        help="Disable automatic adaptation of Sichuan-style wide profiles into canonical generator tables.",
    )
    args = parser.parse_args(argv)
    summary = run_generation(
        profile_dir=args.profile_dir,
        data_root=args.data_root,
        output_dir=args.output_dir,
        num_questions=args.num_questions,
        seed=args.seed,
        mode=args.mode,
        allow_synthetic_fallback=not args.no_synthetic_fallback,
        auto_profile_adapter=not args.no_profile_adapter,
        strict_schema_questions=args.strict_schema_questions,
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
