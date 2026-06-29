from __future__ import annotations

from itertools import combinations
from typing import Any

from .column_inference import canonical_dimension_key, mask_value, parse_period_value


def build_join_graph(metadata_items: list[dict[str, Any]], raw_samples: dict[str, dict[str, set[str]]]) -> dict[str, Any]:
    nodes = [
        {
            "table_id": item["table_id"],
            "file_path": item["file_path"],
            "sheet_name": item.get("sheet_name"),
            "n_rows": item.get("n_rows", 0),
            "n_cols": item.get("n_cols", 0),
            "geo_grain": item.get("geo_grain", "unknown"),
        }
        for item in metadata_items
    ]
    edges = []
    for left, right in combinations(metadata_items, 2):
        edge = _score_pair(left, right, raw_samples)
        if edge["confidence"] >= 0.35:
            edges.append(edge)
    edges.sort(key=lambda edge: (-edge["confidence"], edge["source"], edge["target"]))
    return {"nodes": nodes, "edges": edges}


def _score_pair(
    left: dict[str, Any], right: dict[str, Any], raw_samples: dict[str, dict[str, set[str]]]
) -> dict[str, Any]:
    left_keys = set(left.get("join_key_candidates", []))
    right_keys = set(right.get("join_key_candidates", []))
    shared_keys = sorted(left_keys & right_keys)
    confidence = 0.0
    reasons = []
    if shared_keys:
        confidence += min(0.45, 0.15 * len(shared_keys) + 0.15)
        reasons.append(f"shared semantic keys: {', '.join(shared_keys)}")

    value_overlap_keys = []
    for key in shared_keys:
        overlap = _semantic_value_overlap(left, right, key, raw_samples)
        if overlap >= 0.2:
            confidence += min(0.25, overlap * 0.25)
            value_overlap_keys.append(key)
    if value_overlap_keys:
        reasons.append(f"sample value overlap on {', '.join(value_overlap_keys)}")

    if _time_ranges_overlap(left.get("period_coverage", {}), right.get("period_coverage", {})):
        confidence += 0.2
        reasons.append("time coverage overlaps")

    if left.get("geo_grain") == right.get("geo_grain") and left.get("geo_grain") != "unknown":
        confidence += 0.1
        reasons.append("same geo grain")
    elif {left.get("geo_grain"), right.get("geo_grain")} <= {"province", "city", "district"}:
        confidence += 0.05
        reasons.append("compatible geo hierarchy")

    return {
        "source": left["table_id"],
        "target": right["table_id"],
        "join_key_candidates": shared_keys,
        "confidence": round(min(confidence, 0.99), 3),
        "reason": "; ".join(reasons) if reasons else "low shared structure",
    }


def _semantic_value_overlap(
    left: dict[str, Any],
    right: dict[str, Any],
    semantic_key: str,
    raw_samples: dict[str, dict[str, set[str]]],
) -> float:
    left_columns = _columns_for_semantic_key(left, semantic_key)
    right_columns = _columns_for_semantic_key(right, semantic_key)
    left_values = set()
    right_values = set()
    for column in left_columns:
        left_values.update(raw_samples.get(left["table_id"], {}).get(column, set()))
    for column in right_columns:
        right_values.update(raw_samples.get(right["table_id"], {}).get(column, set()))
    if not left_values or not right_values:
        return 0.0
    return len(left_values & right_values) / len(left_values | right_values)


def _columns_for_semantic_key(item: dict[str, Any], semantic_key: str) -> list[str]:
    return [
        column["name"]
        for column in item.get("columns", [])
        if canonical_dimension_key(column["name"]) == semantic_key
    ]


def _time_ranges_overlap(left_coverage: dict[str, Any], right_coverage: dict[str, Any]) -> bool:
    left_ranges = [
        (coverage.get("min"), coverage.get("max"))
        for coverage in left_coverage.values()
        if coverage.get("min") and coverage.get("max")
    ]
    right_ranges = [
        (coverage.get("min"), coverage.get("max"))
        for coverage in right_coverage.values()
        if coverage.get("min") and coverage.get("max")
    ]
    for left_min, left_max in left_ranges:
        for right_min, right_max in right_ranges:
            if left_min <= right_max and right_min <= left_max:
                return True
    return False


def collect_raw_value_samples(rows: list[dict[str, Any]], columns: list[str], limit: int = 200) -> dict[str, set[str]]:
    samples: dict[str, set[str]] = {column: set() for column in columns}
    for row in rows[:limit]:
        for column in columns:
            value = row.get(column)
            if value in (None, ""):
                continue
            period = parse_period_value(value)
            if period is not None:
                normalized = period.isoformat()[:7]
            else:
                normalized = str(value).strip()
            if normalized and mask_value(normalized) != "<empty>":
                samples[column].add(normalized)
    return samples
