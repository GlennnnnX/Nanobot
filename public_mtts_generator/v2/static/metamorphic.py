from __future__ import annotations

import hashlib
import os
import re
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.operators.bdg2 import (
    BDG2_LOAD_SHAPE_DIVERGENCE,
    BDG2_LOAD_SHAPE_METADATA,
    BDG2_POST_SHOCK_DEVIATION,
    BDG2_POST_SHOCK_METADATA,
    BDG2_RECOVERY_METADATA,
    BDG2_WEATHER_SHOCK_RECOVERY,
)
from public_mtts_generator.v2.static.operators.recruit import (
    RECRUIT_CROSS_PLATFORM,
    RECRUIT_CROSS_PLATFORM_METADATA,
    RECRUIT_HOLIDAY_LEADTIME,
    RECRUIT_HOLIDAY_LEADTIME_METADATA,
)
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_COMPETING_OUTCOME,
    REL_STACK_COMPETING_OUTCOME_METADATA,
    REL_STACK_ORDERED_LIFECYCLE,
    REL_STACK_ORDERED_LIFECYCLE_METADATA,
)
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
    WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
)


SHIFT_DAYS_BY_FAMILY = {
    RECRUIT_CROSS_PLATFORM: RECRUIT_CROSS_PLATFORM_METADATA.date_shift_days,
    RECRUIT_HOLIDAY_LEADTIME: RECRUIT_HOLIDAY_LEADTIME_METADATA.date_shift_days,
    BDG2_POST_SHOCK_DEVIATION: BDG2_POST_SHOCK_METADATA.date_shift_days,
    BDG2_LOAD_SHAPE_DIVERGENCE: BDG2_LOAD_SHAPE_METADATA.date_shift_days,
    BDG2_WEATHER_SHOCK_RECOVERY: BDG2_RECOVERY_METADATA.date_shift_days,
    REL_STACK_ORDERED_LIFECYCLE: (REL_STACK_ORDERED_LIFECYCLE_METADATA.date_shift_days),
    REL_STACK_COMPETING_OUTCOME: (REL_STACK_COMPETING_OUTCOME_METADATA.date_shift_days),
    WALMART_MARKDOWN_DELAYED_REBOUND: (
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA.date_shift_days
    ),
}

_TEMPORAL_COLUMNS = {
    RECRUIT_CROSS_PLATFORM: {
        "visits": ("visit_date",),
        "air_reserve": ("visit_datetime", "reserve_datetime"),
        "hpg_reserve": ("visit_datetime", "reserve_datetime"),
    },
    RECRUIT_HOLIDAY_LEADTIME: {
        "visits": ("visit_date",),
        "air_reserve": ("visit_datetime", "reserve_datetime"),
        "hpg_reserve": ("visit_datetime", "reserve_datetime"),
        "calendar": ("calendar_date",),
    },
    BDG2_POST_SHOCK_DEVIATION: {
        "electricity": ("timestamp",),
        "weather": ("timestamp",),
    },
    BDG2_LOAD_SHAPE_DIVERGENCE: {
        "electricity": ("timestamp",),
        "weather": ("timestamp",),
    },
    BDG2_WEATHER_SHOCK_RECOVERY: {
        "electricity": ("timestamp",),
        "weather": ("timestamp",),
    },
    REL_STACK_ORDERED_LIFECYCLE: {
        "posts": ("CreationDate",),
        "postHistory": ("CreationDate",),
        "comments": ("CreationDate",),
    },
    REL_STACK_COMPETING_OUTCOME: {
        "posts": ("CreationDate",),
        "postHistory": ("CreationDate",),
        "comments": ("CreationDate",),
        "votes": ("CreationDate",),
    },
    WALMART_MARKDOWN_DELAYED_REBOUND: {
        "train": ("Date",),
        "features": ("Date",),
    },
}

_CONTEXT_DATE_FIELDS = {
    RECRUIT_CROSS_PLATFORM: (
        "window_start",
        "window_end",
        "horizon_start",
        "horizon_end",
    ),
    RECRUIT_HOLIDAY_LEADTIME: (
        "window_start",
        "window_end",
        "horizon_start",
        "horizon_end",
    ),
    BDG2_POST_SHOCK_DEVIATION: ("start", "end"),
    BDG2_LOAD_SHAPE_DIVERGENCE: ("start", "end"),
    BDG2_WEATHER_SHOCK_RECOVERY: ("start", "end"),
    REL_STACK_ORDERED_LIFECYCLE: ("start", "end"),
    REL_STACK_COMPETING_OUTCOME: ("start", "end"),
    WALMART_MARKDOWN_DELAYED_REBOUND: (
        "window_start",
        "window_end",
        "horizon_start",
        "horizon_end",
    ),
}

_DIAGNOSTIC_DATE_FIELDS = {
    RECRUIT_CROSS_PLATFORM: ("horizon_start", "horizon_end"),
    RECRUIT_HOLIDAY_LEADTIME: ("horizon_start", "horizon_end"),
    BDG2_POST_SHOCK_DEVIATION: (
        "horizon_start",
        "horizon_end_exclusive",
    ),
    BDG2_LOAD_SHAPE_DIVERGENCE: (
        "horizon_start",
        "horizon_end_exclusive",
    ),
    BDG2_WEATHER_SHOCK_RECOVERY: (
        "horizon_start",
        "horizon_end_exclusive",
    ),
    REL_STACK_ORDERED_LIFECYCLE: (
        "question_context_start",
        "question_context_end_exclusive",
    ),
    REL_STACK_COMPETING_OUTCOME: (
        "question_context_start",
        "question_context_end_exclusive",
        "event_observation_end_exclusive",
        "source_snapshot_date",
    ),
    WALMART_MARKDOWN_DELAYED_REBOUND: ("horizon_start", "horizon_end"),
}

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SECOND_SPACE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
_NUMERIC_TZ_OFFSET = re.compile(
    r"(?:T| )\d{2}:\d{2}:\d{2}(?:\.\d+)?[+-]\d{2}(?::?\d{2})?$"
)
_FRACTION = re.compile(r"\.(\d+)")


def _family_days(family: str, days: int | None) -> int:
    try:
        declared = SHIFT_DAYS_BY_FAMILY[family]
    except KeyError as exc:
        raise ValueError(f"unknown static operator family: {family}") from exc
    if days is None:
        return declared
    if isinstance(days, bool) or not isinstance(days, int) or days == 0:
        raise ValueError("date shift days must be a non-zero integer")
    return days


def _source_path(bundle: MaterializedBundle, filename: str) -> Path:
    relative = Path(filename)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"bundle table path must be relative: {filename}")
    path = Path(bundle.bundle_dir) / relative
    if not path.is_file():
        raise FileNotFoundError(f"bundle table file missing: {filename}")
    return path


def _target_path(output_dir: Path, filename: str) -> Path:
    path = output_dir / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _link_or_copy(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _seed_for_role(seed: int, role: str) -> int:
    payload = f"{seed}:{role}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def _permutation(row_count: int, *, seed: int, role: str) -> np.ndarray:
    order = np.random.default_rng(_seed_for_role(seed, role)).permutation(row_count)
    if row_count > 1 and np.array_equal(order, np.arange(row_count)):
        order = np.roll(order, 1)
    return order


def shuffle_bundle_rows(
    bundle: MaterializedBundle,
    output_dir: Path,
    *,
    seed: int,
) -> MaterializedBundle:
    """Create a deterministic row-order variant without changing table values."""

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    for role, filename in bundle.table_roles.items():
        source = _source_path(bundle, filename)
        target = _target_path(output_dir, filename)
        suffix = source.suffix.lower()
        if suffix == ".csv":
            frame = pd.read_csv(source, dtype=str, keep_default_na=False)
            if len(frame) <= 1:
                _link_or_copy(source, target)
                continue
            order = _permutation(len(frame), seed=seed, role=role)
            frame.iloc[order].reset_index(drop=True).to_csv(target, index=False)
        elif suffix == ".parquet":
            table = pq.read_table(source)
            if table.num_rows <= 1:
                _link_or_copy(source, target)
                continue
            order = _permutation(table.num_rows, seed=seed, role=role)
            shuffled = table.take(pa.array(order, type=pa.int64()))
            pq.write_table(shuffled, target)
        else:
            raise ValueError(f"unsupported static table format: {filename}")
    return MaterializedBundle(
        context=deepcopy(bundle.context),
        table_roles=dict(bundle.table_roles),
        diagnostics=deepcopy(bundle.diagnostics),
        bundle_dir=output_dir,
    )


def _format_shifted_csv_value(raw: Any, timestamp: pd.Timestamp) -> Any:
    if pd.isna(raw):
        return raw
    text = str(raw)
    if _DATE_ONLY.fullmatch(text):
        return timestamp.strftime("%Y-%m-%d")
    separator = "T" if "T" in text else " "
    result = timestamp.strftime(f"%Y-%m-%d{separator}%H:%M:%S")
    fraction = _FRACTION.search(text)
    if fraction is not None:
        result += "." + timestamp.strftime("%f")[: len(fraction.group(1))]
    if text.endswith("Z"):
        result += "Z"
    return result


def _shift_csv(
    source: Path,
    target: Path,
    *,
    columns: Sequence[str],
    days: int,
) -> None:
    frame = pd.read_csv(source, dtype=str, keep_default_na=False)
    missing = [column for column in columns if column not in frame]
    if missing:
        raise ValueError(
            f"temporal CSV {source.name} missing columns: {', '.join(missing)}"
        )
    delta = pd.Timedelta(days=days)
    for column in columns:
        raw = frame[column]
        if raw.str.strip().eq("").any():
            raise ValueError(
                f"temporal CSV {source.name} column {column} contains blank timestamp"
            )
        if raw.str.contains(_NUMERIC_TZ_OFFSET.pattern, regex=True).any():
            raise ValueError(
                f"temporal CSV {source.name} column {column} contains unsupported "
                "numeric timezone offset"
            )
        parsed = pd.to_datetime(raw, errors="raise", format="mixed")
        shifted = parsed + delta
        if not raw.empty and raw.str.fullmatch(_DATE_ONLY.pattern).all():
            frame[column] = shifted.dt.strftime("%Y-%m-%d")
        elif not raw.empty and raw.str.fullmatch(_SECOND_SPACE.pattern).all():
            frame[column] = shifted.dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            frame[column] = [
                _format_shifted_csv_value(value, timestamp)
                for value, timestamp in zip(raw, shifted, strict=True)
            ]
    frame.to_csv(target, index=False)


def _duration_scalar(timestamp_type: pa.TimestampType, days: int) -> pa.Scalar:
    units_per_second = {
        "s": 1,
        "ms": 1_000,
        "us": 1_000_000,
        "ns": 1_000_000_000,
    }
    unit = timestamp_type.unit
    value = days * 86_400 * units_per_second[unit]
    return pa.scalar(value, type=pa.duration(unit))


def _shift_parquet(
    source: Path,
    target: Path,
    *,
    columns: Sequence[str],
    days: int,
) -> None:
    table = pq.read_table(source)
    missing = [column for column in columns if column not in table.column_names]
    if missing:
        raise ValueError(
            f"temporal Parquet {source.name} missing columns: {', '.join(missing)}"
        )
    for column in columns:
        index = table.schema.get_field_index(column)
        field = table.schema.field(index)
        if not pa.types.is_timestamp(field.type):
            raise ValueError(
                f"temporal Parquet {source.name}.{column} must be a timestamp"
            )
        shifted = pc.add(table.column(index), _duration_scalar(field.type, days))
        table = table.set_column(index, field, shifted)
    pq.write_table(table, target)


def _shift_date_text(value: Any, days: int, *, month: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError("temporal contract fields must be strings")
    source = f"{value}-01" if month else value
    shifted = pd.Timestamp(source) + pd.Timedelta(days=days)
    if month:
        return shifted.strftime("%Y-%m")
    if _DATE_ONLY.fullmatch(value):
        return shifted.strftime("%Y-%m-%d")
    fraction = _FRACTION.search(value)
    separator = "T" if "T" in value else " "
    result = shifted.strftime(f"%Y-%m-%d{separator}%H:%M:%S")
    if fraction is not None:
        result += "." + shifted.strftime("%f")[: len(fraction.group(1))]
    if value.endswith("Z"):
        result += "Z"
    return result


def _shift_required_fields(
    payload: dict[str, Any],
    fields: Sequence[str],
    *,
    days: int,
) -> None:
    missing = [field for field in fields if field not in payload]
    if missing:
        raise ValueError("temporal contract missing fields: " + ", ".join(missing))
    for field in fields:
        payload[field] = _shift_date_text(payload[field], days)


def shift_bundle_dates(
    family: str,
    bundle: MaterializedBundle,
    output_dir: Path,
    *,
    days: int | None = None,
) -> MaterializedBundle:
    """Shift one static bundle using the family's explicit temporal contract."""

    resolved_days = _family_days(family, days)
    temporal_columns = _TEMPORAL_COLUMNS[family]
    missing_roles = sorted(set(temporal_columns) - set(bundle.table_roles))
    if missing_roles:
        raise ValueError("temporal bundle missing roles: " + ", ".join(missing_roles))

    context = deepcopy(bundle.context)
    diagnostics = deepcopy(bundle.diagnostics)
    _shift_required_fields(
        context,
        _CONTEXT_DATE_FIELDS[family],
        days=resolved_days,
    )
    _shift_required_fields(
        diagnostics,
        _DIAGNOSTIC_DATE_FIELDS[family],
        days=resolved_days,
    )
    if family == REL_STACK_COMPETING_OUTCOME:
        if "year" not in context:
            raise ValueError("temporal contract missing fields: year")
        context["year"] = pd.Timestamp(context["start"]).year

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    for role, filename in bundle.table_roles.items():
        source = _source_path(bundle, filename)
        target = _target_path(output_dir, filename)
        columns = temporal_columns.get(role)
        if columns is None:
            _link_or_copy(source, target)
        elif source.suffix.lower() == ".csv":
            _shift_csv(source, target, columns=columns, days=resolved_days)
        elif source.suffix.lower() == ".parquet":
            _shift_parquet(source, target, columns=columns, days=resolved_days)
        else:
            raise ValueError(f"unsupported temporal table format: {filename}")

    return MaterializedBundle(
        context=context,
        table_roles=dict(bundle.table_roles),
        diagnostics=diagnostics,
        bundle_dir=output_dir,
    )


def _shift_list_item(
    payload: dict[str, Any],
    field: str,
    index: int,
    *,
    days: int,
    month: bool = False,
) -> None:
    value = payload.get(field)
    if not isinstance(value, list) or len(value) <= index:
        raise ValueError(f"oracle normalization requires {field}[{index}]")
    value[index] = _shift_date_text(value[index], days, month=month)


def _shift_tuple_items(
    value: tuple[Any, ...] | None,
    indices: Sequence[int],
    *,
    days: int,
    month: bool = False,
) -> tuple[Any, ...] | None:
    if value is None:
        return None
    result = list(value)
    for index in indices:
        if len(result) <= index:
            raise ValueError(f"oracle normalization requires key index {index}")
        result[index] = _shift_date_text(result[index], days, month=month)
    return tuple(result)


def _shift_dict_month_keys(payload: dict[str, Any], field: str, *, days: int) -> None:
    value = payload.get(field)
    if not isinstance(value, Mapping):
        raise ValueError(f"oracle normalization requires mapping field {field}")
    payload[field] = {
        _shift_date_text(month, days, month=True): deepcopy(count)
        for month, count in value.items()
    }


def normalize_shifted_oracle_run(
    family: str,
    run: OracleRun,
    *,
    days: int | None = None,
) -> OracleRun:
    """Inverse-shift semantic fields while retaining raw shifted relation hashes."""

    inverse_days = -_family_days(family, days)
    answer = deepcopy(run.full_answer)
    winner_key = run.winner_key
    runner_up_key = run.runner_up_key

    if family == RECRUIT_CROSS_PLATFORM:
        _shift_required_fields(
            answer,
            ("event_date", "window_start", "window_end"),
            days=inverse_days,
        )
        _shift_list_item(answer, "winner_key", 1, days=inverse_days)
        _shift_list_item(answer, "runner_up_key", 1, days=inverse_days)
        winner_key = _shift_tuple_items(winner_key, (1,), days=inverse_days)
        runner_up_key = _shift_tuple_items(runner_up_key, (1,), days=inverse_days)
    elif family == RECRUIT_HOLIDAY_LEADTIME:
        _shift_required_fields(
            answer,
            ("holiday_date", "window_start", "window_end"),
            days=inverse_days,
        )
        _shift_list_item(answer, "stage1_winner_key", 1, days=inverse_days)
        _shift_list_item(answer, "stage1_runner_up_key", 1, days=inverse_days)
        winner_key = _shift_tuple_items(winner_key, (1,), days=inverse_days)
        runner_up_key = _shift_tuple_items(runner_up_key, (1,), days=inverse_days)
    elif family == BDG2_POST_SHOCK_DEVIATION:
        _shift_required_fields(answer, ("shock_date",), days=inverse_days)
    elif family == BDG2_WEATHER_SHOCK_RECOVERY:
        _shift_required_fields(answer, ("shock_date",), days=inverse_days)
    elif family == BDG2_LOAD_SHAPE_DIVERGENCE:
        _shift_required_fields(
            answer,
            ("week_a_start", "week_b_start"),
            days=inverse_days,
        )
        winner_key = _shift_tuple_items(winner_key, (0, 1), days=inverse_days)
        runner_up_key = _shift_tuple_items(runner_up_key, (0, 1), days=inverse_days)
    elif family == WALMART_MARKDOWN_DELAYED_REBOUND:
        _shift_required_fields(
            answer,
            (
                "event_date",
                "window_start",
                "window_end",
                "horizon_start",
                "horizon_end",
            ),
            days=inverse_days,
        )
        for field in (
            "stage1_winner_key",
            "stage1_runner_up_key",
            "stage2_winner_key",
            "stage2_runner_up_key",
        ):
            _shift_list_item(answer, field, 1, days=inverse_days)
        stage1_inputs = answer.get("stage1_winner_inputs")
        if not isinstance(stage1_inputs, dict):
            raise ValueError(
                "oracle normalization requires mapping field stage1_winner_inputs"
            )
        _shift_required_fields(
            stage1_inputs,
            ("event_date", "comparison_date"),
            days=inverse_days,
        )
        stage2_inputs = answer.get("stage2_winner_inputs")
        if not isinstance(stage2_inputs, dict):
            raise ValueError(
                "oracle normalization requires mapping field stage2_winner_inputs"
            )
        _shift_required_fields(
            stage2_inputs,
            ("date_t0", "date_t7", "date_t14", "date_t21"),
            days=inverse_days,
        )
        winner_key = _shift_tuple_items(winner_key, (1,), days=inverse_days)
        runner_up_key = _shift_tuple_items(runner_up_key, (1,), days=inverse_days)
    elif family == REL_STACK_ORDERED_LIFECYCLE:
        _shift_required_fields(
            answer,
            ("first_answer_at", "reopened_at"),
            days=inverse_days,
        )
        checkpoints = answer.get("winner_checkpoints")
        if not isinstance(checkpoints, Mapping):
            raise ValueError(
                "oracle normalization requires mapping field winner_checkpoints"
            )
        for checkpoint in checkpoints.values():
            if not isinstance(checkpoint, dict) or "timestamp" not in checkpoint:
                raise ValueError("oracle normalization requires checkpoint timestamp")
            checkpoint["timestamp"] = _shift_date_text(
                checkpoint["timestamp"], inverse_days
            )
    elif family == REL_STACK_COMPETING_OUTCOME:
        answer["selected_month"] = _shift_date_text(
            answer.get("selected_month"), inverse_days, month=True
        )
        _shift_dict_month_keys(answer, "resolved_month_support", days=inverse_days)
        _shift_dict_month_keys(answer, "stage2_candidate_counts", days=inverse_days)
        for field in ("stage1_winner_key", "stage1_runner_up_key"):
            _shift_list_item(answer, field, 0, days=inverse_days, month=True)
            _shift_list_item(answer, field, 1, days=inverse_days, month=True)
        for field in ("stage2_winner_key", "stage2_runner_up_key"):
            _shift_list_item(answer, field, 0, days=inverse_days, month=True)
        winner_key = _shift_tuple_items(
            winner_key, (0, 1), days=inverse_days, month=True
        )
        runner_up_key = _shift_tuple_items(
            runner_up_key, (0, 1), days=inverse_days, month=True
        )
    else:  # _family_days already rejects unknown families.
        raise AssertionError(f"unhandled static operator family: {family}")

    return OracleRun(
        full_answer=answer,
        candidate_count=run.candidate_count,
        winner_key=winner_key,
        runner_up_key=runner_up_key,
        winner_margin=run.winner_margin,
        candidate_relation_sha256=run.candidate_relation_sha256,
    )
