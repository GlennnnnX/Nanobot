from __future__ import annotations

from collections import Counter
from typing import Any

from .column_inference import (
    BUSINESS_TOKENS,
    GEO_TOKENS,
    canonical_dimension_key,
    contains_any,
    mask_value,
    parse_period_value,
)


def infer_period_coverage(rows: list[dict[str, Any]], time_columns: list[str]) -> dict[str, Any]:
    coverage: dict[str, Any] = {}
    for column in time_columns:
        parsed = []
        unparsed = []
        for row in rows:
            value = row.get(column)
            if value in (None, ""):
                continue
            period = parse_period_value(value)
            if period is None:
                unparsed.append(mask_value(value))
            else:
                parsed.append(period)
        if not parsed:
            coverage[column] = {
                "min": None,
                "max": None,
                "period_count": 0,
                "time_grain": "unknown",
                "unparsed_examples_masked": sorted(set(unparsed))[:3],
            }
            continue
        unique_periods = sorted(set(parsed))
        coverage[column] = {
            "min": unique_periods[0].isoformat(),
            "max": unique_periods[-1].isoformat(),
            "period_count": len(unique_periods),
            "time_grain": _infer_time_grain(unique_periods),
            "unparsed_examples_masked": sorted(set(unparsed))[:3],
        }
    return coverage


def _infer_time_grain(periods: list[Any]) -> str:
    if not periods:
        return "unknown"
    if any(period.day != 1 for period in periods):
        return "day"
    if len({period.month for period in periods}) > 1:
        return "month"
    if len({period.year for period in periods}) > 1:
        return "year"
    return "month"


def infer_geo_grain(column_profiles: list[dict[str, Any]]) -> str:
    semantic_keys = {
        profile.get("semantic_key")
        for profile in column_profiles
        if profile.get("inferred_role") == "dimension"
    }
    if "district" in semantic_keys:
        return "district"
    if "city" in semantic_keys:
        return "city"
    if "province" in semantic_keys:
        return "province"
    if any(
        contains_any(profile["name"], GEO_TOKENS)
        for profile in column_profiles
        if profile.get("inferred_role") == "dimension"
    ):
        return "unknown"
    return "national"


def infer_business_grain(column_profiles: list[dict[str, Any]]) -> list[str]:
    result = []
    for profile in column_profiles:
        if profile.get("inferred_role") != "dimension":
            continue
        if contains_any(profile["name"], BUSINESS_TOKENS):
            result.append(profile["name"])
    return result


def infer_grain_candidates(
    column_profiles: list[dict[str, Any]], time_columns: list[str], dimension_columns: list[str]
) -> list[list[str]]:
    base = []
    if time_columns:
        base.append(time_columns[0])
    base.extend(dimension_columns)
    if not base:
        return []
    candidates = [base[:10]]

    semantic_counts = Counter(
        profile.get("semantic_key")
        for profile in column_profiles
        if profile.get("name") in dimension_columns and profile.get("semantic_key")
    )
    high_value_dimensions = [
        profile["name"]
        for profile in column_profiles
        if profile.get("name") in dimension_columns
        and semantic_counts.get(profile.get("semantic_key"), 0) == 1
    ]
    compact = []
    if time_columns:
        compact.append(time_columns[0])
    compact.extend(high_value_dimensions[:6])
    if compact and compact != candidates[0]:
        candidates.append(compact)
    return candidates


def infer_join_key_candidates(column_profiles: list[dict[str, Any]]) -> list[str]:
    candidates = []
    for profile in column_profiles:
        if profile.get("inferred_role") not in {"time", "dimension", "flag"}:
            continue
        key = canonical_dimension_key(profile["name"])
        if key not in candidates:
            candidates.append(key)
    return candidates
