from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from hybrid_benchmark.io_utils import read_jsonl


def _task_metadata(task: dict[str, Any]) -> dict[str, Any]:
    for raw_path in task.get("input_files", []):
        path = Path(raw_path)
        if path.name == "task_metadata.json" and path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _observations_path(task: dict[str, Any]) -> Path | None:
    for raw_path in task.get("input_files", []):
        path = Path(raw_path)
        if path.name == "observations.csv":
            return path
    return None


def _paths_by_name(task: dict[str, Any]) -> dict[str, Path]:
    return {Path(raw_path).name: Path(raw_path) for raw_path in task.get("input_files", [])}


def _read_csv_frame(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def _date_text(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series).dt.date.astype(str)


def _read_m5_source_rows(task: dict[str, Any]) -> list[dict[str, Any]]:
    paths = _paths_by_name(task)
    sales_path = next(
        (path for name, path in paths.items() if name.startswith("sales_train_") and name.endswith(".csv")),
        None,
    )
    calendar_path = paths.get("calendar.csv")
    prices_path = paths.get("sell_prices.csv")
    if sales_path is None or calendar_path is None:
        return []

    sales = _read_csv_frame(sales_path)
    calendar = _read_csv_frame(calendar_path)
    prices = _read_csv_frame(prices_path) if prices_path is not None else pd.DataFrame()
    day_columns = [column for column in sales.columns if str(column).startswith("d_")]
    id_columns = [
        column
        for column in ["item_id", "dept_id", "cat_id", "store_id", "state_id"]
        if column in sales.columns
    ]
    if sales.empty or calendar.empty or not day_columns:
        return []

    long = sales.melt(id_vars=id_columns, value_vars=day_columns, var_name="d", value_name="sales")
    calendar_columns = [column for column in ["d", "date", "wm_yr_wk"] if column in calendar.columns]
    long = long.merge(calendar[calendar_columns], on="d", how="left")
    if (
        not prices.empty
        and {"store_id", "item_id", "wm_yr_wk"}.issubset(long.columns)
        and {"store_id", "item_id", "wm_yr_wk"}.issubset(prices.columns)
    ):
        long = long.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")
    if "date" in long.columns:
        long["date"] = _date_text(long["date"])
    columns = [
        "date",
        "item_id",
        "dept_id",
        "cat_id",
        "store_id",
        "state_id",
        "sales",
        "sell_price",
    ]
    existing = [column for column in columns if column in long.columns]
    return long[existing].to_dict("records")


def _read_favorita_source_rows(task: dict[str, Any]) -> list[dict[str, Any]]:
    paths = _paths_by_name(task)
    if any(name not in paths for name in ["train.csv", "items.csv", "stores.csv"]):
        return []

    train = _read_csv_frame(paths["train.csv"])
    items = _read_csv_frame(paths["items.csv"])
    stores = _read_csv_frame(paths["stores.csv"])
    transactions = _read_csv_frame(paths["transactions.csv"]) if "transactions.csv" in paths else pd.DataFrame()
    oil = _read_csv_frame(paths["oil.csv"]) if "oil.csv" in paths else pd.DataFrame()
    holidays = _read_csv_frame(paths["holidays_events.csv"]) if "holidays_events.csv" in paths else pd.DataFrame()
    if train.empty:
        return []

    train["date"] = pd.to_datetime(train["date"])
    train["unit_sales"] = pd.to_numeric(train["unit_sales"], errors="coerce").fillna(0.0)
    train["onpromotion"] = train["onpromotion"].astype(str).str.lower().isin({"true", "1"})
    frame = train.merge(items, on="item_nbr", how="left")
    frame = frame.merge(stores, on="store_nbr", how="left")
    task_family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    if not transactions.empty:
        transactions["date"] = pd.to_datetime(transactions["date"])
        merge_how = "inner" if task_family == "favorita_transaction_normalization" else "left"
        frame = frame.merge(transactions, on=["date", "store_nbr"], how=merge_how)
    if not oil.empty:
        oil["date"] = pd.to_datetime(oil["date"])
        frame = frame.merge(oil, on="date", how="left")
    if not holidays.empty:
        holidays["date"] = pd.to_datetime(holidays["date"])
        holidays = holidays.drop_duplicates("date", keep="first")
        frame = frame.merge(holidays, on="date", how="left", suffixes=("", "_holiday"))
    if "transactions" in frame.columns:
        frame["transactions"] = pd.to_numeric(frame["transactions"], errors="coerce")
    if "dcoilwtico" in frame.columns:
        frame["dcoilwtico"] = pd.to_numeric(frame["dcoilwtico"], errors="coerce")
    frame["date"] = _date_text(frame["date"])
    columns = [
        "date",
        "store_nbr",
        "item_nbr",
        "family",
        "city",
        "state",
        "cluster",
        "unit_sales",
        "onpromotion",
        "transactions",
        "dcoilwtico",
        "type",
        "locale",
        "locale_name",
    ]
    existing = [column for column in columns if column in frame.columns]
    return frame[existing].to_dict("records")


def _read_rows(task: dict[str, Any]) -> list[dict[str, Any]]:
    path = _observations_path(task)
    if path is not None and path.exists():
        with path.open(encoding="utf-8") as handle:
            return list(csv.DictReader(handle))
    metadata = _task_metadata(task)
    source_dataset = str(
        task.get("metadata", {}).get("source_dataset")
        or metadata.get("source_dataset")
        or ""
    )
    if source_dataset == "m5":
        return _read_m5_source_rows(task)
    if source_dataset == "favorita":
        return _read_favorita_source_rows(task)
    return []


def _float(value: Any) -> float:
    if value is None or value == "" or pd.isna(value):
        return 0.0
    return float(value)


def _date(value: Any) -> date:
    return date.fromisoformat(str(value)[:10])


def _close(observed: float, expected: Any) -> bool:
    expected_number = float(expected)
    return abs(observed - expected_number) <= max(abs(expected_number) * 1e-6, 1e-6)


def _in_window(row: dict[str, str], window: dict[str, Any]) -> bool:
    current = _date(row["date"])
    return _date(str(window["start"])) <= current <= _date(str(window["end"]))


def _verify_m5_rolling(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    daily: defaultdict[str, float] = defaultdict(float)
    for row in rows:
        if row["store_id"] == str(answer["store_id"]) and row["cat_id"] == str(answer["cat_id"]):
            daily[row["date"]] += _float(row["sales"])
    current = sum(value for day, value in daily.items() if _in_date_window(day, answer["window"]))
    previous = sum(
        value for day, value in daily.items() if _in_date_window(day, answer["previous_window"])
    )
    pct_change = (current - previous) / previous if previous else 0.0
    return (
        _close(current, answer["current_sales"])
        and _close(previous, answer["previous_sales"])
        and _close(current - previous, answer["delta"])
        and _close(pct_change, answer["pct_change"])
    )


def _in_date_window(value: str, window: dict[str, Any]) -> bool:
    current = _date(value)
    return _date(str(window["start"])) <= current <= _date(str(window["end"]))


def _verify_m5_hierarchy(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    current_start = _date(str(answer["window"]["start"]))
    current_end = _date(str(answer["window"]["end"]))
    previous_start = current_start - timedelta(days=7)
    previous_end = current_start - timedelta(days=1)
    parent_previous = 0.0
    parent_current = 0.0
    child_previous = 0.0
    child_current = 0.0
    for row in rows:
        row_date = _date(row["date"])
        sales = _float(row["sales"])
        is_child = (
            row["store_id"] == str(answer["child_store_id"])
            and row["cat_id"] == str(answer["child_cat_id"])
        )
        if previous_start <= row_date <= previous_end:
            parent_previous += sales
            if is_child:
                child_previous += sales
        if current_start <= row_date <= current_end:
            parent_current += sales
            if is_child:
                child_current += sales
    return _close(parent_current - parent_previous, answer["parent_delta"]) and _close(
        child_current - child_previous,
        answer["child_delta"],
    )


def _verify_m5_price_lag(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    treated_pre = 0.0
    treated_post = 0.0
    control_items = {str(row["item_id"]) for row in answer.get("control_items", [])}
    control_by_item: defaultdict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for row in rows:
        sales = _float(row["sales"])
        if (
            row["item_id"] == str(answer["treated_item_id"])
            and row["store_id"] == str(answer["store_id"])
        ):
            if _in_window(row, answer["pre_window"]):
                treated_pre += sales
            if _in_window(row, answer["post_window"]):
                treated_post += sales
        if row["item_id"] in control_items:
            if _in_window(row, answer["pre_window"]):
                control_by_item[row["item_id"]][0] += sales
            if _in_window(row, answer["post_window"]):
                control_by_item[row["item_id"]][1] += sales
    control_changes = [after - before for before, after in control_by_item.values()]
    control_change = sum(control_changes) / len(control_changes) if control_changes else 0.0
    return _close(treated_post - treated_pre, answer["treated_sales_change"]) and _close(
        control_change,
        answer["control_sales_change"],
    )


def _verify_favorita_promotion(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    promotion = [
        _float(row["unit_sales"])
        for row in rows
        if str(row.get("onpromotion", "")).lower() in {"true", "1"}
    ]
    baseline = [
        _float(row["unit_sales"])
        for row in rows
        if str(row.get("onpromotion", "")).lower() not in {"true", "1"}
    ]
    if not promotion or not baseline:
        return False
    promotion_avg = sum(promotion) / len(promotion)
    baseline_avg = sum(baseline) / len(baseline)
    uplift = (promotion_avg - baseline_avg) / baseline_avg if baseline_avg else 0.0
    return (
        _close(promotion_avg, answer["promotion_avg_sales"])
        and _close(baseline_avg, answer["baseline_avg_sales"])
        and _close(uplift, answer["uplift_ratio"])
    )


def _verify_favorita_transaction(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    previous_sales = 0.0
    current_sales = 0.0
    previous_transactions_by_day: dict[str, float] = {}
    current_transactions_by_day: dict[str, float] = {}
    for row in rows:
        sales = _float(row["unit_sales"])
        if _in_window(row, answer["previous_window"]):
            previous_sales += sales
            previous_transactions_by_day[row["date"]] = _float(row["transactions"])
        if _in_window(row, answer["current_window"]):
            current_sales += sales
            current_transactions_by_day[row["date"]] = _float(row["transactions"])
    previous_transactions = sum(previous_transactions_by_day.values())
    current_transactions = sum(current_transactions_by_day.values())
    previous_spt = previous_sales / previous_transactions if previous_transactions else 0.0
    current_spt = current_sales / current_transactions if current_transactions else 0.0
    return (
        _close(previous_sales, answer["previous_sales"])
        and _close(current_sales, answer["current_sales"])
        and _close(previous_transactions, answer["previous_transactions"])
        and _close(current_transactions, answer["current_transactions"])
        and _close(previous_spt, answer["previous_sales_per_transaction"])
        and _close(current_spt, answer["current_sales_per_transaction"])
        and _close(current_sales - previous_sales, answer["sales_delta"])
        and _close(current_spt - previous_spt, answer["sales_per_transaction_delta"])
    )


def _verify_favorita_oil_holiday(rows: list[dict[str, str]], answer: dict[str, Any]) -> bool:
    daily_sales: defaultdict[str, float] = defaultdict(float)
    oil_by_day: dict[str, float] = {}
    for row in rows:
        if str(row.get("store_nbr")) != str(answer["store_nbr"]):
            continue
        if str(row.get("family")) != str(answer["family"]):
            continue
        day = str(row["date"])
        daily_sales[day] += _float(row["unit_sales"])
        oil_value = row.get("dcoilwtico")
        if oil_value not in {None, ""} and not pd.isna(oil_value):
            oil_by_day[day] = _float(oil_value)

    event_days = [
        day
        for day in daily_sales
        if _in_date_window(day, answer["event_window"])
    ]
    baseline_days = [
        day
        for day in daily_sales
        if _in_date_window(day, answer["baseline_window"])
    ]
    if not event_days or not baseline_days:
        return False
    event_sales = sum(daily_sales[day] for day in event_days)
    baseline_avg_sales = sum(daily_sales[day] for day in baseline_days) / len(baseline_days)
    event_oil_values = [oil_by_day[day] for day in event_days if day in oil_by_day]
    baseline_oil_values = [oil_by_day[day] for day in baseline_days if day in oil_by_day]
    event_oil = event_oil_values[0] if event_oil_values else 0.0
    baseline_avg_oil = sum(baseline_oil_values) / len(baseline_oil_values) if baseline_oil_values else 0.0
    return (
        _close(event_sales, answer["event_sales"])
        and _close(baseline_avg_sales, answer["baseline_avg_daily_sales"])
        and _close(event_sales - baseline_avg_sales, answer["event_vs_baseline_delta"])
        and _close(event_oil, answer["event_oil_price"])
        and _close(baseline_avg_oil, answer["baseline_avg_oil_price"])
    )


def gold_recomputed_from_bounded_input(task: dict[str, Any]) -> bool:
    rows = _read_rows(task)
    answer = (task.get("gold_answer") or {}).get("answer")
    if not rows or not isinstance(answer, dict):
        return False
    family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    try:
        if family == "m5_rolling_window_extrema":
            return _verify_m5_rolling(rows, answer)
        if family == "m5_hierarchy_reversal":
            return _verify_m5_hierarchy(rows, answer)
        if family == "m5_price_lag_control":
            return _verify_m5_price_lag(rows, answer)
        if family == "favorita_promotion_uplift_control":
            return _verify_favorita_promotion(rows, answer)
        if family == "favorita_transaction_normalization":
            return _verify_favorita_transaction(rows, answer)
        if family == "favorita_oil_holiday_event_window":
            return _verify_favorita_oil_holiday(rows, answer)
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return False
    return False


def _input_issue(result: dict[str, Any]) -> bool:
    text = f"{result.get('stdout') or ''}\n{result.get('stderr') or ''}".lower()
    return any(
        marker in text
        for marker in [
            "no such file",
            "filenotfounderror",
            "permission denied",
            "operation not permitted",
        ]
    )


_SCORE_FAILURE_ATTRIBUTIONS = {
    "schema_mismatch": "agent_framework_schema_mismatch",
    "numeric_mismatch": "agent_framework_numeric_mismatch",
    "temporal_window_mismatch": "agent_framework_temporal_window_mismatch",
    "evidence_table_mismatch": "agent_framework_evidence_table_mismatch",
    "evidence_column_mismatch": "agent_framework_evidence_column_mismatch",
}


def _classify(
    *,
    result: dict[str, Any],
    score: dict[str, Any],
    gold_recomputed: bool,
) -> tuple[str, bool, str]:
    if not gold_recomputed:
        return "harness_gold_recompute_failed", False, "bounded input did not reproduce gold answer"
    if _input_issue(result):
        return "harness_input_access_error", False, "runner output indicates input access failure"
    run_error = str(result.get("run_error") or "")
    if run_error == "llm_error":
        return "environment_or_provider_llm_error", False, "LLM/provider call failed"
    if run_error == "timeout":
        diagnostics = result.get("timeout_diagnostics")
        if not isinstance(diagnostics, dict) or not diagnostics.get("classification"):
            return (
                "inconclusive_timeout_unclassified",
                True,
                "legacy timeout has no observability diagnostics",
            )
        classification = diagnostics.get("classification")
        if classification == "timeout_without_observable_trajectory":
            return (
                "inconclusive_timeout_without_observable_trajectory",
                True,
                "timeout had no observable agent trajectory; do not infer reasoning difficulty",
            )
        if classification != "timeout_with_observable_trajectory":
            return (
                "inconclusive_timeout_unclassified",
                True,
                "timeout observability classification is unknown",
            )
        return (
            "agent_framework_timeout_with_observable_trajectory",
            True,
            "observable timeout requires repeated budget-hard diagnosis before promotion",
        )
    if run_error == "missing_final_answer":
        return (
            "agent_framework_missing_final_answer",
            True,
            "runner completed but Nanobot did not produce a usable final answer",
        )
    if run_error == "empty_final_response":
        return (
            "agent_framework_empty_final_response",
            True,
            "provider returned empty visible output during finalization",
        )
    if run_error == "empty_content_length_exhausted":
        return (
            "agent_framework_output_budget_exhausted",
            True,
            "provider exhausted content budget before producing visible final output",
        )
    if run_error.startswith("returncode_"):
        return (
            "harness_or_runner_process_failure",
            False,
            "Nanobot process exited nonzero before a trustworthy scored answer",
        )
    if run_error:
        return (
            "harness_or_runner_unknown_failure",
            False,
            "runner reported an unclassified non-timeout failure",
        )
    if score.get("status") == "fail":
        failure_type = str(score.get("failure_type") or "")
        if failure_type in _SCORE_FAILURE_ATTRIBUTIONS:
            return (
                _SCORE_FAILURE_ATTRIBUTIONS[failure_type],
                True,
                f"run completed but strict structured scorer failed: {failure_type}",
            )
        return (
            "agent_framework_final_answer_contract_or_numeric_mismatch",
            True,
            "run completed but strict structured scorer failed",
        )
    try:
        duration_s = float(result.get("duration_s") or 0.0)
        timeout_s = float(result.get("timeout_s") or 0.0)
    except (TypeError, ValueError):
        duration_s = 0.0
        timeout_s = 0.0
    if score.get("status") == "pass" and timeout_s > 0 and duration_s >= timeout_s * 0.75:
        return (
            "agent_framework_slow_success_after_data_access",
            True,
            "baseline eventually produced a correct answer but used most of the timeout budget",
        )
    return "not_hard_in_this_run", True, "baseline completed and strict scorer passed"


def build_candidates(
    *,
    tasks: list[dict[str, Any]],
    results: list[dict[str, Any]],
    scores: list[dict[str, Any]],
    baseline_config: str,
    parallel_workers: int,
) -> list[dict[str, Any]]:
    tasks_by_id = {str(task["task_id"]): task for task in tasks}
    scores_by_id = {str(score["task_id"]): score for score in scores}
    candidates: list[dict[str, Any]] = []
    for result in results:
        task_id = str(result.get("task_id"))
        task = tasks_by_id.get(task_id)
        score = scores_by_id.get(task_id)
        if task is None or score is None:
            continue
        metadata = _task_metadata(task)
        gold_recomputed = gold_recomputed_from_bounded_input(task)
        attribution, harness_clean, notes = _classify(
            result=result,
            score=score,
            gold_recomputed=gold_recomputed,
        )
        score_failure_type = str(score.get("failure_type") or "")
        score_failure_types = score.get("failure_types")
        if not isinstance(score_failure_types, list):
            score_failure_types = [score_failure_type] if score_failure_type else []
        budget_timeout_diagnostic_candidate = (
            harness_clean
            and attribution == "agent_framework_timeout_with_observable_trajectory"
        )
        hard_task_candidate = harness_clean and attribution not in {
            "not_hard_in_this_run",
            "agent_framework_timeout_with_observable_trajectory",
            "inconclusive_timeout_unclassified",
            "inconclusive_timeout_without_observable_trajectory",
        }
        candidates.append(
            {
                "task_id": task_id,
                "source": task.get("source"),
                "source_dataset": task.get("metadata", {}).get("source_dataset")
                or metadata.get("source_dataset"),
                "task_family": task.get("task_family") or metadata.get("task_family"),
                "input_rows": metadata.get("row_count"),
                "input_files": len(task.get("input_files", [])),
                "baseline_config": baseline_config,
                "timeout_s": result.get("timeout_s"),
                "parallel_workers": parallel_workers,
                "run_status": result.get("run_status"),
                "run_error": result.get("run_error") or "",
                "duration_s": result.get("duration_s"),
                "score": score.get("status"),
                "score_reason": score.get("reason"),
                "score_failure_type": score_failure_type,
                "score_failure_types": score_failure_types,
                "failure_attribution": attribution,
                "harness_clean": harness_clean,
                "gold_recomputed_from_bounded_input": gold_recomputed,
                "budget_timeout_diagnostic_candidate": (
                    budget_timeout_diagnostic_candidate
                ),
                "hard_task_candidate": hard_task_candidate,
                "skill_optimization_candidate": hard_task_candidate,
                "notes": notes,
            }
        )
    return candidates


def write_candidate_artifacts(
    *,
    candidates: list[dict[str, Any]],
    out_jsonl: Path,
    out_md: Path,
    run_label: str,
) -> None:
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    out_jsonl.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in candidates) + "\n",
        encoding="utf-8",
    )
    lines = [
        f"# {run_label} Hard Task Candidates",
        "",
        "| task_id | dataset | family | rows | run_status | run_error | duration_s | score | attribution | harness_clean |",
        "|---|---|---|---:|---|---|---:|---|---|---|",
    ]
    for row in candidates:
        lines.append(
            "| {task_id} | {source_dataset} | {task_family} | {input_rows} | {run_status} | {run_error} | {duration_s} | {score} | {failure_attribution} | {harness_clean} |".format(
                **row
            )
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build public_mtts hard-task candidate artifacts.")
    parser.add_argument("--pool", type=Path, required=True)
    parser.add_argument("--results", type=Path, nargs="+", required=True)
    parser.add_argument("--scores", type=Path, nargs="+", required=True)
    parser.add_argument("--baseline-config", required=True)
    parser.add_argument("--parallel-workers", type=int, required=True)
    parser.add_argument("--out-jsonl", type=Path, required=True)
    parser.add_argument("--out-md", type=Path, required=True)
    parser.add_argument("--run-label", default="public_mtts")
    args = parser.parse_args()

    if len(args.results) != len(args.scores):
        parser.error("--results and --scores must have the same number of paths")
    results: list[dict[str, Any]] = []
    scores: list[dict[str, Any]] = []
    for path in args.results:
        results.extend(read_jsonl(path))
    for path in args.scores:
        scores.extend(read_jsonl(path))
    candidates = build_candidates(
        tasks=[task for task in read_jsonl(args.pool) if task.get("source") == "public_mtts"],
        results=results,
        scores=scores,
        baseline_config=args.baseline_config,
        parallel_workers=args.parallel_workers,
    )
    write_candidate_artifacts(
        candidates=candidates,
        out_jsonl=args.out_jsonl,
        out_md=args.out_md,
        run_label=args.run_label,
    )
    print(f"wrote {len(candidates)} candidates to {args.out_jsonl} and {args.out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
