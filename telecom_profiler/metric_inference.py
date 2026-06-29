from __future__ import annotations

from collections import defaultdict
from typing import Any

from .column_inference import normalize_name


def canonical_metric_name(name: str) -> str:
    normalized = normalize_name(name)
    if any(token in normalized for token in ["arpu"]):
        return "arpu"
    if any(token in normalized for token in ["收入", "营收", "出账", "revenue", "income"]):
        return "revenue"
    if any(token in normalized for token in ["用户数", "用户", "users", "subscriber"]):
        return "users"
    if any(token in normalized for token in ["净增", "net_add"]):
        return "net_add_users"
    if any(token in normalized for token in ["流失", "churn"]):
        return "churn"
    if any(token in normalized for token in ["同比", "yoy"]):
        return "yoy_growth"
    if any(token in normalized for token in ["环比", "mom"]):
        return "mom_growth"
    if any(token in normalized for token in ["增长率", "growth"]):
        return "growth_rate"
    if any(token in normalized for token in ["占比", "ratio"]):
        return "ratio"
    if any(token in normalized for token in ["完成率", "coverage", "complete"]):
        return "completion_rate"
    if any(token in normalized for token in ["预算", "budget"]):
        return "budget"
    if any(token in normalized for token in ["目标", "target"]):
        return "target"
    return normalized


def build_metric_index(metadata_items: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    related: dict[str, set[str]] = defaultdict(set)

    for item in metadata_items:
        table_metrics = []
        grain = item.get("grain_candidates", [[]])[0] if item.get("grain_candidates") else []
        time_range = _primary_time_range(item.get("period_coverage", {}))
        for column in item.get("columns", []):
            if column.get("inferred_role") != "metric":
                continue
            metric_name = canonical_metric_name(column["name"])
            table_metrics.append(metric_name)
            entry = grouped.setdefault(
                metric_name,
                {
                    "metric_name": metric_name,
                    "aliases": [],
                    "tables": [],
                    "related_metrics": [],
                },
            )
            if column["name"] not in entry["aliases"]:
                entry["aliases"].append(column["name"])
            entry["tables"].append(
                {
                    "table_id": item["table_id"],
                    "column": column["name"],
                    "grain": grain,
                    "time_range": time_range,
                    "unit_candidate": column.get("unit_candidate"),
                    "is_cumulative_candidate": bool(column.get("is_cumulative_candidate")),
                    "available_dimensions": item.get("dimension_columns", []),
                }
            )
        for metric in table_metrics:
            related[metric].update(other for other in table_metrics if other != metric)

    for metric_name, entry in grouped.items():
        entry["aliases"] = sorted(entry["aliases"])
        entry["tables"] = sorted(entry["tables"], key=lambda row: (row["table_id"], row["column"]))
        entry["related_metrics"] = sorted(related.get(metric_name, set()))
    return dict(sorted(grouped.items()))


def _primary_time_range(period_coverage: dict[str, Any]) -> dict[str, Any]:
    for column, coverage in period_coverage.items():
        return {
            "column": column,
            "min": coverage.get("min"),
            "max": coverage.get("max"),
            "period_count": coverage.get("period_count", 0),
            "time_grain": coverage.get("time_grain", "unknown"),
        }
    return {"column": None, "min": None, "max": None, "period_count": 0, "time_grain": "unknown"}
