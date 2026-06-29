from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
import argparse
import json

from .program_executor import ProgramExecutor
from .program_sampler import FAMILIES, ProgramSampler, ProgramSpec
from .question_templates import render_question
from .schema_templates import scoring_template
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

    registry = TableRegistry(profile_path, data_path)
    sampler = ProgramSampler(registry, seed=seed)
    executor = ProgramExecutor(registry)
    specs = sampler.sample(max(num_questions * 3, num_questions + 16))
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []

    for spec in specs:
        if len(accepted) >= num_questions:
            break
        try:
            result = executor.execute(spec)
            item = _build_item(
                spec=spec,
                result=result,
                item_index=len(accepted) + 1,
                executor=executor,
                mode=mode,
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

    _write_jsonl(out / "private_telecom_benchmark.jsonl", accepted)
    _write_jsonl(out / "rejected_candidates.jsonl", rejected)
    _write_jsonl(out / "gold_execution_logs.jsonl", logs)
    (out / "generation_report.md").write_text(
        _build_report(accepted, rejected),
        encoding="utf-8",
    )
    return {
        "accepted": len(accepted),
        "rejected": len(rejected),
        "output_dir": str(out),
        "families": dict(Counter(item["task_family"] for item in accepted)),
    }


def _build_item(
    *,
    spec: ProgramSpec,
    result: Any,
    item_index: int,
    executor: ProgramExecutor,
    mode: str,
) -> dict[str, Any]:
    question = render_question(spec, mode=mode, data_files=[Path(path).name for path in result.data_files])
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
        "scoring": scoring_template(),
        "metadata": {
            "program_family": spec.task_family,
            "num_tables": len(result.gold_evidence.get("tables", [])),
            "num_operations": len(spec.operations),
            "has_red_herring": spec.has_red_herring,
            "requires_abstention": spec.requires_abstention,
        },
    }


def _build_report(accepted: list[dict[str, Any]], rejected: list[dict[str, Any]]) -> str:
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
    family_labels = {
        "A_yoy_contribution_decomposition": "Family A",
        "B_hierarchical_reversal": "Family B",
        "C_cumulative_to_monthly_definition_switch": "Family C",
        "D_multi_table_reconciliation": "Family D",
        "E_coverage_rule_scope": "Family E",
        "F_abstention_insufficient_evidence": "Family F",
        "G_primary_driver_ranking_with_hedge": "Family G",
        "H_boundary_sustained_incident": "Family H",
    }
    for family in FAMILIES:
        lines.append(
            f"| {family_labels[family]} `{family}` | {accepted_by_family[family]} | {rejected_by_family[family]} |"
        )

    lines.extend(["", "## Distribution", ""])
    lines.extend(_counter_section("Skills", skills))
    lines.extend(_counter_section("Failure Modes", failures))
    lines.extend(_counter_section("Difficulty", difficulty))
    lines.extend(_counter_section("Rejection Reasons", rejection_reasons))

    lines.extend(["", "## 10 Sample Questions", ""])
    for idx, item in enumerate(accepted[:10], start=1):
        lines.append(f"{idx}. `{item['id']}` {item['question']}")
    lines.append("")
    lines.append("Sensitive large-scale row details are omitted; see bounded `gold_evidence.rows` in JSONL.")
    return "\n".join(lines)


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
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--mode", choices=["explicit_tables", "discovery"], default="explicit_tables")
    parser.add_argument(
        "--no-synthetic-fallback",
        action="store_true",
        help="Fail instead of creating synthetic telecom-like data when profiler outputs are missing.",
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
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
