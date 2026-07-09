from __future__ import annotations

import argparse
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from hybrid_benchmark.io_utils import write_jsonl
from public_mtts_generator.recipes import TaskRecipe, load_recipes


@dataclass(frozen=True)
class DatasetTables:
    source_dataset: str
    frame: pd.DataFrame
    input_files: list[Path]
    tables: dict[str, pd.DataFrame]


def _require_files(root: Path, names: list[str]) -> list[Path]:
    missing = [name for name in names if not (root / name).exists()]
    if missing:
        raise FileNotFoundError(f"{root}: missing required files: {', '.join(missing)}")
    return [root / name for name in names]


def _date(value: Any) -> str:
    return pd.Timestamp(value).date().isoformat()


def _finite_number(value: Any) -> float:
    if pd.isna(value):
        return 0.0
    return float(value)


def load_m5(root: Path, *, max_series: int | None = None) -> DatasetTables:
    files = _require_files(root, ["calendar.csv", "sell_prices.csv"])
    sales_file = root / "sales_train_validation.csv"
    if not sales_file.exists():
        sales_file = root / "sales_train_evaluation.csv"
    if not sales_file.exists():
        raise FileNotFoundError(f"{root}: missing sales_train_validation.csv or sales_train_evaluation.csv")
    files = [sales_file, *files]

    sales = pd.read_csv(sales_file, nrows=max_series)
    calendar = pd.read_csv(root / "calendar.csv")
    prices = pd.read_csv(root / "sell_prices.csv")
    day_columns = [column for column in sales.columns if column.startswith("d_")]
    id_columns = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]
    long = sales.melt(
        id_vars=id_columns,
        value_vars=day_columns,
        var_name="d",
        value_name="sales",
    )
    calendar_columns = ["d", "date", "wm_yr_wk", *[c for c in calendar.columns if c.startswith("snap_")]]
    long = long.merge(calendar[calendar_columns], on="d", how="left")
    long = long.merge(prices, on=["store_id", "item_id", "wm_yr_wk"], how="left")
    long["date"] = pd.to_datetime(long["date"])
    long["sales"] = pd.to_numeric(long["sales"], errors="coerce").fillna(0.0)
    long["sell_price"] = pd.to_numeric(long.get("sell_price"), errors="coerce")
    return DatasetTables(
        "m5",
        long,
        files,
        {
            sales_file.name: sales,
            "calendar.csv": calendar,
            "sell_prices.csv": prices,
        },
    )


def _read_favorita_train(
    path: Path,
    *,
    max_rows: int | None,
    start_date: str | None,
    chunksize: int,
) -> pd.DataFrame:
    usecols = ["id", "date", "store_nbr", "item_nbr", "unit_sales", "onpromotion"]
    dtype = {"onpromotion": "string"}
    if start_date is None and max_rows is not None:
        return pd.read_csv(path, nrows=max_rows, usecols=usecols, dtype=dtype)
    if start_date is None and max_rows is None:
        raise ValueError("Favorita train.csv is too large for full eager loading; pass max_rows or start_date.")

    start_ts = pd.Timestamp(start_date) if start_date else None
    remaining = max_rows
    chunks: list[pd.DataFrame] = []
    for chunk in pd.read_csv(path, usecols=usecols, chunksize=chunksize, dtype=dtype):
        chunk["date"] = pd.to_datetime(chunk["date"])
        if start_ts is not None:
            chunk = chunk[chunk["date"] >= start_ts]
        if chunk.empty:
            continue
        if remaining is not None:
            chunk = chunk.head(remaining)
            remaining -= len(chunk)
        chunks.append(chunk)
        if remaining is not None and remaining <= 0:
            break
    if not chunks:
        raise ValueError("no Favorita train rows matched the configured date/row limits")
    return pd.concat(chunks, ignore_index=True)


def load_favorita(
    root: Path,
    *,
    max_rows: int | None = None,
    start_date: str | None = "2016-01-01",
    chunksize: int = 1_000_000,
) -> DatasetTables:
    files = _require_files(
        root,
        [
            "train.csv",
            "stores.csv",
            "items.csv",
            "transactions.csv",
            "oil.csv",
            "holidays_events.csv",
        ],
    )
    train = _read_favorita_train(
        root / "train.csv",
        max_rows=max_rows,
        start_date=start_date,
        chunksize=chunksize,
    )
    stores = pd.read_csv(root / "stores.csv")
    items = pd.read_csv(root / "items.csv")
    transactions = pd.read_csv(root / "transactions.csv")
    oil = pd.read_csv(root / "oil.csv")
    holidays = pd.read_csv(root / "holidays_events.csv")

    train["date"] = pd.to_datetime(train["date"])
    train["unit_sales"] = pd.to_numeric(train["unit_sales"], errors="coerce").fillna(0.0)
    train["onpromotion"] = train["onpromotion"].astype(str).str.lower().isin({"true", "1"})
    transactions["date"] = pd.to_datetime(transactions["date"])
    oil["date"] = pd.to_datetime(oil["date"])
    holidays["date"] = pd.to_datetime(holidays["date"])
    holidays = holidays.drop_duplicates("date", keep="first")

    frame = train.merge(items, on="item_nbr", how="left")
    frame = frame.merge(stores, on="store_nbr", how="left")
    frame = frame.merge(transactions, on=["date", "store_nbr"], how="left")
    frame = frame.merge(oil, on="date", how="left")
    frame = frame.merge(holidays, on="date", how="left", suffixes=("", "_holiday"))
    frame["transactions"] = pd.to_numeric(frame.get("transactions"), errors="coerce")
    frame["dcoilwtico"] = pd.to_numeric(frame.get("dcoilwtico"), errors="coerce")
    return DatasetTables(
        "favorita",
        frame,
        files,
        {
            "train.csv": train,
            "stores.csv": stores,
            "items.csv": items,
            "transactions.csv": transactions,
            "oil.csv": oil,
            "holidays_events.csv": holidays,
        },
    )


def _schema_node(value: Any) -> dict[str, Any]:
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        return {"type": "string"}
    if value is None:
        return {"type": "null"}
    if isinstance(value, dict):
        return {
            "type": "object",
            "required": list(value),
            "properties": {key: _schema_node(child) for key, child in value.items()},
            "additionalProperties": False,
        }
    if isinstance(value, list):
        return {
            "type": "array",
            "items": _schema_node(value[0]) if value else {},
        }
    raise TypeError(f"unsupported answer value type: {type(value).__name__}")


def _schema_for_answer(answer: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["answer", "evidence", "causal_language"],
        "properties": {
            "answer": _schema_node(answer),
            "evidence": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["tables", "columns"],
                    "properties": {
                        "tables": {"type": "array", "items": {"type": "string"}},
                        "columns": {"type": "array", "items": {"type": "string"}},
                    },
                    "additionalProperties": False,
                },
            },
            "causal_language": {"type": "string"},
        },
        "additionalProperties": False,
    }


def _stable_source_item_id(source_dataset: str, family: str, ordinal: int) -> str:
    if source_dataset == "m5":
        if family == "m5_rolling_window_extrema":
            stable_index = ordinal if ordinal <= 4 else ordinal + 2
        elif family == "m5_hierarchy_reversal":
            stable_index = 5 if ordinal == 1 else 200 + ordinal
        elif family == "m5_price_lag_control":
            stable_index = 6 if ordinal == 1 else 300 + ordinal
        else:
            stable_index = ordinal
        return f"m5_{stable_index:04d}"
    if source_dataset == "favorita":
        if family == "favorita_promotion_uplift_control":
            stable_index = ordinal + 6 if ordinal <= 4 else ordinal + 100
        elif family == "favorita_transaction_normalization":
            stable_index = ordinal + 10
        elif family == "favorita_oil_holiday_event_window":
            stable_index = ordinal + 300
        else:
            stable_index = ordinal
        return f"favorita_{stable_index:04d}"
    return f"{source_dataset}_{ordinal:04d}"


def _task(
    *,
    repo_root: Path,
    source_item_id: str,
    source_dataset: str,
    family: str,
    question: str,
    answer: dict[str, Any],
    evidence: dict[str, Any],
    input_files: list[Path],
    required_skills: list[str],
    failure_modes: list[str],
    program: dict[str, Any],
    numeric_specs: list[dict[str, Any]],
    temporal_specs: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    expected_output_schema = _schema_for_answer(answer)
    gold_answer = {
        "answer": answer,
        "numeric_answers": numeric_specs,
        "temporal": {"windows": temporal_specs},
        "evidence": evidence,
    }
    data_files = [str(path.resolve()) for path in input_files]
    return {
        "id": source_item_id,
        "task_id": f"public_mtts:{source_item_id}",
        "source": "public_mtts",
        "source_item_id": source_item_id,
        "split": "generated",
        "track": "business_multi_table_ts",
        "question": question,
        "input_files": data_files,
        "input_context": {
            "source_dataset": source_dataset,
            "task_family": family,
            "expected_output_schema": expected_output_schema,
        },
        "gold_answer": gold_answer,
        "gold_evidence": [evidence],
        "gold_program": json.dumps(program, ensure_ascii=False, sort_keys=True),
        "skill_tags": required_skills,
        "failure_modes": failure_modes,
        "metrics": ["schema", "numeric", "temporal", "evidence"],
        "answer_contract": "raw_json",
        "validation": {"scoring": "schema_numeric_temporal_evidence"},
        "provenance": {
            "generator": "public_mtts_generator",
            "source_dataset": source_dataset,
            "repo_root": str(repo_root),
        },
        "data_files": data_files,
        "required_skills": required_skills,
        "expected_failure_modes": failure_modes,
        "expected_output_schema": expected_output_schema,
        "output_mode": "raw_json",
        "task_family": family,
        "difficulty": "hard",
        "metadata": metadata,
        "scoring": {"method": "schema_numeric_temporal_evidence"},
    }


def _numeric(path: str, expected: float, name: str, *, relative_tolerance: float = 0.05) -> dict[str, Any]:
    return {
        "name": name,
        "path": path,
        "expected": expected,
        "relative_tolerance": relative_tolerance,
        "normalize_percentage": False,
    }


def _window(path: str, start: Any, end: Any, name: str) -> dict[str, Any]:
    return {
        "name": name,
        "path": path,
        "expected_start": _date(start),
        "expected_end": _date(end),
        "iou_threshold": 0.8,
    }


def _metadata(source_dataset: str, family: str, operators: list[str]) -> dict[str, Any]:
    return {
        "source_dataset": source_dataset,
        "family": family,
        "temporal_depth": 2,
        "table_depth": 2,
        "operators": operators,
    }


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_") or "task"


def _recipe_source_item_id(recipe: TaskRecipe, ordinal: int) -> str:
    return f"{recipe.source_dataset}_recipe_{_safe_id(recipe.recipe_id)}_{ordinal:04d}"


def _retag_recipe_task(task: dict[str, Any], recipe: TaskRecipe, ordinal: int) -> dict[str, Any]:
    source_item_id = _recipe_source_item_id(recipe, ordinal)
    task["id"] = source_item_id
    task["source_item_id"] = source_item_id
    task["task_id"] = f"public_mtts:{source_item_id}"
    task.setdefault("metadata", {})["recipe_id"] = recipe.recipe_id
    task.setdefault("metadata", {})["recipe_family"] = recipe.family
    task.setdefault("metadata", {})["selection_strategy"] = recipe.selection_strategy
    task.setdefault("metadata", {})["recipe_metadata"] = recipe.metadata
    provenance = task.setdefault("provenance", {})
    provenance["recipe_id"] = recipe.recipe_id
    provenance["recipe_family"] = recipe.family
    provenance["selection_strategy"] = recipe.selection_strategy
    gold_program = json.loads(str(task.get("gold_program") or "{}"))
    gold_program["recipe_id"] = recipe.recipe_id
    gold_program["selection_strategy"] = recipe.selection_strategy
    task["gold_program"] = json.dumps(gold_program, ensure_ascii=False, sort_keys=True)
    return task


def _parse_window_text(value: str) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    if ".." not in value:
        return None
    left, right = value.split("..", 1)
    return pd.Timestamp(left), pd.Timestamp(right)


def _answer(task: dict[str, Any]) -> dict[str, Any]:
    gold = task.get("gold_answer") or {}
    answer = gold.get("answer") if isinstance(gold, dict) else {}
    return answer if isinstance(answer, dict) else {}


def _source_window(task: dict[str, Any]) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    gold = task.get("gold_answer") or {}
    evidence = gold.get("evidence") if isinstance(gold, dict) else {}
    windows = evidence.get("required_time_windows") if isinstance(evidence, dict) else None
    if isinstance(windows, list) and windows:
        parsed = _parse_window_text(str(windows[0]))
        if parsed is not None:
            return parsed
    answer = _answer(task)
    for key in ("window", "post_window", "promotion_window", "event_window", "current_window"):
        window = answer.get(key)
        if isinstance(window, dict) and window.get("start") and window.get("end"):
            return pd.Timestamp(window["start"]), pd.Timestamp(window["end"])
    return None


def _bounded_m5_rows(frame: pd.DataFrame, task: dict[str, Any]) -> pd.DataFrame:
    answer = _answer(task)
    window = _source_window(task)
    rows = frame.copy()
    rows["date"] = pd.to_datetime(rows["date"])
    if window is not None:
        rows = rows[(rows["date"] >= window[0]) & (rows["date"] <= window[1])]
    family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    if family == "m5_price_lag_control" and answer.get("treated_item_id"):
        dept = frame[frame["item_id"].astype(str) == str(answer["treated_item_id"])]["dept_id"]
        if not dept.empty:
            rows = rows[rows["dept_id"].astype(str) == str(dept.iloc[0])]
    elif answer.get("store_id"):
        rows = rows[rows["store_id"].astype(str) == str(answer["store_id"])]
        if answer.get("cat_id"):
            rows = rows[rows["cat_id"].astype(str) == str(answer["cat_id"])]
    elif answer.get("state_id"):
        rows = rows[rows["state_id"].astype(str) == str(answer["state_id"])]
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
    existing = [column for column in columns if column in rows.columns]
    return rows[existing].sort_values(existing[:1])


def _bounded_favorita_rows(frame: pd.DataFrame, task: dict[str, Any]) -> pd.DataFrame:
    answer = _answer(task)
    window = _source_window(task)
    rows = frame.copy()
    rows["date"] = pd.to_datetime(rows["date"])
    if window is not None:
        rows = rows[(rows["date"] >= window[0]) & (rows["date"] <= window[1])]
    if answer.get("store_nbr") is not None:
        rows = rows[rows["store_nbr"].astype(str) == str(answer["store_nbr"])]
    if answer.get("item_nbr") is not None:
        rows = rows[rows["item_nbr"].astype(str) == str(answer["item_nbr"])]
    if answer.get("family"):
        rows = rows[rows["family"].astype(str) == str(answer["family"])]
    family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    if family == "favorita_transaction_normalization" and "transactions" in rows.columns:
        rows = rows.dropna(subset=["transactions"])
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
    existing = [column for column in columns if column in rows.columns]
    return rows[existing].sort_values(existing[:1])


def _date_strings(frame: pd.DataFrame, column: str = "date") -> pd.DataFrame:
    if column in frame.columns:
        frame = frame.copy()
        frame[column] = pd.to_datetime(frame[column]).dt.date.astype(str)
    return frame


def _day_sort_key(column: str) -> int:
    if column.startswith("d_"):
        try:
            return int(column.removeprefix("d_"))
        except ValueError:
            return 0
    return 0


def _m5_sales_table_name(tables: DatasetTables) -> str:
    for name in tables.tables:
        if name.startswith("sales_train_") and name.endswith(".csv"):
            return name
    return "sales_train_validation.csv"


def _bounded_m5_source_tables(tables: DatasetTables, task: dict[str, Any]) -> dict[str, pd.DataFrame]:
    answer = _answer(task)
    window = _source_window(task)
    sales_name = _m5_sales_table_name(tables)
    sales = tables.tables[sales_name].copy()
    calendar = tables.tables["calendar.csv"].copy()
    prices = tables.tables["sell_prices.csv"].copy()

    calendar["date"] = pd.to_datetime(calendar["date"])
    if window is not None:
        calendar = calendar[(calendar["date"] >= window[0]) & (calendar["date"] <= window[1])]
    d_columns = sorted(
        [column for column in calendar["d"].astype(str).tolist() if column in sales.columns],
        key=_day_sort_key,
    )

    family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    if family == "m5_price_lag_control" and answer.get("treated_item_id"):
        dept = sales[sales["item_id"].astype(str) == str(answer["treated_item_id"])]["dept_id"]
        if not dept.empty:
            sales = sales[sales["dept_id"].astype(str) == str(dept.iloc[0])]
    elif answer.get("store_id"):
        sales = sales[sales["store_id"].astype(str) == str(answer["store_id"])]
        if answer.get("cat_id"):
            sales = sales[sales["cat_id"].astype(str) == str(answer["cat_id"])]
    elif answer.get("state_id"):
        sales = sales[sales["state_id"].astype(str) == str(answer["state_id"])]

    id_columns = [column for column in sales.columns if not column.startswith("d_")]
    sales = sales[id_columns + d_columns]

    if not sales.empty:
        item_ids = set(sales["item_id"].astype(str))
        store_ids = set(sales["store_id"].astype(str))
        prices = prices[
            prices["item_id"].astype(str).isin(item_ids)
            & prices["store_id"].astype(str).isin(store_ids)
        ]
    if "wm_yr_wk" in prices.columns and "wm_yr_wk" in calendar.columns:
        prices = prices[prices["wm_yr_wk"].isin(set(calendar["wm_yr_wk"]))]

    return {
        sales_name: sales.sort_values([column for column in ["state_id", "store_id", "cat_id", "dept_id", "item_id"] if column in sales.columns]),
        "calendar.csv": _date_strings(calendar).sort_values("date"),
        "sell_prices.csv": prices.sort_values(
            [column for column in ["store_id", "item_id", "wm_yr_wk"] if column in prices.columns]
        ),
    }


def _bounded_favorita_source_tables(tables: DatasetTables, task: dict[str, Any]) -> dict[str, pd.DataFrame]:
    answer = _answer(task)
    window = _source_window(task)
    train = tables.tables["train.csv"].copy()
    stores = tables.tables["stores.csv"].copy()
    items = tables.tables["items.csv"].copy()
    transactions = tables.tables["transactions.csv"].copy()
    oil = tables.tables["oil.csv"].copy()
    holidays = tables.tables["holidays_events.csv"].copy()

    train["date"] = pd.to_datetime(train["date"])
    transactions["date"] = pd.to_datetime(transactions["date"])
    oil["date"] = pd.to_datetime(oil["date"])
    holidays["date"] = pd.to_datetime(holidays["date"])

    if window is not None:
        train = train[(train["date"] >= window[0]) & (train["date"] <= window[1])]
        transactions = transactions[(transactions["date"] >= window[0]) & (transactions["date"] <= window[1])]
        oil = oil[(oil["date"] >= window[0]) & (oil["date"] <= window[1])]
        holidays = holidays[(holidays["date"] >= window[0]) & (holidays["date"] <= window[1])]
    if answer.get("store_nbr") is not None:
        train = train[train["store_nbr"].astype(str) == str(answer["store_nbr"])]
        transactions = transactions[transactions["store_nbr"].astype(str) == str(answer["store_nbr"])]
    if answer.get("item_nbr") is not None:
        train = train[train["item_nbr"].astype(str) == str(answer["item_nbr"])]
    elif answer.get("family"):
        family_items = items[items["family"].astype(str) == str(answer["family"])]["item_nbr"]
        train = train[train["item_nbr"].isin(set(family_items))]
    family = str(task.get("task_family") or task.get("metadata", {}).get("family") or "")
    if family == "favorita_transaction_normalization" and not transactions.empty:
        valid_pairs = transactions[["date", "store_nbr"]].drop_duplicates()
        train = train.merge(valid_pairs, on=["date", "store_nbr"], how="inner")

    item_ids = set(train["item_nbr"]) if "item_nbr" in train.columns else set()
    store_ids = set(train["store_nbr"]) if "store_nbr" in train.columns else set()
    if item_ids:
        items = items[items["item_nbr"].isin(item_ids)]
    if store_ids:
        stores = stores[stores["store_nbr"].isin(store_ids)]

    return {
        "train.csv": _date_strings(train).sort_values(
            [column for column in ["date", "store_nbr", "item_nbr", "id"] if column in train.columns]
        ),
        "items.csv": items.sort_values([column for column in ["family", "item_nbr"] if column in items.columns]),
        "stores.csv": stores.sort_values([column for column in ["store_nbr"] if column in stores.columns]),
        "transactions.csv": _date_strings(transactions).sort_values(
            [column for column in ["date", "store_nbr"] if column in transactions.columns]
        ),
        "oil.csv": _date_strings(oil).sort_values([column for column in ["date"] if column in oil.columns]),
        "holidays_events.csv": _date_strings(holidays).sort_values(
            [column for column in ["date", "locale", "locale_name"] if column in holidays.columns]
        ),
    }


def _join_graph(source_dataset: str, table_names: list[str]) -> list[dict[str, Any]]:
    if source_dataset == "m5":
        sales_name = next((name for name in table_names if name.startswith("sales_train_")), "sales_train_validation.csv")
        return [
            {"left": sales_name, "right": "calendar.csv", "keys": ["d"]},
            {"left": sales_name, "right": "sell_prices.csv", "keys": ["store_id", "item_id"]},
            {"left": "calendar.csv", "right": "sell_prices.csv", "keys": ["wm_yr_wk"]},
        ]
    if source_dataset == "favorita":
        return [
            {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
            {"left": "train.csv", "right": "stores.csv", "keys": ["store_nbr"]},
            {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
            {"left": "train.csv", "right": "oil.csv", "keys": ["date"]},
            {"left": "train.csv", "right": "holidays_events.csv", "keys": ["date"]},
        ]
    return []


def _source_tables_metadata(source_tables: dict[str, pd.DataFrame]) -> list[dict[str, Any]]:
    return [
        {
            "file": name,
            "rows": int(len(frame)),
            "columns": [str(column) for column in frame.columns],
        }
        for name, frame in source_tables.items()
    ]


def _materialize_task_inputs(
    tasks: list[dict[str, Any]],
    *,
    output_path: Path,
    m5: DatasetTables | None,
    favorita: DatasetTables | None,
) -> None:
    task_data_root = output_path.parent / "task_data"
    if task_data_root.exists():
        shutil.rmtree(task_data_root)
    for task in tasks:
        task_dir = task_data_root / _safe_id(str(task["task_id"]))
        task_dir.mkdir(parents=True, exist_ok=True)
        source_dataset = task.get("metadata", {}).get("source_dataset")
        if source_dataset == "m5" and m5 is not None:
            source_tables = _bounded_m5_source_tables(m5, task)
        elif source_dataset == "favorita" and favorita is not None:
            source_tables = _bounded_favorita_source_tables(favorita, task)
        else:
            source_tables = {}
        files: list[str] = []
        for table_name, rows in source_tables.items():
            table_path = task_dir / table_name
            rows.to_csv(table_path, index=False)
            files.append(str(table_path.resolve()))
        table_names = list(source_tables)
        table_metadata = _source_tables_metadata(source_tables)
        join_graph = _join_graph(str(source_dataset or ""), table_names)
        metadata_path = task_dir / "task_metadata.json"
        metadata_path.write_text(
            json.dumps(
                {
                    "task_id": task["task_id"],
                    "source_dataset": source_dataset,
                    "task_family": task.get("task_family"),
                    "row_count": int(sum(len(rows) for rows in source_tables.values())),
                    "source_tables": table_metadata,
                    "join_graph": join_graph,
                    "bounded": True,
                    "source_shaped_tables": True,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        files.append(str(metadata_path.resolve()))
        task["input_files"] = files
        task["data_files"] = files
        task.setdefault("input_context", {})["source_tables"] = table_metadata
        task.setdefault("input_context", {})["join_graph"] = join_graph
        task.setdefault("input_context", {})["bounded_input_note"] = (
            "Input files are task-specific, source-shaped extracts from the local public dataset. "
            "They are not pre-joined; solve the task by joining the bounded tables."
        )
        task.setdefault("metadata", {})["table_depth"] = len(source_tables)
        task.setdefault("metadata", {})["source_shaped_tables"] = True


def _m5_rolling(tables: DatasetTables, repo_root: Path, index: int) -> dict[str, Any] | None:
    tasks = _m5_rolling_many(tables, repo_root, start_index=index, limit=1)
    return tasks[0] if tasks else None


def _m5_rolling_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    frame = tables.frame
    daily = frame.groupby(["store_id", "cat_id", "date"], dropna=False)["sales"].sum().reset_index()
    candidates = []
    for (store_id, cat_id), group in daily.groupby(["store_id", "cat_id"], dropna=False):
        group = group.sort_values("date").copy()
        group["rolling_7"] = group["sales"].rolling(7, min_periods=7).sum()
        group["previous_7"] = group["rolling_7"].shift(7)
        group["delta"] = group["rolling_7"] - group["previous_7"]
        valid = group.dropna(subset=["rolling_7", "previous_7", "delta"])
        if not valid.empty:
            row = valid.sort_values("delta").iloc[0]
            if row["delta"] < 0:
                candidates.append((row["delta"], store_id, cat_id, row))
    if not candidates:
        return []
    tasks = []
    seen: set[tuple[str, str]] = set()
    for _, store_id, cat_id, row in sorted(candidates, key=lambda item: item[0]):
        key = (str(store_id), str(cat_id))
        if key in seen:
            continue
        seen.add(key)
        end = pd.Timestamp(row["date"])
        start = end - pd.Timedelta(days=6)
        previous_end = start - pd.Timedelta(days=1)
        previous_start = previous_end - pd.Timedelta(days=6)
        answer = {
            "store_id": str(store_id),
            "cat_id": str(cat_id),
            "window": {"start": _date(start), "end": _date(end)},
            "previous_window": {"start": _date(previous_start), "end": _date(previous_end)},
            "current_sales": _finite_number(row["rolling_7"]),
            "previous_sales": _finite_number(row["previous_7"]),
            "delta": _finite_number(row["delta"]),
            "pct_change": _finite_number(row["delta"] / row["previous_7"]) if row["previous_7"] else 0.0,
        }
        evidence = {
            "required_tables": ["sales_train_validation.csv", "calendar.csv"],
            "required_columns": ["store_id", "cat_id", "date", "sales"],
            "required_time_windows": [f"{answer['previous_window']['start']}..{answer['window']['end']}"],
            "causal_claim_allowed": False,
        }
        question = (
            f"In M5, find the 7-day rolling sales drop for store {store_id} and category {cat_id}. "
            "Compare the current 7-day window with the immediately previous 7-day window. "
            "Return raw JSON with answer, evidence, and causal_language."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id(
                    "m5",
                    "m5_rolling_window_extrema",
                    len(tasks) + 1,
                ),
                source_dataset="m5",
                family="m5_rolling_window_extrema",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "denominator_discipline"],
                failure_modes=["window_error", "wrong_denominator"],
                program={"family": "m5_rolling_window_extrema", "params": answer},
                numeric_specs=[
                    _numeric("answer.delta", answer["delta"], "delta"),
                    _numeric(
                        "answer.pct_change",
                        answer["pct_change"],
                        "pct_change",
                        relative_tolerance=0.1,
                    ),
                ],
                temporal_specs=[_window("answer.window", start, end, "rolling_window")],
                metadata=_metadata("m5", "m5_rolling_window_extrema", ["rolling_window", "groupby"]),
            )
        )
        if len(tasks) >= limit:
            break
    return tasks


def _m5_hierarchy(tables: DatasetTables, repo_root: Path, index: int) -> dict[str, Any] | None:
    tasks = _m5_hierarchy_many(tables, repo_root, start_index=index, limit=1)
    return tasks[0] if tasks else None


def _m5_hierarchy_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    frame = tables.frame.sort_values("date")
    dates = sorted(frame["date"].dropna().unique())
    if len(dates) < 14:
        return []
    parent_daily = frame.groupby(["state_id", "date"], dropna=False)["sales"].sum().reset_index()
    child_daily = (
        frame.groupby(["state_id", "store_id", "cat_id", "date"], dropna=False)["sales"]
        .sum()
        .reset_index()
    )
    candidates = []
    for offset in range(0, len(dates) - 13):
        first = set(dates[offset : offset + 7])
        second = set(dates[offset + 7 : offset + 14])
        parent_window = parent_daily[parent_daily["date"].isin(first | second)].copy()
        parent_window["period"] = parent_window["date"].isin(second)
        parent_pivot = (
            parent_window.groupby(["state_id", "period"], dropna=False)["sales"]
            .sum()
            .unstack(fill_value=0.0)
        )
        child_window = child_daily[child_daily["date"].isin(first | second)].copy()
        child_window["period"] = child_window["date"].isin(second)
        child_pivot = (
            child_window.groupby(["state_id", "store_id", "cat_id", "period"], dropna=False)["sales"]
            .sum()
            .unstack(fill_value=0.0)
        )
        for state_id, parent_row in parent_pivot.iterrows():
            parent_first = float(parent_row.get(False, 0.0))
            parent_second = float(parent_row.get(True, 0.0))
            parent_delta = parent_second - parent_first
            if parent_delta <= 0 or state_id not in child_pivot.index.get_level_values("state_id"):
                continue
            state_children = child_pivot.xs(state_id, level="state_id", drop_level=False)
            state_children = state_children.copy()
            state_children["child_delta"] = state_children.get(True, 0.0) - state_children.get(False, 0.0)
            negative_children = state_children[state_children["child_delta"] < 0]
            if negative_children.empty:
                continue
            child_index, child_row = min(
                negative_children.iterrows(),
                key=lambda item: item[1]["child_delta"],
            )
            _, store_id, cat_id = child_index
            child_first = float(child_row.get(False, 0.0))
            child_second = float(child_row.get(True, 0.0))
            child_delta = float(child_row["child_delta"])
            start = min(dates[offset + 7 : offset + 14])
            end = max(dates[offset + 7 : offset + 14])
            candidates.append(
                (
                    child_delta,
                    -parent_delta,
                    str(state_id),
                    str(store_id),
                    str(cat_id),
                    state_id,
                    store_id,
                    cat_id,
                    parent_delta,
                    child_first,
                    child_second,
                    start,
                    end,
                    min(first),
                )
            )
    tasks = []
    seen: set[tuple[str, str, str, str]] = set()
    for (
        child_delta,
        _,
        _state_key,
        _store_key,
        _cat_key,
        state_id,
        store_id,
        cat_id,
        parent_delta,
        child_first,
        child_second,
        start,
        end,
        previous_start,
    ) in sorted(candidates, key=lambda item: item[:5]):
        key = (str(state_id), str(store_id), str(cat_id), _date(start))
        if key in seen:
            continue
        seen.add(key)
        answer = {
            "state_id": str(state_id),
            "parent_delta": _finite_number(parent_delta),
            "child_store_id": str(store_id),
            "child_cat_id": str(cat_id),
            "child_delta": _finite_number(child_delta),
            "child_previous_sales": _finite_number(child_first),
            "child_current_sales": _finite_number(child_second),
            "window": {"start": _date(start), "end": _date(end)},
        }
        evidence = {
            "required_tables": ["sales_train_validation.csv", "calendar.csv"],
            "required_columns": ["state_id", "store_id", "cat_id", "date", "sales"],
            "required_time_windows": [f"{_date(previous_start)}..{_date(end)}"],
            "causal_claim_allowed": False,
        }
        question = (
            f"In M5, state {state_id} increased over the target window. "
            f"Check whether a child store-category moved in the opposite direction and return the largest negative child contributor."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id("m5", "m5_hierarchy_reversal", len(tasks) + 1),
                source_dataset="m5",
                family="m5_hierarchy_reversal",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "hierarchy_rollup_drilldown"],
                failure_modes=["hierarchy_error", "driver_ranking_error"],
                program={"family": "m5_hierarchy_reversal", "params": answer},
                numeric_specs=[
                    _numeric("answer.parent_delta", answer["parent_delta"], "parent_delta"),
                    _numeric("answer.child_delta", answer["child_delta"], "child_delta"),
                ],
                temporal_specs=[_window("answer.window", start, end, "target_window")],
                metadata=_metadata("m5", "m5_hierarchy_reversal", ["hierarchy_rollup", "drilldown"]),
            )
        )
        if len(tasks) >= limit:
            break
    return tasks


def _m5_price_lag(tables: DatasetTables, repo_root: Path, index: int) -> dict[str, Any] | None:
    tasks = _m5_price_lag_many(tables, repo_root, start_index=index, limit=1)
    return tasks[0] if tasks else None


def _m5_price_lag_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    frame = tables.frame.dropna(subset=["sell_price"]).sort_values("date")
    tasks = []
    for (store_id, item_id), group in frame.groupby(["store_id", "item_id"], dropna=False):
        group = group.sort_values("date").copy()
        group["previous_price"] = group["sell_price"].shift(1)
        changes = group[group["previous_price"].notna() & (group["sell_price"] != group["previous_price"])]
        if changes.empty:
            continue
        event = changes.iloc[0]
        event_date = pd.Timestamp(event["date"])
        pre_start = event_date - pd.Timedelta(days=7)
        pre_end = event_date - pd.Timedelta(days=1)
        post_start = event_date
        post_end = event_date + pd.Timedelta(days=6)
        pre = group[(group["date"] >= pre_start) & (group["date"] <= pre_end)]["sales"].sum()
        post = group[(group["date"] >= post_start) & (group["date"] <= post_end)]["sales"].sum()
        controls = []
        control_candidates = frame[
            (frame["dept_id"] == event["dept_id"])
            & (frame["item_id"] != item_id)
            & (frame["date"] >= pre_start)
            & (frame["date"] <= post_end)
        ]
        for control_item, control in control_candidates.groupby("item_id", dropna=False):
            if control["sell_price"].nunique(dropna=True) > 1:
                continue
            control_pre = control[(control["date"] >= pre_start) & (control["date"] <= pre_end)]["sales"].sum()
            control_post = control[(control["date"] >= post_start) & (control["date"] <= post_end)]["sales"].sum()
            controls.append({"item_id": str(control_item), "change": _finite_number(control_post - control_pre)})
        if not controls:
            continue
        control_change = sum(row["change"] for row in controls) / len(controls)
        answer = {
            "treated_item_id": str(item_id),
            "store_id": str(store_id),
            "price_change_date": _date(event_date),
            "price_before": _finite_number(event["previous_price"]),
            "price_after": _finite_number(event["sell_price"]),
            "pre_window": {"start": _date(pre_start), "end": _date(pre_end)},
            "post_window": {"start": _date(post_start), "end": _date(post_end)},
            "treated_sales_change": _finite_number(post - pre),
            "control_sales_change": _finite_number(control_change),
            "control_items": controls,
        }
        evidence = {
            "required_tables": ["sales_train_validation.csv", "calendar.csv", "sell_prices.csv"],
            "required_columns": ["item_id", "store_id", "dept_id", "date", "sales", "sell_price"],
            "required_time_windows": [f"{_date(pre_start)}..{_date(post_end)}"],
            "causal_claim_allowed": False,
        }
        question = (
            f"In M5, item {item_id} in store {store_id} changed price on {_date(event_date)}. "
            "Compare its post-change sales against the previous window and against same-department controls with no price change. "
            "Use cautious causal language."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id("m5", "m5_price_lag_control", len(tasks) + 1),
                source_dataset="m5",
                family="m5_price_lag_control",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "denominator_discipline", "diagnosis_evidence"],
                failure_modes=["control_group_error", "causal_overclaim", "window_error"],
                program={"family": "m5_price_lag_control", "params": answer},
                numeric_specs=[
                    _numeric("answer.treated_sales_change", answer["treated_sales_change"], "treated_sales_change"),
                    _numeric("answer.control_sales_change", answer["control_sales_change"], "control_sales_change"),
                ],
                temporal_specs=[_window("answer.post_window", post_start, post_end, "post_window")],
                metadata=_metadata("m5", "m5_price_lag_control", ["lead_lag", "control_group"]),
            )
        )
        if len(tasks) >= limit:
            break
    return tasks


def _favorita_promotion(tables: DatasetTables, repo_root: Path, index: int) -> dict[str, Any] | None:
    tasks = _favorita_promotion_many(tables, repo_root, start_index=index, limit=1)
    return tasks[0] if tasks else None


def _favorita_promotion_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    group_cols = ["store_nbr", "item_nbr", "family"]
    frame = tables.frame[
        [*group_cols, "date", "unit_sales", "onpromotion"]
    ].sort_values("date")
    promo_frame = frame[frame["onpromotion"]]
    if promo_frame.empty:
        return []
    promo_stats = (
        promo_frame.groupby(group_cols, dropna=False)
        .agg(
            promotion_days=("unit_sales", "size"),
            promo_start=("date", "min"),
            promo_end=("date", "max"),
            promotion_avg_sales=("unit_sales", "mean"),
        )
        .reset_index()
    )
    promo_stats = promo_stats[promo_stats["promotion_days"] >= 3]
    if promo_stats.empty:
        return []
    baseline_frame = frame.merge(
        promo_stats[[*group_cols, "promo_start", "promo_end"]],
        on=group_cols,
        how="inner",
    )
    baseline_frame["baseline_start"] = baseline_frame["promo_start"] - pd.Timedelta(days=7)
    baseline_frame["baseline_end"] = baseline_frame["promo_end"] + pd.Timedelta(days=7)
    baseline_frame = baseline_frame[
        (~baseline_frame["onpromotion"])
        & (baseline_frame["date"] >= baseline_frame["baseline_start"])
        & (baseline_frame["date"] <= baseline_frame["baseline_end"])
    ]
    baseline_stats = (
        baseline_frame.groupby(group_cols, dropna=False)
        .agg(
            baseline_days=("unit_sales", "size"),
            baseline_avg_sales=("unit_sales", "mean"),
        )
        .reset_index()
    )
    candidates = promo_stats.merge(baseline_stats, on=group_cols, how="inner")
    candidates = candidates[candidates["baseline_days"] >= 3].copy()
    if candidates.empty:
        return []
    candidates["baseline_start"] = candidates["promo_start"] - pd.Timedelta(days=7)
    candidates["baseline_end"] = candidates["promo_end"] + pd.Timedelta(days=7)
    candidates["uplift_ratio"] = 0.0
    nonzero_baseline = candidates["baseline_avg_sales"] != 0
    candidates.loc[nonzero_baseline, "uplift_ratio"] = (
        candidates.loc[nonzero_baseline, "promotion_avg_sales"]
        - candidates.loc[nonzero_baseline, "baseline_avg_sales"]
    ) / candidates.loc[nonzero_baseline, "baseline_avg_sales"]
    candidates["abs_uplift_ratio"] = candidates["uplift_ratio"].abs()
    candidates = candidates.sort_values(
        ["abs_uplift_ratio", "store_nbr", "item_nbr", "family", "promo_start"],
        ascending=[False, True, True, True, True],
    )
    tasks = []
    for _, candidate in candidates.head(limit).iterrows():
        store_nbr = candidate["store_nbr"]
        item_nbr = candidate["item_nbr"]
        family = candidate["family"]
        promo_start = candidate["promo_start"]
        promo_end = candidate["promo_end"]
        baseline_start = candidate["baseline_start"]
        baseline_end = candidate["baseline_end"]
        promo_avg = candidate["promotion_avg_sales"]
        baseline_avg = candidate["baseline_avg_sales"]
        uplift = candidate["uplift_ratio"]
        answer = {
            "store_nbr": int(store_nbr),
            "item_nbr": int(item_nbr),
            "family": str(family),
            "promotion_window": {"start": _date(promo_start), "end": _date(promo_end)},
            "baseline_window": {"start": _date(baseline_start), "end": _date(baseline_end)},
            "promotion_avg_sales": _finite_number(promo_avg),
            "baseline_avg_sales": _finite_number(baseline_avg),
            "uplift_ratio": _finite_number(uplift),
        }
        evidence = {
            "required_tables": ["train.csv", "items.csv", "stores.csv"],
            "required_columns": ["date", "store_nbr", "item_nbr", "family", "unit_sales", "onpromotion"],
            "required_time_windows": [f"{_date(baseline_start)}..{_date(baseline_end)}"],
            "causal_claim_allowed": False,
        }
        question = (
            f"For Favorita, evaluate promotion uplift for item {item_nbr} family {family} in store {store_nbr}. "
            "Compare promotion days with adjacent non-promotion days and return cautious raw JSON."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id(
                    "favorita",
                    "favorita_promotion_uplift_control",
                    len(tasks) + 1,
                ),
                source_dataset="favorita",
                family="favorita_promotion_uplift_control",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "denominator_discipline", "diagnosis_evidence"],
                failure_modes=["control_group_error", "wrong_denominator", "causal_overclaim"],
                program={"family": "favorita_promotion_uplift_control", "params": answer},
                numeric_specs=[
                    _numeric(
                        "answer.uplift_ratio",
                        answer["uplift_ratio"],
                        "uplift_ratio",
                        relative_tolerance=0.1,
                    )
                ],
                temporal_specs=[_window("answer.promotion_window", promo_start, promo_end, "promotion_window")],
                metadata=_metadata(
                    "favorita",
                    "favorita_promotion_uplift_control",
                    ["event_window", "control_group"],
                ),
            )
        )
    return tasks


def _favorita_transaction(tables: DatasetTables, repo_root: Path, index: int) -> dict[str, Any] | None:
    tasks = _favorita_transaction_many(tables, repo_root, start_index=index, limit=1)
    return tasks[0] if tasks else None


def _favorita_transaction_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    frame = tables.frame.dropna(subset=["transactions"]).sort_values("date")
    daily = (
        frame.groupby(["store_nbr", "family", "date"], dropna=False)
        .agg(unit_sales=("unit_sales", "sum"), transactions=("transactions", "first"))
        .reset_index()
    )
    candidates = []
    for (store_nbr, family), group in daily.groupby(["store_nbr", "family"], dropna=False):
        group = group.sort_values("date")
        if len(group) < 14:
            continue
        for offset in range(0, len(group) - 13):
            previous = group.iloc[offset : offset + 7]
            current = group.iloc[offset + 7 : offset + 14]
            prev_sales = previous["unit_sales"].sum()
            curr_sales = current["unit_sales"].sum()
            prev_tx = previous["transactions"].sum()
            curr_tx = current["transactions"].sum()
            if prev_tx <= 0 or curr_tx <= 0:
                continue
            prev_spt = prev_sales / prev_tx
            curr_spt = curr_sales / curr_tx
            sales_delta = curr_sales - prev_sales
            spt_delta = curr_spt - prev_spt
            if sales_delta > 0 and spt_delta > 0:
                candidates.append(
                    (
                        spt_delta,
                        store_nbr,
                        family,
                        previous,
                        current,
                        prev_sales,
                        curr_sales,
                        prev_tx,
                        curr_tx,
                    )
                )
    if not candidates:
        return []
    tasks = []
    for _, store_nbr, family, previous, current, prev_sales, curr_sales, prev_tx, curr_tx in sorted(
        candidates,
        key=lambda item: item[0],
        reverse=True,
    ):
        previous_window = {"start": _date(previous["date"].min()), "end": _date(previous["date"].max())}
        current_window = {"start": _date(current["date"].min()), "end": _date(current["date"].max())}
        prev_spt = prev_sales / prev_tx
        curr_spt = curr_sales / curr_tx
        answer = {
            "store_nbr": int(store_nbr),
            "family": str(family),
            "previous_window": previous_window,
            "current_window": current_window,
            "previous_sales": _finite_number(prev_sales),
            "current_sales": _finite_number(curr_sales),
            "previous_transactions": _finite_number(prev_tx),
            "current_transactions": _finite_number(curr_tx),
            "previous_sales_per_transaction": _finite_number(prev_spt),
            "current_sales_per_transaction": _finite_number(curr_spt),
            "sales_delta": _finite_number(curr_sales - prev_sales),
            "sales_per_transaction_delta": _finite_number(curr_spt - prev_spt),
        }
        evidence = {
            "required_tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
            "required_columns": ["date", "store_nbr", "family", "unit_sales", "transactions"],
            "required_time_windows": [f"{previous_window['start']}..{current_window['end']}"],
            "denominator": "transactions",
            "causal_claim_allowed": False,
        }
        question = (
            f"For Favorita store {store_nbr} and family {family}, decide whether sales growth is better explained by more transactions "
            "or by higher sales per transaction. Return raw JSON with the decomposition."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id(
                    "favorita",
                    "favorita_transaction_normalization",
                    len(tasks) + 1,
                ),
                source_dataset="favorita",
                family="favorita_transaction_normalization",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "denominator_discipline"],
                failure_modes=["denominator_error", "normalization_error"],
                program={"family": "favorita_transaction_normalization", "params": answer},
                numeric_specs=[
                    _numeric("answer.sales_delta", answer["sales_delta"], "sales_delta"),
                    _numeric(
                        "answer.sales_per_transaction_delta",
                        answer["sales_per_transaction_delta"],
                        "sales_per_transaction_delta",
                    ),
                ],
                temporal_specs=[
                    _window(
                        "answer.current_window",
                        current["date"].min(),
                        current["date"].max(),
                        "current_window",
                    )
                ],
                metadata=_metadata("favorita", "favorita_transaction_normalization", ["normalization", "decomposition"]),
            )
        )
        if len(tasks) >= limit:
            break
    return tasks


def _favorita_oil_holiday_many(
    tables: DatasetTables,
    repo_root: Path,
    *,
    start_index: int,
    limit: int,
) -> list[dict[str, Any]]:
    frame = tables.frame.sort_values("date").copy()
    holiday_type_column = "type_holiday" if "type_holiday" in frame.columns else "type"
    daily = (
        frame.groupby(["store_nbr", "family", "date"], dropna=False)
        .agg(
            unit_sales=("unit_sales", "sum"),
            dcoilwtico=("dcoilwtico", "first"),
            event_type=(holiday_type_column, "first"),
            event_locale=("locale", "first"),
            event_locale_name=("locale_name", "first"),
            event_description=("description", "first"),
        )
        .reset_index()
    )
    candidates = []
    for _, event in daily[daily["event_type"].notna()].iterrows():
        event_date = pd.Timestamp(event["date"])
        baseline_start = event_date - pd.Timedelta(days=7)
        baseline_end = event_date - pd.Timedelta(days=1)
        baseline = daily[
            (daily["store_nbr"] == event["store_nbr"])
            & (daily["family"] == event["family"])
            & (daily["date"] >= baseline_start)
            & (daily["date"] <= baseline_end)
        ]
        if len(baseline) < 3:
            continue
        event_sales = _finite_number(event["unit_sales"])
        baseline_avg_sales = _finite_number(baseline["unit_sales"].mean())
        delta = event_sales - baseline_avg_sales
        candidates.append(
            (
                abs(float(delta)),
                str(event["store_nbr"]),
                str(event["family"]),
                event,
                baseline_start,
                baseline_end,
                baseline,
                event_sales,
                baseline_avg_sales,
                delta,
            )
        )

    tasks = []
    for (
        _,
        _store_key,
        _family_key,
        event,
        baseline_start,
        baseline_end,
        baseline,
        event_sales,
        baseline_avg_sales,
        delta,
    ) in sorted(candidates, key=lambda item: (-item[0], item[1], item[2])):
        event_date = pd.Timestamp(event["date"])
        baseline_avg_oil = _finite_number(baseline["dcoilwtico"].mean())
        event_oil = _finite_number(event["dcoilwtico"])
        answer = {
            "store_nbr": int(event["store_nbr"]),
            "family": str(event["family"]),
            "event_date": _date(event_date),
            "event_type": str(event["event_type"]),
            "event_description": str(event.get("event_description") or ""),
            "event_window": {"start": _date(event_date), "end": _date(event_date)},
            "baseline_window": {"start": _date(baseline_start), "end": _date(baseline_end)},
            "event_sales": _finite_number(event_sales),
            "baseline_avg_daily_sales": _finite_number(baseline_avg_sales),
            "event_vs_baseline_delta": _finite_number(delta),
            "event_oil_price": _finite_number(event_oil),
            "baseline_avg_oil_price": _finite_number(baseline_avg_oil),
        }
        evidence = {
            "required_tables": ["train.csv", "items.csv", "stores.csv", "oil.csv", "holidays_events.csv"],
            "required_columns": [
                "date",
                "store_nbr",
                "family",
                "unit_sales",
                "dcoilwtico",
                "type",
                "locale",
                "locale_name",
            ],
            "required_time_windows": [f"{_date(baseline_start)}..{_date(event_date)}"],
            "causal_claim_allowed": False,
        }
        question = (
            f"For Favorita store {int(event['store_nbr'])} and family {event['family']}, compare sales on "
            f"{_date(event_date)} ({event['event_type']}) with the prior 7-day baseline and include oil price context. "
            "Return descriptive raw JSON and avoid causal claims."
        )
        tasks.append(
            _task(
                repo_root=repo_root,
                source_item_id=_stable_source_item_id(
                    "favorita",
                    "favorita_oil_holiday_event_window",
                    len(tasks) + 1,
                ),
                source_dataset="favorita",
                family="favorita_oil_holiday_event_window",
                question=question,
                answer=answer,
                evidence=evidence,
                input_files=tables.input_files,
                required_skills=["temporal_alignment", "event_window_analysis", "diagnosis_evidence"],
                failure_modes=["event_window_error", "context_join_error", "causal_overclaim"],
                program={"family": "favorita_oil_holiday_event_window", "params": answer},
                numeric_specs=[
                    _numeric("answer.event_vs_baseline_delta", answer["event_vs_baseline_delta"], "event_delta"),
                    _numeric("answer.event_oil_price", answer["event_oil_price"], "event_oil_price"),
                    _numeric(
                        "answer.baseline_avg_oil_price",
                        answer["baseline_avg_oil_price"],
                        "baseline_avg_oil_price",
                    ),
                ],
                temporal_specs=[_window("answer.event_window", event_date, event_date, "event_window")],
                metadata=_metadata(
                    "favorita",
                    "favorita_oil_holiday_event_window",
                    ["event_window", "external_context"],
                ),
            )
        )
        if len(tasks) >= limit:
            break
    return tasks


def _compile_recipe_tasks(
    recipes: list[TaskRecipe],
    *,
    repo_root: Path,
    m5: DatasetTables | None,
    favorita: DatasetTables | None,
) -> list[dict[str, Any]]:
    compiled: list[dict[str, Any]] = []
    for recipe in recipes:
        if recipe.source_dataset == "m5":
            tables = m5
        elif recipe.source_dataset == "favorita":
            tables = favorita
        else:
            tables = None
        if tables is None:
            continue
        if recipe.family == "m5_rolling_window_extrema":
            tasks = _m5_rolling_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "m5_hierarchy_reversal":
            tasks = _m5_hierarchy_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "m5_price_lag_control":
            tasks = _m5_price_lag_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "favorita_promotion_uplift_control":
            tasks = _favorita_promotion_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "favorita_transaction_normalization":
            tasks = _favorita_transaction_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "favorita_oil_holiday_event_window":
            tasks = _favorita_oil_holiday_many(tables, repo_root, start_index=1, limit=recipe.limit)
        else:
            tasks = []
        for ordinal, task in enumerate(tasks[: recipe.limit], start=1):
            compiled.append(_retag_recipe_task(task, recipe, ordinal))
    return compiled


def generate_public_mtts_tasks(
    *,
    repo_root: Path,
    m5_root: Path,
    favorita_root: Path,
    output_path: Path,
    max_tasks: int = 100,
    max_m5_series: int | None = None,
    max_favorita_rows: int | None = None,
    favorita_start_date: str | None = "2016-01-01",
    favorita_chunksize: int = 1_000_000,
    recipes_path: Path | None = None,
    recipes_only: bool = False,
) -> dict[str, Any]:
    tasks: list[dict[str, Any]] = []
    recipe_tasks: list[dict[str, Any]] = []
    skipped: dict[str, str] = {}
    next_index = 1
    m5: DatasetTables | None = None
    favorita: DatasetTables | None = None
    recipes = load_recipes(recipes_path) if recipes_path is not None else []
    recipe_sources = {recipe.source_dataset for recipe in recipes}

    try:
        if not recipes_only or "m5" in recipe_sources:
            m5 = load_m5(m5_root, max_series=max_m5_series)
            if not recipes_only:
                per_family_limit = max(1, max_tasks // 5)
                rolling_limit = per_family_limit
                rolling_tasks = _m5_rolling_many(m5, repo_root, start_index=next_index, limit=rolling_limit)
                tasks.extend(rolling_tasks)
                next_index += len(rolling_tasks)
                for miner in (_m5_hierarchy, _m5_price_lag):
                    task = miner(m5, repo_root, next_index)
                    if task is not None:
                        tasks.append(task)
                        next_index += 1
    except Exception as exc:
        skipped["m5"] = str(exc)

    try:
        if not recipes_only or "favorita" in recipe_sources:
            favorita = load_favorita(
                favorita_root,
                max_rows=max_favorita_rows,
                start_date=favorita_start_date,
                chunksize=favorita_chunksize,
            )
            if not recipes_only:
                promotion_tasks = _favorita_promotion_many(
                    favorita,
                    repo_root,
                    start_index=next_index,
                    limit=max(1, max_tasks // 5),
                )
                tasks.extend(promotion_tasks)
                next_index += len(promotion_tasks)
                remaining = max(1, max_tasks - len(tasks))
                transaction_tasks = _favorita_transaction_many(
                    favorita,
                    repo_root,
                    start_index=next_index,
                    limit=remaining,
                )
                tasks.extend(transaction_tasks)
                next_index += len(transaction_tasks)
    except Exception as exc:
        skipped["favorita"] = str(exc)

    if recipes:
        recipe_tasks = _compile_recipe_tasks(recipes, repo_root=repo_root, m5=m5, favorita=favorita)
        tasks.extend(recipe_tasks)

    tasks = tasks[:max_tasks]
    recipe_task_ids = {str(task.get("task_id")) for task in recipe_tasks}
    accepted_recipe_tasks = sum(1 for task in tasks if str(task.get("task_id")) in recipe_task_ids)
    _materialize_task_inputs(tasks, output_path=output_path, m5=m5, favorita=favorita)
    write_jsonl(output_path, tasks)
    summary = {
        "validation_status": "ok",
        "accepted": len(tasks),
        "skipped_sources": skipped,
        "output_path": str(output_path),
        "families": sorted({task["task_family"] for task in tasks}),
        "recipe_tasks": accepted_recipe_tasks,
    }
    summary_path = output_path.with_name("generation_summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate public multi-table time-series hard tasks.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--m5-root", type=Path, default=Path("data/raw/m5"))
    parser.add_argument("--favorita-root", type=Path, default=Path("data/raw/favorita"))
    parser.add_argument("--out", type=Path, default=Path("outputs/public_mtts/public_mtts_tasks.jsonl"))
    parser.add_argument("--max-tasks", type=int, default=100)
    parser.add_argument("--max-m5-series", type=int)
    parser.add_argument("--max-favorita-rows", type=int, default=3_000_000)
    parser.add_argument("--favorita-start-date", default="2016-01-01")
    parser.add_argument("--favorita-chunksize", type=int, default=1_000_000)
    parser.add_argument("--recipes", type=Path)
    parser.add_argument("--recipes-only", action="store_true")
    args = parser.parse_args()
    if args.recipes_only and args.recipes is None:
        parser.error("--recipes-only requires --recipes")

    repo_root = args.root.resolve()
    summary = generate_public_mtts_tasks(
        repo_root=repo_root,
        m5_root=(repo_root / args.m5_root).resolve() if not args.m5_root.is_absolute() else args.m5_root,
        favorita_root=(repo_root / args.favorita_root).resolve()
        if not args.favorita_root.is_absolute()
        else args.favorita_root,
        output_path=(repo_root / args.out).resolve() if not args.out.is_absolute() else args.out,
        max_tasks=args.max_tasks,
        max_m5_series=args.max_m5_series,
        max_favorita_rows=args.max_favorita_rows,
        favorita_start_date=args.favorita_start_date,
        favorita_chunksize=args.favorita_chunksize,
        recipes_path=(repo_root / args.recipes).resolve()
        if args.recipes is not None and not args.recipes.is_absolute()
        else args.recipes,
        recipes_only=args.recipes_only,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
