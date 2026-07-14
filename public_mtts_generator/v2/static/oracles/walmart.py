from __future__ import annotations

import math
import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

import duckdb
import pandas as pd

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
)


_TABLE_ROLES = ("train", "features", "stores")
_TRAIN_COLUMNS = ("Store", "Dept", "Date", "Weekly_Sales", "IsHoliday")
_FEATURE_COLUMNS = (
    "Store",
    "Date",
    "MarkDown1",
    "MarkDown2",
    "MarkDown3",
    "MarkDown4",
    "MarkDown5",
    "IsHoliday",
)
_STORE_COLUMNS = ("Store", "Type", "Size")
_REQUIRED_COLUMNS = {
    "train": _TRAIN_COLUMNS,
    "features": _FEATURE_COLUMNS,
    "stores": _STORE_COLUMNS,
}
_CONTEXT_KEYS = ("window_start", "window_end", "horizon_start", "horizon_end")
_MARKDOWN_COLUMNS = tuple(f"MarkDown{index}" for index in range(1, 6))
_POSITIVE_INTEGER = re.compile(r"[1-9][0-9]*\Z")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
_MONEY = re.compile(r"-?[0-9]+(?:\.[0-9]{1,2})?\Z")
_MAX_MONEY_CENTS = 999_999_999_999_999_999
_MAX_HUGEINT = 2**127 - 1
_STAGE1_GATE_SCALED = 10 * 10**12
_STAGE2_GATE_MILLS = 500_000

_STAGE1_FIELDS = (
    "store",
    "event_date",
    "comparison_date",
    "store_type",
    "size",
    "current_markdown",
    "prior_markdown",
    "markdown_delta",
    "markdown_intensity_delta",
)
_STAGE2_FIELDS = (
    "store",
    "event_date",
    "dept",
    "date_t0",
    "date_t7",
    "date_t14",
    "date_t21",
    "sales_t0",
    "sales_t7",
    "sales_t14",
    "sales_t21",
    "delayed_rebound",
)


def _require_integer(value: Any, *, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer")
    return value


def _round_ratio_half_even(
    numerator: int,
    denominator: int,
    fractional_digits: int,
) -> int:
    numerator = _require_integer(numerator, label="numerator")
    denominator = _require_integer(denominator, label="denominator")
    fractional_digits = _require_integer(fractional_digits, label="fractional_digits")
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if fractional_digits < 0:
        raise ValueError("fractional_digits must be non-negative")

    scaled = abs(numerator) * 10**fractional_digits
    quotient, remainder = divmod(scaled, denominator)
    doubled_remainder = remainder * 2
    if doubled_remainder > denominator or (
        doubled_remainder == denominator and quotient % 2 == 1
    ):
        quotient += 1
    return -quotient if numerator < 0 else quotient


def _format_scaled(value: int, fractional_digits: int) -> str:
    value = _require_integer(value, label="value")
    fractional_digits = _require_integer(fractional_digits, label="fractional_digits")
    if fractional_digits < 0:
        raise ValueError("fractional_digits must be non-negative")
    sign = "-" if value < 0 else ""
    digits = str(abs(value))
    if fractional_digits == 0:
        return f"{sign}{digits}"
    digits = digits.zfill(fractional_digits + 1)
    return f"{sign}{digits[:-fractional_digits]}.{digits[-fractional_digits:]}"


def _json_number_from_scaled(value: int, fractional_digits: int) -> float:
    result = float(_format_scaled(value, fractional_digits))
    if not math.isfinite(result):
        raise ValueError("scaled JSON number must be finite")
    return 0.0 if result == 0.0 else result


def _parse_money_cents(value: str, *, allow_na: bool = False) -> int | None:
    if allow_na and value == "NA":
        return None
    if not isinstance(value, str) or _MONEY.fullmatch(value) is None:
        raise ValueError(f"invalid Walmart money token: {value!r}")
    sign, digits, exponent = Decimal(value).as_tuple()
    coefficient = 0
    for digit in digits:
        coefficient = coefficient * 10 + digit
    cents = coefficient * 10 ** (exponent + 2)
    signed_cents = -cents if sign else cents
    if abs(signed_cents) > _MAX_MONEY_CENTS:
        raise ValueError("Walmart money token exceeds DECIMAL(18,2) domain")
    return signed_cents


def _canonical_date(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or _ISO_DATE.fullmatch(value) is None:
        raise ValueError(f"{label} must be ISO date-only")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} must be ISO date-only") from exc
    return value


def _canonical_positive_integer(value: Any, *, label: str) -> int:
    value = _require_integer(value, label=label)
    if value <= 0:
        raise ValueError(f"{label} must be positive")
    if value > _MAX_HUGEINT:
        raise ValueError(f"{label} exceeds signed HUGEINT domain")
    return value


def _canonical_fixed(value: Any, fractional_digits: int, *, label: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{label} must be a fixed-width string")
    pattern = rf"-?(?:0|[1-9]\d*)\.\d{{{fractional_digits}}}\Z"
    if re.fullmatch(pattern, value) is None:
        raise ValueError(f"{label} must have {fractional_digits} fractional digits")
    negative = value.startswith("-")
    unsigned = value[1:] if negative else value
    whole, fraction = unsigned.split(".")
    scaled = int(whole) * 10**fractional_digits + int(fraction)
    if negative:
        scaled = -scaled
    if _format_scaled(scaled, fractional_digits) != value:
        raise ValueError(f"{label} is not canonical")
    return value


def _require_exact_fields(
    row: Mapping[str, Any],
    fields: tuple[str, ...],
    *,
    label: str,
) -> None:
    if not isinstance(row, Mapping) or set(row) != set(fields):
        raise ValueError(f"{label} must contain exactly the canonical fields")


def _canonical_stage1_row(row: Mapping[str, Any]) -> dict[str, Any]:
    _require_exact_fields(row, _STAGE1_FIELDS, label="Stage-1 row")
    store_type = row["store_type"]
    if not isinstance(store_type, str) or not store_type.strip():
        raise ValueError("Stage-1 store_type must be non-empty text")
    return {
        "stage": "stage1",
        "store": _canonical_positive_integer(row["store"], label="Stage-1 store"),
        "event_date": _canonical_date(row["event_date"], label="Stage-1 event_date"),
        "comparison_date": _canonical_date(
            row["comparison_date"], label="Stage-1 comparison_date"
        ),
        "store_type": store_type,
        "size": _canonical_positive_integer(row["size"], label="Stage-1 size"),
        "current_markdown": _canonical_fixed(
            row["current_markdown"], 2, label="Stage-1 current_markdown"
        ),
        "prior_markdown": _canonical_fixed(
            row["prior_markdown"], 2, label="Stage-1 prior_markdown"
        ),
        "markdown_delta": _canonical_fixed(
            row["markdown_delta"], 2, label="Stage-1 markdown_delta"
        ),
        "markdown_intensity_delta": _canonical_fixed(
            row["markdown_intensity_delta"],
            12,
            label="Stage-1 markdown_intensity_delta",
        ),
    }


def _canonical_stage2_row(row: Mapping[str, Any]) -> dict[str, Any]:
    _require_exact_fields(row, _STAGE2_FIELDS, label="Stage-2 row")
    return {
        "stage": "stage2",
        "store": _canonical_positive_integer(row["store"], label="Stage-2 store"),
        "event_date": _canonical_date(row["event_date"], label="Stage-2 event_date"),
        "dept": _canonical_positive_integer(row["dept"], label="Stage-2 dept"),
        "date_t0": _canonical_date(row["date_t0"], label="Stage-2 date_t0"),
        "date_t7": _canonical_date(row["date_t7"], label="Stage-2 date_t7"),
        "date_t14": _canonical_date(row["date_t14"], label="Stage-2 date_t14"),
        "date_t21": _canonical_date(row["date_t21"], label="Stage-2 date_t21"),
        "sales_t0": _canonical_fixed(row["sales_t0"], 2, label="Stage-2 sales_t0"),
        "sales_t7": _canonical_fixed(row["sales_t7"], 2, label="Stage-2 sales_t7"),
        "sales_t14": _canonical_fixed(row["sales_t14"], 2, label="Stage-2 sales_t14"),
        "sales_t21": _canonical_fixed(row["sales_t21"], 2, label="Stage-2 sales_t21"),
        "delayed_rebound": _canonical_fixed(
            row["delayed_rebound"], 3, label="Stage-2 delayed_rebound"
        ),
    }


def _walmart_relation_payload(
    stage1_rows: Iterable[Mapping[str, Any]],
    stage2_rows: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    stage1 = [_canonical_stage1_row(row) for row in stage1_rows]
    stage1.sort(key=lambda row: (row["store"], row["event_date"]))
    stage1_keys = [(row["store"], row["event_date"]) for row in stage1]
    if len(set(stage1_keys)) != len(stage1_keys):
        raise ValueError("duplicate Stage-1 identity")

    stage2 = [_canonical_stage2_row(row) for row in stage2_rows]
    stage2.sort(key=lambda row: (row["store"], row["event_date"], row["dept"]))
    stage2_keys = [(row["store"], row["event_date"], row["dept"]) for row in stage2]
    if len(set(stage2_keys)) != len(stage2_keys):
        raise ValueError("duplicate Stage-2 identity")

    rows_by_stage1 = {key: [] for key in stage1_keys}
    for row in stage2:
        key = (row["store"], row["event_date"])
        if key not in rows_by_stage1:
            raise ValueError("orphan Stage-2 identity")
        rows_by_stage1[key].append(row)
    nested = [
        {"stage1_key": [key[0], key[1]], "rows": rows_by_stage1[key]}
        for key in stage1_keys
    ]
    return {"stage1": stage1, "stage2_by_stage1": nested}


def _walmart_relation_hashes(
    stage1_rows: Iterable[Mapping[str, Any]],
    stage2_rows: Iterable[Mapping[str, Any]],
) -> tuple[str, dict[str, str]]:
    payload = _walmart_relation_payload(stage1_rows, stage2_rows)
    stage_hashes = {
        "stage1": canonical_sha256(payload["stage1"]),
        "stage2_by_stage1": canonical_sha256(payload["stage2_by_stage1"]),
    }
    return canonical_sha256(payload), stage_hashes


def _parse_positive_integer_text(value: str, *, label: str) -> int:
    if not isinstance(value, str) or _POSITIVE_INTEGER.fullmatch(value) is None:
        raise ValueError(f"Walmart {label} must be positive integer text")
    parsed = int(value)
    if parsed > _MAX_HUGEINT:
        raise ValueError(f"Walmart {label} exceeds signed HUGEINT domain")
    return parsed


def _parse_friday(value: str, *, label: str) -> date:
    if not isinstance(value, str) or _ISO_DATE.fullmatch(value) is None:
        raise ValueError(f"Walmart {label} must be ISO date-only")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"Walmart {label} must be ISO date-only") from exc
    if parsed.weekday() != 4:
        raise ValueError(f"Walmart {label} must be a Friday")
    return parsed


def _validate_context(
    context: Mapping[str, Any],
) -> tuple[dict[str, str], dict[str, date]]:
    if not isinstance(context, Mapping) or set(context) != set(_CONTEXT_KEYS):
        raise ValueError("Walmart context keys must be exact")
    text = {key: context[key] for key in _CONTEXT_KEYS}
    parsed = {
        key: _parse_friday(text[key], label=f"context {key}") for key in _CONTEXT_KEYS
    }
    if parsed["window_start"] >= parsed["window_end"]:
        raise ValueError("Walmart context requires window_start < window_end")
    expected_horizon_start = parsed["window_start"] - timedelta(days=28)
    expected_horizon_end = parsed["window_end"] + timedelta(days=21)
    if parsed["horizon_start"] != expected_horizon_start:
        raise ValueError("Walmart context horizon_start must equal window_start - 28d")
    if parsed["horizon_end"] != expected_horizon_end:
        raise ValueError("Walmart context horizon_end must equal window_end + 21d")
    return text, parsed


def _bundle_paths(bundle: MaterializedBundle) -> dict[str, Path]:
    if set(bundle.table_roles) != set(_TABLE_ROLES):
        raise ValueError("unexpected Walmart table roles")
    paths: dict[str, Path] = {}
    for role in _TABLE_ROLES:
        relative = bundle.table_roles[role]
        if not isinstance(relative, str):
            raise ValueError(f"Walmart {role} table role path must be text")
        path = bundle.bundle_dir / relative
        if not path.is_file():
            raise FileNotFoundError(f"Walmart bundle missing {path}")
        paths[role] = path
    return paths


def _read_bundle_frames(paths: Mapping[str, Path]) -> dict[str, pd.DataFrame]:
    frames = {
        role: pd.read_csv(path, dtype=str, keep_default_na=False)
        for role, path in paths.items()
    }
    for role, frame in frames.items():
        missing = [column for column in _REQUIRED_COLUMNS[role] if column not in frame]
        if missing:
            raise ValueError(f"Walmart {role} missing columns: {', '.join(missing)}")
    return frames


def _validate_bundle(
    bundle: MaterializedBundle,
) -> tuple[dict[str, str], dict[str, date], dict[str, pd.DataFrame]]:
    context, context_dates = _validate_context(bundle.context)
    frames = _read_bundle_frames(_bundle_paths(bundle))
    train = frames["train"].copy()
    features = frames["features"].copy()
    stores = frames["stores"].copy()

    if train.duplicated(["Store", "Dept", "Date"]).any():
        raise ValueError("Walmart train has duplicate Store,Dept,Date")
    if features.duplicated(["Store", "Date"]).any():
        raise ValueError("Walmart features has duplicate Store,Date")
    if stores.duplicated(["Store"]).any():
        raise ValueError("Walmart stores has duplicate Store")

    train["__store"] = [
        _parse_positive_integer_text(value, label="train.Store")
        for value in train["Store"]
    ]
    train["__dept"] = [
        _parse_positive_integer_text(value, label="train.Dept")
        for value in train["Dept"]
    ]
    features["__store"] = [
        _parse_positive_integer_text(value, label="features.Store")
        for value in features["Store"]
    ]
    stores["__store"] = [
        _parse_positive_integer_text(value, label="stores.Store")
        for value in stores["Store"]
    ]
    stores["__size"] = [
        _parse_positive_integer_text(value, label="stores.Size")
        for value in stores["Size"]
    ]
    if not stores["Type"].map(lambda value: bool(value.strip())).all():
        raise ValueError("Walmart stores.Type must be non-empty text")

    train["__date"] = [
        _parse_friday(value, label="train.Date") for value in train["Date"]
    ]
    features["__date"] = [
        _parse_friday(value, label="features.Date") for value in features["Date"]
    ]
    horizon_start = context_dates["horizon_start"]
    horizon_end = context_dates["horizon_end"]
    for role, frame in (("train", train), ("features", features)):
        if any(
            value < horizon_start or value >= horizon_end for value in frame["__date"]
        ):
            raise ValueError(f"Walmart {role}.Date is outside horizon")

    for role, frame in (("train", train), ("features", features)):
        if not frame["IsHoliday"].isin(("TRUE", "FALSE")).all():
            raise ValueError(f"Walmart {role}.IsHoliday must be TRUE or FALSE")

    train["__sales"] = [_parse_money_cents(value) for value in train["Weekly_Sales"]]
    for column in _MARKDOWN_COLUMNS:
        parsed_markdown = [
            _parse_money_cents(value, allow_na=True) for value in features[column]
        ]
        features[f"__{column}"] = pd.Series(
            parsed_markdown,
            index=features.index,
            dtype=object,
        )

    store_ids = set(stores["__store"])
    if set(features["__store"]) - store_ids:
        raise ValueError("Walmart features references unknown Store")
    if set(train["__store"]) - store_ids:
        raise ValueError("Walmart train references unknown Store")

    feature_holidays = {
        (store, row_date): holiday
        for store, row_date, holiday in zip(
            features["__store"],
            features["__date"],
            features["IsHoliday"],
            strict=True,
        )
    }
    for store, row_date, holiday in zip(
        train["__store"], train["__date"], train["IsHoliday"], strict=True
    ):
        key = (store, row_date)
        if key not in feature_holidays:
            raise ValueError("Walmart train row has no matching feature row")
        if feature_holidays[key] != holiday:
            raise ValueError("Walmart joined IsHoliday values disagree")

    return (
        context,
        context_dates,
        {
            "train": train,
            "features": features,
            "stores": stores,
        },
    )


def _build_stage1_relation(
    frames: Mapping[str, pd.DataFrame],
    context_dates: Mapping[str, date],
) -> tuple[list[dict[str, Any]], dict[tuple[int, str], int]]:
    features = frames["features"]
    stores = frames["stores"]
    store_lookup = {
        store: (store_type, size)
        for store, store_type, size in zip(
            stores["__store"], stores["Type"], stores["__size"], strict=True
        )
    }
    markdown_columns = [f"__{column}" for column in _MARKDOWN_COLUMNS]
    feature_lookup: dict[tuple[int, date], tuple[int | None, ...]] = {}
    for values in features[["__store", "__date", *markdown_columns]].itertuples(
        index=False, name=None
    ):
        store, event_date, *markdown_values = values
        feature_lookup[(store, event_date)] = tuple(markdown_values)

    rows: list[dict[str, Any]] = []
    ranks: dict[tuple[int, str], int] = {}
    window_start = context_dates["window_start"]
    window_end = context_dates["window_end"]
    for (store, event_date), current_values in feature_lookup.items():
        if event_date < window_start or event_date >= window_end:
            continue
        comparison_date = event_date - timedelta(days=28)
        prior_values = feature_lookup.get((store, comparison_date))
        if prior_values is None:
            continue
        all_values = (*current_values, *prior_values)
        if any(value is None or value < 0 for value in all_values):
            continue
        current_markdown = sum(current_values)
        prior_markdown = sum(prior_values)
        markdown_delta = current_markdown - prior_markdown
        store_type, size = store_lookup[store]
        rank = _round_ratio_half_even(10 * markdown_delta, size, 12)
        event_text = event_date.isoformat()
        key = (store, event_text)
        rows.append(
            {
                "store": store,
                "event_date": event_text,
                "comparison_date": comparison_date.isoformat(),
                "store_type": store_type,
                "size": size,
                "current_markdown": _format_scaled(current_markdown, 2),
                "prior_markdown": _format_scaled(prior_markdown, 2),
                "markdown_delta": _format_scaled(markdown_delta, 2),
                "markdown_intensity_delta": _format_scaled(rank, 12),
            }
        )
        ranks[key] = rank
    return rows, ranks


def _rank_stage1(
    rows: Iterable[Mapping[str, Any]],
    ranks: Mapping[tuple[int, str], int],
) -> list[Mapping[str, Any]]:
    materialized = list(rows)
    try:
        return sorted(
            materialized,
            key=lambda row: (
                -ranks[(row["store"], row["event_date"])],
                row["event_date"],
                row["store"],
            ),
        )
    except KeyError as exc:
        raise ValueError("Stage-1 rank is missing") from exc


def _select_stage1(
    rows: Iterable[Mapping[str, Any]],
    ranks: Mapping[tuple[int, str], int],
) -> tuple[Mapping[str, Any], Mapping[str, Any], int, int, int, int]:
    ranked = _rank_stage1(rows, ranks)
    if len(ranked) < 2:
        raise ValueError("Walmart Stage-1 requires a winner and runner")
    candidate_count = len(ranked)
    store_count = len({row["store"] for row in ranked})
    date_count = len({row["event_date"] for row in ranked})
    if candidate_count < 30:
        raise ValueError("Walmart Stage-1 candidate support is below 30")
    if store_count < 10:
        raise ValueError("Walmart Stage-1 store support is below 10")
    if date_count < 8:
        raise ValueError("Walmart Stage-1 date support is below 8")
    winner, runner = ranked[:2]
    winner_rank = ranks[(winner["store"], winner["event_date"])]
    runner_rank = ranks[(runner["store"], runner["event_date"])]
    if winner_rank <= 0:
        raise ValueError("Walmart Stage-1 winner must be positive")
    margin = winner_rank - runner_rank
    if margin < _STAGE1_GATE_SCALED:
        raise ValueError("Walmart Stage-1 winner margin is below 10.0")
    return winner, runner, candidate_count, store_count, date_count, margin


def _build_stage2_relation(
    stage1_rows: Iterable[Mapping[str, Any]],
    train: pd.DataFrame,
) -> tuple[list[dict[str, Any]], dict[tuple[int, str, int], int]]:
    sales_lookup = {
        (store, dept, sales_date): sales
        for store, dept, sales_date, sales in zip(
            train["__store"],
            train["__dept"],
            train["__date"],
            train["__sales"],
            strict=True,
        )
    }
    departments_by_store: dict[int, set[int]] = {}
    for store, dept in zip(train["__store"], train["__dept"], strict=True):
        departments_by_store.setdefault(store, set()).add(dept)

    rows: list[dict[str, Any]] = []
    ranks: dict[tuple[int, str, int], int] = {}
    for stage1_row in stage1_rows:
        store = stage1_row["store"]
        event_text = stage1_row["event_date"]
        event_date = date.fromisoformat(event_text)
        dates = (
            event_date,
            event_date + timedelta(days=7),
            event_date + timedelta(days=14),
            event_date + timedelta(days=21),
        )
        for dept in sorted(departments_by_store.get(store, set())):
            keys = [(store, dept, sales_date) for sales_date in dates]
            if not all(key in sales_lookup for key in keys):
                continue
            sales = tuple(sales_lookup[key] for key in keys)
            rebound_mills = (sales[2] + sales[3] - sales[0] - sales[1]) * 5
            key = (store, event_text, dept)
            rows.append(
                {
                    "store": store,
                    "event_date": event_text,
                    "dept": dept,
                    "date_t0": dates[0].isoformat(),
                    "date_t7": dates[1].isoformat(),
                    "date_t14": dates[2].isoformat(),
                    "date_t21": dates[3].isoformat(),
                    "sales_t0": _format_scaled(sales[0], 2),
                    "sales_t7": _format_scaled(sales[1], 2),
                    "sales_t14": _format_scaled(sales[2], 2),
                    "sales_t21": _format_scaled(sales[3], 2),
                    "delayed_rebound": _format_scaled(rebound_mills, 3),
                }
            )
            ranks[key] = rebound_mills
    return rows, ranks


def _rank_stage2(
    stage1_key: tuple[int, str],
    rows: Iterable[Mapping[str, Any]],
    ranks: Mapping[tuple[int, str, int], int],
) -> list[Mapping[str, Any]]:
    store, event_date = stage1_key
    selected = [
        row for row in rows if row["store"] == store and row["event_date"] == event_date
    ]
    try:
        return sorted(
            selected,
            key=lambda row: (
                -ranks[(row["store"], row["event_date"], row["dept"])],
                row["dept"],
            ),
        )
    except KeyError as exc:
        raise ValueError("Stage-2 rank is missing") from exc


def _select_stage2(
    stage1_key: tuple[int, str],
    rows: Iterable[Mapping[str, Any]],
    ranks: Mapping[tuple[int, str, int], int],
) -> tuple[Mapping[str, Any], Mapping[str, Any], int, int]:
    ranked = _rank_stage2(stage1_key, rows, ranks)
    if len(ranked) < 2:
        raise ValueError("Walmart Stage-2 requires a winner and runner")
    complete_department_count = len(ranked)
    if complete_department_count < 20:
        raise ValueError("Walmart Stage-2 department support is below 20")
    winner, runner = ranked[:2]
    winner_key = (winner["store"], winner["event_date"], winner["dept"])
    runner_key = (runner["store"], runner["event_date"], runner["dept"])
    winner_rank = ranks[winner_key]
    runner_rank = ranks[runner_key]
    if winner_rank <= 0:
        raise ValueError("Walmart Stage-2 winner must be positive")
    margin = winner_rank - runner_rank
    if margin < _STAGE2_GATE_MILLS:
        raise ValueError("Walmart Stage-2 winner margin is below 500.0")
    return winner, runner, complete_department_count, margin


def execute_walmart_pandas(
    family: str,
    bundle: MaterializedBundle,
) -> OracleRun:
    if family != WALMART_MARKDOWN_DELAYED_REBOUND:
        raise ValueError(f"unknown Walmart operator family: {family}")
    context, context_dates, frames = _validate_bundle(bundle)
    stage1_rows, stage1_ranks = _build_stage1_relation(frames, context_dates)
    (
        stage1_winner,
        stage1_runner,
        stage1_candidate_count,
        stage1_store_count,
        stage1_date_count,
        stage1_margin,
    ) = _select_stage1(stage1_rows, stage1_ranks)
    stage2_rows, stage2_ranks = _build_stage2_relation(stage1_rows, frames["train"])
    selected_stage1_key = (
        stage1_winner["store"],
        stage1_winner["event_date"],
    )
    (
        stage2_winner,
        stage2_runner,
        stage2_complete_department_count,
        stage2_margin,
    ) = _select_stage2(selected_stage1_key, stage2_rows, stage2_ranks)
    combined_hash, stage_hashes = _walmart_relation_hashes(stage1_rows, stage2_rows)

    stage1_winner_rank = stage1_ranks[selected_stage1_key]
    stage2_winner_key = (
        stage2_winner["store"],
        stage2_winner["event_date"],
        stage2_winner["dept"],
    )
    stage2_runner_key = (
        stage2_runner["store"],
        stage2_runner["event_date"],
        stage2_runner["dept"],
    )
    stage2_winner_rank = stage2_ranks[stage2_winner_key]
    stage1_runner_key = (
        stage1_runner["store"],
        stage1_runner["event_date"],
    )
    full_answer = {
        "event_date": stage1_winner["event_date"],
        "store": stage1_winner["store"],
        "dept": stage2_winner["dept"],
        "delayed_rebound": _json_number_from_scaled(stage2_winner_rank, 3),
        "window_start": context["window_start"],
        "window_end": context["window_end"],
        "horizon_start": context["horizon_start"],
        "horizon_end": context["horizon_end"],
        "stage1_candidate_count": stage1_candidate_count,
        "stage1_store_count": stage1_store_count,
        "stage1_date_count": stage1_date_count,
        "stage1_winner_key": list(selected_stage1_key),
        "stage1_runner_up_key": list(stage1_runner_key),
        "stage1_winner_inputs": {
            "store": stage1_winner["store"],
            "event_date": stage1_winner["event_date"],
            "comparison_date": stage1_winner["comparison_date"],
            "size": stage1_winner["size"],
            "current_markdown": stage1_winner["current_markdown"],
            "prior_markdown": stage1_winner["prior_markdown"],
        },
        "stage1_winner_markdown_intensity_delta": _json_number_from_scaled(
            stage1_winner_rank, 12
        ),
        "stage1_winner_margin": _json_number_from_scaled(stage1_margin, 12),
        "stage2_complete_department_count": stage2_complete_department_count,
        "stage2_winner_key": list(stage2_winner_key),
        "stage2_runner_up_key": list(stage2_runner_key),
        "stage2_winner_inputs": {
            "store": stage2_winner["store"],
            "dept": stage2_winner["dept"],
            "date_t0": stage2_winner["date_t0"],
            "date_t7": stage2_winner["date_t7"],
            "date_t14": stage2_winner["date_t14"],
            "date_t21": stage2_winner["date_t21"],
            "sales_t0": stage2_winner["sales_t0"],
            "sales_t7": stage2_winner["sales_t7"],
            "sales_t14": stage2_winner["sales_t14"],
            "sales_t21": stage2_winner["sales_t21"],
        },
        "stage2_winner_margin": _json_number_from_scaled(stage2_margin, 3),
        "stage_relations_sha256": stage_hashes,
        "candidate_relation_sha256": combined_hash,
    }
    return OracleRun(
        full_answer=full_answer,
        candidate_count=stage1_candidate_count,
        winner_key=selected_stage1_key,
        runner_up_key=stage1_runner_key,
        winner_margin=_json_number_from_scaled(stage1_margin, 12),
        candidate_relation_sha256=combined_hash,
    )


def _duckdb_bundle_paths(bundle: MaterializedBundle) -> dict[str, Path]:
    if set(bundle.table_roles) != set(_TABLE_ROLES):
        raise ValueError("unexpected Walmart table roles")
    paths: dict[str, Path] = {}
    for role in _TABLE_ROLES:
        relative = bundle.table_roles[role]
        if not isinstance(relative, str):
            raise ValueError(f"Walmart {role} table role path must be text")
        path = bundle.bundle_dir / relative
        if not path.is_file():
            raise FileNotFoundError(f"Walmart bundle missing {path}")
        paths[role] = path
    return paths


def _duckdb_validate_context(
    context: Mapping[str, Any],
) -> tuple[dict[str, str], dict[str, date]]:
    if not isinstance(context, Mapping) or set(context) != set(_CONTEXT_KEYS):
        raise ValueError("Walmart context keys must be exact")
    text: dict[str, str] = {}
    parsed: dict[str, date] = {}
    for key in _CONTEXT_KEYS:
        value = context[key]
        if (
            not isinstance(value, str)
            or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z", value) is None
        ):
            raise ValueError(f"Walmart context {key} must be ISO date-only")
        try:
            parsed_value = date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"Walmart context {key} must be ISO date-only") from exc
        if parsed_value.isoformat() != value:
            raise ValueError(f"Walmart context {key} must be ISO date-only")
        if parsed_value.weekday() != 4:
            raise ValueError(f"Walmart context {key} must be a Friday")
        text[key] = value
        parsed[key] = parsed_value
    if parsed["window_start"] >= parsed["window_end"]:
        raise ValueError("Walmart context requires window_start < window_end")
    if parsed["horizon_start"] != parsed["window_start"] - timedelta(days=28):
        raise ValueError("Walmart context horizon_start must equal window_start - 28d")
    if parsed["horizon_end"] != parsed["window_end"] + timedelta(days=21):
        raise ValueError("Walmart context horizon_end must equal window_end + 21d")
    return text, parsed


def _duckdb_dict_rows(cursor: Any) -> list[dict[str, Any]]:
    fields = [column[0] for column in cursor.description]
    return [dict(zip(fields, values, strict=True)) for values in cursor.fetchall()]


def _duckdb_count(
    connection: duckdb.DuckDBPyConnection,
    query: str,
    parameters: list[Any] | None = None,
) -> int:
    return int(connection.execute(query, parameters or []).fetchone()[0])


def _duckdb_require_columns(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    role: str,
) -> None:
    columns = {
        row[1] for row in connection.execute(f"PRAGMA table_info('{table}')").fetchall()
    }
    missing = [column for column in _REQUIRED_COLUMNS[role] if column not in columns]
    if missing:
        raise ValueError(f"Walmart {role} missing columns: {', '.join(missing)}")


def _install_walmart_duckdb_contract(
    connection: duckdb.DuckDBPyConnection,
) -> None:
    connection.execute(
        r"""
        CREATE TEMP MACRO walmart_money_grammar(value) AS (
            value IS NOT NULL
            AND regexp_full_match(value, '-?[0-9]+(?:[.][0-9]{1,2})?')
        );

        CREATE TEMP MACRO walmart_exact_cents(value) AS (
            CAST(
                REPLACE(
                    CAST(TRY_CAST(value AS DECIMAL(18,2)) AS VARCHAR),
                    '.',
                    ''
                )
                AS HUGEINT
            )
        );

        CREATE TEMP MACRO walmart_half_even_scaled12(numerator, denominator) AS (
            SIGN(CAST(numerator AS HUGEINT)) * (
                (
                    ABS(CAST(numerator AS HUGEINT))
                    * CAST(1000000000000 AS HUGEINT)
                ) // CAST(denominator AS HUGEINT)
                + CASE
                    WHEN 2 * (
                        (
                            ABS(CAST(numerator AS HUGEINT))
                            * CAST(1000000000000 AS HUGEINT)
                        ) % CAST(denominator AS HUGEINT)
                    ) > CAST(denominator AS HUGEINT)
                    THEN 1
                    WHEN 2 * (
                        (
                            ABS(CAST(numerator AS HUGEINT))
                            * CAST(1000000000000 AS HUGEINT)
                        ) % CAST(denominator AS HUGEINT)
                    ) = CAST(denominator AS HUGEINT)
                     AND (
                        (
                            ABS(CAST(numerator AS HUGEINT))
                            * CAST(1000000000000 AS HUGEINT)
                        ) // CAST(denominator AS HUGEINT)
                     ) % 2 = 1
                    THEN 1
                    ELSE 0
                  END
            )
        );
        """
    )


def execute_walmart_duckdb(
    family: str,
    bundle: MaterializedBundle,
) -> OracleRun:
    if family != WALMART_MARKDOWN_DELAYED_REBOUND:
        raise ValueError(f"unknown Walmart operator family: {family}")
    context, _ = _duckdb_validate_context(bundle.context)
    paths = _duckdb_bundle_paths(bundle)
    connection = duckdb.connect()
    try:
        _install_walmart_duckdb_contract(connection)
        for role in _TABLE_ROLES:
            connection.execute(
                f"""
                CREATE TEMP TABLE walmart_{role}_raw AS
                SELECT *
                FROM read_csv_auto(?, header = true, all_varchar = true)
                """,
                [str(paths[role])],
            )
            _duckdb_require_columns(
                connection,
                f"walmart_{role}_raw",
                role,
            )

        duplicate_checks = (
            (
                "train",
                '"Store", "Dept", "Date"',
                "Walmart train has duplicate Store,Dept,Date",
            ),
            (
                "features",
                '"Store", "Date"',
                "Walmart features has duplicate Store,Date",
            ),
            ("stores", '"Store"', "Walmart stores has duplicate Store"),
        )
        for role, keys, message in duplicate_checks:
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM (
                    SELECT {keys}
                    FROM walmart_{role}_raw
                    GROUP BY {keys}
                    HAVING COUNT(*) != 1
                )
                """,
            ):
                raise ValueError(message)

        integer_fields = (
            ("train", "Store", "train.Store"),
            ("train", "Dept", "train.Dept"),
            ("features", "Store", "features.Store"),
            ("stores", "Store", "stores.Store"),
            ("stores", "Size", "stores.Size"),
        )
        for role, column, label in integer_fields:
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE "{column}" IS NULL
                   OR NOT regexp_full_match("{column}", '[1-9][0-9]*')
                """,
            ):
                raise ValueError(f"Walmart {label} must be positive integer text")
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE TRY_CAST("{column}" AS HUGEINT) IS NULL
                   OR TRY_CAST("{column}" AS HUGEINT) <= 0
                """,
            ):
                raise ValueError(f"Walmart {label} exceeds signed HUGEINT domain")

        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_stores_raw
            WHERE "Type" IS NULL
               OR NOT EXISTS (
                    SELECT 1
                    FROM UNNEST(string_split("Type", '')) AS characters(character)
                    WHERE unicode(character) NOT IN (
                        9, 10, 11, 12, 13, 28, 29, 30, 31, 32, 133, 160,
                        5760, 8192, 8193, 8194, 8195, 8196, 8197, 8198,
                        8199, 8200, 8201, 8202, 8232, 8233, 8239, 8287,
                        12288
                    )
               )
            """,
        ):
            raise ValueError("Walmart stores.Type must be non-empty text")

        for role in ("train", "features"):
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE "Date" IS NULL
                   OR NOT regexp_full_match(
                        "Date", '[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}'
                   )
                   OR TRY_CAST("Date" AS DATE) IS NULL
                   OR CAST(TRY_CAST("Date" AS DATE) AS VARCHAR) != "Date"
                """,
            ):
                raise ValueError(f"Walmart {role}.Date must be ISO date-only")
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE EXTRACT(ISODOW FROM CAST("Date" AS DATE)) != 5
                """,
            ):
                raise ValueError(f"Walmart {role}.Date must be a Friday")
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE CAST("Date" AS DATE) < CAST(? AS DATE)
                   OR CAST("Date" AS DATE) >= CAST(? AS DATE)
                """,
                [context["horizon_start"], context["horizon_end"]],
            ):
                raise ValueError(f"Walmart {role}.Date is outside horizon")
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_{role}_raw
                WHERE "IsHoliday" IS NULL
                   OR "IsHoliday" NOT IN ('TRUE', 'FALSE')
                """,
            ):
                raise ValueError(f"Walmart {role}.IsHoliday must be TRUE or FALSE")

        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_train_raw
            WHERE NOT walmart_money_grammar("Weekly_Sales")
            """,
        ):
            raise ValueError("Walmart train.Weekly_Sales must be exact-cent money text")
        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_train_raw
            WHERE walmart_money_grammar("Weekly_Sales")
              AND TRY_CAST("Weekly_Sales" AS DECIMAL(18,2)) IS NULL
            """,
        ):
            raise ValueError("Walmart train.Weekly_Sales exceeds DECIMAL(18,2) domain")
        for column in _MARKDOWN_COLUMNS:
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_features_raw
                WHERE "{column}" IS NULL
                   OR (
                        "{column}" != 'NA'
                        AND NOT walmart_money_grammar("{column}")
                   )
                """,
            ):
                raise ValueError(
                    f"Walmart features.{column} must be exact-cent money text"
                )
            if _duckdb_count(
                connection,
                f"""
                SELECT COUNT(*)
                FROM walmart_features_raw
                WHERE "{column}" != 'NA'
                  AND walmart_money_grammar("{column}")
                  AND TRY_CAST("{column}" AS DECIMAL(18,2)) IS NULL
                """,
            ):
                raise ValueError(
                    f"Walmart features.{column} exceeds DECIMAL(18,2) domain"
                )

        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_features_raw AS features
            LEFT JOIN walmart_stores_raw AS stores
              ON stores."Store" = features."Store"
            WHERE stores."Store" IS NULL
            """,
        ):
            raise ValueError("Walmart features references unknown Store")
        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_train_raw AS train
            LEFT JOIN walmart_stores_raw AS stores
              ON stores."Store" = train."Store"
            WHERE stores."Store" IS NULL
            """,
        ):
            raise ValueError("Walmart train references unknown Store")
        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_train_raw AS train
            LEFT JOIN walmart_features_raw AS features
              ON features."Store" = train."Store"
             AND features."Date" = train."Date"
            WHERE features."Store" IS NULL
            """,
        ):
            raise ValueError("Walmart train row has no matching feature row")
        if _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_train_raw AS train
            JOIN walmart_features_raw AS features
              ON features."Store" = train."Store"
             AND features."Date" = train."Date"
            WHERE train."IsHoliday" != features."IsHoliday"
            """,
        ):
            raise ValueError("Walmart joined IsHoliday values disagree")

        connection.execute(
            """
            CREATE TEMP TABLE walmart_stores AS
            SELECT
                CAST("Store" AS HUGEINT) AS store_id,
                CAST("Type" AS VARCHAR) AS store_type,
                CAST("Size" AS HUGEINT) AS size
            FROM walmart_stores_raw
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE walmart_features AS
            SELECT
                CAST("Store" AS HUGEINT) AS store_id,
                CAST("Date" AS DATE) AS feature_date,
                CASE WHEN "MarkDown1" = 'NA' THEN NULL
                     ELSE walmart_exact_cents("MarkDown1") END
                    AS markdown1_cents,
                CASE WHEN "MarkDown2" = 'NA' THEN NULL
                     ELSE walmart_exact_cents("MarkDown2") END
                    AS markdown2_cents,
                CASE WHEN "MarkDown3" = 'NA' THEN NULL
                     ELSE walmart_exact_cents("MarkDown3") END
                    AS markdown3_cents,
                CASE WHEN "MarkDown4" = 'NA' THEN NULL
                     ELSE walmart_exact_cents("MarkDown4") END
                    AS markdown4_cents,
                CASE WHEN "MarkDown5" = 'NA' THEN NULL
                     ELSE walmart_exact_cents("MarkDown5") END
                    AS markdown5_cents,
                CAST("IsHoliday" AS VARCHAR) AS is_holiday
            FROM walmart_features_raw
            """
        )
        connection.execute(
            """
            CREATE TEMP TABLE walmart_train AS
            SELECT
                CAST("Store" AS HUGEINT) AS store_id,
                CAST("Dept" AS HUGEINT) AS dept_id,
                CAST("Date" AS DATE) AS sales_date,
                walmart_exact_cents("Weekly_Sales") AS weekly_sales_cents,
                CAST("IsHoliday" AS VARCHAR) AS is_holiday
            FROM walmart_train_raw
            """
        )

        connection.execute(
            """
            CREATE TEMP TABLE walmart_stage1_relation AS
            WITH markdown_pairs AS (
                SELECT
                    current.store_id,
                    current.feature_date AS event_date,
                    prior.feature_date AS comparison_date,
                    stores.store_type,
                    stores.size,
                    current.markdown1_cents
                        + current.markdown2_cents
                        + current.markdown3_cents
                        + current.markdown4_cents
                        + current.markdown5_cents AS current_markdown_cents,
                    prior.markdown1_cents
                        + prior.markdown2_cents
                        + prior.markdown3_cents
                        + prior.markdown4_cents
                        + prior.markdown5_cents AS prior_markdown_cents
                FROM walmart_features AS current
                JOIN walmart_features AS prior
                  ON prior.store_id = current.store_id
                 AND prior.feature_date = current.feature_date - INTERVAL 28 DAY
                JOIN walmart_stores AS stores
                  ON stores.store_id = current.store_id
                WHERE current.feature_date >= CAST(? AS DATE)
                  AND current.feature_date < CAST(? AS DATE)
                  AND current.markdown1_cents IS NOT NULL
                  AND current.markdown2_cents IS NOT NULL
                  AND current.markdown3_cents IS NOT NULL
                  AND current.markdown4_cents IS NOT NULL
                  AND current.markdown5_cents IS NOT NULL
                  AND prior.markdown1_cents IS NOT NULL
                  AND prior.markdown2_cents IS NOT NULL
                  AND prior.markdown3_cents IS NOT NULL
                  AND prior.markdown4_cents IS NOT NULL
                  AND prior.markdown5_cents IS NOT NULL
                  AND current.markdown1_cents >= 0
                  AND current.markdown2_cents >= 0
                  AND current.markdown3_cents >= 0
                  AND current.markdown4_cents >= 0
                  AND current.markdown5_cents >= 0
                  AND prior.markdown1_cents >= 0
                  AND prior.markdown2_cents >= 0
                  AND prior.markdown3_cents >= 0
                  AND prior.markdown4_cents >= 0
                  AND prior.markdown5_cents >= 0
            ), deltas AS (
                SELECT
                    *,
                    current_markdown_cents - prior_markdown_cents
                        AS markdown_delta_cents
                FROM markdown_pairs
            ), numerators AS (
                SELECT
                    *,
                    CAST(10 AS HUGEINT) * markdown_delta_cents AS numerator
                FROM deltas
            )
            SELECT
                store_id,
                event_date,
                comparison_date,
                store_type,
                size,
                current_markdown_cents,
                prior_markdown_cents,
                markdown_delta_cents,
                walmart_half_even_scaled12(numerator, size)
                    AS markdown_intensity_delta_scaled
            FROM numerators
            """,
            [context["window_start"], context["window_end"]],
        )

        stage1_candidate_count, stage1_store_count, stage1_date_count = (
            connection.execute(
                """
                SELECT
                    COUNT(*),
                    COUNT(DISTINCT store_id),
                    COUNT(DISTINCT event_date)
                FROM walmart_stage1_relation
                """
            ).fetchone()
        )
        stage1_candidate_count = int(stage1_candidate_count)
        stage1_store_count = int(stage1_store_count)
        stage1_date_count = int(stage1_date_count)
        stage1_top = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT *
                FROM walmart_stage1_relation
                ORDER BY
                    markdown_intensity_delta_scaled DESC,
                    event_date ASC,
                    store_id ASC
                LIMIT 2
                """
            )
        )
        if len(stage1_top) < 2:
            raise ValueError("Walmart Stage-1 requires a winner and runner")
        if stage1_candidate_count < 30:
            raise ValueError("Walmart Stage-1 candidate support is below 30")
        if stage1_store_count < 10:
            raise ValueError("Walmart Stage-1 store support is below 10")
        if stage1_date_count < 8:
            raise ValueError("Walmart Stage-1 date support is below 8")
        stage1_winner_internal, stage1_runner_internal = stage1_top
        stage1_winner_rank = int(
            stage1_winner_internal["markdown_intensity_delta_scaled"]
        )
        stage1_runner_rank = int(
            stage1_runner_internal["markdown_intensity_delta_scaled"]
        )
        if stage1_winner_rank <= 0:
            raise ValueError("Walmart Stage-1 winner must be positive")
        stage1_margin = stage1_winner_rank - stage1_runner_rank
        if stage1_margin < _STAGE1_GATE_SCALED:
            raise ValueError("Walmart Stage-1 winner margin is below 10.0")

        connection.execute(
            """
            CREATE TEMP TABLE walmart_stage2_relation AS
            SELECT
                stage1.store_id,
                stage1.event_date,
                t0.dept_id,
                t0.sales_date AS date_t0,
                t7.sales_date AS date_t7,
                t14.sales_date AS date_t14,
                t21.sales_date AS date_t21,
                t0.weekly_sales_cents AS sales_t0_cents,
                t7.weekly_sales_cents AS sales_t7_cents,
                t14.weekly_sales_cents AS sales_t14_cents,
                t21.weekly_sales_cents AS sales_t21_cents,
                CAST(5 AS HUGEINT) * (
                    t14.weekly_sales_cents
                    + t21.weekly_sales_cents
                    - t0.weekly_sales_cents
                    - t7.weekly_sales_cents
                ) AS delayed_rebound_mills
            FROM walmart_stage1_relation AS stage1
            JOIN walmart_train AS t0
              ON t0.store_id = stage1.store_id
             AND t0.sales_date = stage1.event_date
            JOIN walmart_train AS t7
              ON t7.store_id = t0.store_id
             AND t7.dept_id = t0.dept_id
             AND t7.sales_date = stage1.event_date + INTERVAL 7 DAY
            JOIN walmart_train AS t14
              ON t14.store_id = t0.store_id
             AND t14.dept_id = t0.dept_id
             AND t14.sales_date = stage1.event_date + INTERVAL 14 DAY
            JOIN walmart_train AS t21
              ON t21.store_id = t0.store_id
             AND t21.dept_id = t0.dept_id
             AND t21.sales_date = stage1.event_date + INTERVAL 21 DAY
            """
        )

        selected_store = int(stage1_winner_internal["store_id"])
        selected_event_date = stage1_winner_internal["event_date"].isoformat()
        stage2_complete_department_count = _duckdb_count(
            connection,
            """
            SELECT COUNT(*)
            FROM walmart_stage2_relation
            WHERE store_id = CAST(? AS HUGEINT)
              AND event_date = CAST(? AS DATE)
            """,
            [selected_store, selected_event_date],
        )
        stage2_top = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT *
                FROM walmart_stage2_relation
                WHERE store_id = CAST(? AS HUGEINT)
                  AND event_date = CAST(? AS DATE)
                ORDER BY delayed_rebound_mills DESC, dept_id ASC
                LIMIT 2
                """,
                [selected_store, selected_event_date],
            )
        )
        if len(stage2_top) < 2:
            raise ValueError("Walmart Stage-2 requires a winner and runner")
        if stage2_complete_department_count < 20:
            raise ValueError("Walmart Stage-2 department support is below 20")
        stage2_winner_internal, stage2_runner_internal = stage2_top
        stage2_winner_rank = int(stage2_winner_internal["delayed_rebound_mills"])
        stage2_runner_rank = int(stage2_runner_internal["delayed_rebound_mills"])
        if stage2_winner_rank <= 0:
            raise ValueError("Walmart Stage-2 winner must be positive")
        stage2_margin = stage2_winner_rank - stage2_runner_rank
        if stage2_margin < _STAGE2_GATE_MILLS:
            raise ValueError("Walmart Stage-2 winner margin is below 500.0")

        stage1_internal_rows = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT
                    store_id,
                    event_date,
                    comparison_date,
                    store_type,
                    size,
                    current_markdown_cents,
                    prior_markdown_cents,
                    markdown_delta_cents,
                    markdown_intensity_delta_scaled
                FROM walmart_stage1_relation
                """
            )
        )
        stage1_rows = [
            {
                "store": int(row["store_id"]),
                "event_date": row["event_date"].isoformat(),
                "comparison_date": row["comparison_date"].isoformat(),
                "store_type": str(row["store_type"]),
                "size": int(row["size"]),
                "current_markdown": _format_scaled(
                    int(row["current_markdown_cents"]), 2
                ),
                "prior_markdown": _format_scaled(int(row["prior_markdown_cents"]), 2),
                "markdown_delta": _format_scaled(int(row["markdown_delta_cents"]), 2),
                "markdown_intensity_delta": _format_scaled(
                    int(row["markdown_intensity_delta_scaled"]), 12
                ),
            }
            for row in stage1_internal_rows
        ]
        stage2_internal_rows = _duckdb_dict_rows(
            connection.execute(
                """
                SELECT
                    store_id,
                    event_date,
                    dept_id,
                    date_t0,
                    date_t7,
                    date_t14,
                    date_t21,
                    sales_t0_cents,
                    sales_t7_cents,
                    sales_t14_cents,
                    sales_t21_cents,
                    delayed_rebound_mills
                FROM walmart_stage2_relation
                """
            )
        )
        stage2_rows = [
            {
                "store": int(row["store_id"]),
                "event_date": row["event_date"].isoformat(),
                "dept": int(row["dept_id"]),
                "date_t0": row["date_t0"].isoformat(),
                "date_t7": row["date_t7"].isoformat(),
                "date_t14": row["date_t14"].isoformat(),
                "date_t21": row["date_t21"].isoformat(),
                "sales_t0": _format_scaled(int(row["sales_t0_cents"]), 2),
                "sales_t7": _format_scaled(int(row["sales_t7_cents"]), 2),
                "sales_t14": _format_scaled(int(row["sales_t14_cents"]), 2),
                "sales_t21": _format_scaled(int(row["sales_t21_cents"]), 2),
                "delayed_rebound": _format_scaled(int(row["delayed_rebound_mills"]), 3),
            }
            for row in stage2_internal_rows
        ]
        combined_hash, stage_hashes = _walmart_relation_hashes(stage1_rows, stage2_rows)

        stage1_by_key = {(row["store"], row["event_date"]): row for row in stage1_rows}
        stage2_by_key = {
            (row["store"], row["event_date"], row["dept"]): row for row in stage2_rows
        }
        selected_stage1_key = (selected_store, selected_event_date)
        stage1_runner_key = (
            int(stage1_runner_internal["store_id"]),
            stage1_runner_internal["event_date"].isoformat(),
        )
        stage2_winner_key = (
            int(stage2_winner_internal["store_id"]),
            stage2_winner_internal["event_date"].isoformat(),
            int(stage2_winner_internal["dept_id"]),
        )
        stage2_runner_key = (
            int(stage2_runner_internal["store_id"]),
            stage2_runner_internal["event_date"].isoformat(),
            int(stage2_runner_internal["dept_id"]),
        )
        stage1_winner = stage1_by_key[selected_stage1_key]
        stage2_winner = stage2_by_key[stage2_winner_key]
        full_answer = {
            "event_date": selected_event_date,
            "store": selected_store,
            "dept": stage2_winner_key[2],
            "delayed_rebound": _json_number_from_scaled(stage2_winner_rank, 3),
            "window_start": context["window_start"],
            "window_end": context["window_end"],
            "horizon_start": context["horizon_start"],
            "horizon_end": context["horizon_end"],
            "stage1_candidate_count": stage1_candidate_count,
            "stage1_store_count": stage1_store_count,
            "stage1_date_count": stage1_date_count,
            "stage1_winner_key": list(selected_stage1_key),
            "stage1_runner_up_key": list(stage1_runner_key),
            "stage1_winner_inputs": {
                "store": stage1_winner["store"],
                "event_date": stage1_winner["event_date"],
                "comparison_date": stage1_winner["comparison_date"],
                "size": stage1_winner["size"],
                "current_markdown": stage1_winner["current_markdown"],
                "prior_markdown": stage1_winner["prior_markdown"],
            },
            "stage1_winner_markdown_intensity_delta": _json_number_from_scaled(
                stage1_winner_rank, 12
            ),
            "stage1_winner_margin": _json_number_from_scaled(stage1_margin, 12),
            "stage2_complete_department_count": stage2_complete_department_count,
            "stage2_winner_key": list(stage2_winner_key),
            "stage2_runner_up_key": list(stage2_runner_key),
            "stage2_winner_inputs": {
                "store": stage2_winner["store"],
                "dept": stage2_winner["dept"],
                "date_t0": stage2_winner["date_t0"],
                "date_t7": stage2_winner["date_t7"],
                "date_t14": stage2_winner["date_t14"],
                "date_t21": stage2_winner["date_t21"],
                "sales_t0": stage2_winner["sales_t0"],
                "sales_t7": stage2_winner["sales_t7"],
                "sales_t14": stage2_winner["sales_t14"],
                "sales_t21": stage2_winner["sales_t21"],
            },
            "stage2_winner_margin": _json_number_from_scaled(stage2_margin, 3),
            "stage_relations_sha256": stage_hashes,
            "candidate_relation_sha256": combined_hash,
        }
        return OracleRun(
            full_answer=full_answer,
            candidate_count=stage1_candidate_count,
            winner_key=selected_stage1_key,
            runner_up_key=stage1_runner_key,
            winner_margin=_json_number_from_scaled(stage1_margin, 12),
            candidate_relation_sha256=combined_hash,
        )
    finally:
        connection.close()
