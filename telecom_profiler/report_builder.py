from __future__ import annotations

from collections import Counter
from typing import Any


def build_profile_report(
    *,
    file_count: int,
    table_count: int,
    metadata_items: list[dict[str, Any]],
    metric_index: dict[str, Any],
    join_graph: dict[str, Any],
    warnings: list[dict[str, Any]],
    scan_summary: dict[str, Any] | None = None,
) -> str:
    sheet_count = sum(1 for item in metadata_items if item.get("sheet_name"))
    geo_distribution = Counter(item.get("geo_grain", "unknown") for item in metadata_items)
    business_distribution = Counter(
        ",".join(item.get("business_grain") or ["none"]) for item in metadata_items
    )
    time_distribution = Counter(_primary_time_grain(item) for item in metadata_items)
    top_metrics = sorted(
        ((name, len(entry.get("tables", []))) for name, entry in metric_index.items()),
        key=lambda row: (-row[1], row[0]),
    )[:20]

    lines = [
        "# Telecom Table Profile Report",
        "",
        "## 1. 扫描概览",
        "",
        f"- 文件数: {file_count}",
        f"- sheet 数: {sheet_count}",
        f"- 表数量: {table_count}",
        *_scan_summary_lines(scan_summary),
        "",
        "## 2. geo_grain / business_grain / time_grain 分布",
        "",
        _counter_table("geo_grain", geo_distribution),
        "",
        _counter_table("business_grain", business_distribution),
        "",
        _counter_table("time_grain", time_distribution),
        "",
        "## 3. 最常见指标",
        "",
        _metric_table(top_metrics),
        "",
        "## 4. 指标类别",
        "",
        _metric_family_summary(metric_index),
        "",
        "## 5. 可能的累计值表",
        "",
        _table_list(_cumulative_tables(metadata_items)),
        "",
        "## 6. 可做同比/环比的表",
        "",
        _table_list(_yoy_mom_tables(metadata_items)),
        "",
        "## 7. 高置信跨表 join",
        "",
        _join_table(join_graph.get("edges", [])[:20]),
        "",
        "## 8. 高风险 warning",
        "",
        _warning_table(warnings),
        "",
        "## 数据安全说明",
        "",
        "- 报告不输出原始业务明细行。",
        "- sample values 在 JSON catalog 中已脱敏或截断。",
        "- 金额、收入、用户数等 metric 只保留统计范围和结构信息。",
        "",
    ]
    return "\n".join(lines)


def _scan_summary_lines(scan_summary: dict[str, Any] | None) -> list[str]:
    if not scan_summary:
        return []
    lines = [
        f"- input_roots: {len(scan_summary.get('input_roots', []))}",
        f"- total_files_seen: {scan_summary.get('total_files_seen', 0)}",
        f"- supported_files_scanned: {scan_summary.get('supported_files_scanned', 0)}",
        f"- skipped_files: {scan_summary.get('skipped_files', 0)}",
        f"- max_files: {scan_summary.get('max_files')}",
        f"- max_files_truncated: {scan_summary.get('max_files_truncated', False)}",
        "",
        "### skipped_by_reason",
        "",
        _mapping_table("reason", scan_summary.get("skipped_by_reason", {})),
        "",
        "### skipped_by_suffix",
        "",
        _mapping_table("suffix", scan_summary.get("skipped_by_suffix", {})),
    ]
    return lines


def _mapping_table(label: str, values: dict[str, Any]) -> str:
    if not values:
        return "无。"
    lines = [f"| {label} | count |", "|---|---:|"]
    for key, count in sorted(values.items(), key=lambda row: (-row[1], row[0])):
        display = key if key else "<no_suffix>"
        lines.append(f"| {display} | {count} |")
    return "\n".join(lines)


def _counter_table(label: str, counter: Counter[str]) -> str:
    lines = [f"| {label} | table_count |", "|---|---:|"]
    for key, count in sorted(counter.items(), key=lambda row: (-row[1], row[0])):
        lines.append(f"| {key} | {count} |")
    return "\n".join(lines)


def _metric_table(metrics: list[tuple[str, int]]) -> str:
    if not metrics:
        return "未发现 metric column。"
    lines = ["| metric | table_count |", "|---|---:|"]
    for metric, count in metrics:
        lines.append(f"| {metric} | {count} |")
    return "\n".join(lines)


def _metric_family_summary(metric_index: dict[str, Any]) -> str:
    families = {
        "收入类": ["revenue", "budget", "target"],
        "用户类": ["users", "net_add_users", "churn"],
        "ARPU类": ["arpu"],
        "增长率类": ["yoy_growth", "mom_growth", "growth_rate", "ratio", "completion_rate"],
    }
    lines = ["| 类别 | metric | table_count |", "|---|---|---:|"]
    for family, metrics in families.items():
        found = [metric for metric in metrics if metric in metric_index]
        if not found:
            lines.append(f"| {family} | none | 0 |")
            continue
        for metric in found:
            lines.append(f"| {family} | {metric} | {len(metric_index[metric].get('tables', []))} |")
    return "\n".join(lines)


def _cumulative_tables(metadata_items: list[dict[str, Any]]) -> list[str]:
    result = []
    for item in metadata_items:
        if any(column.get("is_cumulative_candidate") for column in item.get("columns", [])):
            result.append(item["table_id"])
    return result


def _yoy_mom_tables(metadata_items: list[dict[str, Any]]) -> list[str]:
    result = []
    for item in metadata_items:
        if any(column.get("is_yoy_mom_candidate") for column in item.get("columns", [])):
            result.append(item["table_id"])
    return result


def _table_list(table_ids: list[str]) -> str:
    if not table_ids:
        return "未发现。"
    return "\n".join(f"- `{table_id}`" for table_id in sorted(table_ids))


def _join_table(edges: list[dict[str, Any]]) -> str:
    if not edges:
        return "未发现高置信 join 候选。"
    lines = ["| source | target | keys | confidence | reason |", "|---|---|---|---:|---|"]
    for edge in edges:
        keys = ", ".join(edge.get("join_key_candidates", []))
        lines.append(
            f"| `{edge['source']}` | `{edge['target']}` | {keys} | "
            f"{edge.get('confidence', 0):.3f} | {edge.get('reason', '')} |"
        )
    return "\n".join(lines)


def _warning_table(warnings: list[dict[str, Any]]) -> str:
    if not warnings:
        return "未发现高风险 warning。"
    lines = ["| level | category | table_id | message |", "|---|---|---|---|"]
    priority = {"error": 0, "warning": 1, "info": 2}
    for warning in sorted(
        warnings,
        key=lambda row: (priority.get(row.get("level", "warning"), 1), row.get("category", "")),
    )[:50]:
        table_id = warning.get("table_id") or warning.get("file_path") or "global"
        message = str(warning.get("message", "")).replace("|", "/")
        lines.append(f"| {warning.get('level', 'warning')} | {warning.get('category')} | `{table_id}` | {message} |")
    return "\n".join(lines)


def _primary_time_grain(item: dict[str, Any]) -> str:
    coverage = item.get("period_coverage", {})
    for value in coverage.values():
        return value.get("time_grain", "unknown")
    return "none"
