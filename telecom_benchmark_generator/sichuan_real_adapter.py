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
    "finance_metric_observations",
}

PSEUDONYM_PROVINCES = ["示例东省", "示例西省", "示例北省", "示例南省"]
PSEUDONYM_CITY_PREFIX = "示例市"
PSEUDONYM_DISTRICT_PREFIX = "示例区县"
YEAR_MONTH_RE = re.compile(r"(20\d{2})年0?(\d{1,2})月")
YEAR_ONLY_RE = re.compile(r"20\d{2}年")
COMPACT_PERIOD_RE = re.compile(r"(20\d{2})([01]\d)")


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
    observations, coverage = _extract_finance_observations(profiles, Path(data_root))
    if observations.empty:
        return None

    out = Path(output_dir)
    tables_dir = out / "tables"
    adapted_profile_dir = out / "profile"
    tables_dir.mkdir(parents=True, exist_ok=True)

    observations.to_csv(tables_dir / "finance_metric_observations.csv", index=False)
    coverage.to_csv(tables_dir / "source_family_coverage.csv", index=False)

    run_profile(data_root=tables_dir, output_dir=adapted_profile_dir, sample_rows=5, scan_rows=10000)
    (tables_dir / "adapter_manifest.json").write_text(
        json.dumps(
            {
                "adapter": "sichuan_real_finance",
                "source_profile": str(profile_path),
                "raw_derived_tables": [
                    "finance_metric_observations.csv",
                    "source_family_coverage.csv",
                ],
                "notes": [
                    "Sichuan real generation uses finance_metric_observations directly.",
                    "No legacy province/channel/network staging views are generated for this adapter.",
                ],
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )

    report_path = out / "adapter_report.md"
    report_path.write_text(
        _adapter_report(
            source_profile=profile_path,
            observations=observations,
            coverage=coverage,
        ),
        encoding="utf-8",
    )
    return AdapterResult(
        adapted=True,
        data_root=tables_dir,
        profile_dir=adapted_profile_dir,
        report_path=report_path,
        row_count=len(observations),
    )


def _load_metadata(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _extract_finance_observations(
    profiles: list[dict[str, Any]],
    data_root: Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    entity_maps: dict[str, dict[str, str]] = {"province": {}, "city": {}, "district": {}, "unknown": {}}

    for profile in sorted(profiles, key=_profile_priority):
        source_family = _source_family(profile["file_path"])
        entity_level = _entity_level(profile["file_path"])
        table_rows = _read_profile_rows(profile, data_root)
        if not table_rows:
            coverage_rows.append(_coverage_row(profile, source_family, entity_level, "unreadable", 0, 0, 0, 0))
            continue
        entity_column = _choose_entity_column(profile, table_rows)
        if entity_column is None:
            coverage_rows.append(_coverage_row(profile, source_family, entity_level, "missing_entity", len(table_rows), 0, 0, 0))
            continue

        observed_before = len(rows)
        entity_values: set[str] = set()
        periods: set[str] = set()
        metric_names: set[str] = set()
        for row_index, raw_row in enumerate(table_rows, start=1):
            raw_entity = _clean_entity(raw_row.get(entity_column))
            if raw_entity is None:
                continue
            entity = _entity_alias(entity_maps.setdefault(entity_level, {}), raw_entity, entity_level)
            entity_values.add(entity)
            for column in _metric_candidate_columns(profile, raw_row, entity_column):
                value = raw_row.get(column)
                if _is_dimension_column(column, entity_column, profile):
                    continue
                number = parse_number(value)
                if number is None:
                    continue
                period = _period_from_column_or_file(column, profile["file_path"])
                metric_name = _metric_name(column)
                metric_category = _metric_category(column, source_family)
                metric_names.add(metric_name)
                if period:
                    periods.add(period)
                rows.append(
                    {
                        "period": period,
                        "entity_level": entity_level,
                        "entity": entity,
                        "metric_name": metric_name,
                        "metric_category": metric_category,
                        "value": round(float(number), 10),
                        "unit": _unit_for_metric(column),
                        "source_family": source_family,
                        "source_table_id": profile.get("table_id"),
                        "source_sheet": profile.get("sheet_name") or "",
                        "source_column": column,
                        "source_row_index": row_index,
                        "derivation": "raw",
                    }
                )
        observed = len(rows) - observed_before
        status = "included" if observed else "no_numeric_observations"
        coverage_rows.append(
            _coverage_row(
                profile,
                source_family,
                entity_level,
                status,
                len(table_rows),
                observed,
                len(entity_values),
                len(periods),
                metric_count=len(metric_names),
            )
        )

    observations = pd.DataFrame(rows)
    if not observations.empty:
        observations = observations.sort_values(
            ["source_family", "period", "entity_level", "entity", "metric_category", "metric_name"],
            kind="stable",
        ).reset_index(drop=True)
    coverage = pd.DataFrame(coverage_rows)
    if not coverage.empty:
        coverage = coverage.sort_values(["source_family", "source_file", "source_sheet"], kind="stable").reset_index(drop=True)
    return observations, coverage


def _coverage_row(
    profile: dict[str, Any],
    source_family: str,
    entity_level: str,
    status: str,
    source_rows: int,
    observation_rows: int,
    entity_count: int,
    period_count: int,
    *,
    metric_count: int = 0,
) -> dict[str, Any]:
    return {
        "source_family": source_family,
        "source_file": Path(str(profile.get("file_path", ""))).name,
        "source_table_id": profile.get("table_id"),
        "source_sheet": profile.get("sheet_name") or "",
        "entity_level": entity_level,
        "status": status,
        "source_rows_read": source_rows,
        "observation_rows": observation_rows,
        "entity_count": entity_count,
        "period_count": period_count,
        "metric_count": metric_count,
    }


def _profile_priority(profile: dict[str, Any]) -> tuple[int, str]:
    path = str(profile.get("file_path", ""))
    standardized = 0 if "standardized_final" in path else 1
    province = 0 if profile.get("geo_grain") == "province" else 1
    return (standardized, province, path)


def _source_family(file_path: str) -> str:
    stem = Path(file_path).stem
    return re.sub(r"[_-]?20\d{4}$", "", stem)


def _entity_level(file_path: str) -> str:
    text = str(file_path)
    if "区县数据" in text:
        return "district"
    if "市州数据" in text:
        return "city"
    if "全国各省份" in text:
        return "province"
    return "unknown"


def _choose_entity_column(profile: dict[str, Any], rows: list[dict[str, Any]]) -> str | None:
    if not rows:
        return None
    columns = list(rows[0])
    dimension_columns = _dimension_column_names(profile)
    preferred_tokens = ["单位", "区域"]
    for token in preferred_tokens:
        candidates = [
            column
            for column in columns
            if column in dimension_columns
            and token in column
            and "编码" not in column
            and not column.startswith("序号")
        ]
        if candidates:
            return candidates[-1] if token == "区域" else candidates[0]
    for token in preferred_tokens:
        candidates = [
            column
            for column in columns
            if token in column and "编码" not in column and not column.startswith("序号")
            and not _looks_like_metric_column_name(column)
        ]
        if candidates:
            return candidates[-1] if token == "区域" else candidates[0]
    return _choose_region_column(profile, rows)


def _dimension_column_names(profile: dict[str, Any]) -> set[str]:
    names = {str(value) for value in profile.get("dimension_columns", [])}
    for item in profile.get("columns", []):
        if item.get("inferred_role") == "dimension":
            names.add(str(item.get("name")))
    return names


def _looks_like_metric_column_name(column: str) -> bool:
    metric_tokens = [
        "金额",
        "同比",
        "环比",
        "占比",
        "占收比",
        "收入",
        "欠费",
        "应收",
        "现金",
        "回收",
        "余额",
        "排名",
        "%",
    ]
    return any(token in str(column) for token in metric_tokens)


def _clean_entity(value: Any) -> str | None:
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


def _entity_alias(entity_map: dict[str, str], raw_entity: str, entity_level: str) -> str:
    if raw_entity in entity_map:
        return entity_map[raw_entity]
    index = len(entity_map)
    if entity_level == "province":
        alias = PSEUDONYM_PROVINCES[index] if index < len(PSEUDONYM_PROVINCES) else f"示例省{index + 1:02d}"
    elif entity_level == "city":
        alias = f"{PSEUDONYM_CITY_PREFIX}{index + 1:02d}"
    elif entity_level == "district":
        alias = f"{PSEUDONYM_DISTRICT_PREFIX}{index + 1:03d}"
    else:
        alias = f"示例实体{index + 1:03d}"
    entity_map[raw_entity] = alias
    return alias


def _metric_candidate_columns(
    profile: dict[str, Any],
    raw_row: dict[str, Any],
    entity_column: str,
) -> list[str]:
    profiled = {
        str(column)
        for column in [*profile.get("metric_columns", []), *profile.get("flag_columns", [])]
        if column not in (None, "")
    }
    if profiled:
        exact = [column for column in raw_row if str(column) in profiled]
        if exact:
            return exact
    return [
        column
        for column in raw_row
        if not _is_dimension_column(str(column), entity_column, profile)
    ]


def _is_dimension_column(column: str, entity_column: str, profile: dict[str, Any] | None = None) -> bool:
    if column == entity_column:
        return True
    normalized = str(column)
    if profile is not None:
        dimension_columns = {str(value) for value in profile.get("dimension_columns", [])}
        if normalized in dimension_columns:
            return True
        for item in profile.get("columns", []):
            if item.get("name") == normalized and item.get("inferred_role") == "dimension":
                return True
    dimension_tokens = [
        "编码",
        "代码",
        "编号",
        "标识",
        "号码",
        "客户名称",
        "客户类型",
        "产品名称",
        "账户名称",
        "合同",
        "地市",
        "区县",
        "分公司",
        "账期",
    ]
    return (
        normalized.startswith("序号")
        or "编码" in normalized
        or normalized.startswith("unnamed")
        or normalized in {"单位", "区域"}
        or normalized.endswith("__单位")
        or any(token in normalized for token in dimension_tokens)
    )


def _period_from_column_or_file(column: str, file_path: str) -> str:
    match = YEAR_MONTH_RE.search(column)
    if match:
        year = int(match.group(1))
        month = int(match.group(2))
        if 1 <= month <= 12:
            return f"{year:04d}-{month:02d}"
    match = COMPACT_PERIOD_RE.search(column)
    if match:
        month = int(match.group(2))
        if 1 <= month <= 12:
            return f"{int(match.group(1)):04d}-{month:02d}"
    match = COMPACT_PERIOD_RE.search(Path(file_path).stem)
    if match:
        month = int(match.group(2))
        if 1 <= month <= 12:
            return f"{int(match.group(1)):04d}-{month:02d}"
    return ""


def _metric_name(column: str) -> str:
    name = str(column)
    name = YEAR_MONTH_RE.sub("", name)
    name = YEAR_ONLY_RE.sub("", name)
    name = COMPACT_PERIOD_RE.sub("", name)
    name = re.sub(r"__\*+$", "", name)
    name = re.sub(r"_\d+$", "", name)
    name = name.replace("\n", "_")
    name = re.sub(r"_+", "_", name).strip("_")
    return name or str(column)


def _metric_category(column: str, source_family: str) -> str:
    column_text = str(column)
    family_text = str(source_family)
    if "排名" in column_text:
        return "rank"
    if "收现率" in column_text:
        return "cash_collection_rate"
    if "营业现金比率" in column_text or "现金比率" in column_text:
        return "cash_ratio"
    if "现金流" in column_text or "现金净流量" in column_text:
        return "cash_flow"
    if "保证金" in column_text:
        return "deposit_recovery"
    if "欠费" in column_text:
        return "arrears"
    if "长账" in column_text or "一年以上" in column_text or "账龄" in column_text:
        return "aged_receivable"
    if "应收" in column_text or "预收" in column_text:
        return "receivable"
    if "收入" in column_text or "营收" in column_text:
        return "revenue"
    if "回收率" in column_text or "回款" in column_text:
        return "recovery"
    if "公有池" in column_text or "私有池" in column_text or "未认领" in column_text:
        return "pool_funds"
    if "同比" in column_text or "环比" in column_text or "增幅" in column_text or "变动" in column_text:
        return "growth_rate"
    if "收现率" in family_text:
        return "cash_collection_rate"
    if "营业现金比率" in family_text:
        return "cash_ratio"
    if "保证金" in family_text:
        return "deposit_recovery"
    if "欠费" in family_text:
        return "arrears"
    if "长账" in family_text or "账龄" in family_text:
        return "aged_receivable"
    if "应收" in family_text:
        return "receivable"
    if "收入" in family_text or "营收" in family_text:
        return "revenue"
    if "公有池" in family_text or "私有池" in family_text or "未认领" in family_text:
        return "pool_funds"
    return "other_finance_metric"


def _unit_for_metric(column: str) -> str:
    text = str(column)
    if "万元" in text:
        return "万元"
    if "亿元" in text:
        return "亿元"

    parts = [part for part in re.split(r"__|_", text) if part]
    leaf = parts[-1] if parts else text
    amount_tokens = ["金额", "收入", "应收", "欠费", "现金流入", "现金净流量", "余额", "未回收", "待回收"]
    ratio_tokens = ["%", "率", "占比", "占收比", "同比", "环比", "增幅", "变动", "PP"]
    if any(token in leaf for token in ratio_tokens):
        return "ratio"
    if any(token in leaf for token in amount_tokens):
        return "amount"
    if any(token in text for token in amount_tokens):
        return "amount"
    if any(token in text for token in ratio_tokens):
        return "ratio"
    if "排名" in text:
        return "rank"
    return "unknown"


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


def _adapter_report(
    *,
    source_profile: Path,
    observations: pd.DataFrame,
    coverage: pd.DataFrame,
) -> str:
    periods = sorted(str(period) for period in observations["period"].dropna().unique() if str(period))
    categories = sorted(str(value) for value in observations["metric_category"].dropna().unique())
    entity_levels = (
        observations.groupby("entity_level", dropna=False)["entity"].nunique().sort_values(ascending=False).to_dict()
        if not observations.empty
        else {}
    )
    status_counts = coverage["status"].value_counts().to_dict() if not coverage.empty else {}
    family_summary = []
    if not coverage.empty:
        grouped = (
            coverage.groupby("source_family", dropna=False)
            .agg(
                profiles=("source_table_id", "count"),
                included=("status", lambda values: int((values == "included").sum())),
                observations=("observation_rows", "sum"),
                entities=("entity_count", "max"),
                periods=("period_count", "max"),
                metrics=("metric_count", "max"),
            )
            .sort_values("observations", ascending=False)
        )
        for source_family, row in grouped.head(20).iterrows():
            family_summary.append(
                f"| `{source_family}` | {int(row['profiles'])} | {int(row['included'])} | "
                f"{int(row['observations'])} | {int(row['entities'])} | {int(row['periods'])} | {int(row['metrics'])} |"
            )
    family_table = [
        "| source_family | profiles | included | observation_rows | max_entities | max_periods | max_metrics |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        *family_summary,
    ]
    return "\n".join(
        [
            "# Sichuan Real Profile Adapter Report",
            "",
            f"- source profile: {source_profile}",
            f"- source profile entries: {len(coverage)}",
            f"- included profile entries: {status_counts.get('included', 0)}",
            f"- raw observation rows: {len(observations)}",
            f"- source rows read: {int(coverage['source_rows_read'].sum()) if not coverage.empty else 0}",
            f"- periods: {periods[0]}..{periods[-1]}" if periods else "- periods: none",
            f"- metric categories: {', '.join(categories)}" if categories else "- metric categories: none",
            f"- entity levels: {json.dumps(entity_levels, ensure_ascii=False, sort_keys=True)}",
            f"- skipped/unusable profile statuses: {json.dumps({k: v for k, v in status_counts.items() if k != 'included'}, ensure_ascii=False, sort_keys=True)}",
            "",
            "## Source Family Coverage",
            "",
            *family_table,
            "",
            "## Output Semantics",
            "",
            "- `finance_metric_observations.csv`: raw numeric observations unfolded from profiler metadata and source tables.",
            "- `source_family_coverage.csv`: per profile-entry audit trail with read/inclusion status.",
            "- The Sichuan real generator reads these observation/audit tables directly.",
            "- No legacy province/channel/network compatibility staging views are generated for this adapter.",
            "",
            "Original business files are not modified. Reports intentionally include schema/count coverage only, not raw business data dumps.",
        ]
    )
