from __future__ import annotations

from collections import defaultdict
from typing import Any

from .column_inference import canonical_dimension_key


GEO_LEVELS = ["national", "province", "city", "district"]
BUSINESS_LEVELS = ["business_line", "product", "package"]
CHANNEL_LEVELS = ["channel", "sub_channel"]


def build_hierarchy_index(
    metadata_items: list[dict[str, Any]], raw_samples: dict[str, dict[str, set[str]]]
) -> dict[str, Any]:
    return {
        "geo": _build_family("geo", GEO_LEVELS, metadata_items, raw_samples),
        "business": _build_family("business", BUSINESS_LEVELS, metadata_items, raw_samples),
        "channel": _build_family("channel", CHANNEL_LEVELS, metadata_items, raw_samples),
    }


def _build_family(
    family_name: str,
    levels: list[str],
    metadata_items: list[dict[str, Any]],
    raw_samples: dict[str, dict[str, set[str]]],
) -> dict[str, Any]:
    level_columns: dict[str, list[dict[str, str]]] = defaultdict(list)
    for item in metadata_items:
        if family_name == "geo" and item.get("geo_grain") == "national":
            level_columns["national"].append({"table_id": item["table_id"], "column": "__table__"})
        for column in item.get("columns", []):
            key = canonical_dimension_key(column["name"])
            if key in levels and column.get("inferred_role") in {"dimension", "time", "flag"}:
                level_columns[key].append({"table_id": item["table_id"], "column": column["name"]})

    parent_child = []
    for parent, child in zip(levels, levels[1:]):
        for item in metadata_items:
            parent_cols = _columns_for_key(item, parent)
            child_cols = _columns_for_key(item, child)
            if not parent_cols or not child_cols:
                continue
            confidence = 0.7
            if _has_values(raw_samples, item["table_id"], parent_cols) and _has_values(
                raw_samples, item["table_id"], child_cols
            ):
                confidence = 0.85
            parent_child.append(
                {
                    "parent_level": parent,
                    "child_level": child,
                    "table_id": item["table_id"],
                    "parent_columns": parent_cols,
                    "child_columns": child_cols,
                    "confidence": confidence,
                    "reason": "both hierarchy levels appear in the same sampled table",
                }
            )

    return {
        "levels": {
            level: {
                "candidate_columns": sorted(
                    level_columns.get(level, []), key=lambda row: (row["table_id"], row["column"])
                ),
                "table_count": len({row["table_id"] for row in level_columns.get(level, [])}),
            }
            for level in levels
        },
        "parent_child_candidates": sorted(
            parent_child,
            key=lambda row: (row["parent_level"], row["child_level"], row["table_id"]),
        ),
    }


def _columns_for_key(item: dict[str, Any], key: str) -> list[str]:
    return [
        column["name"]
        for column in item.get("columns", [])
        if canonical_dimension_key(column["name"]) == key
    ]


def _has_values(raw_samples: dict[str, dict[str, set[str]]], table_id: str, columns: list[str]) -> bool:
    table_samples = raw_samples.get(table_id, {})
    return any(table_samples.get(column) for column in columns)
