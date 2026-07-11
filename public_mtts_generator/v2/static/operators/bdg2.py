from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable, Mapping


BDG2_POST_SHOCK_DEVIATION = "bdg2_post_shock_load_deviation"
BDG2_LOAD_SHAPE_DIVERGENCE = "bdg2_temperature_matched_load_shape_divergence"

_SHAPE_INPUT_FIELDS = {
    "week_a_start",
    "week_b_start",
    "primaryspaceusage",
    "temperature_diff",
    "site_tv",
    "group_tv",
    "group_sqm_share",
    "group_meter_count",
}
_FIXED_NUMERIC_FIELDS = (
    "temperature_diff",
    "site_tv",
    "group_tv",
    "group_sqm_share",
)


def _fixed12(value: Any, *, field: str) -> str:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be finite")
    return f"{numeric:.12f}"


def ndjson_fixed12_v1(
    rows: Iterable[Mapping[str, Any]],
) -> tuple[bytes, str]:
    """Serialize the frozen BDG2 load-shape candidate relation.

    Input rows contain eight source/derived fields. The serializer rounds the
    four primitive derived numerics first, derives ``excess_tv`` from the two
    rounded TV values, emits five fixed-12 JSON strings, sorts by the frozen
    identity, and joins rows with one newline and no trailing newline.
    """

    normalized: list[dict[str, Any]] = []
    for source in rows:
        if set(source) != _SHAPE_INPUT_FIELDS:
            raise ValueError(
                "ndjson_fixed12_v1 rows require exact input fields"
            )
        fixed = {
            field: _fixed12(source[field], field=field)
            for field in _FIXED_NUMERIC_FIELDS
        }
        meter_count = source["group_meter_count"]
        if (
            isinstance(meter_count, bool)
            or not isinstance(meter_count, int)
            or meter_count < 0
        ):
            raise ValueError("group_meter_count must be a non-negative integer")
        for field in ("week_a_start", "week_b_start", "primaryspaceusage"):
            if not isinstance(source[field], str) or not source[field]:
                raise ValueError(f"{field} must be a non-empty string")
        group_tv = float(fixed["group_tv"])
        site_tv = float(fixed["site_tv"])
        normalized.append(
            {
                "excess_tv": f"{group_tv - site_tv:.12f}",
                "group_meter_count": meter_count,
                "group_sqm_share": fixed["group_sqm_share"],
                "group_tv": fixed["group_tv"],
                "primaryspaceusage": source["primaryspaceusage"],
                "site_tv": fixed["site_tv"],
                "temperature_diff": fixed["temperature_diff"],
                "week_a_start": source["week_a_start"],
                "week_b_start": source["week_b_start"],
            }
        )
    normalized.sort(
        key=lambda row: (
            row["week_a_start"],
            row["week_b_start"],
            row["primaryspaceusage"],
        )
    )
    payload = "\n".join(
        json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for row in normalized
    ).encode("utf-8")
    return payload, hashlib.sha256(payload).hexdigest()
