from __future__ import annotations

from pathlib import Path
from typing import Any
import json

import pandas as pd


PROVINCES = ["示例东省", "示例西省", "示例北省", "示例南省"]
BUSINESS_LINES = ["移动业务", "宽带业务", "政企业务"]
CHANNELS = ["线上", "营业厅", "政企直销"]
CITY_BY_PROVINCE = {
    "示例东省": ["示例东港市", "示例东山市"],
    "示例西省": ["示例西宁市", "示例西川市"],
    "示例北省": ["示例北城市", "示例北原市"],
    "示例南省": ["示例南湾市", "示例南江市"],
}


def write_synthetic_telecom_fixture(data_root: str | Path) -> dict[str, Path]:
    root = Path(data_root)
    root.mkdir(parents=True, exist_ok=True)
    province = _province_monthly_revenue()
    channel = _channel_business_revenue(province)
    summary = _province_summary_revenue(channel)
    city = _city_monthly_revenue(province)
    slo = _network_slo_monthly()
    users = _city_channel_users(city)
    catalog = _product_catalog()

    paths = {
        "province_monthly_revenue": root / "province_monthly_revenue.csv",
        "channel_business_revenue": root / "channel_business_revenue.csv",
        "province_summary_revenue": root / "province_summary_revenue.csv",
        "city_monthly_revenue": root / "city_monthly_revenue.csv",
        "network_slo_monthly": root / "network_slo_monthly.csv",
        "city_channel_users": root / "city_channel_users.jsonl",
        "product_catalog": root / "product_catalog.csv",
    }
    province.to_csv(paths["province_monthly_revenue"], index=False)
    channel.to_csv(paths["channel_business_revenue"], index=False)
    summary.to_csv(paths["province_summary_revenue"], index=False)
    city.to_csv(paths["city_monthly_revenue"], index=False)
    slo.to_csv(paths["network_slo_monthly"], index=False)
    catalog.to_csv(paths["product_catalog"], index=False)
    paths["city_channel_users"].write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in users.to_dict(orient="records")),
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "Synthetic telecom-like benchmark fixture. Values are fabricated for smoke tests.\n",
        encoding="utf-8",
    )
    return paths


def _months() -> list[str]:
    return [str(period) for period in pd.period_range("2024-01", "2025-06", freq="M")]


def _province_monthly_revenue() -> pd.DataFrame:
    base_by_province = {
        "示例东省": 1120.0,
        "示例西省": 940.0,
        "示例北省": 830.0,
        "示例南省": 760.0,
    }
    line_factor = {"移动业务": 1.0, "宽带业务": 0.58, "政企业务": 0.38}
    rows: list[dict[str, Any]] = []
    monthly_values: dict[tuple[int, str, str], float] = {}

    for period in _months():
        year = int(period[:4])
        month = int(period[5:7])
        for province in PROVINCES:
            for line in BUSINESS_LINES:
                if period == "2024-05" and province == "示例北省" and line == "政企业务":
                    continue
                base = base_by_province[province] * line_factor[line]
                season = 1.0 + (month - 1) * 0.012
                if year == 2024:
                    revenue = base * season
                else:
                    growth = _growth_factor(province, line, month)
                    previous = monthly_values.get((2024, province, line, month), base * season)
                    revenue = previous * growth
                monthly_values[(year, province, line, month)] = round(revenue, 4)

    ytd: dict[tuple[int, str, str], float] = {}
    for period in _months():
        year = int(period[:4])
        month = int(period[5:7])
        for province in PROVINCES:
            for line in BUSINESS_LINES:
                key = (year, province, line, month)
                if key not in monthly_values:
                    continue
                ytd_key = (year, province, line)
                ytd[ytd_key] = ytd.get(ytd_key, 0.0) + monthly_values[key]
                users = monthly_values[key] * {"移动业务": 210, "宽带业务": 165, "政企业务": 72}[line]
                coverage = _coverage(period, province, line)
                rows.append(
                    {
                        "period": period,
                        "province": province,
                        "business_line": line,
                        "revenue": round(monthly_values[key], 2),
                        "revenue_ytd": round(ytd[ytd_key], 2),
                        "users": int(users),
                        "arpu": round(monthly_values[key] * 10000 / max(users, 1), 2),
                        "coverage": coverage,
                        "comparable_scope": not (
                            province == "示例北省" and line == "政企业务" and period in {"2025-04", "2025-05", "2025-06"}
                        ),
                    }
                )
    return pd.DataFrame(rows)


def _growth_factor(province: str, line: str, month: int) -> float:
    base = {
        "示例东省": 1.13,
        "示例西省": 1.07,
        "示例北省": 1.03,
        "示例南省": 0.99,
    }[province]
    line_adjust = {"移动业务": 0.01, "宽带业务": 0.0, "政企业务": -0.015}[line]
    if month == 6:
        return {
            "示例东省": 0.95,
            "示例西省": 0.93,
            "示例北省": 0.97,
            "示例南省": 0.9,
        }[province] + line_adjust / 2
    if province == "示例南省" and month in {2, 3}:
        return 0.94 + line_adjust
    return base + line_adjust + (month % 3) * 0.005


def _coverage(period: str, province: str, line: str) -> float:
    if period in {"2025-03", "2025-04"} and province == "示例南省":
        return 0.91 if line == "政企业务" else 0.94
    if period == "2025-02" and province == "示例西省" and line == "宽带业务":
        return 0.93
    stable = sum(ord(char) for char in f"{period}:{province}:{line}")
    return 0.97 + (stable % 3) * 0.01


def _channel_business_revenue(province: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    shares = {
        "移动业务": {"线上": 0.62, "营业厅": 0.38},
        "宽带业务": {"线上": 0.35, "营业厅": 0.65},
        "政企业务": {"政企直销": 0.82, "线上": 0.18},
    }
    for row in province.to_dict(orient="records"):
        for channel, share in shares[row["business_line"]].items():
            rows.append(
                {
                    "period": row["period"],
                    "province": row["province"],
                    "business_line": row["business_line"],
                    "channel": channel,
                    "revenue": round(row["revenue"] * share, 2),
                    "coverage": row["coverage"],
                }
            )
    return pd.DataFrame(rows)


def _province_summary_revenue(channel: pd.DataFrame) -> pd.DataFrame:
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
            row["summary_revenue"] + adjustments.get((row["period"], row["province"]), 0.0),
            2,
        )
    return summary


def _city_monthly_revenue(province: pd.DataFrame) -> pd.DataFrame:
    prev_lookup = {
        (row["period"], row["province"], row["business_line"]): row["revenue"]
        for row in province.to_dict(orient="records")
    }
    rows: list[dict[str, Any]] = []
    for row in province.to_dict(orient="records"):
        cities = CITY_BY_PROVINCE[row["province"]]
        for city_idx, city in enumerate(cities):
            share = 0.57 if city_idx == 0 else 0.43
            current = row["revenue"] * share
            prev_period = f"{int(row['period'][:4]) - 1}-{row['period'][5:7]}"
            previous = prev_lookup.get((prev_period, row["province"], row["business_line"]))
            if previous is None:
                previous_city = None
            else:
                previous_city = previous * share
            if (
                row["province"] == "示例东省"
                and city == "示例东港市"
                and row["period"] in {"2025-03", "2025-04"}
                and previous_city is not None
            ):
                current = previous_city * (0.9 if row["period"] == "2025-03" else 0.88)
            if (
                row["province"] == "示例东省"
                and city == "示例东山市"
                and row["period"] in {"2025-03", "2025-04"}
            ):
                current = row["revenue"] - rows[-1]["revenue"]
            rows.append(
                {
                    "period": row["period"],
                    "province": row["province"],
                    "city": city,
                    "business_line": row["business_line"],
                    "revenue": round(current, 2),
                    "previous_year_revenue": None if previous_city is None else round(previous_city, 2),
                    "coverage": row["coverage"],
                }
            )
    return pd.DataFrame(rows)


def _network_slo_monthly() -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    threshold = 0.985
    for period in _months():
        month = int(period[5:7])
        for province in PROVINCES:
            value = 0.991 - (month % 4) * 0.001
            if province == "示例东省" and period in {"2025-02", "2025-03", "2025-04"}:
                value = {"2025-02": 0.978, "2025-03": 0.974, "2025-04": 0.981}[period]
            if province == "示例南省" and period in {"2025-05", "2025-06"}:
                value = {"2025-05": 0.982, "2025-06": 0.979}[period]
            rows.append(
                {
                    "period": period,
                    "province": province,
                    "metric": "service_success_rate",
                    "value": round(value, 4),
                    "threshold": threshold,
                    "coverage": 0.98,
                }
            )
    return pd.DataFrame(rows)


def _city_channel_users(city: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for row in city[city["business_line"] == "移动业务"].to_dict(orient="records"):
        for channel in ["线上", "营业厅"]:
            rows.append(
                {
                    "period": row["period"],
                    "province": row["province"],
                    "city": row["city"],
                    "channel": channel,
                    "product": "5G套餐",
                    "users": int(row["revenue"] * (140 if channel == "线上" else 75)),
                    "net_add_users": int(row["revenue"] * (2.2 if channel == "线上" else 1.1)),
                    "mom_rate": 0.01,
                    "valid_flag": True,
                }
            )
    return pd.DataFrame(rows)


def _product_catalog() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"business_line": "移动业务", "product": "5G套餐", "channel": "线上", "sub_channel": "APP"},
            {"business_line": "移动业务", "product": "5G套餐", "channel": "营业厅", "sub_channel": "自营厅"},
            {"business_line": "宽带业务", "product": "千兆宽带", "channel": "营业厅", "sub_channel": "代理厅"},
            {"business_line": "政企业务", "product": "云网融合", "channel": "政企直销", "sub_channel": "客户经理"},
        ]
    )
