from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import math
import re
from typing import Any


TIME_TOKENS = [
    "日期",
    "月份",
    "账期",
    "统计月",
    "时间",
    "年份",
    "period",
    "month",
    "date",
    "time",
    "year_month",
    "yyyymm",
]

GEO_TOKENS = [
    "省",
    "省份",
    "省公司",
    "地市",
    "城市",
    "市",
    "区县",
    "区",
    "region",
    "province",
    "city",
    "district",
    "county",
]

BUSINESS_TOKENS = [
    "业务",
    "业务线",
    "产品",
    "渠道",
    "套餐",
    "客户类型",
    "service",
    "business",
    "product",
    "channel",
    "package",
    "plan",
    "customer_type",
]

METRIC_TOKENS = [
    "收入",
    "营收",
    "出账",
    "arpu",
    "用户数",
    "用户",
    "净增",
    "流失",
    "同比",
    "环比",
    "增长率",
    "占比",
    "完成率",
    "预算",
    "目标",
    "revenue",
    "income",
    "users",
    "subscriber",
    "net_add",
    "churn",
    "growth",
    "rate",
    "ratio",
    "budget",
    "target",
]

CUMULATIVE_TOKENS = ["累计", "年累计", "截至", "ytd", "cum", "cumulative"]
MONTHLY_TOKENS = ["当月", "本月", "monthly", "current_month"]
YOY_MOM_TOKENS = ["同比", "环比", "yoy", "mom", "year_on_year", "month_on_month"]
FLAG_TOKENS = [
    "覆盖率",
    "完整率",
    "缺失",
    "有效",
    "coverage",
    "complete",
    "valid",
    "quality",
    "flag",
]
RATE_TOKENS = ["率", "ratio", "rate", "占比", "同比", "环比", "growth", "coverage", "%"]
AMOUNT_TOKENS = ["收入", "营收", "出账", "arpu", "预算", "目标", "revenue", "income", "amount"]


def normalize_name(name: str) -> str:
    text = str(name or "").strip().lower()
    text = text.replace("（", "(").replace("）", ")")
    text = re.sub(r"[\s\-\/]+", "_", text)
    text = re.sub(r"[^\w\u4e00-\u9fff%]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or "unnamed"


def contains_any(text: str, tokens: list[str]) -> bool:
    haystack = normalize_name(text)
    return any(normalize_name(token) in haystack for token in tokens)


def parse_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value).strip()
    if not raw:
        return None
    cleaned = raw.replace(",", "").replace("%", "")
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return None
    if "%" in raw:
        number = number / Decimal("100")
    return float(number)


def parse_period_value(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    if not raw:
        return None

    matchers = [
        (r"^(\d{4})[-/年](\d{1,2})(?:[-/月](\d{1,2})日?)?$", True),
        (r"^(\d{4})(\d{2})(\d{2})$", True),
        (r"^(\d{4})(\d{2})$", False),
        (r"^(\d{4})$", False),
    ]
    for pattern, may_have_day in matchers:
        match = re.match(pattern, raw)
        if not match:
            continue
        year = int(match.group(1))
        month = int(match.group(2)) if len(match.groups()) >= 2 and match.group(2) else 1
        day = 1
        if may_have_day and len(match.groups()) >= 3 and match.group(3):
            day = int(match.group(3))
        try:
            return date(year, month, day)
        except ValueError:
            return None

    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m", "%Y/%m"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def mask_value(value: Any) -> str:
    if value is None:
        return "<null>"
    if isinstance(value, bool):
        return "<bool>"
    if parse_number(value) is not None:
        return "<number>"
    period = parse_period_value(value)
    if period is not None:
        return period.isoformat()[:7]
    text = re.sub(r"\s+", " ", str(value).strip())
    if not text:
        return "<empty>"
    if len(text) == 1:
        return "*"
    if len(text) == 2:
        return text[0] + "*"
    return f"{text[:2]}...({len(text)})"


def infer_dtype(values: list[Any]) -> str:
    non_null = [value for value in values if value not in (None, "")]
    if not non_null:
        return "empty"
    if all(isinstance(value, bool) for value in non_null):
        return "bool"

    numeric_count = sum(parse_number(value) is not None for value in non_null)
    period_count = sum(parse_period_value(value) is not None for value in non_null)
    if numeric_count == len(non_null):
        if all(float(parse_number(value)).is_integer() for value in non_null):
            return "integer"
        return "float"
    if period_count / len(non_null) >= 0.8:
        return "date"
    if numeric_count / len(non_null) >= 0.8:
        return "mixed_numeric"
    return "string"


def infer_unit_candidate(name: str) -> str | None:
    normalized = normalize_name(name)
    if "亿元" in normalized:
        return "亿元"
    if "万元" in normalized:
        return "万元"
    if "千元" in normalized:
        return "千元"
    if "元" in normalized:
        return "元"
    if "%" in normalized or contains_any(normalized, RATE_TOKENS):
        return "rate"
    if "户" in normalized or "人" in normalized or "users" in normalized:
        return "count"
    if "arpu" in normalized:
        return "元/户"
    if contains_any(normalized, AMOUNT_TOKENS):
        return "amount"
    return None


def canonical_dimension_key(name: str) -> str:
    normalized = normalize_name(name)
    if contains_any(normalized, TIME_TOKENS):
        return "period"
    if "区县" in normalized or "district" in normalized or "county" in normalized:
        return "district"
    if "地市" in normalized or "城市" in normalized or normalized in {"市", "city"}:
        return "city"
    if "省" in normalized or "province" in normalized or "region" in normalized:
        return "province"
    if "业务线" in normalized or "business_line" in normalized or "service" in normalized:
        return "business_line"
    if "业务" in normalized or "business" in normalized:
        return "business_line"
    if "产品" in normalized or "product" in normalized:
        return "product"
    if "套餐" in normalized or "package" in normalized or "plan" in normalized:
        return "package"
    if "子渠道" in normalized or "sub_channel" in normalized:
        return "sub_channel"
    if "渠道" in normalized or "channel" in normalized:
        return "channel"
    if "客户类型" in normalized or "customer_type" in normalized:
        return "customer_type"
    return normalized


def infer_column_profile(name: str, values: list[Any], sample_rows: int = 5) -> dict[str, Any]:
    dtype = infer_dtype(values)
    non_null_values = [value for value in values if value not in (None, "")]
    non_null_rate = len(non_null_values) / len(values) if values else 0.0
    unique_values = {str(value) for value in non_null_values}

    normalized = normalize_name(name)
    is_rate = contains_any(normalized, RATE_TOKENS)
    is_amount = contains_any(normalized, AMOUNT_TOKENS) and not is_rate
    is_cumulative = contains_any(normalized, CUMULATIVE_TOKENS)
    is_yoy_mom = contains_any(normalized, YOY_MOM_TOKENS)
    unit = infer_unit_candidate(name)

    if contains_any(normalized, TIME_TOKENS) or dtype == "date":
        role = "time"
    elif contains_any(normalized, FLAG_TOKENS) or dtype == "bool":
        role = "flag"
    elif contains_any(normalized, METRIC_TOKENS) or (
        dtype in {"integer", "float", "mixed_numeric"} and not contains_any(normalized, GEO_TOKENS)
    ):
        role = "metric"
    elif contains_any(normalized, GEO_TOKENS) or contains_any(normalized, BUSINESS_TOKENS):
        role = "dimension"
    elif dtype == "string" and len(unique_values) <= max(20, len(non_null_values) // 2 + 1):
        role = "dimension"
    elif dtype == "string":
        role = "text"
    else:
        role = "unknown"

    numbers = [parse_number(value) for value in non_null_values]
    numbers = [number for number in numbers if number is not None]
    numeric_summary = None
    if numbers and role == "metric":
        numeric_summary = {
            "min_approx": safe_number_label(min(numbers)),
            "max_approx": safe_number_label(max(numbers)),
            "non_null_count": len(numbers),
        }

    masked_samples: list[str] = []
    for value in non_null_values:
        masked = mask_value(value)
        if masked not in masked_samples:
            masked_samples.append(masked)
        if len(masked_samples) >= sample_rows:
            break

    return {
        "name": str(name),
        "normalized_name": normalized,
        "semantic_key": canonical_dimension_key(name) if role in {"time", "dimension", "flag"} else None,
        "inferred_role": role,
        "dtype": dtype,
        "non_null_rate": round(non_null_rate, 4),
        "unique_count": len(unique_values),
        "sample_values_masked": masked_samples,
        "unit_candidate": unit,
        "is_rate_candidate": bool(is_rate),
        "is_amount_candidate": bool(is_amount),
        "is_cumulative_candidate": bool(is_cumulative),
        "is_yoy_mom_candidate": bool(is_yoy_mom),
        "is_monthly_candidate": bool(contains_any(normalized, MONTHLY_TOKENS)),
        "numeric_summary": numeric_summary,
    }


def safe_number_label(value: float) -> str:
    if value == 0:
        return "0"
    if not math.isfinite(value):
        return "<non_finite>"
    return f"{value:.2g}"
