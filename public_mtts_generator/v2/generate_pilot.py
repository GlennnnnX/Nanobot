from __future__ import annotations

import argparse
import csv
import importlib.metadata
import shutil
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from evaluation.scoring.json_utils import strict_json_dumps
from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.io_utils import write_jsonl
from public_mtts_generator.v2.artifacts import (
    build_task_artifacts,
    tree_sha256,
    write_human_audit_checklist,
)
from public_mtts_generator.v2.cascade_families import (
    cascade_candidate_search_metrics,
)
from public_mtts_generator.v2.metamorphic import (
    date_shift_bundle,
    row_order_shuffle_bundle,
)
from public_mtts_generator.v2.favorita_families import (
    favorita_candidate_search_metrics,
)
from public_mtts_generator.v2.m5_families import m5_candidate_search_metrics
from public_mtts_generator.v2.models import (
    DATE_SHIFT_DAYS,
    FAMILY_SPECS,
    FAVORITA_CASCADE_FAMILY,
    GENERATOR_SEED,
    GENERATOR_VERSION,
    M5_CASCADE_FAMILY,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
    OLIST_DATE_SHIFT_DAYS,
    V2_PILOT_FAMILIES,
)
from public_mtts_generator.v2.olist_families import olist_candidate_search_metrics
from public_mtts_generator.v2.olist_delay_families import (
    olist_delay_candidate_search_metrics,
)
from public_mtts_generator.v2.sources import FavoritaSource, M5Source, OlistSource
from public_mtts_generator.v2.validation import (
    NoEligibleCandidatesError,
    assert_agent_artifacts_safe,
    assert_leave_one_table_rejected,
    assert_metamorphic_relation,
    assert_scorer_mutations_fail,
    assert_semantic_table_necessity,
    assert_visible_leaf_coverage,
    execute_dual_oracle,
)


@dataclass
class GeneratedTask:
    family: str
    dataset: str
    context: dict[str, Any]
    diagnostics: dict[str, Any]
    spec: dict[str, Any]
    bundle_dir: Path
    agent_task: dict[str, Any]
    gold_row: dict[str, Any]
    full_answer: dict[str, Any]
    semantic_group_id: str


class ContextRejectedError(AssertionError):
    """A valid context that does not meet the frozen pilot difficulty floor."""


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        strict_json_dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _source_hashes(
    *,
    m5: M5Source | None,
    favorita: FavoritaSource | None,
    olist: OlistSource | None,
) -> dict[str, str]:
    paths: dict[str, Path] = {}
    if m5 is not None:
        paths.update(
            {
                "m5_sales": m5.sales_path,
                "m5_calendar": m5.root / "calendar.csv",
                "m5_sell_prices": m5.root / "sell_prices.csv",
            }
        )
    if favorita is not None:
        paths.update(
            {
                "favorita_train": favorita.root / "train.csv",
                "favorita_items": favorita.root / "items.csv",
                "favorita_stores": favorita.root / "stores.csv",
                "favorita_transactions": favorita.root / "transactions.csv",
            }
        )
        if favorita.train_source != paths["favorita_train"]:
            paths["favorita_filtered_cache"] = favorita.train_source
    if olist is not None:
        paths.update(
            {
                f"olist_{role}": olist.root / filename
                for role, filename in OlistSource.FILES.items()
            }
        )
    return {name: sha256_file(path) for name, path in sorted(paths.items())}


def _generator_code_tree_hash() -> str:
    root = Path(__file__).resolve().parent
    files = {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
        and "__pycache__" not in path.parts
        and (path.suffix == ".py" or path.name == "requirements-v2.txt")
    }
    return canonical_sha256(files)


def _base_context(
    context: dict[str, Any], family: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    source_diagnostics = {
        f"source_{key}": value
        for key, value in context.items()
        if key in {"candidate_customers", "candidate_entities", "candidate_windows"}
    }
    visible = {
        key: value
        for key, value in context.items()
        if key not in {"candidate_customers", "candidate_entities", "candidate_windows"}
    }
    family_spec = FAMILY_SPECS[family]
    if family_spec.dataset in {"favorita", "olist"}:
        visible.update(
            {
                "start_date": family_spec.horizon_start,
                "end_date": family_spec.horizon_end,
            }
        )
    return visible, source_diagnostics


def _bundle_candidate_metrics(
    family: str,
    spec: dict[str, Any],
    bundle_dir: Path,
) -> dict[str, Any]:
    if family == OLIST_CASCADE_FAMILY:
        metrics = olist_candidate_search_metrics(spec, bundle_dir)
    elif family == OLIST_DELAY_CASCADE_FAMILY:
        metrics = olist_delay_candidate_search_metrics(spec, bundle_dir)
    elif family in {M5_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY}:
        metrics = cascade_candidate_search_metrics(spec, bundle_dir)
    elif family.startswith("m5_"):
        metrics = m5_candidate_search_metrics(spec, bundle_dir)
    else:
        metrics = favorita_candidate_search_metrics(spec, bundle_dir)
    if metrics["scanned_entity_count"] < 5:
        raise ContextRejectedError(
            f"insufficient scanned entities: {metrics['scanned_entity_count']}"
        )
    if metrics["scanned_window_count"] < 3:
        raise ContextRejectedError(
            f"insufficient scanned windows: {metrics['scanned_window_count']}"
        )
    minimum_eligible_candidates = 2 if family == OLIST_CASCADE_FAMILY else 3
    if metrics["eligible_candidate_count"] < minimum_eligible_candidates:
        raise ContextRejectedError(
            f"insufficient eligible candidates: {metrics['eligible_candidate_count']}"
        )
    if metrics.get("stage1_candidate_count", 2) < 2:
        raise ContextRejectedError(
            "insufficient Stage 1 candidates: "
            f"{metrics['stage1_candidate_count']}"
        )
    if (
        family == OLIST_DELAY_CASCADE_FAMILY
        and float(metrics["stage1_winner_margin_days"]) < 0.25
    ):
        raise ContextRejectedError(
            "insufficient Stage 1 winner margin: "
            f"{metrics['stage1_winner_margin_days']}"
        )
    return metrics


def _executor_spec(
    family: str,
    context: dict[str, Any],
    table_roles: dict[str, str],
) -> dict[str, Any]:
    if family == "m5_revenue_window_extrema":
        return {
            "family": family,
            "tables": table_roles,
            "day_start": "d_1800",
            "day_end": "d_1883",
            "store_id": context["store_id"],
            "minimum_previous_revenue": 100.0,
        }
    if family == "m5_same_store_price_adjusted":
        return {
            "family": family,
            "tables": table_roles,
            "day_start": "d_1800",
            "day_end": "d_1911",
            "store_id": context["store_id"],
            "dept_id": context["dept_id"],
            "minimum_price_change_fraction": 0.02,
            "minimum_pre_sales": 7.0,
            "minimum_controls": 5,
        }
    if family == M5_CASCADE_FAMILY:
        return {
            "family": family,
            "tables": table_roles,
            "day_start": "d_1800",
            "day_end": "d_1911",
            "stage1_day_end": "d_1855",
            "stage2_day_start": "d_1856",
            "candidate_store_ids": list(context["store_ids"]),
            "minimum_stage1_previous_revenue": 200.0,
            "minimum_price_change_fraction": 0.02,
            "minimum_baseline_sales": 7.0,
            "minimum_controls": 5,
            "recovery_rolling_days": 7,
            "maximum_recovery_days": 28,
        }
    if family == OLIST_CASCADE_FAMILY:
        cascade_start = pd.Timestamp(context["start_date"])
        stage2_start = cascade_start + pd.DateOffset(years=1)
        stage1_end = stage2_start - pd.Timedelta(days=1)
        return {
            "family": family,
            "tables": table_roles,
            "customer_state": context["customer_state"],
            "start_date": cascade_start.date().isoformat(),
            "stage1_end_date": stage1_end.date().isoformat(),
            "stage2_start_date": stage2_start.date().isoformat(),
            "end_date": context["end_date"],
            "minimum_stage1_orders": 8,
            "minimum_stage1_value": 500.0,
            "minimum_stage2_orders": 10,
            "minimum_stage2_allocated_payment": 500.0,
            "minimum_late_reviewed_orders": 2,
            "minimum_ontime_reviewed_orders": 5,
        }
    if family == OLIST_DELAY_CASCADE_FAMILY:
        cascade_start = pd.Timestamp(context["start_date"])
        stage2_start = cascade_start + pd.DateOffset(years=1)
        stage1_end = stage2_start - pd.Timedelta(days=1)
        return {
            "family": family,
            "tables": table_roles,
            "customer_state": context["customer_state"],
            "start_date": cascade_start.date().isoformat(),
            "stage1_end_date": stage1_end.date().isoformat(),
            "stage2_start_date": stage2_start.date().isoformat(),
            "end_date": context["end_date"],
            "minimum_stage1_orders": 8,
            "minimum_stage1_value": 500.0,
            "minimum_stage2_orders": 8,
            "minimum_stage2_allocated_payment": 500.0,
            "minimum_stage2_reviewed_orders": 1,
        }
    common = {
        "family": family,
        "tables": table_roles,
        "start_date": context["start_date"],
        "end_date": context["end_date"],
        "target_state": context["state"],
        "target_store_type": context["store_type"],
    }
    if family == "favorita_contiguous_promotion_lift":
        common.update(
            {
                "target_family": context["target_family"],
                "matched_baseline_lags_days": [7, 14, 21, 28],
                "minimum_campaign_days": 3,
                "maximum_campaign_days": 7,
                "minimum_baseline_mean": 10.0,
            }
        )
    elif family == FAVORITA_CASCADE_FAMILY:
        cascade_start = pd.Timestamp(context["start_date"])
        common.update(
            {
                "stage1_campaign_start": (
                    cascade_start + pd.Timedelta(days=28)
                ).date().isoformat(),
                "stage1_campaign_end": (
                    cascade_start + pd.Timedelta(days=55)
                ).date().isoformat(),
                "stage2_start": (
                    cascade_start + pd.Timedelta(days=56)
                ).date().isoformat(),
                "matched_baseline_lags_days": [7, 14, 21, 28],
                "minimum_campaign_days": 3,
                "maximum_campaign_days": 7,
                "minimum_lag_baseline_mean": 10.0,
                "minimum_previous_sales": 100.0,
                "mixed_driver_fraction": 0.01,
            }
        )
    else:
        common.update(
            {
                "minimum_previous_sales": 100.0,
                "mixed_driver_fraction": 0.01,
            }
        )
    return common


def _semantic_group_id(
    family: str,
    context: dict[str, Any],
) -> str:
    return (
        "sg_"
        + canonical_sha256(
            {
                "generator_version": GENERATOR_VERSION,
                "family": family,
                "context": context,
            }
        )[:24]
    )


def _finalize_artifact(
    *,
    family: str,
    dataset: str,
    context: dict[str, Any],
    staging_dir: Path,
    task_data_root: Path,
    table_roles: dict[str, str],
    oracle_spec: dict[str, Any],
    full_answer: dict[str, Any],
    oracle_answer: dict[str, Any],
    semantic_group_id: str,
    variant_kind: str,
    date_shift_days: int,
    source_hashes: dict[str, str],
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    provisional_agent, _ = build_task_artifacts(
        family=family,
        dataset=dataset,
        context=context,
        bundle_dir=staging_dir,
        bundle_rel_dir=Path("task_data/__pending__"),
        table_roles=table_roles,
        oracle_spec=oracle_spec,
        full_answer=full_answer,
        oracle_answer=oracle_answer,
        semantic_group_id=semantic_group_id,
        variant_kind=variant_kind,
        date_shift_days=date_shift_days,
        source_hashes=source_hashes,
    )
    opaque_id = str(provisional_agent["source_item_id"])
    final_dir = task_data_root / opaque_id
    if final_dir.exists():
        raise FileExistsError(f"task artifact collision: {final_dir}")
    staging_dir.rename(final_dir)
    agent_task, gold_row = build_task_artifacts(
        family=family,
        dataset=dataset,
        context=context,
        bundle_dir=final_dir,
        bundle_rel_dir=Path("task_data") / opaque_id,
        table_roles=table_roles,
        oracle_spec=oracle_spec,
        full_answer=full_answer,
        oracle_answer=oracle_answer,
        semantic_group_id=semantic_group_id,
        variant_kind=variant_kind,
        date_shift_days=date_shift_days,
        source_hashes=source_hashes,
    )
    if agent_task["task_id"] != provisional_agent["task_id"]:
        raise AssertionError("task identity changed after final bundle placement")
    return final_dir, agent_task, gold_row


def _generate_base_family(
    *,
    family: str,
    contexts: list[dict[str, Any]],
    m5: M5Source | None,
    favorita: FavoritaSource | None,
    olist: OlistSource | None,
    staging_root: Path,
    task_data_root: Path,
    source_hashes: dict[str, str],
    target_count: int = 5,
) -> tuple[list[GeneratedTask], list[str]]:
    family_spec = FAMILY_SPECS[family]
    generated: list[GeneratedTask] = []
    failures: list[str] = []
    for attempt, raw_context in enumerate(contexts):
        if len(generated) == target_count:
            break
        context, diagnostics = _base_context(raw_context, family)
        staging = staging_root / f"{family}-{attempt:04d}"
        staging.mkdir()
        try:
            if family_spec.dataset == "m5":
                if m5 is None:  # pragma: no cover - guarded by generate_pilot
                    raise ValueError("M5 source is required")
                day_end = 1883 if family == "m5_revenue_window_extrema" else 1911
                table_roles = m5.materialize(
                    context=context,
                    day_start=1800,
                    day_end=day_end,
                    output_dir=staging,
                )
            elif family_spec.dataset == "favorita":
                if favorita is None:  # pragma: no cover - guarded by generate_pilot
                    raise ValueError("Favorita source is required")
                table_roles, stores = favorita.materialize(
                    family=family,
                    context=context,
                    output_dir=staging,
                )
                diagnostics["materialized_store_count"] = len(stores)
            else:
                if olist is None:  # pragma: no cover - guarded by generate_pilot
                    raise ValueError("Olist source is required")
                table_roles = olist.materialize(
                    context=context,
                    output_dir=staging,
                )
            spec = _executor_spec(family, context, table_roles)
            primary, oracle = execute_dual_oracle(family, spec, staging)
            diagnostics.update(_bundle_candidate_metrics(family, spec, staging))
            semantic_group_id = _semantic_group_id(family, context)
            final_dir, agent_task, gold_row = _finalize_artifact(
                family=family,
                dataset=family_spec.dataset,
                context=context,
                staging_dir=staging,
                task_data_root=task_data_root,
                table_roles=table_roles,
                oracle_spec=spec,
                full_answer=primary,
                oracle_answer=oracle,
                semantic_group_id=semantic_group_id,
                variant_kind="base",
                date_shift_days=0,
                source_hashes=source_hashes,
            )
            assert_visible_leaf_coverage(agent_task, gold_row)
            generated.append(
                GeneratedTask(
                    family=family,
                    dataset=family_spec.dataset,
                    context=context,
                    diagnostics=diagnostics,
                    spec=spec,
                    bundle_dir=final_dir,
                    agent_task=agent_task,
                    gold_row=gold_row,
                    full_answer=primary,
                    semantic_group_id=semantic_group_id,
                )
            )
        except (NoEligibleCandidatesError, ContextRejectedError) as exc:
            failures.append(f"{raw_context}: {type(exc).__name__}: {exc}")
            if staging.exists():
                shutil.rmtree(staging)
    if len(generated) != target_count:
        preview = "\n".join(failures[:10])
        raise RuntimeError(
            f"{family}: generated {len(generated)}/{target_count} tasks\n{preview}"
        )
    return generated, failures


def _shifted_context(context: dict[str, Any], days: int) -> dict[str, Any]:
    shifted = deepcopy(context)
    for field in ("start_date", "end_date"):
        if field in shifted:
            shifted[field] = (
                (pd.Timestamp(shifted[field]) + pd.Timedelta(days=days))
                .date()
                .isoformat()
            )
    return shifted


def _generate_variants(
    base: GeneratedTask,
    *,
    staging_root: Path,
    task_data_root: Path,
    source_hashes: dict[str, str],
) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    variants: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]] = []
    for variant_kind in ("row_order_shuffle", "date_shift"):
        staging = staging_root / f"{base.agent_task['source_item_id']}-{variant_kind}"
        if variant_kind == "row_order_shuffle":
            row_order_shuffle_bundle(
                base.bundle_dir,
                staging,
                seed=GENERATOR_SEED,
            )
            context = deepcopy(base.context)
            spec = deepcopy(base.spec)
            date_shift_days = 0
        else:
            shift_days = (
                OLIST_DATE_SHIFT_DAYS
                if base.dataset == "olist"
                else DATE_SHIFT_DAYS
            )
            date_shift_bundle(
                base.bundle_dir,
                staging,
                dataset=base.dataset,
                days=shift_days,
            )
            context = _shifted_context(base.context, shift_days)
            spec = _executor_spec(base.family, context, base.spec["tables"])
            date_shift_days = shift_days
        variant_answer, variant_oracle = execute_dual_oracle(base.family, spec, staging)
        assert_metamorphic_relation(
            base.family,
            base.full_answer,
            variant_answer,
            variant_kind=variant_kind,
            date_shift_days=date_shift_days,
        )
        _, agent_task, gold_row = _finalize_artifact(
            family=base.family,
            dataset=base.dataset,
            context=context,
            staging_dir=staging,
            task_data_root=task_data_root,
            table_roles=base.spec["tables"],
            oracle_spec=spec,
            full_answer=variant_answer,
            oracle_answer=variant_oracle,
            semantic_group_id=base.semantic_group_id,
            variant_kind=variant_kind,
            date_shift_days=date_shift_days,
            source_hashes=source_hashes,
        )
        assert_visible_leaf_coverage(agent_task, gold_row)
        variants.append((agent_task, gold_row, variant_answer))
    return variants


def _artifact_hashes(output_root: Path) -> dict[str, str]:
    names = (
        "agent_tasks.jsonl",
        "gold_key.jsonl",
        "metamorphic_agent_tasks.jsonl",
        "metamorphic_gold_key.jsonl",
        "human_audit_checklist.csv",
        "README.md",
        "validation_report.json",
    )
    hashes = {
        name: sha256_file(output_root / name)
        for name in names
        if (output_root / name).is_file()
    }
    hashes["task_data_tree"] = tree_sha256(output_root / "task_data")
    return hashes


def _difficulty_metrics(base: GeneratedTask) -> dict[str, Any]:
    required_tables = list(dict.fromkeys(base.spec["tables"].values()))
    table_rows: dict[str, int] = {}
    for name in required_tables:
        with (base.bundle_dir / name).open(
            encoding="utf-8", newline=""
        ) as handle:
            reader = csv.reader(handle)
            next(reader, None)
            table_rows[name] = sum(1 for _ in reader)
    gold_program = base.gold_row["gold_program"]
    required_join_count = int(gold_program["required_join_count"])
    label_join_count = int(gold_program.get("label_join_count", 0))
    substantive_join_count = int(
        gold_program.get(
            "substantive_join_count",
            required_join_count - label_join_count,
        )
    )
    metrics = {
        "task_id": base.agent_task["task_id"],
        "family": base.family,
        "materialized_table_count": len(required_tables),
        "required_table_count": len(required_tables),
        "required_join_count": required_join_count,
        "substantive_join_count": substantive_join_count,
        "label_join_count": label_join_count,
        "operator_dag_depth": len(base.gold_row["gold_program"]["operator_dag"]),
        "checkpoint_count": len(base.gold_row["gold_program"]["checkpoint_contract"]),
        "table_rows": table_rows,
    }
    if metrics["materialized_table_count"] < 3:
        raise AssertionError(f"insufficient materialized tables: {metrics}")
    if metrics["substantive_join_count"] < 2:
        raise AssertionError(f"insufficient required joins: {metrics}")
    empty_tables = [name for name, row_count in table_rows.items() if row_count < 1]
    if empty_tables:
        raise AssertionError(f"empty required tables: {empty_tables}")
    if metrics["operator_dag_depth"] < 6:
        raise AssertionError(f"operator chain too short: {metrics}")
    metrics.update(
        _bundle_candidate_metrics(
            base.family,
            base.spec,
            base.bundle_dir,
        )
    )
    return metrics


def generate_pilot(
    *,
    output_root: Path,
    m5_root: Path | None,
    favorita_root: Path | None,
    olist_root: Path | None = None,
    favorita_train_cache: Path | None = None,
    family_names: tuple[str, ...] = V2_PILOT_FAMILIES,
    tasks_per_family: int = 5,
    tasks_per_family_overrides: dict[str, int] | None = None,
    pilot_label: str = "v2.0",
) -> dict[str, Any]:
    requested_datasets = {FAMILY_SPECS[family].dataset for family in family_names}
    required_roots = {
        "m5": m5_root,
        "favorita": favorita_root,
        "olist": olist_root,
    }
    missing_roots = sorted(
        dataset
        for dataset in requested_datasets
        if required_roots[dataset] is None
    )
    if missing_roots:
        raise ValueError(
            "missing dataset roots for requested families: " + ", ".join(missing_roots)
        )
    if output_root.exists():
        raise FileExistsError(f"pilot output already exists: {output_root}")
    output_root.mkdir(parents=True)
    task_data_root = output_root / "task_data"
    staging_root = output_root / ".staging"
    task_data_root.mkdir()
    staging_root.mkdir()

    m5 = M5Source.load(m5_root) if "m5" in requested_datasets else None
    favorita = (
        FavoritaSource.load(
            favorita_root,
            train_cache=favorita_train_cache,
        )
        if "favorita" in requested_datasets
        else None
    )
    olist = OlistSource.load(olist_root) if "olist" in requested_datasets else None
    source_hashes = _source_hashes(m5=m5, favorita=favorita, olist=olist)
    context_sets: dict[str, list[dict[str, Any]]] = {}
    if m5 is not None:
        context_sets.update(
            {
                "m5_revenue_window_extrema": m5.revenue_contexts(),
                "m5_same_store_price_adjusted": m5.price_contexts(),
                M5_CASCADE_FAMILY: m5.cascade_contexts(),
            }
        )
    if favorita is not None:
        promotion_contexts = [
            context
            for context in favorita.promotion_contexts()
            if context["target_family"] in {"GROCERY I", "BEVERAGES"}
        ]
        context_sets.update(
            {
                "favorita_contiguous_promotion_lift": promotion_contexts,
                "favorita_transaction_shapley_decomposition": (
                    favorita.transaction_contexts()
                ),
                FAVORITA_CASCADE_FAMILY: favorita.cascade_contexts(),
            }
        )
    if olist is not None:
        if OLIST_CASCADE_FAMILY in family_names:
            context_sets[OLIST_CASCADE_FAMILY] = olist.cascade_contexts(
                family=OLIST_CASCADE_FAMILY
            )
        if OLIST_DELAY_CASCADE_FAMILY in family_names:
            context_sets[OLIST_DELAY_CASCADE_FAMILY] = olist.cascade_contexts(
                family=OLIST_DELAY_CASCADE_FAMILY
            )

    bases: list[GeneratedTask] = []
    context_rejections: dict[str, list[str]] = {}
    for family in family_names:
        generated, rejections = _generate_base_family(
            family=family,
            contexts=context_sets[family],
            m5=m5,
            favorita=favorita,
            olist=olist,
            staging_root=staging_root,
            task_data_root=task_data_root,
            source_hashes=source_hashes,
            target_count=(tasks_per_family_overrides or {}).get(
                family, tasks_per_family
            ),
        )
        bases.extend(generated)
        context_rejections[family] = rejections

    missing_table_rejection_checks = 0
    semantic_role_counterfactual_checks = 0
    mutation_checks = 0
    variant_agent_tasks: list[dict[str, Any]] = []
    variant_gold_rows: list[dict[str, Any]] = []
    relation_checks = 0
    difficulty_metrics = [_difficulty_metrics(base) for base in bases]
    for base in bases:
        missing_table_rejection_checks += assert_leave_one_table_rejected(
            base.family,
            base.spec,
            base.bundle_dir,
        )
        semantic_role_counterfactual_checks += assert_semantic_table_necessity(
            base.family,
            base.spec,
            base.bundle_dir,
        )
        mutation_checks += assert_scorer_mutations_fail(
            base.agent_task,
            base.gold_row,
            base.full_answer,
            family=base.family,
        )
        for agent_task, gold_row, _ in _generate_variants(
            base,
            staging_root=staging_root,
            task_data_root=task_data_root,
            source_hashes=source_hashes,
        ):
            variant_agent_tasks.append(agent_task)
            variant_gold_rows.append(gold_row)
            relation_checks += 1

    shutil.rmtree(staging_root)
    agent_tasks = [task.agent_task for task in bases]
    gold_rows = [task.gold_row for task in bases]
    assert_agent_artifacts_safe([*agent_tasks, *variant_agent_tasks])
    write_jsonl(output_root / "agent_tasks.jsonl", agent_tasks)
    write_jsonl(output_root / "gold_key.jsonl", gold_rows)
    write_jsonl(
        output_root / "metamorphic_agent_tasks.jsonl",
        variant_agent_tasks,
    )
    write_jsonl(
        output_root / "metamorphic_gold_key.jsonl",
        variant_gold_rows,
    )
    write_human_audit_checklist(
        output_root / "human_audit_checklist.csv",
        [
            {
                "task_id": base.agent_task["task_id"],
                "dataset": base.dataset,
                "family": base.family,
                "variant_kind": "base",
            }
            for base in bases
        ],
    )
    (output_root / "README.md").write_text(
        f"""# Public MTTS Generator {pilot_label} Pilot

本目录包含 {len(bases)} 条 base tasks 与 {len(variant_agent_tasks)} 条 metamorphic variants。Agent-visible
final answer 被刻意压缩为 winner/window/核心 metric；完整 arithmetic 与
intermediate checkpoints 仅保存在 evaluator-only `gold_key*.jsonl`。

每条 base task 均经过 Pandas primary executor 与 DuckDB independent
full-candidate implementation；两者共享 physical bundle 与 `oracle_spec`，DuckDB
不读取 Pandas winner。row-order variant 要求 answer invariant，date-shift variant 要求 numeric
与 entity invariant、temporal fields equivariant。`human_audit_checklist.csv`
仍为 `pending`，不得视为 human sign-off。

这些任务使用 directory-level artifacts，不声明 OS sandbox。P2/P3 在真实人工
审计与 baseline calibration 完成前保持关闭。
""",
        encoding="utf-8",
    )

    family_counts: dict[str, int] = {}
    selected_contexts: dict[str, list[dict[str, Any]]] = {}
    for base in bases:
        family_counts[base.family] = family_counts.get(base.family, 0) + 1
        selected_contexts.setdefault(base.family, []).append(base.context)
    validation_report = {
        "status": "automated_pass",
        "base_task_count": len(bases),
        "variant_task_count": len(variant_agent_tasks),
        "dual_oracle_base_pass": len(bases),
        "dual_oracle_variant_pass": len(variant_agent_tasks),
        "metamorphic_relation_pass": relation_checks,
        "missing_table_rejection_checks": missing_table_rejection_checks,
        "semantic_role_counterfactual_checks": semantic_role_counterfactual_checks,
        "scorer_mutation_failures_rejected": mutation_checks,
        "agent_artifact_leakage_findings": 0,
        "human_review_status": "pending",
        "difficulty_gate_pass": len(difficulty_metrics),
        "difficulty_metrics": difficulty_metrics,
        "context_rejections": context_rejections,
        "p2_p3_gate": "closed_pending_human_audit_and_baseline_calibration",
    }
    _write_json(output_root / "validation_report.json", validation_report)
    artifact_hashes = _artifact_hashes(output_root)
    generation_manifest = {
        "manifest_schema_version": "public_mtts_v2_generation_manifest_v2",
        "pilot_label": pilot_label,
        "generator_version": GENERATOR_VERSION,
        "generator_code_tree_sha256": _generator_code_tree_hash(),
        "source_version": "-and-".join(sorted(requested_datasets))
        + "-frozen-sha256",
        "oracle_version": "duckdb-1.5.4",
        "seed": GENERATOR_SEED,
        "date_shift_days_by_family": {
            family: (
                OLIST_DATE_SHIFT_DAYS
                if FAMILY_SPECS[family].dataset == "olist"
                else DATE_SHIFT_DAYS
            )
            for family in family_names
        },
        "dependencies": {
            name: importlib.metadata.version(name)
            for name in ("duckdb", "pandas", "numpy", "pyarrow")
        },
        "source_hashes": source_hashes,
        "family_counts": family_counts,
        "requested_tasks_per_family": {
            family: (tasks_per_family_overrides or {}).get(family, tasks_per_family)
            for family in family_names
        },
        "base_task_count": len(bases),
        "variant_task_count": len(variant_agent_tasks),
        "selected_contexts": selected_contexts,
        "context_rejections": context_rejections,
        "oracle_specs_sha256": canonical_sha256([base.spec for base in bases]),
        "generator_contract_sha256": canonical_sha256(
            {
                "generator_version": GENERATOR_VERSION,
                "family_specs": {
                    family: asdict(spec) for family, spec in FAMILY_SPECS.items()
                },
                "oracle_specs": [base.spec for base in bases],
            }
        ),
        "difficulty_metrics_sha256": canonical_sha256(difficulty_metrics),
        "context_policy": {
            "ranking": "sha256(seed|family|canonical_context_key)",
            "fixed_horizon": True,
            "gold_cropped_context": False,
            "olist_context_pool": "top_4_customer_states_by_customer_count",
            "promotion_target_families": ["BEVERAGES", "GROCERY I"],
            "favorita_store_pool_size": 6,
        },
        "difficulty_policy": {
            "minimum_materialized_tables": 3,
            "minimum_required_joins": 2,
            "minimum_rows_per_required_table": 1,
            "minimum_scanned_entities": 5,
            "minimum_scanned_windows": 3,
            "minimum_stage1_candidates": 2,
            "minimum_stage1_winner_margin_days_by_family": {
                OLIST_DELAY_CASCADE_FAMILY: 0.25
            },
            "minimum_eligible_candidates_by_family": {
                family: 2 if family == OLIST_CASCADE_FAMILY else 3
                for family in family_names
            },
            "minimum_operator_dag_depth": 6,
        },
        "materialization_policy": {
            "favorita_store_pool_size": 6,
            "favorita_max_target_stores": 4,
            "promotion_distractor_family_count": 2,
            "olist_customer_context_count": 4,
            "olist_payment_allocation_grain": "order_id_x_seller_state_x_category",
            "fixed_context_horizons": True,
        },
        "output_contract": "compact_raw_json_with_hidden_gold_checkpoints",
        "artifact_hashes": artifact_hashes,
    }
    generation_manifest["identity_sha256"] = canonical_sha256(generation_manifest)
    _write_json(output_root / "generation_manifest.json", generation_manifest)
    return {
        "generation_manifest": generation_manifest,
        "validation_report": validation_report,
        "output_tree_sha256": tree_sha256(output_root),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--m5-root", type=Path, default=Path("data/raw/m5"))
    parser.add_argument(
        "--favorita-root",
        type=Path,
        default=Path("data/raw/favorita"),
    )
    parser.add_argument("--favorita-train-cache", type=Path)
    args = parser.parse_args()
    result = generate_pilot(
        output_root=args.output_root.resolve(),
        m5_root=args.m5_root.resolve(),
        favorita_root=args.favorita_root.resolve(),
        favorita_train_cache=(
            args.favorita_train_cache.resolve()
            if args.favorita_train_cache is not None
            else None
        ),
    )
    print(
        "generated Public MTTS v2 pilot: "
        f"20 base, 40 variants, tree={result['output_tree_sha256']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
