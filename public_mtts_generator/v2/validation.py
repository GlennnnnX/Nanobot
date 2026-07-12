from __future__ import annotations

import csv
import json
import math
import shutil
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

import pandas as pd

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.task_views import assert_agent_safe_task, join_agent_gold
from public_mtts_generator.v2.artifacts import visible_answer
from public_mtts_generator.v2.cascade_families import (
    assert_cascade_answers_match,
    execute_cascade_duckdb,
    execute_cascade_pandas,
)
from public_mtts_generator.v2.favorita_families import (
    assert_favorita_answers_match,
    execute_favorita_duckdb,
    execute_favorita_pandas,
)
from public_mtts_generator.v2.m5_families import (
    assert_m5_answers_match,
    execute_m5_duckdb,
    execute_m5_pandas,
)
from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    M5_CASCADE_FAMILY,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
)
from public_mtts_generator.v2.olist_families import (
    assert_olist_answers_match,
    execute_olist_duckdb,
    execute_olist_pandas,
)
from public_mtts_generator.v2.olist_delay_families import (
    assert_olist_delay_answers_match,
    execute_olist_delay_duckdb,
    execute_olist_delay_pandas,
)


OLIST_FAMILIES = {OLIST_CASCADE_FAMILY, OLIST_DELAY_CASCADE_FAMILY}


class NoEligibleCandidatesError(ValueError):
    """Both independent executors found the context infeasible."""


def execute_dual_oracle(
    family: str,
    spec: dict[str, Any],
    bundle_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if family == OLIST_DELAY_CASCADE_FAMILY:
        executors = (execute_olist_delay_pandas, execute_olist_delay_duckdb)
        matcher = assert_olist_delay_answers_match
    elif family == OLIST_CASCADE_FAMILY:
        executors = (execute_olist_pandas, execute_olist_duckdb)
        matcher = assert_olist_answers_match
    elif family in {M5_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY}:
        executors = (execute_cascade_pandas, execute_cascade_duckdb)
        matcher = assert_cascade_answers_match
    elif family.startswith("m5_"):
        executors = (execute_m5_pandas, execute_m5_duckdb)
        matcher = assert_m5_answers_match
    else:
        executors = (execute_favorita_pandas, execute_favorita_duckdb)
        matcher = assert_favorita_answers_match
    answers: list[dict[str, Any] | None] = []
    no_candidate_errors: list[ValueError | None] = []
    expected_message = f"{family}: no eligible candidates"
    no_candidate_messages = {expected_message}
    if family == OLIST_DELAY_CASCADE_FAMILY:
        no_candidate_messages.update(
            {
                f"{family}: no eligible stage1 candidates",
                f"{family}: no adjacent eligible month pairs",
            }
        )
    for executor in executors:
        try:
            answers.append(executor(spec, bundle_dir))
            no_candidate_errors.append(None)
        except ValueError as exc:
            if str(exc) not in no_candidate_messages:
                raise
            answers.append(None)
            no_candidate_errors.append(exc)
    if all(error is not None for error in no_candidate_errors):
        raise NoEligibleCandidatesError(expected_message)
    if any(error is not None for error in no_candidate_errors):
        statuses = [
            "no_candidates" if error is not None else "answer"
            for error in no_candidate_errors
        ]
        raise AssertionError(
            f"{family}: oracle candidate-existence mismatch: {statuses}"
        )
    primary, oracle = answers
    assert primary is not None and oracle is not None
    matcher(primary, oracle)
    return primary, oracle


def assert_leave_one_table_rejected(
    family: str,
    spec: dict[str, Any],
    bundle_dir: Path,
) -> int:
    checks = 0
    for filename in dict.fromkeys(spec["tables"].values()):
        with tempfile.TemporaryDirectory(prefix="mtts-v2-necessity-") as raw_tmp:
            target = Path(raw_tmp) / "bundle"
            shutil.copytree(bundle_dir, target)
            (target / filename).unlink()
            if family == OLIST_DELAY_CASCADE_FAMILY:
                executors = (execute_olist_delay_pandas, execute_olist_delay_duckdb)
            elif family == OLIST_CASCADE_FAMILY:
                executors = (execute_olist_pandas, execute_olist_duckdb)
            elif family in {M5_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY}:
                executors = (execute_cascade_pandas, execute_cascade_duckdb)
            elif family.startswith("m5_"):
                executors = (execute_m5_pandas, execute_m5_duckdb)
            else:
                executors = (execute_favorita_pandas, execute_favorita_duckdb)
            for executor in executors:
                try:
                    executor(spec, target)
                except (FileNotFoundError, ValueError):
                    continue
                raise AssertionError(
                    f"{family}: executor accepted bundle missing {filename}"
                )
            checks += 1
    return checks


def assert_semantic_table_necessity(
    family: str,
    spec: dict[str, Any],
    bundle_dir: Path,
) -> int:
    """Verify role contracts and value-level dependence for both executors."""
    headers: dict[str, set[str]] = {}
    for role, filename in spec["tables"].items():
        with (bundle_dir / filename).open(encoding="utf-8", newline="") as handle:
            headers[role] = set(next(csv.reader(handle), []))
    if family in OLIST_FAMILIES:
        required_by_role = {
            "customers": {"customer_id", "customer_state"},
            "orders": {
                "order_id",
                "customer_id",
                "order_status",
                "order_purchase_timestamp",
                "order_delivered_customer_date",
                "order_estimated_delivery_date",
            },
            "items": {
                "order_id",
                "order_item_id",
                "product_id",
                "seller_id",
                "price",
                "freight_value",
            },
            "payments": {"order_id", "payment_sequential", "payment_value"},
            "reviews": {"order_id", "review_id", "review_score"},
            "products": {"product_id", "product_category_name"},
            "sellers": {"seller_id", "seller_state"},
            "translation": {
                "product_category_name",
                "product_category_name_english",
            },
        }
        for role, required_columns in required_by_role.items():
            if not required_columns <= headers[role]:
                raise AssertionError(
                    f"{family}: role {role} lacks required semantic columns "
                    f"{sorted(required_columns - headers[role])}"
                )
        join_contracts = (
            ("customers", "orders", {"customer_id"}),
            ("orders", "items", {"order_id"}),
            ("orders", "payments", {"order_id"}),
            ("orders", "reviews", {"order_id"}),
            ("items", "products", {"product_id"}),
            ("items", "sellers", {"seller_id"}),
            ("products", "translation", {"product_category_name"}),
        )
        for left, right, keys in join_contracts:
            if not keys <= headers[left] & headers[right]:
                raise AssertionError(
                    f"Olist {left}-to-{right} join keys missing: {sorted(keys)}"
                )
        role_count = len(required_by_role)
    else:
        exclusive_by_role = {
            "m5_revenue_window_extrema": {
                "sales": {"dept_id", "d_1800"},
                "calendar": {"date"},
                "prices": {"sell_price"},
            },
            "m5_same_store_price_adjusted": {
                "sales": {"dept_id", "d_1800"},
                "calendar": {"date"},
                "prices": {"sell_price"},
            },
            M5_CASCADE_FAMILY: {
                "sales": {"dept_id", "d_1800"},
                "calendar": {"date"},
                "prices": {"sell_price"},
            },
            "favorita_contiguous_promotion_lift": {
                "train": {"unit_sales", "onpromotion"},
                "items": {"family"},
                "stores": {"state", "type"},
            },
            "favorita_transaction_shapley_decomposition": {
                "train": {"unit_sales"},
                "items": {"family"},
                "stores": {"state", "type"},
                "transactions": {"transactions"},
            },
            FAVORITA_CASCADE_FAMILY: {
                "train": {"unit_sales", "onpromotion"},
                "items": {"family"},
                "stores": {"state", "type"},
                "transactions": {"transactions"},
            },
        }[family]
        if family.startswith("m5_"):
            exclusive_by_role["sales"] = {
                "dept_id",
                str(spec.get("day_start", "d_1800")),
            }
        for role, exclusive_columns in exclusive_by_role.items():
            if not exclusive_columns <= headers[role]:
                raise AssertionError(
                    f"{family}: role {role} lacks unique semantic columns "
                    f"{sorted(exclusive_columns - headers[role])}"
                )
            other_columns = set().union(
                *(columns for other, columns in headers.items() if other != role)
            )
            if exclusive_columns & other_columns:
                raise AssertionError(
                    f"{family}: role {role} semantic columns duplicated elsewhere: "
                    f"{sorted(exclusive_columns & other_columns)}"
                )
        role_count = len(exclusive_by_role)

    if family.startswith("m5_"):
        if "d" not in headers["calendar"]:
            raise AssertionError("M5 calendar join key d missing")
        if not {"store_id", "item_id"} <= headers["sales"] & headers["prices"]:
            raise AssertionError("M5 sales-to-price entity keys missing")
        if "wm_yr_wk" not in headers["calendar"] & headers["prices"]:
            raise AssertionError("M5 calendar-to-price week key missing")
    elif family not in OLIST_FAMILIES:
        if "item_nbr" not in headers["train"] & headers["items"]:
            raise AssertionError("Favorita train-to-items key missing")
        if "store_nbr" not in headers["train"] & headers["stores"]:
            raise AssertionError("Favorita train-to-stores key missing")
        if (
            "transactions" in spec["tables"]
            and not {
                "date",
                "store_nbr",
            }
            <= headers["train"] & headers["transactions"]
        ):
            raise AssertionError("Favorita train-to-transactions keys missing")
    if family == OLIST_DELAY_CASCADE_FAMILY:
        executors = (execute_olist_delay_pandas, execute_olist_delay_duckdb)
        matcher = assert_olist_delay_answers_match
    elif family == OLIST_CASCADE_FAMILY:
        executors = (execute_olist_pandas, execute_olist_duckdb)
        matcher = assert_olist_answers_match
    elif family in {M5_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY}:
        executors = (execute_cascade_pandas, execute_cascade_duckdb)
        matcher = assert_cascade_answers_match
    elif family.startswith("m5_"):
        executors = (execute_m5_pandas, execute_m5_duckdb)
        matcher = assert_m5_answers_match
    else:
        executors = (execute_favorita_pandas, execute_favorita_duckdb)
        matcher = assert_favorita_answers_match
    baseline_answers = [executor(spec, bundle_dir) for executor in executors]
    for role, filename in spec["tables"].items():
        with tempfile.TemporaryDirectory(prefix="mtts-v2-counterfactual-") as raw_tmp:
            target = Path(raw_tmp) / "bundle"
            shutil.copytree(bundle_dir, target)
            path = target / filename
            frame = pd.read_csv(path)
            if role == "sales":
                day_columns = [
                    column for column in frame.columns if column.startswith("d_")
                ]
                frame.loc[:, day_columns] = 0
            elif role == "calendar":
                dates = pd.to_datetime(frame["date"], errors="raise")
                frame["date"] = (dates + pd.Timedelta(days=365)).dt.strftime("%Y-%m-%d")
            elif role == "prices":
                frame["sell_price"] = 0.0
            elif role == "train":
                frame["unit_sales"] = 0.0
            elif role == "items":
                if family in OLIST_FAMILIES:
                    frame["price"] = 0.0
                    frame["freight_value"] = 0.0
                else:
                    frame["family"] = "__counterfactual_family__"
            elif role == "stores":
                frame["state"] = "__counterfactual_state__"
                frame["type"] = "__counterfactual_type__"
            elif role == "transactions":
                frame["transactions"] = 0
            elif role == "customers":
                frame["customer_state"] = "__counterfactual_customer_state__"
            elif role == "orders":
                frame["order_status"] = "__counterfactual_order_status__"
            elif role == "payments":
                frame["payment_value"] = 0.0
            elif role == "reviews":
                frame["review_score"] = 999.0
            elif role == "products":
                frame["product_category_name"] = (
                    "__counterfactual_product_category__"
                )
            elif role == "sellers":
                frame["seller_state"] = "__counterfactual_seller_state__"
            elif role == "translation":
                frame["product_category_name_english"] = (
                    "__counterfactual_english_category__"
                )
            else:  # pragma: no cover - family contracts enumerate all roles
                raise AssertionError(f"unsupported semantic role: {role}")
            frame.to_csv(path, index=False, lineterminator="\n")

            for executor, baseline in zip(executors, baseline_answers):
                try:
                    changed = executor(spec, target)
                except (FileNotFoundError, ValueError):
                    continue
                try:
                    matcher(baseline, changed)
                except AssertionError:
                    continue
                raise AssertionError(
                    f"{family}: {role} value counterfactual left answer unchanged "
                    f"for {executor.__name__}"
                )
    return role_count


def _shift_dates(value: Any, *, days: int) -> Any:
    if isinstance(value, dict):
        shifted = {}
        for key, child in value.items():
            if key in {"start", "end", "event_date", "recovery_date"} and isinstance(
                child, str
            ):
                shifted[key] = (
                    (pd.Timestamp(child) + pd.Timedelta(days=days)).date().isoformat()
                )
            elif key in {"selected_month", "previous_month", "current_month"} and isinstance(
                child, str
            ):
                shifted[key] = (
                    pd.Timestamp(f"{child}-01") + pd.Timedelta(days=days)
                ).strftime("%Y-%m")
            else:
                shifted[key] = _shift_dates(child, days=days)
        return shifted
    if isinstance(value, list):
        return [_shift_dates(child, days=days) for child in value]
    return value


def assert_metamorphic_relation(
    family: str,
    base_answer: dict[str, Any],
    variant_answer: dict[str, Any],
    *,
    variant_kind: str,
    date_shift_days: int,
) -> None:
    expected = (
        base_answer
        if variant_kind == "row_order_shuffle"
        else _shift_dates(base_answer, days=date_shift_days)
    )
    if family == OLIST_DELAY_CASCADE_FAMILY:
        assert_olist_delay_answers_match(expected, variant_answer)
    elif family == OLIST_CASCADE_FAMILY:
        assert_olist_answers_match(expected, variant_answer)
    elif family in {M5_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY}:
        assert_cascade_answers_match(expected, variant_answer)
    elif family.startswith("m5_"):
        assert_m5_answers_match(expected, variant_answer)
    else:
        assert_favorita_answers_match(expected, variant_answer)


def assert_visible_leaf_coverage(
    agent_task: dict[str, Any],
    gold_row: dict[str, Any],
) -> None:
    schema = agent_task["expected_output_schema"]
    required = set(schema.get("required") or [])
    scoring = gold_row["gold_answer"]
    covered = {str(spec["path"]) for spec in scoring.get("exact_answers") or []}
    covered.update(str(spec["path"]) for spec in scoring.get("numeric_answers") or [])
    covered.update(
        str(spec["path"])
        for spec in (scoring.get("temporal") or {}).get("windows") or []
    )
    if required != covered:
        raise AssertionError(
            f"visible leaf coverage mismatch: required={sorted(required)} "
            f"covered={sorted(covered)}"
        )


def _wrong_value(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + max(abs(value) * 0.1, 1.0)
    if isinstance(value, str):
        return value + "__wrong"
    if isinstance(value, dict) and {"start", "end"} <= set(value):
        changed = dict(value)
        changed["start"] = "1900-01-01"
        return changed
    raise TypeError(f"cannot mutate visible value: {value!r}")


def assert_scorer_mutations_fail(
    agent_task: dict[str, Any],
    gold_row: dict[str, Any],
    full_answer: dict[str, Any],
    *,
    family: str,
) -> int:
    task = join_agent_gold([agent_task], [gold_row])[0]
    correct = visible_answer(family, full_answer)
    correct_result = {"final_answer": json.dumps(correct, allow_nan=False)}
    if evaluate_one(task, correct_result)["status"] != "pass":
        raise AssertionError(f"correct visible answer did not pass: {task['task_id']}")

    mutations: list[dict[str, Any] | str] = []
    for field, value in correct.items():
        changed = deepcopy(correct)
        changed[field] = _wrong_value(value)
        mutations.append(changed)
    missing = deepcopy(correct)
    missing.pop(next(iter(missing)))
    mutations.append(missing)
    extra = {**correct, "fabricated": 1}
    mutations.append(extra)
    numeric_fields = [
        field for field, value in correct.items() if isinstance(value, float)
    ]
    if numeric_fields:
        nonfinite = deepcopy(correct)
        nonfinite[numeric_fields[0]] = math.nan
        mutations.append(json.dumps(nonfinite, allow_nan=True))

    for mutation in mutations:
        text = mutation if isinstance(mutation, str) else json.dumps(mutation)
        if evaluate_one(task, {"final_answer": text})["status"] == "pass":
            raise AssertionError(
                f"scorer mutation passed for {task['task_id']}: {text}"
            )
    return len(mutations)


def assert_agent_artifacts_safe(agent_tasks: list[dict[str, Any]]) -> None:
    serialized = json.dumps(agent_tasks, ensure_ascii=False, sort_keys=True).casefold()
    for task in agent_tasks:
        assert_agent_safe_task(task)
    forbidden_literals = (
        "semantic_task_group_id",
        "full_oracle_answer",
        "hidden_checkpoints",
        "checkpoint_contract",
        "gold_answer",
        "gold_program",
    )
    leaked = [literal for literal in forbidden_literals if literal in serialized]
    if leaked:
        raise AssertionError("agent artifact leakage: " + ", ".join(leaked))
