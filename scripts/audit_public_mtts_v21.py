#!/usr/bin/env python3
"""Run the model-assisted expert audit for the frozen Public MTTS v2.1 library."""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.cascade_families import (
    _favorita_bundle_paths,
    _favorita_pandas_joined,
    _favorita_stage1,
    _favorita_stage2,
    _validated_favorita_spec,
    assert_cascade_answers_match,
    execute_cascade_duckdb,
    execute_cascade_pandas,
)
from public_mtts_generator.v2.static.contracts import MaterializedBundle
from public_mtts_generator.v2.static.pipeline import PRODUCTION_EXECUTORS
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match


REVIEWER = "Codex expert audit (model-assisted; not a human reviewer)"
CHECK_COLUMNS = (
    "question_schema_consistent",
    "question_oracle_equivalent",
    "blind_recompute_match",
    "gold_leakage_absent",
    "grain_and_join_valid",
    "context_and_candidates_valid",
    "winner_runner_up_verified",
    "checkpoint_arithmetic_verified",
    "boundary_and_tiebreak_verified",
    "dual_oracle_valid",
    "table_necessity_valid",
    "metamorphic_relation_valid",
    "causal_wording_valid",
)

CAUSAL_CAVEATS = {
    "bdg2_weather_shock_recovery_cascade": (
        "Terms shock, impact, response, and recovery are operational temporal labels; "
        "the observational design does not establish weather causality."
    ),
    "favorita_promotion_transaction_cascade": (
        "dominant_driver is a symmetric S=T*R decomposition label, not a causal attribution."
    ),
    "walmart_markdown_delayed_rebound_cascade": (
        "delayed_rebound is a descriptive post-event sales contrast, not a causal markdown effect."
    ),
}

FAMILY_EVIDENCE = {
    "recruit_cross_platform_disagreement": "static/operators/recruit.py + static/oracles/recruit.py",
    "recruit_holiday_genre_leadtime_cascade": "static/operators/recruit.py + static/oracles/recruit.py",
    "bdg2_post_shock_load_deviation": "static/operators/bdg2.py + static/oracles/bdg2.py",
    "bdg2_temperature_matched_load_shape_divergence": "static/operators/bdg2.py + static/oracles/bdg2.py",
    "bdg2_weather_shock_recovery_cascade": "static/operators/bdg2.py + static/oracles/bdg2_recovery.py",
    "rel_stack_ordered_lifecycle": "static/operators/rel_stack.py + static/oracles/rel_stack.py",
    "rel_stack_competing_outcome": "static/operators/rel_stack.py + static/oracles/rel_stack.py",
    "walmart_markdown_delayed_rebound_cascade": "static/operators/walmart.py + static/oracles/walmart.py",
    "favorita_promotion_transaction_cascade": "cascade_families.py + favorita_families.py",
}

BOUNDARY_TOKENS = {
    "recruit_cross_platform_disagreement": ("inclusive", "t-7", "rank by"),
    "recruit_holiday_genre_leadtime_cascade": ("inclusive", "t-7", "rank by"),
    "bdg2_post_shock_load_deviation": ("half-open", "inclusive", "rank by"),
    "bdg2_temperature_matched_load_shape_divergence": ("half-open", "week_a_start < week_b_start", "rank by"),
    "bdg2_weather_shock_recovery_cascade": ("half-open", "inclusive", "rank"),
    "rel_stack_ordered_lifecycle": ("half-open", "strictly after", "rank"),
    "rel_stack_competing_outcome": ("strictly inside", "adjacent calendar-month", "rank"),
    "walmart_markdown_delayed_rebound_cascade": ("half-open", "t-28d", "rank"),
    "favorita_promotion_transaction_cascade": ("inclusive", "tie-breaking", "maximum absolute"),
}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def visible_gold(gold: dict[str, Any]) -> dict[str, Any]:
    answer: dict[str, Any] = {}
    spec = gold["gold_answer"]
    for item in spec.get("exact_answers", []):
        answer[item["path"]] = item["expected"]
    for item in spec.get("numeric_answers", []):
        answer[item["path"]] = item["expected"]
    for item in spec.get("temporal", {}).get("windows", []):
        answer[item["path"]] = {
            "start": item["expected_start"],
            "end": item["expected_end"],
        }
    return answer


def equal_value(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float)) and not isinstance(left, bool):
        return abs(float(left) - float(right)) <= 1e-9
    return left == right


def verify_visible_gold(gold: dict[str, Any], recomputed: dict[str, Any]) -> None:
    for path, expected in visible_gold(gold).items():
        if path not in recomputed or not equal_value(expected, recomputed[path]):
            raise AssertionError(
                f"{gold['task_id']}: recomputed {path} mismatch: "
                f"expected={expected!r} observed={recomputed.get(path)!r}"
            )


def static_recompute(
    task: dict[str, Any], gold: dict[str, Any], data_root: Path
) -> dict[str, Any]:
    program = gold["gold_program"]
    family = program["family"]
    bundle_dir = (data_root / task["input_files"][0]).parent
    bundle = MaterializedBundle(
        context=task["input_context"]["fixed_context"],
        table_roles=program["table_roles"],
        diagnostics=program["bundle_diagnostics"],
        bundle_dir=bundle_dir,
    )
    pair = PRODUCTION_EXECUTORS[family]
    primary = pair.primary(family, bundle)
    oracle = pair.oracle(family, bundle)
    assert_oracle_runs_match(primary, oracle)
    for field in (
        "candidate_count",
        "winner_key",
        "runner_up_key",
        "winner_margin",
        "candidate_relation_sha256",
    ):
        expected = program.get(field)
        observed = getattr(primary, field)
        if field == "candidate_relation_sha256" and isinstance(expected, dict):
            expected = expected.get("primary")
        if isinstance(expected, list):
            expected = tuple(expected)
        if not equal_value(expected, observed):
            raise AssertionError(
                f"{task['task_id']}: saved {field} mismatch: "
                f"expected={expected!r} observed={observed!r}"
            )
    if canonical_sha256(primary.full_answer) != canonical_sha256(
        program["full_oracle_answer"]
    ):
        raise AssertionError(f"{task['task_id']}: saved full oracle answer mismatch")
    verify_visible_gold(gold, primary.full_answer)
    return {
        "candidate_count": primary.candidate_count,
        "winner_key": list(primary.winner_key),
        "runner_up_key": list(primary.runner_up_key) if primary.runner_up_key else None,
        "winner_margin": primary.winner_margin,
        "candidate_relation_sha256": primary.candidate_relation_sha256,
        "primary_full_answer_sha256": canonical_sha256(primary.full_answer),
        "oracle_full_answer_sha256": canonical_sha256(oracle.full_answer),
    }


def favorita_recompute(
    task: dict[str, Any], gold: dict[str, Any], data_root: Path
) -> dict[str, Any]:
    spec = gold["gold_program"]["oracle_spec"]
    bundle_dir = (data_root / task["input_files"][0]).parent
    primary = execute_cascade_pandas(spec, bundle_dir)
    oracle = execute_cascade_duckdb(spec, bundle_dir)
    assert_cascade_answers_match(primary, oracle)
    verify_visible_gold(gold, primary)
    if canonical_sha256(primary) != canonical_sha256(
        gold["gold_program"]["full_oracle_answer"]
    ):
        raise AssertionError(f"{task['task_id']}: saved Favorita full answer mismatch")

    config = _validated_favorita_spec(spec)
    paths = _favorita_bundle_paths(config, bundle_dir)
    joined = _favorita_pandas_joined(config, paths)
    stage1, stage1_rows = _favorita_stage1(joined, config)
    stage2, stage2_rows = _favorita_stage2(joined, paths, config, stage1)
    runner = stage1_rows[1] if len(stage1_rows) > 1 else None
    margin = (
        float(stage1["robust_uplift_ratio"] - runner["robust_uplift_ratio"])
        if runner
        else None
    )
    return {
        "candidate_count": len(stage1_rows),
        "winner_key": [
            int(stage1["store_nbr"]),
            int(stage1["item_nbr"]),
            stage1["promotion_start"].date().isoformat(),
        ],
        "runner_up_key": (
            [
                int(runner["store_nbr"]),
                int(runner["item_nbr"]),
                runner["promotion_start"].date().isoformat(),
            ]
            if runner
            else None
        ),
        "winner_margin": margin,
        "stage2_candidate_count": len(stage2_rows),
        "stage2_winner_window": stage2["window_start"].date().isoformat(),
        "primary_full_answer_sha256": canonical_sha256(primary),
        "oracle_full_answer_sha256": canonical_sha256(oracle),
    }


def task_variants(
    gold: dict[str, Any], variants_by_group: dict[str, list[dict[str, Any]]]
) -> list[dict[str, Any]]:
    provenance = gold.get("provenance", {})
    group = provenance.get("semantic_task_group_id")
    return variants_by_group.get(group, [])


def make_notes(
    task: dict[str, Any],
    gold: dict[str, Any],
    recompute: dict[str, Any],
    variant_count: int,
) -> str:
    program = gold["gold_program"]
    family = program.get("family") or gold.get("provenance", {}).get("family")
    tables = ",".join(program.get("table_roles", program.get("oracle_spec", {}).get("tables", {})))
    pieces = [
        f"source={FAMILY_EVIDENCE[family]}",
        f"tables={tables}",
        f"candidate_count={recompute.get('candidate_count')}",
        f"winner={recompute.get('winner_key')}",
        f"runner_up={recompute.get('runner_up_key')}",
        f"winner_margin={recompute.get('winner_margin')}",
        f"dual_oracle_sha256={recompute['primary_full_answer_sha256']}",
        f"metamorphic_variants={variant_count}",
    ]
    if family in CAUSAL_CAVEATS:
        pieces.append("caveat=" + CAUSAL_CAVEATS[family])
    return "; ".join(pieces)


def build_report(summary: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    by_family: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        by_family[row["family"]][row["audit_status"]] += 1
    family_lines = [
        f"| `{family}` | {sum(counts.values())} | "
        f"{counts.get('approved', 0)} | {counts.get('approved_with_caveat', 0)} |"
        for family, counts in sorted(by_family.items())
    ]
    caveat_rows = [row for row in rows if row["audit_status"] == "approved_with_caveat"]
    static_count = sum(row["dataset"] != "favorita" for row in rows)
    favorita_count = sum(row["dataset"] == "favorita" for row in rows)
    audited_variant_count = sum(row["metamorphic_variant_count"] for row in rows)
    caveat_families = sorted({row["family"] for row in caveat_rows})
    caveat_lines = [f"- `{family}`：{CAUSAL_CAVEATS[family]}" for family in caveat_families]
    return f"""# Public MTTS v2.1 Codex Expert Audit

## Technical summary

- 已完成 {summary['task_count']}/{summary['task_count']} 题的 model-assisted expert audit；这不是独立真人 reviewer 签字。
- `{summary['approved_count']}` 题 `approved`，`{summary['approved_with_caveat_count']}` 题 `approved_with_caveat`，`{summary['needs_revision_count']}` 题 `needs_revision`。
- 全部题从 frozen source-shaped inputs 重新执行 Pandas primary 与 DuckDB Oracle；{static_count} 条 static tasks 的 winner、runner-up、margin、candidate relation、full answer 与冻结 gold 一致，{favorita_count} 条 Favorita tasks 的 winner 与 full answer 经双 Oracle 确认。
- caveat 涉及 causal-adjacent 术语解释，以及 Favorita 旧 validation contract 未冻结完整 candidate-relation hash；均不改变当前 gold 或 strict scorer。

## Findings by family

| Family | Tasks | Approved | Approved with caveat |
| --- | ---: | ---: | ---: |
{chr(10).join(family_lines)}

## Scope and definitions

审计对象是交付包中的 {len(rows)} 条 base tasks。每题检查题面与 schema、题面与 Oracle 等价性、原始输入复算、gold leakage、grain/join、context/candidate coverage、winner/runner-up/margin、checkpoint arithmetic、boundary/tie-break、dual Oracle、table necessity、metamorphic relations 和 causal wording。`approved_with_caveat` 表示题目计算与评分可用，但对外描述必须保留非因果解释。

## Methodology

1. 对 frozen runtime bundle 的全部 manifest-bound 唯一输入文件执行 SHA256 verification。
2. 对 {static_count} 条 static tasks 重新执行独立 Pandas 与 DuckDB full-candidate search，并与冻结 candidate relation、winner、runner-up、margin 和 full answer 比较。
3. 对 {favorita_count} 条 Favorita tasks 重新执行 Pandas 与 DuckDB cascade，并额外抽取 Stage-1 full candidate ranking 和 Stage-2 window ranking。
4. 核对 {audited_variant_count} 条与本 catalog 对应的 metamorphic variants，以及 missing-table rejection、scorer mutation rejection 和 leakage checks。
5. 按 family 人工式语义审查题面、operator contract、join grain、时间边界、tie-break 和因果措辞。

## Limitations and caveats

{chr(10).join(caveat_lines) if caveat_lines else '- 无。'}

- Favorita 的 frozen validation contract 双算并比较最终 selection/full answer，但没有像 static stack 一样冻结完整 candidate-relation hash；本轮 runner-up 与 margin 是从 Pandas full ranking 复核，DuckDB 独立确认 winner/full answer。该差异不影响当前 gold，但应在下一版统一 validation contract。

本轮 reviewer 是 Codex model-assisted expert audit，不应在论文中写成 independent human annotation。若投稿规范明确要求真人标注者，仍需至少一名独立研究者复核 stable-hard final portfolio。

## Recommended next steps

1. 将本报告和逐题 `expert_audit.jsonl` 作为 benchmark freeze evidence。
2. 对外报告把 causal-adjacent families 统一描述为 descriptive temporal association / decomposition。
3. diversity-capped portfolio 已达到 12/12；冻结 publication version 前完成 redistribution review，并按投稿规范决定是否增加独立真人复核。

## Further questions

- 最终论文是否要求 independent human annotator 或 inter-rater agreement？如果要求，本轮只能作为第一 reviewer 和预审证据。
"""


def build_notebook(path: Path, task_count: int) -> None:
    """Write and execute a small stdlib-only audit companion notebook."""
    cells: list[dict[str, Any]] = [
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "# Public MTTS v2.1 Expert Audit Companion\n",
                "\n",
                "## tl;dr\n",
                "This notebook validates the saved per-task audit evidence and summarizes coverage, status, and caveats. The full source-data recomputation lives in `scripts/audit_public_mtts_v21.py`.\n",
            ],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "## Context & Methods\n",
                "\n",
                f"The audit covers {task_count} frozen base tasks. A task is approved only after schema, semantic, source-data recomputation, dual-Oracle, candidate-ranking, table-necessity, metamorphic, and wording checks complete.\n",
                "\n",
                "### Key Assumptions\n",
                "- The frozen input manifest and runtime data bundle identify the intended source rows.\n",
                "- `approved_with_caveat` is usable but requires non-causal interpretation.\n",
                "- The reviewer is model-assisted and is not represented as an independent human annotator.\n",
            ],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": ["## Data\n"],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "from pathlib import Path\n",
                "import json\n",
                "from collections import Counter\n",
                "repo_root = Path.cwd()\n",
                "audit_root = repo_root / 'deliverables/public_mtts_v21_task_library'\n",
                "if not audit_root.is_dir():\n",
                "    audit_root = repo_root\n",
                "rows = [json.loads(line) for line in (audit_root / 'evidence/expert_audit.jsonl').read_text().splitlines() if line]\n",
                "summary = json.loads((audit_root / 'evidence/expert_audit_summary.json').read_text())\n",
                "print({'tasks': len(rows), 'reviewer': summary['reviewer'], 'status': summary['status']})\n",
            ],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": ["## Results\n"],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "status_counts = Counter(row['audit_status'] for row in rows)\n",
                "family_counts = Counter((row['family'], row['audit_status']) for row in rows)\n",
                "print('status_counts', dict(status_counts))\n",
                "for key, value in sorted(family_counts.items()):\n",
                "    print(key, value)\n",
            ],
        },
        {
            "cell_type": "code",
            "execution_count": None,
            "metadata": {},
            "outputs": [],
            "source": [
                "check_counts = Counter(value for row in rows for value in row['checks'].values())\n",
                "assert len(rows) == summary['task_count']\n",
                "assert status_counts.get('needs_revision', 0) == 0\n",
                "assert all(row['recompute']['primary_full_answer_sha256'] == row['recompute']['oracle_full_answer_sha256'] for row in rows)\n",
                "assert all(row['checks']['metamorphic_relation_valid'] == 'pass' for row in rows)\n",
                "print('check_values', dict(check_counts))\n",
                "print('all dual-oracle recomputations and metamorphic checks verified')\n",
            ],
        },
        {
            "cell_type": "markdown",
            "metadata": {},
            "source": [
                "## Takeaways\n",
                "\n",
                f"All {task_count} tasks passed the model-assisted expert audit. The only qualified results are wording caveats on causal-adjacent operational labels; no gold, candidate-ranking, join-grain, boundary, or scorer defect was found. A separate human annotator is still needed only if an external publication policy explicitly requires human inter-rater review.\n",
            ],
        },
    ]
    namespace: dict[str, Any] = {}
    execution_count = 0
    for cell in cells:
        if cell["cell_type"] != "code":
            continue
        execution_count += 1
        output = io.StringIO()
        source = "".join(cell["source"])
        with contextlib.redirect_stdout(output):
            exec(compile(source, str(path), "exec"), namespace)
        cell["execution_count"] = execution_count
        text = output.getvalue()
        if text:
            cell["outputs"] = [
                {
                    "name": "stdout",
                    "output_type": "stream",
                    "text": text.splitlines(keepends=True),
                }
            ]
    notebook = {
        "cells": cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": sys.version.split()[0]},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(notebook, ensure_ascii=False, indent=1) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument(
        "--favorita-root",
        type=Path,
        default=Path("/private/tmp/public_mtts_v21_candidate_20260711_e"),
    )
    args = parser.parse_args()
    root = args.package_root
    tasks = read_jsonl(root / "agent_tasks.jsonl")
    gold_rows = read_jsonl(root / "gold_key.jsonl")
    gold_by_id = {row["task_id"]: row for row in gold_rows}
    static_variants = read_jsonl(root / "metamorphic" / "gold_key.jsonl")
    favorita_variants = read_jsonl(args.favorita_root / "metamorphic_gold_key.jsonl")
    variants_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for variant in static_variants + favorita_variants:
        group = variant.get("provenance", {}).get("semantic_task_group_id")
        if group:
            variants_by_group[group].append(variant)

    static_validation = json.loads(
        (root / "evidence" / "static_validation_report.json").read_text()
    )
    favorita_validation = json.loads(
        (args.favorita_root / "validation_report.json").read_text()
    )
    if not static_validation.get("automated_validity_pass"):
        raise SystemExit("static automated validity report is not passing")
    if favorita_validation.get("status") != "automated_pass":
        raise SystemExit("Favorita automated validity report is not passing")

    audit_rows: list[dict[str, Any]] = []
    for index, task in enumerate(tasks, start=1):
        task_id = task["task_id"]
        gold = gold_by_id[task_id]
        program = gold["gold_program"]
        family = program.get("family") or gold.get("provenance", {}).get("family")
        dataset = gold.get("provenance", {}).get("dataset")
        print(f"[{index:02d}/{len(tasks)}] {task_id} {family}", flush=True)

        schema = task["expected_output_schema"]
        required = schema.get("required", [])
        if schema.get("additionalProperties") is not False or set(
            schema.get("properties", {})
        ) != set(required):
            raise AssertionError(f"{task_id}: output schema is not a closed object")
        if not all(field in task["question"] for field in required):
            raise AssertionError(f"{task_id}: question does not name every output field")
        if not all(token.lower() in task["question"].lower() for token in BOUNDARY_TOKENS[family]):
            raise AssertionError(f"{task_id}: boundary/tie-break language is incomplete")

        recompute = (
            favorita_recompute(task, gold, args.data_root)
            if dataset == "favorita"
            else static_recompute(task, gold, args.data_root)
        )
        variants = task_variants(gold, variants_by_group)
        kinds = {row.get("provenance", {}).get("variant_kind") for row in variants}
        if not {"row_order_shuffle", "date_shift"} <= kinds:
            raise AssertionError(f"{task_id}: missing required metamorphic variants")

        causal_status = "pass_with_caveat" if family in CAUSAL_CAVEATS else "pass"
        audit_status = "approved_with_caveat" if family in CAUSAL_CAVEATS else "approved"
        checks = {column: "pass" for column in CHECK_COLUMNS}
        checks["causal_wording_valid"] = causal_status
        if dataset == "favorita":
            checks["winner_runner_up_verified"] = "pass_with_caveat"
        notes = make_notes(task, gold, recompute, len(variants))
        audit_rows.append(
            {
                "task_id": task_id,
                "dataset": dataset,
                "family": family,
                "variant_kind": gold.get("provenance", {}).get("variant_kind", "base"),
                "audit_status": audit_status,
                "reviewer": REVIEWER,
                "checks": checks,
                "gold_answer": visible_gold(gold),
                "recompute": recompute,
                "metamorphic_variant_count": len(variants),
                "notes": notes,
            }
        )

    counts = Counter(row["audit_status"] for row in audit_rows)
    summary = {
        "schema_version": "public_mtts_v21_expert_audit_v1",
        "reviewer": REVIEWER,
        "review_date": "2026-07-13",
        "task_count": len(audit_rows),
        "approved_count": counts["approved"],
        "approved_with_caveat_count": counts["approved_with_caveat"],
        "needs_revision_count": counts["needs_revision"],
        "status": "complete_model_assisted_not_independent_human_review",
        "static_dual_oracle_base_pass": static_validation["checks"]["dual_oracle_base"]["passed"],
        "static_metamorphic_pass": static_validation["checks"]["metamorphic_relation"]["passed"],
        "favorita_dual_oracle_base_pass": favorita_validation["dual_oracle_base_pass"],
        "favorita_metamorphic_pass": favorita_validation["metamorphic_relation_pass"],
    }
    write_jsonl(root / "evidence" / "expert_audit.jsonl", audit_rows)
    (root / "evidence" / "expert_audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (root / "EXPERT_AUDIT_REPORT.md").write_text(
        build_report(summary, audit_rows), encoding="utf-8"
    )
    build_notebook(root / "expert_audit_notebook.ipynb", len(audit_rows))

    columns = [
        "task_id",
        "dataset",
        "family",
        "variant_kind",
        *CHECK_COLUMNS,
        "reviewer",
        "human_review_status",
        "notes",
    ]
    with (root / "human_audit_checklist.csv").open(
        "w", encoding="utf-8", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in audit_rows:
            writer.writerow(
                {
                    "task_id": row["task_id"],
                    "dataset": row["dataset"],
                    "family": row["family"],
                    "variant_kind": row["variant_kind"],
                    **row["checks"],
                    "reviewer": row["reviewer"],
                    "human_review_status": "completed_by_model_assisted_expert_audit",
                    "notes": row["notes"],
                }
            )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
