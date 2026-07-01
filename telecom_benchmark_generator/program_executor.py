from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import json
import math

import pandas as pd

from .dsl import (
    abstain_if_missing,
    contribution_to_growth,
    coverage_guard,
    cumulative_to_monthly,
    mom,
    reconcile_total,
    yoy,
)
from .evidence_extractor import build_evidence
from .program_sampler import ProgramSpec
from .table_registry import TableProfile, TableRegistry


@dataclass
class ExecutionResult:
    gold_answer: dict[str, Any]
    gold_evidence: dict[str, Any]
    data_files: list[str]
    execution_log: dict[str, Any]


class ProgramExecutor:
    def __init__(self, registry: TableRegistry):
        self.registry = registry

    def execute(self, spec: ProgramSpec) -> ExecutionResult:
        handler = {
            "A_yoy_contribution_decomposition": self._execute_family_a,
            "B_hierarchical_reversal": self._execute_family_b,
            "C_cumulative_to_monthly_definition_switch": self._execute_family_c,
            "D_multi_table_reconciliation": self._execute_family_d,
            "E_coverage_rule_scope": self._execute_family_e,
            "F_abstention_insufficient_evidence": self._execute_family_f,
            "G_primary_driver_ranking_with_hedge": self._execute_family_g,
            "H_boundary_sustained_incident": self._execute_family_h,
        }[spec.task_family]
        return _clean(handler(spec))

    def gold_program(self, spec: ProgramSpec) -> str:
        return json.dumps(
            {
                "family": spec.task_family,
                "params": spec.params,
                "operations": spec.operations,
            },
            ensure_ascii=False,
            sort_keys=True,
        )

    def _province_table(self) -> tuple[TableProfile, pd.DataFrame, dict[str, str]]:
        profile, frame, columns = self.registry.table_and_columns(
            file_hint="province_monthly_revenue",
            required_semantics=["period", "province", "business_line"],
            metric_hints=["revenue"],
        )
        columns["revenue"] = profile.column_named(["revenue", "收入_万元"]) or columns["metric"]
        columns["revenue_ytd"] = profile.column_named(["revenue_ytd", "累计收入", "累计收入_万元"]) or columns["revenue"]
        columns["coverage"] = profile.semantic_column("coverage") or profile.column_named(["coverage", "覆盖率"])
        columns["comparable_scope"] = profile.column_named(["comparable_scope", "口径可比"])
        return profile, frame, columns

    def _execute_family_a(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self._province_table()
        period = spec.params["period"]
        previous = spec.params["previous_period"]
        line = spec.params["business_line"]
        current = _subset(frame, c, period=period, business_line=line)
        prior = _subset(frame, c, period=previous, business_line=line)
        if c.get("coverage"):
            current = coverage_guard(current, coverage_col=c["coverage"], threshold=0.95)
            prior = coverage_guard(prior, coverage_col=c["coverage"], threshold=0.95)
        current = _comparable(current, c.get("comparable_scope"))
        prior = _comparable(prior, c.get("comparable_scope"))
        current_by = _sum_by(current, c["province"], c["revenue"])
        prior_by = _sum_by(prior, c["province"], c["revenue"])
        contributions = contribution_to_growth(current_by, prior_by)
        positive = [row for row in contributions if row["growth_amount"] > 0]
        if not positive:
            raise ValueError("no positive contribution candidate")
        winner = max(positive, key=lambda row: row["contribution_rate"] or -math.inf)
        answer = {
            "province": winner["group"],
            "current_revenue": winner["current"],
            "previous_revenue": winner["previous"],
            "growth_amount": winner["growth_amount"],
            "national_growth_amount": winner["total_growth_amount"],
            "contribution_rate": winner["contribution_rate"],
        }
        rows = _evidence_rows(
            pd.concat([current, prior]),
            [c["period"], c["province"], c["business_line"], c["revenue"], c.get("coverage"), c.get("comparable_scope")],
            province=winner["group"],
        )
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["business_line"], c["revenue"], c.get("coverage"), c.get("comparable_scope")],
            rows=rows,
            time_windows=[{"current": period, "reference": previous}],
            intermediate_values={"all_contributions": contributions},
            assumptions=["coverage_guard applies because the question explicitly scopes comparable covered provinces."],
        )
        return self._result(answer, evidence, [profile])

    def _execute_family_b(self, spec: ProgramSpec) -> ExecutionResult:
        province_profile, province_frame, pc = self._province_table()
        city_profile, city_frame, cc = self.registry.table_and_columns(
            file_hint="city_monthly_revenue",
            required_semantics=["period", "province", "city", "business_line"],
            metric_hints=["revenue"],
        )
        cc["revenue"] = city_profile.column_named(["revenue", "收入_万元"]) or cc["metric"]
        cc["previous"] = city_profile.column_named(["previous_year_revenue", "去年同期收入"])
        if cc["previous"] is None:
            raise ValueError("city table lacks previous_year_revenue")
        period = spec.params["period"]
        province = spec.params["province"]
        window_periods = _period_window(period, spec.params["min_len"])
        previous = spec.params["previous_period"]

        current_total = _sum_metric(_subset(province_frame, pc, period=period, province=province), pc["revenue"])
        prior_total = _sum_metric(_subset(province_frame, pc, period=previous, province=province), pc["revenue"])
        overall_yoy = yoy(current_total, prior_total)
        if overall_yoy is None or overall_yoy <= 0:
            raise ValueError("province overall yoy is not positive")

        city_slice = city_frame[
            (city_frame[cc["province"]] == province) & (city_frame[cc["period"]].isin(window_periods))
        ].copy()
        city_rollup = (
            city_slice.groupby([cc["period"], cc["city"]], dropna=False)[[cc["revenue"], cc["previous"]]]
            .sum()
            .reset_index()
        )
        city_rollup["growth_amount"] = city_rollup[cc["revenue"]] - city_rollup[cc["previous"]]
        city_rollup["is_negative"] = city_rollup["growth_amount"] < 0
        negative_cities = []
        for city, group in city_rollup.groupby(cc["city"]):
            months = group.sort_values(cc["period"])
            if len(months) >= spec.params["min_len"] and months["is_negative"].all():
                negative_cities.append(
                    {
                        "city": city,
                        "periods": months[cc["period"]].tolist(),
                        "negative_growth": float(months["growth_amount"].sum()),
                    }
                )
        if not negative_cities:
            raise ValueError("no hidden negative city subgroup")
        answer = {
            "province": province,
            "overall_yoy_positive": True,
            "negative_cities": negative_cities,
            "negative_growth_total": sum(item["negative_growth"] for item in negative_cities),
            "overall_yoy_rate": overall_yoy,
        }
        evidence = build_evidence(
            tables=[province_profile.table_id, city_profile.table_id],
            columns=[pc["period"], pc["province"], pc["revenue"], cc["city"], cc["previous"]],
            rows=_evidence_rows(city_rollup, [cc["period"], cc["city"], cc["revenue"], cc["previous"], "growth_amount"]),
            time_windows=[{"current": period, "reference": previous, "window": f"{window_periods[0]}..{window_periods[-1]}"}],
            intermediate_values={"province_current": current_total, "province_previous": prior_total},
            assumptions=["City-level prior-year revenue is used for the drill-down YoY check."],
        )
        return self._result(answer, evidence, [province_profile, city_profile])

    def _execute_family_c(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self._province_table()
        period = spec.params["period"]
        previous = spec.params["previous_period"]
        line = spec.params["business_line"]
        work = frame[frame[c["business_line"]] == line].copy()
        work["_year"] = work[c["period"]].astype(str).str[:4]
        monthly = cumulative_to_monthly(
            work,
            value_col=c["revenue_ytd"],
            time_col=c["period"],
            group_cols=[c["province"], c["business_line"], "_year"],
            output_col="_monthly_revenue",
        )
        current = monthly[monthly[c["period"]] == period]
        prior = monthly[monthly[c["period"]] == previous]
        joined = current[[c["province"], "_monthly_revenue"]].merge(
            prior[[c["province"], "_monthly_revenue"]],
            on=c["province"],
            suffixes=("_current", "_previous"),
        )
        joined["decline_amount"] = joined["_monthly_revenue_current"] - joined["_monthly_revenue_previous"]
        joined["mom_rate"] = joined.apply(
            lambda row: mom(row["_monthly_revenue_current"], row["_monthly_revenue_previous"]),
            axis=1,
        )
        declining = joined[joined["decline_amount"] < 0]
        if declining.empty:
            raise ValueError("no province has month-over-month decline")
        row = declining.sort_values("decline_amount").iloc[0]
        answer = {
            "period": period,
            "province": row[c["province"]],
            "monthly_current": row["_monthly_revenue_current"],
            "monthly_previous": row["_monthly_revenue_previous"],
            "mom_rate": row["mom_rate"],
            "decline_amount": row["decline_amount"],
        }
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["business_line"], c["revenue_ytd"]],
            rows=_evidence_rows(monthly, [c["period"], c["province"], c["business_line"], c["revenue_ytd"], "_monthly_revenue"], province=row[c["province"]]),
            time_windows=[{"current": period, "reference": previous}],
            intermediate_values={"candidate_declines": joined.to_dict(orient="records")},
            assumptions=["Cumulative revenue is reset by calendar year before differencing."],
        )
        return self._result(answer, evidence, [profile])

    def _execute_family_d(self, spec: ProgramSpec) -> ExecutionResult:
        summary_profile, summary, sc = self.registry.table_and_columns(
            file_hint="province_summary_revenue",
            required_semantics=["period", "province"],
            metric_hints=["summary_revenue", "revenue"],
        )
        detail_profile, detail, dc = self.registry.table_and_columns(
            file_hint="channel_business_revenue",
            required_semantics=["period", "province", "business_line", "channel"],
            metric_hints=["revenue"],
        )
        sc["summary_revenue"] = summary_profile.column_named(["summary_revenue", "总收入"]) or sc["metric"]
        dc["revenue"] = detail_profile.column_named(["revenue", "收入_万元"]) or dc["metric"]
        reconciled = reconcile_total(
            summary,
            detail,
            keys=[sc["period"], sc["province"]],
            summary_value_col=sc["summary_revenue"],
            detail_value_col=dc["revenue"],
            tolerance=0.01,
        )
        mismatches = reconciled[~reconciled["is_consistent"]].copy()
        if mismatches.empty:
            raise ValueError("no reconciliation mismatches")
        mismatches["absolute_difference"] = mismatches["difference"].abs()
        max_row = mismatches.sort_values("absolute_difference", ascending=False).iloc[0]
        answer = {
            "inconsistent_months": mismatches[[sc["period"], sc["province"], "difference"]].to_dict(orient="records"),
            "max_difference": max_row["difference"],
            "max_difference_period": max_row[sc["period"]],
            "max_difference_province": max_row[sc["province"]],
            "likely_source": "province_summary_revenue vs channel_business_revenue rollup",
        }
        evidence = build_evidence(
            tables=[summary_profile.table_id, detail_profile.table_id],
            columns=[sc["period"], sc["province"], sc["summary_revenue"], dc["business_line"], dc["channel"], dc["revenue"]],
            rows=_evidence_rows(mismatches, [sc["period"], sc["province"], sc["summary_revenue"], "_detail_total", "difference"]),
            time_windows=sorted(mismatches[sc["period"]].astype(str).unique().tolist()),
            intermediate_values={"mismatch_count": int(len(mismatches))},
            assumptions=["Detail table is rolled up by period and province before comparison."],
        )
        return self._result(answer, evidence, [summary_profile, detail_profile])

    def _execute_family_e(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self._province_table()
        period = spec.params["period"]
        line = spec.params["business_line"]
        subset = _subset(frame, c, period=period, business_line=line)
        value_without = _sum_metric(subset, c["revenue"])
        if c.get("coverage"):
            filtered = coverage_guard(subset, coverage_col=c["coverage"], threshold=0.95)
            incorrect = _sum_metric(filtered, c["revenue"])
        else:
            incorrect = value_without
        answer = {
            "metric": "value",
            "period": period,
            "coverage_rule_applies": False,
            "value_without_coverage_filter": value_without,
            "incorrect_value_if_filtered": incorrect,
            "explanation": "普通财务指标 accounting calculation 不属于 coverage-sensitive 指标，coverage rule 不应作用到该指标分母。",
        }
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["business_line"], c["revenue"], c.get("coverage")],
            rows=_evidence_rows(subset, [c["period"], c["province"], c["business_line"], c["revenue"], c.get("coverage")]),
            time_windows=[period],
            intermediate_values={"coverage_filtered_counterfactual": incorrect},
            assumptions=["Coverage is shown as a red-herring rule because the requested metric is an ordinary finance metric."],
        )
        return self._result(answer, evidence, [profile])

    def _execute_family_f(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self._province_table()
        missing: list[str] = []
        provinces = [spec.params["province_a"], spec.params["province_b"]]
        line = spec.params["business_line"]
        for province in provinces:
            for period in [*spec.params["periods"], *spec.params["previous_periods"]]:
                rows = _subset(frame, c, period=period, province=province, business_line=line)
                if rows.empty:
                    missing.append(f"{province} {line} {period} row")
                    continue
                if c.get("comparable_scope") and not rows[c["comparable_scope"]].astype(bool).all():
                    missing.append(f"{province} {line} {period} comparable_scope")
        reason = abstain_if_missing({item: False for item in missing}) if missing else None
        if reason is None:
            raise ValueError("abstention family unexpectedly has complete evidence")
        answer = {
            "abstain": True,
            "reason": reason,
            "missing_evidence": missing,
        }
        rows = frame[
            frame[c["period"]].isin([*spec.params["periods"], *spec.params["previous_periods"]])
            & frame[c["province"]].isin(provinces)
            & (frame[c["business_line"]] == line)
        ]
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["business_line"], c["revenue"], c.get("comparable_scope")],
            rows=_evidence_rows(rows, [c["period"], c["province"], c["business_line"], c["revenue"], c.get("comparable_scope")]),
            time_windows=[{"current": "2025-Q2", "reference": "2024-Q2"}],
            intermediate_values={"missing_evidence": missing},
            assumptions=["Both provinces require complete current and prior Q2 rows at the same business-line grain."],
            abstention_reason=reason,
        )
        return self._result(answer, evidence, [profile])

    def _execute_family_g(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self._province_table()
        period = spec.params["period"]
        previous = spec.params["previous_period"]
        keys = [c["province"], c["business_line"]]
        current = _subset(frame, c, period=period)
        prior = _subset(frame, c, period=previous)
        current_rollup = current.groupby(keys, dropna=False)[c["revenue"]].sum().reset_index(name="current")
        prior_rollup = prior.groupby(keys, dropna=False)[c["revenue"]].sum().reset_index(name="previous")
        joined = current_rollup.merge(prior_rollup, on=keys, how="inner")
        joined["delta"] = joined["current"] - joined["previous"]
        total_delta = float(joined["delta"].sum())
        if total_delta >= 0:
            raise ValueError("national revenue did not decline")
        drivers = joined[joined["delta"] < 0].copy()
        drivers["decline_contribution_rate"] = drivers["delta"] / total_delta
        drivers = drivers.sort_values("decline_contribution_rate", ascending=False).head(spec.params["k"])
        answer = {
            "period": period,
            "drivers": drivers[[c["province"], c["business_line"], "current", "previous", "delta", "decline_contribution_rate"]].to_dict(orient="records"),
            "total_decline": total_delta,
            "hedge": "该排名是指标值下降的 accounting contribution，不构成确定因果判断。",
        }
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["business_line"], c["revenue"]],
            rows=_evidence_rows(joined, [c["province"], c["business_line"], "current", "previous", "delta", "decline_contribution_rate"]),
            time_windows=[{"current": period, "reference": previous}],
            intermediate_values={"total_delta": total_delta},
            assumptions=["Negative deltas are ranked by their share of the total negative month-over-month change."],
        )
        return self._result(answer, evidence, [profile])

    def _execute_family_h(self, spec: ProgramSpec) -> ExecutionResult:
        profile, frame, c = self.registry.table_and_columns(
            file_hint="network_slo_monthly",
            required_semantics=["period", "province"],
            metric_hints=["value"],
        )
        c["metric_name"] = profile.column_named(["metric", "指标"]) or "metric"
        c["value"] = profile.column_named(["value", "指标值"]) or c["metric"]
        c["threshold"] = profile.column_named(["threshold", "阈值"])
        c["coverage"] = profile.semantic_column("coverage") or profile.column_named(["coverage", "覆盖率"])
        subset = frame[
            (frame[c["province"]] == spec.params["province"])
            & (frame[c["metric_name"]] == spec.params["metric"])
        ].copy()
        if c.get("coverage"):
            subset = coverage_guard(subset, coverage_col=c["coverage"], threshold=0.95)
        subset["_below_threshold"] = pd.to_numeric(subset[c["value"]], errors="coerce") < spec.params["threshold"]
        windows = _consecutive_windows(
            subset,
            c["period"],
            "_below_threshold",
            spec.params["min_len"],
            value_col=c["value"],
        )
        if not windows:
            raise ValueError("no sustained incident window")
        chosen = sorted(windows, key=lambda item: (item["length"], -item["min_value"]), reverse=True)[0]
        answer = {
            "metric": spec.params["metric"],
            "entity": spec.params["province"],
            "start_period": chosen["start_period"],
            "end_period": chosen["end_period"],
            "length": chosen["length"],
            "threshold": spec.params["threshold"],
            "min_value": chosen["min_value"],
        }
        evidence = build_evidence(
            tables=[profile.table_id],
            columns=[c["period"], c["province"], c["metric_name"], c["value"], c.get("threshold"), c.get("coverage")],
            rows=_evidence_rows(subset, [c["period"], c["province"], c["metric_name"], c["value"], c.get("threshold"), "_below_threshold"]),
            time_windows=[{"start": chosen["start_period"], "end": chosen["end_period"]}],
            intermediate_values={"candidate_windows": windows},
            assumptions=["Main incident window is the sustained below-threshold run only."],
        )
        return self._result(answer, evidence, [profile])

    def _result(
        self,
        answer: dict[str, Any],
        evidence: dict[str, Any],
        profiles: list[TableProfile],
    ) -> ExecutionResult:
        return ExecutionResult(
            gold_answer=answer,
            gold_evidence=evidence,
            data_files=sorted({profile.file_path for profile in profiles}),
            execution_log={
                "tables": [profile.table_id for profile in profiles],
                "row_evidence_count": len(evidence.get("rows", [])),
            },
        )


def _subset(
    frame: pd.DataFrame,
    columns: dict[str, str],
    *,
    period: str | None = None,
    province: str | None = None,
    business_line: str | None = None,
) -> pd.DataFrame:
    mask = pd.Series([True] * len(frame), index=frame.index)
    if period is not None:
        mask &= frame[columns["period"]].astype(str) == period
    if province is not None:
        mask &= frame[columns["province"]].astype(str) == province
    if business_line is not None:
        mask &= frame[columns["business_line"]].astype(str) == business_line
    return frame[mask].copy()


def _comparable(frame: pd.DataFrame, column: str | None) -> pd.DataFrame:
    if column is None or column not in frame.columns:
        return frame
    return frame[frame[column].astype(bool)].copy()


def _sum_by(frame: pd.DataFrame, group_col: str, value_col: str) -> dict[str, float]:
    if frame.empty:
        return {}
    work = frame.copy()
    work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
    return {
        str(key): float(value)
        for key, value in work.groupby(group_col, dropna=False)[value_col].sum().to_dict().items()
    }


def _sum_metric(frame: pd.DataFrame, value_col: str) -> float:
    if frame.empty:
        return 0.0
    return float(pd.to_numeric(frame[value_col], errors="coerce").sum())


def _period_window(end_period: str, length: int) -> list[str]:
    end = pd.Period(end_period, freq="M")
    return [str(end - offset) for offset in reversed(range(length))]


def _evidence_rows(
    frame: pd.DataFrame,
    columns: list[str | None],
    *,
    province: str | None = None,
) -> list[dict[str, Any]]:
    selected = [column for column in columns if column and column in frame.columns]
    if not selected:
        return []
    work = frame.copy()
    if province is not None and "province" in work.columns:
        work = work[work["province"].astype(str) == province]
    return work[selected].head(20).to_dict(orient="records")


def _consecutive_windows(
    frame: pd.DataFrame,
    period_col: str,
    condition_col: str,
    min_len: int,
    *,
    value_col: str = "value",
) -> list[dict[str, Any]]:
    rows = frame.sort_values(period_col).to_dict(orient="records")
    windows: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    for row in rows:
        if row.get(condition_col):
            current.append(row)
            continue
        _append_window(windows, current, period_col, min_len, value_col)
        current = []
    _append_window(windows, current, period_col, min_len, value_col)
    return windows


def _append_window(
    windows: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    period_col: str,
    min_len: int,
    value_col: str,
) -> None:
    if len(rows) < min_len:
        return
    values = [float(row[value_col]) for row in rows if row.get(value_col) is not None]
    windows.append(
        {
            "start_period": rows[0][period_col],
            "end_period": rows[-1][period_col],
            "length": len(rows),
            "min_value": min(values) if values else None,
        }
    )


def _clean(value: Any) -> Any:
    if isinstance(value, ExecutionResult):
        return ExecutionResult(
            gold_answer=_clean(value.gold_answer),
            gold_evidence=_clean(value.gold_evidence),
            data_files=_clean(value.data_files),
            execution_log=_clean(value.execution_log),
        )
    if isinstance(value, dict):
        return {str(key): _clean(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [_clean(item) for item in value]
    if isinstance(value, tuple):
        return [_clean(item) for item in value]
    if isinstance(value, (pd.Timestamp, pd.Period)):
        return str(value)
    if hasattr(value, "item"):
        return _clean(value.item())
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value
