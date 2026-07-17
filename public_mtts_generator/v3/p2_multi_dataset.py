from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import csv
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any, Iterable, Mapping

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl

from .p2_intent import OUTPUT_SCHEMA, OUTPUT_FIELDS, SCORING_CONTRACT


PROTOCOL = "generator_v3_p2_multi_dataset_fixed_cohort_v1"
RENDER_CONTRACT = "intent_only_multi_dataset_v1"
FAMILY_QUOTAS = {
    "bdg2_post_shock_load_deviation": 5,
    "bdg2_temperature_matched_load_shape_divergence": 5,
    "bdg2_weather_shock_recovery_cascade": 5,
    "walmart_markdown_delayed_rebound_cascade": 5,
    "m5_revenue_window_extrema": 6,
    "m5_same_store_price_adjusted": 5,
    "m5_dept_price_cascade": 4,
    "favorita_contiguous_promotion_lift": 6,
    "favorita_transaction_shapley_decomposition": 5,
    "favorita_promotion_transaction_cascade": 4,
}
DATASET_QUOTAS = {"bdg2": 15, "walmart": 5, "m5": 15, "favorita": 15}

_OBJECTIVES = {
    "bdg2_post_shock_load_deviation": (
        "Identify the building with the most operationally concerning electricity "
        "disruption near an unusual weather episode."
    ),
    "bdg2_temperature_matched_load_shape_divergence": (
        "Identify the building or usage case with the strongest abnormal change in "
        "daily electricity shape under meaningfully comparable weather conditions."
    ),
    "bdg2_weather_shock_recovery_cascade": (
        "Identify the building whose electricity use shows the most operationally "
        "significant delayed recovery after a weather disruption."
    ),
    "walmart_markdown_delayed_rebound_cascade": (
        "Identify the store-department case with the strongest actionable delayed "
        "sales response around markdown activity."
    ),
    "m5_revenue_window_extrema": (
        "Identify the product and store case with the most material revenue change "
        "across defensible comparison periods."
    ),
    "m5_same_store_price_adjusted": (
        "Identify the same-store item case with the strongest price-adjusted demand "
        "shift."
    ),
    "m5_dept_price_cascade": (
        "Identify the department and store case where a price movement is followed "
        "by the most material sales response."
    ),
    "favorita_contiguous_promotion_lift": (
        "Identify the store and product-family promotion case with the strongest "
        "sustained commercial lift."
    ),
    "favorita_transaction_shapley_decomposition": (
        "Identify the store and product-family case whose transaction movement most "
        "plausibly explains a material sales change while acknowledging promotion mix."
    ),
    "favorita_promotion_transaction_cascade": (
        "Identify the promotion case followed by the strongest actionable transaction "
        "and sales response."
    ),
}


def render_intent_only(
    *,
    dataset: str,
    family: str,
    fixed_context: Mapping[str, Any],
    catalogs: Iterable[Mapping[str, Any]],
) -> str:
    objective = _OBJECTIVES.get(family)
    if objective is None:
        raise ValueError(f"unsupported P2 family: {family}")
    if dataset not in DATASET_QUOTAS:
        raise ValueError(f"unsupported P2 dataset: {dataset}")
    catalog_lines = []
    for catalog in catalogs:
        name = str(catalog["name"])
        columns = catalog.get("columns")
        if not isinstance(columns, list) or not columns:
            raise ValueError(f"empty data catalog: {name}")
        catalog_lines.append(f"- `{name}`: columns {', '.join(map(str, columns))}.")
    if not catalog_lines:
        raise ValueError("at least one source table is required")
    context_lines = [
        f"- `{key}`: {json.dumps(value, ensure_ascii=False, sort_keys=True)}"
        for key, value in sorted(fixed_context.items())
    ]
    if not context_lines:
        context_lines = ["- No additional fixed context."]
    lines = [
        f"Analyze the supplied {dataset.upper()} source-shaped tables.",
        "",
        f"Business intent: {objective}",
        "",
        "Data catalog:",
        *catalog_lines,
        "",
        "Analysis context:",
        *context_lines,
        "",
        (
            "The request intentionally does not prescribe a metric formula, eligibility "
            "rule, temporal anchor, join order, intermediate relation, or ranking "
            "procedure. Choose and state a defensible analysis contract before applying "
            "it. Do not imply that an unstated definition is uniquely required."
        ),
        "",
        (
            "Execution budget: deliver a best-effort final answer within 480 seconds "
            "and at most 60 tool calls. When the budget is nearly exhausted, stop "
            "analysis and record remaining limitations under `uncertainties`."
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
    forbidden = ("operator_dag", "gold_program", "winner_margin", "checkpoint")
    if any(token in text.lower() for token in forbidden):
        raise ValueError("P2 renderer leaked evaluator-only terminology")
    return text


def materialize_cohort(
    *,
    static_artifact: Path,
    pilot_artifacts: Iterable[Path],
    output_dir: Path,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"output directory already exists: {output_dir}")
    static_rows, static_source = _load_source(static_artifact, kind="static")
    loaded_pilots = [_load_source(path, kind="pilot") for path in pilot_artifacts]
    if not loaded_pilots:
        raise ValueError("at least one pilot artifact is required")
    pilot_rows = [row for rows, _ in loaded_pilots for row in rows]
    pilot_sources = [source for _, source in loaded_pilots]
    selected = _select_rows([*static_rows, *pilot_rows])

    output_dir.mkdir(parents=True, exist_ok=True)
    p2_root = output_dir / "p2"
    p2_root.mkdir()
    input_root = output_dir / "inputs"
    source_root = output_dir / "source"
    source_root.mkdir()

    p2_agents: list[dict[str, Any]] = []
    p2_gold: list[dict[str, Any]] = []
    source_agents: list[dict[str, Any]] = []
    source_gold: list[dict[str, Any]] = []
    surfaces: dict[str, str] = {}
    input_hashes: dict[str, str] = {}
    for agent, gold, artifact in selected:
        dataset = str(gold["provenance"]["dataset"])
        family = str(gold["provenance"]["family"])
        source_agents.append(deepcopy(agent))
        source_gold.append(deepcopy(gold))
        new_id = _derived_task_id(str(agent["task_id"]))
        copied_files, catalogs = _copy_inputs(
            agent=agent,
            artifact=artifact,
            input_root=input_root,
            dataset=dataset,
            task_suffix=new_id.rsplit(":", 1)[-1],
            hashes=input_hashes,
        )
        fixed_context = agent.get("input_context", {}).get("fixed_context")
        if not isinstance(fixed_context, dict):
            raise ValueError(f"missing fixed_context: {agent['task_id']}")
        question = render_intent_only(
            dataset=dataset,
            family=family,
            fixed_context=fixed_context,
            catalogs=catalogs,
        )
        derived_agent = deepcopy(agent)
        derived_agent.update(
            {
                "task_id": new_id,
                "source_item_id": new_id.rsplit(":", 1)[-1],
                "question": question,
                "input_files": copied_files,
                "input_context": {
                    "protocol": PROTOCOL,
                    "source_dataset": dataset,
                    "fixed_context": deepcopy(fixed_context),
                },
                "metrics": ["p2_hybrid_analysis"],
                "answer_contract": "raw_json",
                "expected_output_schema": deepcopy(OUTPUT_SCHEMA),
                "output_mode": "raw_json",
            }
        )
        surface_sha = canonical_sha256(
            {
                "question": question,
                "input_context": derived_agent["input_context"],
                "input_files": copied_files,
                "expected_output_schema": derived_agent["expected_output_schema"],
            }
        )
        if surface_sha in surfaces:
            raise ValueError(
                f"duplicate P2 agent surface: {surfaces[surface_sha]},{new_id}"
            )
        surfaces[surface_sha] = new_id
        derived_gold = deepcopy(gold)
        derived_gold["task_id"] = new_id
        source_scoring = deepcopy(derived_gold["scoring"])
        derived_gold["provenance"].update(
            {
                "p2_source_task_id_sha256": hashlib.sha256(
                    str(agent["task_id"]).encode()
                ).hexdigest(),
                "p2_source_scoring_sha256": canonical_sha256(source_scoring),
                "p2_render_contract": RENDER_CONTRACT,
                "p2_question_sha256": hashlib.sha256(question.encode()).hexdigest(),
                "p2_agent_surface_sha256": surface_sha,
            }
        )
        derived_gold["scoring"] = {
            "contract": SCORING_CONTRACT,
            "reference_answer_role": "non_unique_reference_only",
            "required_output_fields": list(OUTPUT_FIELDS),
        }
        derived_gold["validation"] = {
            **deepcopy(derived_gold["validation"]),
            "p2_reference_not_unique": True,
        }
        p2_agents.append(derived_agent)
        p2_gold.append(derived_gold)

    source_agent_path = source_root / "agent_tasks.jsonl"
    source_gold_path = source_root / "gold_key.jsonl"
    agent_path = p2_root / "agent_tasks.p2_intent_only.jsonl"
    gold_path = p2_root / "gold_key.p2_intent_only.jsonl"
    write_jsonl(source_agent_path, source_agents)
    write_jsonl(source_gold_path, source_gold)
    write_jsonl(agent_path, p2_agents)
    write_jsonl(gold_path, p2_gold)
    task_ids = [row["task_id"] for row in p2_agents]
    p2_manifest = {
        "artifact_kind": "generator_v3_p2_multi_dataset_development_cohort",
        "status": "prebaseline_frozen_non_unique_reference_hybrid_evaluation_only",
        "render_contract": RENDER_CONTRACT,
        "scoring_contract": SCORING_CONTRACT,
        "selected_task_ids": task_ids,
        "task_count": len(task_ids),
        "files": {
            agent_path.name: sha256_file(agent_path),
            gold_path.name: sha256_file(gold_path),
        },
    }
    _write_json(p2_root / "p2_intent_manifest.json", p2_manifest)

    manifest = {
        "cohort_protocol": PROTOCOL,
        "status": "prebaseline_frozen",
        "task_count": len(task_ids),
        "dataset_counts": dict(sorted(Counter(
            row["provenance"]["dataset"] for row in p2_gold
        ).items())),
        "family_counts": dict(sorted(Counter(
            row["provenance"]["family"] for row in p2_gold
        ).items())),
        "selection_order_task_ids": task_ids,
        "source_artifacts": [static_source, *pilot_sources],
        "bound_input_sha256": dict(sorted(input_hashes.items())),
        "files": {
            "source/agent_tasks.jsonl": sha256_file(source_agent_path),
            "source/gold_key.jsonl": sha256_file(source_gold_path),
            "p2/agent_tasks.p2_intent_only.jsonl": sha256_file(agent_path),
            "p2/gold_key.p2_intent_only.jsonl": sha256_file(gold_path),
            "p2/p2_intent_manifest.json": sha256_file(
                p2_root / "p2_intent_manifest.json"
            ),
        },
        "baseline_outcomes_used_for_selection": False,
        "stable_hard_claim_allowed": False,
        "redistribution_status": "internal_only_upstream_terms_review_required",
    }
    if manifest["dataset_counts"] != DATASET_QUOTAS:
        raise ValueError(f"dataset quota drift: {manifest['dataset_counts']}")
    if manifest["family_counts"] != FAMILY_QUOTAS:
        raise ValueError(f"family quota drift: {manifest['family_counts']}")
    manifest["identity_sha256"] = canonical_sha256(manifest)
    _write_json(output_dir / "cohort_manifest.json", manifest)
    return manifest


def _load_source(
    artifact: Path, *, kind: str
) -> tuple[list[tuple[dict[str, Any], dict[str, Any], Path]], dict[str, Any]]:
    artifact = artifact.resolve()
    manifest_path = artifact / "generation_manifest.json"
    validation_path = artifact / "validation_report.json"
    agent_path = artifact / "agent_tasks.jsonl"
    gold_path = artifact / "gold_key.jsonl"
    manifest = _read_json(manifest_path)
    validation = _read_json(validation_path)
    if validation.get("status") != "automated_pass":
        raise ValueError(f"source validation is not automated_pass: {artifact.name}")
    if kind == "static":
        if manifest.get("automated_validity_pass") is not True:
            raise ValueError("static source is not automated-valid")
        hashes = manifest.get("hashes", {}).get("artifact_files", {})
    elif kind == "pilot":
        hashes = manifest.get("artifact_hashes", {})
    else:
        raise ValueError(f"unsupported source kind: {kind}")
    for name, path in (
        ("agent_tasks.jsonl", agent_path),
        ("gold_key.jsonl", gold_path),
        ("validation_report.json", validation_path),
    ):
        expected = hashes.get(name)
        if not isinstance(expected, str) or sha256_file(path) != expected:
            raise ValueError(f"source artifact hash mismatch: {artifact.name}/{name}")
    agents = read_jsonl(agent_path)
    gold = read_jsonl(gold_path)
    if [row.get("task_id") for row in agents] != [row.get("task_id") for row in gold]:
        raise ValueError(f"source agent/gold order mismatch: {artifact.name}")
    rows = [(agent, gold_row, artifact) for agent, gold_row in zip(agents, gold, strict=True)]
    source = {
        "source_kind": kind,
        "artifact_label": artifact.name,
        "generation_manifest_sha256": sha256_file(manifest_path),
        "validation_report_sha256": sha256_file(validation_path),
        "agent_tasks_sha256": sha256_file(agent_path),
        "gold_key_sha256": sha256_file(gold_path),
        "source_identity_sha256": manifest.get("identity_sha256"),
    }
    return rows, source


def _select_rows(
    rows: Iterable[tuple[dict[str, Any], dict[str, Any], Path]],
) -> list[tuple[dict[str, Any], dict[str, Any], Path]]:
    grouped: dict[str, list[tuple[dict[str, Any], dict[str, Any], Path]]] = {}
    for row in rows:
        family = str(row[1].get("provenance", {}).get("family") or "")
        if family in FAMILY_QUOTAS:
            grouped.setdefault(family, []).append(row)
    selected = []
    for family, quota in FAMILY_QUOTAS.items():
        candidates = sorted(grouped.get(family, []), key=lambda row: row[0]["task_id"])
        if len(candidates) != quota:
            raise ValueError(
                f"family quota source mismatch: {family} expected={quota} "
                f"observed={len(candidates)}"
            )
        selected.extend(candidates)
    return selected


def _copy_inputs(
    *,
    agent: Mapping[str, Any],
    artifact: Path,
    input_root: Path,
    dataset: str,
    task_suffix: str,
    hashes: dict[str, str],
) -> tuple[list[str], list[dict[str, Any]]]:
    copied = []
    catalogs = []
    declared = {
        str(row.get("name")): row
        for row in agent.get("input_context", {}).get("source_tables", [])
        if isinstance(row, dict)
    }
    for value in agent.get("input_files", []):
        relative = Path(str(value))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"unsafe source input path: {value}")
        source = artifact / relative
        if not source.is_file():
            raise FileNotFoundError(f"missing source input: {artifact.name}/{relative}")
        target_relative = Path("inputs") / dataset / task_suffix / source.name
        target = input_root.parent / target_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        actual_sha = sha256_file(target)
        declaration = declared.get(source.name)
        if declaration and declaration.get("sha256") != actual_sha:
            raise ValueError(f"declared input hash mismatch: {agent['task_id']}/{source.name}")
        hashes[target_relative.as_posix()] = actual_sha
        copied.append(target_relative.as_posix())
        with target.open(encoding="utf-8", newline="") as handle:
            columns = next(csv.reader(handle), [])
        catalogs.append({"name": source.name, "columns": columns})
    if not copied:
        raise ValueError(f"task has no input files: {agent['task_id']}")
    return copied, catalogs


def _derived_task_id(source_task_id: str) -> str:
    digest = hashlib.sha256(f"{RENDER_CONTRACT}|{source_task_id}".encode()).hexdigest()
    return f"public_mtts:v3:p2multi:{digest[:24]}"


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Materialize the fixed 50-task multi-dataset P2 cohort"
    )
    parser.add_argument("--static-artifact", type=Path, required=True)
    parser.add_argument("--pilot-artifact", type=Path, action="append", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    manifest = materialize_cohort(
        static_artifact=args.static_artifact,
        pilot_artifacts=args.pilot_artifact,
        output_dir=args.output_dir,
    )
    print(
        json.dumps(
            {
                "task_count": manifest["task_count"],
                "dataset_counts": manifest["dataset_counts"],
                "identity_sha256": manifest["identity_sha256"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
