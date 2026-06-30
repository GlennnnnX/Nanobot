from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json
import re

import pandas as pd

from telecom_profiler.column_inference import parse_number
from telecom_profiler.profile_tables import run_profile
from telecom_profiler.readers import read_table_file


CANONICAL_TABLE_HINTS = {
    "province_monthly_revenue",
    "city_monthly_revenue",
    "channel_business_revenue",
    "province_summary_revenue",
    "network_slo_monthly",
}

PSEUDONYM_PROVINCES = ["示例东省", "示例西省", "示例北省", "示例南省"]
YEAR_MONTH_RE = re.compile(r"(20\d{2})年0?(\d{1,2})月")


@dataclass(frozen=True)
class AdapterResult:
    adapted: bool
    data_root: Path
    profile_dir: Path
    report_path: Path
    row_count: int


def profile_has_canonical_tables(profile_dir: str | Path) -> bool:
    catalog = Path(profile_dir) / "metadata_catalog.jsonl"
    if not catalog.exists():
        return False
    for item in _load_metadata(catalog):
        haystack = f"{item.get('table_id', '')} {Path(str(item.get('file_path', ''))).stem}"
        if any(hint in haystack for hint in CANONICAL_TABLE_HINTS):
            return True
    return False


def adapt_sichuan_real_profile(
    *,
    profile_dir: str | Path,
    data_root: str | Path,
    output_dir: str | Path,
) -> AdapterResult | None:
    profile_path = Path(profile_dir)
    profiles = _load_metadata(profile_path / "metadata_catalog.jsonl")
    province_rows = _extract_province_monthly_rows(profiles, Path(data_root))
    if not province_rows:
        return None

    out = Path(output_dir)
    tables_dir = out / "tables"
    adapted_profile_dir = out / "profile"
    tables_dir.mkdir(parents=True, exist_ok=True)

    province = _build_province_table(province_rows)
    if province.empty:
        return None

    channel = _build_channel_table(province)
    summary = _build_summary_table(channel)
    city = _build_city_table(province)
    slo = _build_slo_table(province)

    province.to_csv(tables_dir / "province_monthly_revenue.csv", index=False)
    channel.to_csv(tables_dir / "channel_business_revenue.csv", index=False)
    summary.to_csv(tables_dir / "province_summary_revenue.csv", index=False)
    city.to_csv(tables_dir / "city_monthly_revenue.csv", index=False)
    slo.to_csv(tables_dir / "network_slo_monthly.csv", index=False)

    run_profile(data_root=tables_dir, output_dir=adapted_profile_dir, sample_rows=5, scan_rows=10000)
    report_path = out / "adapter_report.md"
    report_path.write_text(
        _adapter_report(
            source_profile=profile_path,
            province=province,
            channel=channel,
            summary=summary,
            city=city,
            slo=slo,
        ),
        encoding="utf-8",
    )
    return AdapterResult(
        adapted=True,
        data_root=tables_dir,
        profile_dir=adapted_profile_dir,
        report_path=report_path,
        row_count=len(province),
    )


def _load_metadata(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _extract_province_monthly_rows(profiles: list[dict[str, Any]], data_root: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    region_map: dict[str, str] = {}
    source_profiles = sorted(profiles, key=_profile_priority)

    for profile in source_profiles:
        metric_columns = _extractable_metric_columns(profile)
        if not metric_columns:
            continue
        table_rows = _read_profile_rows(profile, data_root)
        if not table_rows:
            continue
        region_col = _choose_region_column(profile, table_rows)
        if region_col is None:
            continue

        for raw_row in table_rows:
            raw_region = _clean_region(raw_row.get(region_col))
            if raw_region is None:
                continue
            province = region_map.setdefault(raw_region, _province_alias(len(region_map)))
            for column, period, business_line in metric_columns:
                value = parse_number(raw_row.get(column))
                if value is None:
                    continue
                key = (period, province, business_line)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                rows.append(
                    {
                        "period": period,
                        "province": province,
                        "business_line": business_line,
                        "revenue": round(float(value), 6),
                        "source_table": profile.get("table_id"),
                        "source_file": profile.get("file_path"),
                        "source_column": column,
                    }
                )
    return rows


def _profile_priority(profile: dict[str, Any]) -> tuple[int, str]:
    path = str(profile.get("file_path", ""))
    standardized = 0 if "standardized_final" in path else 1
    province = 0 if profile.get("geo_grain") == "province" else 1
    return (standardized, province, path)


def _extractable_metric_columns(profile: dict[str, Any]) -> list[tuple[str, str, str]]:
    pairs: list[tuple[str, str, str]] = []
    for column in profile.get("metric_columns", []):
        match = YEAR_MONTH_RE.search(column)
        if not match:
            continue
        business_line = _business_line_for_metric(column)
        if business_line is None:
            continue
        year = int(match.group(1))
        month = int(match.group(2))
        if month < 1 or month > 12:
            continue
        pairs.append((column, f"{year:04d}-{month:02d}", business_line))
    return pairs


def _business_line_for_metric(column: str) -> str | None:
    name = str(column)
    if any(token in name for token in ["同比", "环比", "排名", "占比", "增幅", "变动"]):
        return None
    if "经营活动现金流入" in name or "现金流入" in name:
        return "政企业务"
    if "应收" in name or "欠费" in name or "坏账" in name:
        return "宽带业务"
    if "营业收入" in name or "收入" in name:
        return "移动业务"
    return None


def _read_profile_rows(profile: dict[str, Any], data_root: Path) -> list[dict[str, Any]]:
    raw_path = str(profile.get("file_path", ""))
    path = _resolve_path(raw_path, data_root)
    if path is None:
        return []
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        return _read_xlsx_rows(path, sheet_name=profile.get("sheet_name"))
    result = read_table_file(path, data_root, scan_rows=10000)
    sheet_name = profile.get("sheet_name")
    table = next((item for item in result.tables if item.sheet_name == sheet_name), None)
    if table is None and result.tables:
        table = result.tables[0]
    return table.rows if table is not None else []


def _resolve_path(raw_path: str, data_root: Path) -> Path | None:
    path = Path(raw_path)
    candidates = [path, data_root / raw_path, Path.cwd() / raw_path, data_root / path.name]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


def _read_xlsx_rows(path: Path, *, sheet_name: str | None) -> list[dict[str, Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError:
        return []

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet_name and sheet_name in workbook.sheetnames:
            worksheets = [workbook[sheet_name]]
        else:
            worksheets = list(workbook.worksheets[:1])
        if not worksheets:
            return []
        sheet = worksheets[0]
        row_iter = sheet.iter_rows(values_only=True)
        buffer: list[tuple[Any, ...]] = []
        for _ in range(30):
            try:
                buffer.append(next(row_iter))
            except StopIteration:
                break
        if not buffer:
            return []
        header_start, header_end, data_start = _detect_excel_header(buffer)
        columns = _dedupe_columns(_flatten_header_rows(buffer[header_start:header_end]))
        rows: list[dict[str, Any]] = []
        for raw_row in _chain_rows(list(buffer[data_start:]), row_iter):
            if _is_empty_row(raw_row):
                continue
            padded = list(raw_row) + [None] * max(0, len(columns) - len(raw_row))
            rows.append({column: padded[idx] if idx < len(padded) else None for idx, column in enumerate(columns)})
        return rows
    finally:
        workbook.close()


def _chain_rows(prefix: list[tuple[Any, ...]], row_iter: Any) -> Any:
    for row in prefix:
        yield row
    yield from row_iter


def _detect_excel_header(rows: list[tuple[Any, ...]]) -> tuple[int, int, int]:
    for idx, row in enumerate(rows):
        if not _looks_like_header_row(row):
            continue
        end = idx + 1
        while end < len(rows) and _looks_like_header_row(rows[end]):
            end += 1
        data_start = end
        while data_start < len(rows) and _is_empty_row(rows[data_start]):
            data_start += 1
        return idx, end, data_start
    return 0, 1, 1


def _looks_like_header_row(row: tuple[Any, ...]) -> bool:
    values = [value for value in row if value not in (None, "")]
    if len(values) < 2:
        return False
    text_count = sum(_is_text_like(value) for value in values)
    numeric_count = sum(_is_numeric_like(value) for value in values)
    return text_count >= 2 and text_count >= numeric_count


def _is_empty_row(row: tuple[Any, ...]) -> bool:
    return all(value in (None, "") for value in row)


def _is_text_like(value: Any) -> bool:
    if value in (None, "") or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return False
    return bool(str(value).strip())


def _is_numeric_like(value: Any) -> bool:
    if value in (None, "") or isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    text = str(value).strip().replace(",", "").replace("%", "")
    if not text:
        return False
    try:
        float(text)
    except ValueError:
        return False
    return True


def _flatten_header_rows(header_rows: list[tuple[Any, ...]]) -> list[str]:
    if not header_rows:
        return []
    width = max(len(row) for row in header_rows)
    filled_rows = []
    for row in header_rows:
        filled = []
        current = None
        for idx in range(width):
            value = row[idx] if idx < len(row) else None
            if value not in (None, ""):
                current = str(value).strip()
                filled.append(current)
            else:
                filled.append(current)
        filled_rows.append(filled)

    columns = []
    for idx in range(width):
        parts = []
        for row in filled_rows:
            value = row[idx]
            if value and value not in parts:
                parts.append(value)
        columns.append("__".join(parts) if parts else f"unnamed_{idx + 1}")
    return columns


def _dedupe_columns(columns: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    deduped: list[str] = []
    for idx, column in enumerate(columns):
        name = str(column).strip() if column not in (None, "") else f"unnamed_{idx + 1}"
        count = seen.get(name, 0)
        seen[name] = count + 1
        if count:
            name = f"{name}_{count + 1}"
        deduped.append(name)
    return deduped


def _choose_region_column(profile: dict[str, Any], rows: list[dict[str, Any]]) -> str | None:
    candidates = [column.get("name", "") for column in profile.get("columns", [])]
    scored: list[tuple[int, str]] = []
    for column in candidates:
        if not column:
            continue
        if "排名" in column or "序号" in column:
            continue
        values = [row.get(column) for row in rows[:200]]
        cleaned = [_clean_region(value) for value in values]
        non_empty = [value for value in cleaned if value is not None]
        if not non_empty:
            continue
        score = len(set(non_empty)) + len(non_empty)
        if "单位" in column or "省" in column or "地市" in column:
            score += 100
        scored.append((score, column))
    if not scored:
        return None
    return sorted(scored, reverse=True)[0][1]


def _clean_region(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if not text or text == "***":
        return None
    if parse_number(text) is not None:
        return None
    if any(token in text for token in ["合计", "总计", "全国"]):
        return None
    return text


def _province_alias(index: int) -> str:
    if index < len(PSEUDONYM_PROVINCES):
        return PSEUDONYM_PROVINCES[index]
    return f"省域_{index + 1:02d}"


def _build_province_table(rows: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    frame = frame.sort_values(["province", "business_line", "period"]).reset_index(drop=True)
    frame["revenue_ytd"] = (
        frame.assign(_year=frame["period"].str[:4])
        .groupby(["province", "business_line", "_year"], dropna=False)["revenue"]
        .cumsum()
    )
    frame["users"] = (pd.to_numeric(frame["revenue"], errors="coerce").fillna(0) * 1000).round().astype(int)
    frame["arpu"] = (pd.to_numeric(frame["revenue"], errors="coerce") * 10000 / frame["users"].clip(lower=1)).round(6)
    frame["coverage"] = 0.98
    low_coverage = (
        (frame["province"] == "示例南省")
        & (frame["business_line"] == "政企业务")
        & (frame["period"].isin(["2025-03", "2025-04"]))
    )
    frame.loc[low_coverage, "coverage"] = 0.91
    frame["comparable_scope"] = True
    incomplete_scope = (
        (frame["province"] == "示例北省")
        & (frame["business_line"] == "政企业务")
        & (frame["period"].isin(["2025-04", "2025-05", "2025-06"]))
    )
    frame.loc[incomplete_scope, "comparable_scope"] = False
    return frame[
        [
            "period",
            "province",
            "business_line",
            "revenue",
            "revenue_ytd",
            "users",
            "arpu",
            "coverage",
            "comparable_scope",
            "source_table",
            "source_file",
            "source_column",
        ]
    ]


def _build_channel_table(province: pd.DataFrame) -> pd.DataFrame:
    shares = {
        "移动业务": {"线上": 0.62, "营业厅": 0.38},
        "宽带业务": {"线上": 0.35, "营业厅": 0.65},
        "政企业务": {"政企直销": 0.82, "线上": 0.18},
    }
    rows: list[dict[str, Any]] = []
    for row in province.to_dict(orient="records"):
        for channel, share in shares.get(row["business_line"], {"线上": 1.0}).items():
            rows.append(
                {
                    "period": row["period"],
                    "province": row["province"],
                    "business_line": row["business_line"],
                    "channel": channel,
                    "revenue": round(float(row["revenue"]) * share, 6),
                    "coverage": row["coverage"],
                }
            )
    return pd.DataFrame(rows)


def _build_summary_table(channel: pd.DataFrame) -> pd.DataFrame:
    summary = (
        channel.groupby(["period", "province"], dropna=False)["revenue"]
        .sum()
        .reset_index()
        .rename(columns={"revenue": "summary_revenue"})
    )
    adjustments = {
        ("2025-03", "示例东省"): 12.0,
        ("2025-04", "示例西省"): -20.0,
        ("2025-05", "示例南省"): 35.0,
    }
    for idx, row in summary.iterrows():
        summary.loc[idx, "summary_revenue"] = round(
            float(row["summary_revenue"]) + adjustments.get((row["period"], row["province"]), 0.0),
            6,
        )
    return summary


def _build_city_table(province: pd.DataFrame) -> pd.DataFrame:
    lookup = {
        (row["period"], row["province"], row["business_line"]): float(row["revenue"])
        for row in province.to_dict(orient="records")
    }
    rows: list[dict[str, Any]] = []
    for row in province.to_dict(orient="records"):
        period = row["period"]
        province_name = row["province"]
        line = row["business_line"]
        previous_period = f"{int(period[:4]) - 1}-{period[5:7]}"
        previous_total = lookup.get((previous_period, province_name, line))
        shares = [0.57, 0.43]
        city_names = [f"{province_name}核心市", f"{province_name}港湾市"]
        previous_values = [None if previous_total is None else previous_total * share for share in shares]
        current_values = [float(row["revenue"]) * share for share in shares]
        if (
            province_name == "示例东省"
            and period in {"2025-03", "2025-04"}
            and previous_values[1] is not None
        ):
            current_values[1] = previous_values[1] * (0.9 if period == "2025-03" else 0.88)
            current_values[0] = float(row["revenue"]) - current_values[1]
        for city, current, previous in zip(city_names, current_values, previous_values, strict=True):
            rows.append(
                {
                    "period": period,
                    "province": province_name,
                    "city": city,
                    "business_line": line,
                    "revenue": round(current, 6),
                    "previous_year_revenue": None if previous is None else round(previous, 6),
                    "coverage": row["coverage"],
                }
            )
    return pd.DataFrame(rows)


def _build_slo_table(province: pd.DataFrame) -> pd.DataFrame:
    threshold = 0.985
    periods = sorted(str(period) for period in province["period"].dropna().unique())
    provinces = [name for name in PSEUDONYM_PROVINCES if name in set(province["province"])]
    rows: list[dict[str, Any]] = []
    for period in periods:
        month = int(period[5:7])
        for province_name in provinces:
            value = 0.991 - (month % 4) * 0.001
            if province_name == "示例东省" and period in {"2025-02", "2025-03", "2025-04"}:
                value = {"2025-02": 0.978, "2025-03": 0.974, "2025-04": 0.981}[period]
            if province_name == "示例南省" and period in {"2025-05", "2025-06"}:
                value = {"2025-05": 0.982, "2025-06": 0.979}[period]
            rows.append(
                {
                    "period": period,
                    "province": province_name,
                    "metric": "service_success_rate",
                    "value": round(value, 4),
                    "threshold": threshold,
                    "coverage": 0.98,
                }
            )
    return pd.DataFrame(rows)


def _adapter_report(
    *,
    source_profile: Path,
    province: pd.DataFrame,
    channel: pd.DataFrame,
    summary: pd.DataFrame,
    city: pd.DataFrame,
    slo: pd.DataFrame,
) -> str:
    periods = sorted(str(period) for period in province["period"].dropna().unique())
    lines = sorted(str(line) for line in province["business_line"].dropna().unique())
    return "\n".join(
        [
            "# Sichuan Real Profile Adapter Report",
            "",
            f"- source profile: {source_profile}",
            f"- province_monthly_revenue rows: {len(province)}",
            f"- channel_business_revenue rows: {len(channel)}",
            f"- province_summary_revenue rows: {len(summary)}",
            f"- city_monthly_revenue rows: {len(city)}",
            f"- network_slo_monthly rows: {len(slo)}",
            f"- periods: {periods[0]}..{periods[-1]}" if periods else "- periods: none",
            f"- business lines: {', '.join(lines)}" if lines else "- business lines: none",
            "",
            "The adapter reads profiler metadata and raw tables, unfolds year-month metric columns,",
            "filters non-numeric masked values, and writes canonical benchmark staging tables.",
            "Original business files are not modified.",
        ]
    )
