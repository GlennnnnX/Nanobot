from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Iterable, Mapping, Sequence

from ..models import FieldBinding


@dataclass(frozen=True)
class ExecutionResult:
    backend: str
    relations: dict[str, Any]
    relation_hashes: dict[str, str]
    answer: dict[str, Any]
    checkpoints: dict[str, Any]
    candidate_count: int

    @property
    def node_relation_hashes(self) -> dict[str, str]:
        """Explicit alias used by manifests and dual-backend comparisons."""

        return self.relation_hashes


def _is_null(value: Any) -> bool:
    if value is None:
        return True
    if type(value).__name__ in {"NAType", "NaTType"} and type(value).__module__.startswith(
        "pandas"
    ):
        return True
    try:
        result = value != value
    except (TypeError, ValueError):
        return False
    if isinstance(result, bool):
        return result
    try:
        return bool(result)
    except (TypeError, ValueError):
        return False


def normalize_scalar(value: Any) -> Any:
    """Convert backend scalar values to strict, canonical JSON values."""

    if _is_null(value):
        return None
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    elif hasattr(value, "item") and not isinstance(
        value, (str, bytes, bytearray)
    ):
        try:
            value = value.item()
        except (TypeError, ValueError):
            pass

    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(dt.timezone.utc).replace(tzinfo=dt.timezone.utc)
        return value.isoformat(timespec="microseconds")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("relation contains a non-finite numeric value")
        if value == 0:
            return 0.0
        return value
    if isinstance(value, (str, int, bool)):
        return value
    raise TypeError(f"unsupported relation scalar: {type(value).__name__}")


def _records_and_columns(relation: Any) -> tuple[list[dict[str, Any]], list[str]]:
    if hasattr(relation, "to_dict") and hasattr(relation, "columns"):
        columns = [str(item) for item in relation.columns]
        records = relation.to_dict(orient="records")
    elif isinstance(relation, Sequence) and not isinstance(
        relation, (str, bytes, bytearray)
    ):
        records = [dict(item) for item in relation]
        columns = sorted({str(key) for row in records for key in row})
    else:
        raise TypeError("relation must be a dataframe or a sequence of row mappings")
    if len(columns) != len(set(columns)):
        raise ValueError("relation contains duplicate column names")
    return records, sorted(columns)


def canonical_relation_payload(relation: Any) -> dict[str, Any]:
    records, columns = _records_and_columns(relation)
    normalized_rows = [
        [_normalize_hash_scalar(row.get(column)) for column in columns]
        for row in records
    ]
    normalized_rows.sort(
        key=lambda row: json.dumps(
            row,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
        )
    )
    return {"columns": columns, "rows": normalized_rows}


def _normalize_hash_scalar(value: Any) -> Any:
    normalized = normalize_scalar(value)
    if isinstance(normalized, float):
        rounded = round(normalized, 12)
        if rounded == 0:
            return 0
        if rounded.is_integer():
            return int(rounded)
        return rounded
    return normalized


def canonical_relation_hash(relation: Any) -> str:
    payload = canonical_relation_payload(relation)
    encoded = json.dumps(
        payload,
        allow_nan=False,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def extract_bound_fields(
    relations: Mapping[str, Any],
    bindings: Iterable[FieldBinding],
    *,
    allow_candidate_count: bool = False,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for binding in bindings:
        if binding.node_id not in relations:
            raise ValueError(f"binding references missing relation: {binding.node_id}")
        records, columns = _records_and_columns(relations[binding.node_id])
        if allow_candidate_count and binding.column == "candidate_count":
            value: Any = len(records)
        else:
            if binding.column not in columns:
                raise ValueError(
                    f"binding references missing column: {binding.node_id}.{binding.column}"
                )
            if len(records) != 1:
                raise ValueError(
                    f"binding relation must contain exactly one row: {binding.node_id}"
                )
            value = records[0][binding.column]
        result[binding.name] = _normalize_bound_value(value, binding)
    return result


def _normalize_bound_value(value: Any, binding: FieldBinding) -> Any:
    if _is_null(value):
        raise ValueError(f"bound field is null: {binding.name}")
    value_type = binding.value_type
    if value_type == "date":
        return _normalize_date(value, binding.name)
    if value_type == "timestamp":
        return _normalize_timestamp(value, binding.name)

    normalized = normalize_scalar(value)
    if value_type == "number":
        if isinstance(normalized, bool) or not isinstance(normalized, (int, float)):
            raise ValueError(f"bound number field has wrong type: {binding.name}")
        if not math.isfinite(float(normalized)):
            raise ValueError(f"bound number field is not finite: {binding.name}")
        return normalized
    if value_type == "integer":
        if isinstance(normalized, bool) or not isinstance(normalized, int):
            raise ValueError(f"bound integer field has wrong type: {binding.name}")
        return normalized
    if value_type == "boolean":
        if not isinstance(normalized, bool):
            raise ValueError(f"bound boolean field has wrong type: {binding.name}")
        return normalized
    if value_type in {"string", "identifier"}:
        if not isinstance(normalized, str):
            raise ValueError(f"bound {value_type} field has wrong type: {binding.name}")
        if value_type == "identifier" and not normalized:
            raise ValueError(f"bound identifier field is empty: {binding.name}")
        return normalized
    raise ValueError(
        f"unsupported output value type for binding {binding.name}: {value_type}"
    )


def _normalize_date(value: Any, name: str) -> str:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, dt.datetime):
        if value.time() != dt.time(0, 0):
            raise ValueError(f"bound date field contains a non-midnight timestamp: {name}")
        value = value.date()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, str):
        try:
            parsed = dt.date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"bound date field is not YYYY-MM-DD: {name}") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"bound date field is not canonical YYYY-MM-DD: {name}")
        return value
    raise ValueError(f"bound date field has wrong type: {name}")


def _normalize_timestamp(value: Any, name: str) -> str:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, dt.datetime):
        return normalize_scalar(value)
    if isinstance(value, str):
        if "T" not in value and " " not in value:
            raise ValueError(f"bound timestamp field is not ISO-8601 date-time: {name}")
        candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
        try:
            parsed = dt.datetime.fromisoformat(candidate)
        except ValueError as exc:
            raise ValueError(f"bound timestamp field is not ISO-8601: {name}") from exc
        return normalize_scalar(parsed)
    raise ValueError(f"bound timestamp field has wrong type: {name}")


__all__ = [
    "ExecutionResult",
    "canonical_relation_hash",
    "canonical_relation_payload",
    "extract_bound_fields",
    "normalize_scalar",
]
