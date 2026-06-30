from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .column_inference import canonical_dimension_key, infer_column_profile
from .grain_inference import (
    infer_business_grain,
    infer_geo_grain,
    infer_grain_candidates,
    infer_join_key_candidates,
    infer_period_coverage,
)
from .hierarchy_inference import build_hierarchy_index
from .join_graph_builder import build_join_graph, collect_raw_value_samples
from .metric_inference import build_metric_index, canonical_metric_name
from .readers import TableData, discover_table_files, make_table_id, read_table_file
from .report_builder import build_profile_report


def run_profile(
    *,
    data_root: str | Path | Sequence[str | Path],
    output_dir: str | Path,
    sample_rows: int = 5,
    max_files: int | None = 1000,
    scan_rows: int = 5000,
) -> dict[str, Any]:
    roots = _coerce_data_roots(data_root)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    discovery = discover_table_files(roots, max_files=max_files)
    metadata_items: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    raw_samples: dict[str, dict[str, set[str]]] = {}

    for discovered in discovery.files:
        result = read_table_file(discovered.path, discovered.data_root, scan_rows=scan_rows)
        warnings.extend(_rewrite_warning_paths(result.warnings, discovered.file_path))
        for table in result.tables:
            if discovered.table_id_prefix:
                table.table_id = make_table_id(
                    discovered.path,
                    discovered.data_root,
                    sheet_name=table.sheet_name,
                    namespace=discovered.table_id_prefix,
                )
                table.file_path = discovered.file_path
            item = profile_table(table, sample_rows=sample_rows)
            metadata_items.append(item)
            raw_samples[table.table_id] = collect_raw_value_samples(table.rows, table.columns)
            warnings.extend(_warnings_for_table(item))

    metric_index = build_metric_index(metadata_items)
    join_graph = build_join_graph(metadata_items, raw_samples)
    hierarchy_index = build_hierarchy_index(metadata_items, raw_samples)
    warnings.extend(_global_warnings(metadata_items, metric_index))
    warnings = _dedupe_warnings(warnings)

    _write_jsonl(out / "metadata_catalog.jsonl", metadata_items)
    _write_json(out / "metric_index.json", metric_index)
    _write_json(out / "join_graph.json", join_graph)
    _write_json(out / "hierarchy_index.json", hierarchy_index)
    _write_json(out / "scan_summary.json", discovery.scan_summary)
    _write_json(out / "warnings.json", warnings)
    (out / "profile_report.md").write_text(
        build_profile_report(
            file_count=len(discovery.files),
            table_count=len(metadata_items),
            metadata_items=metadata_items,
            metric_index=metric_index,
            join_graph=join_graph,
            warnings=warnings,
            scan_summary=discovery.scan_summary,
        ),
        encoding="utf-8",
    )

    return {
        "file_count": len(discovery.files),
        "table_count": len(metadata_items),
        "warning_count": len(warnings),
        "output_dir": str(out),
        "scan_summary": discovery.scan_summary,
    }


def _coerce_data_roots(data_root: str | Path | Sequence[str | Path]) -> list[Path]:
    if isinstance(data_root, (str, Path)):
        return [Path(data_root)]
    return [Path(root) for root in data_root]


def _rewrite_warning_paths(
    warnings: list[dict[str, Any]],
    file_path: str,
) -> list[dict[str, Any]]:
    rewritten = []
    for warning in warnings:
        item = dict(warning)
        if "file_path" in item:
            item["file_path"] = file_path
        rewritten.append(item)
    return rewritten


def profile_table(table: TableData, sample_rows: int = 5) -> dict[str, Any]:
    values_by_column = {
        column: [row.get(column) for row in table.rows]
        for column in table.columns
    }
    columns = [
        infer_column_profile(column, values_by_column.get(column, []), sample_rows=sample_rows)
        for column in table.columns
    ]
    time_columns = [column["name"] for column in columns if column["inferred_role"] == "time"]
    dimension_columns = [
        column["name"] for column in columns if column["inferred_role"] == "dimension"
    ]
    metric_columns = [column["name"] for column in columns if column["inferred_role"] == "metric"]
    flag_columns = [column["name"] for column in columns if column["inferred_role"] == "flag"]
    period_coverage = infer_period_coverage(table.rows, time_columns)
    grain_candidates = infer_grain_candidates(columns, time_columns, dimension_columns)
    geo_grain = infer_geo_grain(columns)
    business_grain = infer_business_grain(columns)
    join_key_candidates = infer_join_key_candidates(columns)

    quality_warnings = list(table.read_warnings)
    if not time_columns:
        quality_warnings.append("No time column inferred.")
    if time_columns and not any(
        coverage.get("period_count", 0) for coverage in period_coverage.values()
    ):
        quality_warnings.append("Time column exists but sampled values could not be parsed.")
    for column in columns:
        if column["non_null_rate"] < 0.5:
            quality_warnings.append(f"Column '{column['name']}' has high missing rate.")
    if not metric_columns:
        quality_warnings.append("No metric column inferred.")
    if _has_mixed_geo_levels(columns):
        quality_warnings.append("Multiple geo hierarchy levels appear; verify aggregation grain.")

    return {
        "table_id": table.table_id,
        "file_path": table.file_path,
        "file_type": table.file_type,
        "sheet_name": table.sheet_name,
        "n_rows": table.n_rows,
        "n_cols": len(table.columns),
        "columns": columns,
        "time_columns": time_columns,
        "dimension_columns": dimension_columns,
        "metric_columns": metric_columns,
        "flag_columns": flag_columns,
        "grain_candidates": grain_candidates,
        "period_coverage": period_coverage,
        "geo_grain": geo_grain,
        "business_grain": business_grain,
        "join_key_candidates": join_key_candidates,
        "quality_warnings": quality_warnings,
        "description": _describe_table(
            table.table_id,
            geo_grain,
            business_grain,
            time_columns,
            metric_columns,
        ),
    }


def _describe_table(
    table_id: str,
    geo_grain: str,
    business_grain: list[str],
    time_columns: list[str],
    metric_columns: list[str],
) -> str:
    business = ", ".join(business_grain) if business_grain else "none"
    time = ", ".join(time_columns) if time_columns else "none"
    return (
        f"{table_id}: geo_grain={geo_grain}, business_grain={business}, "
        f"time_columns={time}, metric_count={len(metric_columns)}"
    )


def _has_mixed_geo_levels(columns: list[dict[str, Any]]) -> bool:
    geo_keys = {
        canonical_dimension_key(column["name"])
        for column in columns
        if column.get("inferred_role") == "dimension"
    } & {"province", "city", "district"}
    return len(geo_keys) >= 2


def _warnings_for_table(item: dict[str, Any]) -> list[dict[str, Any]]:
    warnings = []
    for message in item.get("quality_warnings", []):
        if message.startswith("No time column"):
            category = "missing_time_column"
            level = "warning"
        elif "could not be parsed" in message:
            category = "unparseable_time_format"
            level = "warning"
        elif "missing rate" in message:
            category = "high_missing_rate"
            level = "warning"
        elif "Multiple geo" in message:
            category = "mixed_geo_levels"
            level = "warning"
        elif "No metric" in message:
            category = "missing_metric_column"
            level = "info"
        elif "Duplicate column" in message:
            category = "duplicate_column_name"
            level = "warning"
        else:
            category = "table_quality"
            level = "warning"
        warnings.append(
            {
                "level": level,
                "category": category,
                "table_id": item["table_id"],
                "file_path": item["file_path"],
                "message": message,
            }
        )
    return warnings


def _global_warnings(
    metadata_items: list[dict[str, Any]], metric_index: dict[str, Any]
) -> list[dict[str, Any]]:
    warnings = []
    dtype_by_name: dict[str, set[str]] = {}
    for item in metadata_items:
        for column in item.get("columns", []):
            dtype_by_name.setdefault(column["normalized_name"], set()).add(column["dtype"])
    for normalized_name, dtypes in sorted(dtype_by_name.items()):
        if len(dtypes) > 1:
            warnings.append(
                {
                    "level": "warning",
                    "category": "same_name_dtype_conflict",
                    "message": f"Column '{normalized_name}' has multiple inferred dtypes: {sorted(dtypes)}.",
                }
            )

    for metric_name, entry in metric_index.items():
        units = {
            row.get("unit_candidate")
            for row in entry.get("tables", [])
            if row.get("unit_candidate") is not None
        }
        if len(units) > 1:
            warnings.append(
                {
                    "level": "warning",
                    "category": "metric_unit_inconsistency",
                    "message": f"Metric '{metric_name}' has multiple unit candidates: {sorted(units)}.",
                }
            )
        grain_signatures = {
            tuple(canonical_dimension_key(column) for column in row.get("grain", []))
            for row in entry.get("tables", [])
        }
        if len(grain_signatures) > 1:
            warnings.append(
                {
                    "level": "warning",
                    "category": "same_metric_multiple_grains",
                    "message": f"Metric '{metric_name}' appears at multiple grains.",
                }
            )

    metric_aliases: dict[str, set[str]] = {}
    for item in metadata_items:
        for column in item.get("columns", []):
            if column.get("inferred_role") == "metric":
                metric_aliases.setdefault(canonical_metric_name(column["name"]), set()).add(
                    column["normalized_name"]
                )
    for metric_name, aliases in metric_aliases.items():
        if len(aliases) >= 3:
            warnings.append(
                {
                    "level": "info",
                    "category": "same_metric_multiple_aliases",
                    "message": f"Metric '{metric_name}' has multiple aliases; verify business definition.",
                }
            )
    return warnings


def _dedupe_warnings(warnings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    result = []
    for warning in warnings:
        key = (
            warning.get("level"),
            warning.get("category"),
            warning.get("table_id"),
            warning.get("file_path"),
            warning.get("message"),
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(warning)
    return result


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False, sort_keys=True) for row in rows) + ("\n" if rows else ""),
        encoding="utf-8",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Profile telecom business tables into metadata graph artifacts.")
    parser.add_argument(
        "--data-root",
        required=True,
        nargs="+",
        help="One or more directories containing CSV/XLSX/Parquet/JSON tables.",
    )
    parser.add_argument("--output-dir", required=True, help="Directory for profile artifacts.")
    parser.add_argument("--sample-rows", type=int, default=5, help="Masked sample values per column.")
    parser.add_argument("--max-files", type=int, default=1000, help="Maximum table files to scan.")
    parser.add_argument(
        "--scan-rows",
        type=int,
        default=5000,
        help="Rows sampled per table for inference; CSV readers still count rows by streaming.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    summary = run_profile(
        data_root=args.data_root,
        output_dir=args.output_dir,
        sample_rows=args.sample_rows,
        max_files=args.max_files,
        scan_rows=args.scan_rows,
    )
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
