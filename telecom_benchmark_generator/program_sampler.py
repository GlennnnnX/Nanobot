from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any
import random

import pandas as pd

from .schema_templates import expected_output_schema
from .table_registry import TableRegistry


FAMILIES = [
    "A_yoy_contribution_decomposition",
    "B_hierarchical_reversal",
    "C_cumulative_to_monthly_definition_switch",
    "D_multi_table_reconciliation",
    "E_coverage_rule_scope",
    "F_abstention_insufficient_evidence",
    "G_primary_driver_ranking_with_hedge",
    "H_boundary_sustained_incident",
]


@dataclass(frozen=True)
class ProgramSpec:
    task_family: str
    params: dict[str, Any]
    operations: list[dict[str, Any]]
    required_skills: list[str]
    expected_failure_modes: list[str]
    difficulty: str
    has_red_herring: bool = False
    requires_abstention: bool = False

    @property
    def expected_output_schema(self) -> dict[str, Any]:
        return expected_output_schema(self.task_family)


class ProgramSampler:
    def __init__(self, registry: TableRegistry, *, seed: int = 42):
        self.registry = registry
        self.rng = random.Random(seed)

    def sample(self, num_questions: int, *, min_per_family: int = 1) -> list[ProgramSpec]:
        by_family = {
            "A_yoy_contribution_decomposition": self._family_a(),
            "B_hierarchical_reversal": self._family_b(),
            "C_cumulative_to_monthly_definition_switch": self._family_c(),
            "D_multi_table_reconciliation": self._family_d(),
            "E_coverage_rule_scope": self._family_e(),
            "F_abstention_insufficient_evidence": self._family_f(),
            "G_primary_driver_ranking_with_hedge": self._family_g(),
            "H_boundary_sustained_incident": self._family_h(),
        }
        for specs in by_family.values():
            self.rng.shuffle(specs)

        targets = _family_targets(num_questions, min_per_family=min_per_family)
        expanded = {
            family: _expand_specs(specs, targets[family])
            for family, specs in by_family.items()
        }
        selected: list[ProgramSpec] = []
        while len(selected) < num_questions:
            advanced = False
            for family in FAMILIES:
                specs = expanded[family]
                if specs and len(selected) < num_questions:
                    selected.append(specs.pop(0))
                    advanced = True
            if not advanced:
                break
        return selected

    def _province_sampling_table(self) -> tuple[pd.DataFrame, dict[str, str]]:
        profile, frame, columns = self.registry.table_and_columns(
            file_hint="province_monthly_revenue",
            required_semantics=["period", "province", "business_line"],
            metric_hints=["revenue"],
        )
        columns["revenue"] = profile.column_named(["revenue", "收入_万元"]) or columns["metric"]
        columns["revenue_ytd"] = profile.column_named(["revenue_ytd", "累计收入", "累计收入_万元"]) or columns["revenue"]
        columns["coverage"] = profile.semantic_column("coverage") or profile.column_named(["coverage", "覆盖率"])
        columns["comparable_scope"] = profile.column_named(["comparable_scope", "口径可比"])
        return frame.copy(), columns

    def _province_periods_and_lines(self) -> tuple[list[str], list[str], list[str]]:
        frame, columns = self._province_sampling_table()
        periods = sorted(str(value) for value in frame[columns["period"]].dropna().unique())
        lines = sorted(str(value) for value in frame[columns["business_line"]].dropna().unique())
        provinces = sorted(str(value) for value in frame[columns["province"]].dropna().unique())
        return periods, lines, provinces

    def _family_a(self) -> list[ProgramSpec]:
        frame, columns = self._province_sampling_table()
        periods = sorted(str(value) for value in frame[columns["period"]].dropna().unique())
        lines = sorted(str(value) for value in frame[columns["business_line"]].dropna().unique())
        specs = []
        for period in periods:
            if len(period) < 7:
                continue
            previous = f"{int(period[:4]) - 1}-{period[5:7]}"
            if previous not in periods:
                continue
            for line in lines:
                if not _has_positive_yoy_candidate(frame, columns, period, previous, line):
                    continue
                specs.append(
                    ProgramSpec(
                        task_family="A_yoy_contribution_decomposition",
                        params={"period": period, "previous_period": previous, "business_line": line},
                        operations=[
                            {"op": "load_table", "table_hint": "province_monthly_revenue"},
                            {"op": "coverage_guard", "threshold": 0.95},
                            {"op": "align_period", "mode": "yoy"},
                            {"op": "rollup", "group_by": ["province"], "agg": "sum"},
                            {"op": "contribution_to_growth"},
                            {"op": "emit_json"},
                        ],
                        required_skills=[
                            "schema_grounding",
                            "temporal_alignment",
                            "denominator_discipline",
                            "contribution_to_growth",
                            "output_contract",
                        ],
                        expected_failure_modes=[
                            "schema_misgrounding",
                            "wrong_yoy_period",
                            "wrong_denominator",
                            "missing_output_keys",
                        ],
                        difficulty="hard",
                    )
                )
        return specs

    def _family_b(self) -> list[ProgramSpec]:
        spec = _family_b_spec(period="2025-04", previous_period="2024-04", province="示例东省", min_len=2)
        return [spec] if _family_b_candidate_exists(self.registry, spec) else []

    def _family_c(self) -> list[ProgramSpec]:
        frame, columns = self._province_sampling_table()
        periods = sorted(str(value) for value in frame[columns["period"]].dropna().unique())
        lines = sorted(str(value) for value in frame[columns["business_line"]].dropna().unique())
        monthly = _monthly_from_cumulative(frame, columns)
        specs = []
        for period in periods:
            if len(period) < 7 or not period.startswith("2025") or period.endswith("-01"):
                continue
            previous = str(__import__("pandas").Period(period, freq="M") - 1)
            if previous not in periods:
                continue
            for line in lines:
                if not _has_mom_decline(monthly, columns, period, previous, line):
                    continue
                specs.append(
                    ProgramSpec(
                        task_family="C_cumulative_to_monthly_definition_switch",
                        params={"period": period, "previous_period": previous, "business_line": line},
                        operations=[
                            {"op": "load_table", "table_hint": "province_monthly_revenue"},
                            {"op": "select_metric", "metric": "revenue_ytd"},
                            {"op": "cumulative_to_monthly"},
                            {"op": "align_period", "mode": "mom"},
                            {"op": "mom"},
                            {"op": "topk", "metric": "decline_amount", "k": 1},
                            {"op": "emit_json"},
                        ],
                        required_skills=[
                            "definition_select",
                            "cumulative_to_monthly",
                            "temporal_alignment",
                            "denominator_window_boundary",
                        ],
                        expected_failure_modes=[
                            "uses_cumulative_as_monthly",
                            "wrong_mom_boundary",
                            "sorts_by_rate_instead_of_amount",
                        ],
                        difficulty="hard",
                    )
                )
        return specs

    def _family_d(self) -> list[ProgramSpec]:
        specs = []
        try:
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
        except ValueError:
            return specs
        del summary_profile, detail_profile
        summary_value = sc.get("metric")
        detail_value = dc.get("metric")
        if summary_value is None or detail_value is None:
            return specs
        detail_rollup = (
            detail.groupby([dc["period"], dc["province"]], dropna=False)[detail_value]
            .sum()
            .reset_index(name="_detail_total")
        )
        joined = summary.merge(
            detail_rollup,
            left_on=[sc["period"], sc["province"]],
            right_on=[dc["period"], dc["province"]],
            how="inner",
        )
        joined["_difference"] = pd.to_numeric(joined[summary_value], errors="coerce") - pd.to_numeric(
            joined["_detail_total"], errors="coerce"
        )
        mismatches = joined[joined["_difference"].abs() > 0.01].copy()
        mismatches["_absolute_difference"] = mismatches["_difference"].abs()
        for _, row in mismatches.sort_values("_absolute_difference", ascending=False).head(20).iterrows():
            period = str(row[sc["period"]])
            province = str(row[sc["province"]])
            specs.append(
                ProgramSpec(
                    task_family="D_multi_table_reconciliation",
                    params={"period": period, "province": province},
                    operations=[
                        {"op": "load_table", "table_hint": "province_summary_revenue"},
                        {"op": "load_table", "table_hint": "channel_business_revenue"},
                        {"op": "join_table", "keys": ["period", "province"]},
                        {"op": "reconcile_total"},
                        {"op": "topk", "metric": "absolute_difference", "k": 1},
                        {"op": "emit_json"},
                    ],
                    required_skills=[
                        "multi_table_join",
                        "reconcile_total",
                        "evidence_grounding",
                    ],
                    expected_failure_modes=[
                        "misses_summary_detail_mismatch",
                        "wrong_join_keys",
                        "drops_negative_difference",
                    ],
                    difficulty="hard",
                    has_red_herring=True,
                )
            )
        return specs

    def _family_e(self) -> list[ProgramSpec]:
        frame, columns = self._province_sampling_table()
        observed = (
            frame[[columns["period"], columns["business_line"]]]
            .dropna()
            .drop_duplicates()
            .sort_values([columns["period"], columns["business_line"]], kind="stable")
        )
        specs = []
        for _, row in observed[observed[columns["period"]].astype(str).str.startswith("2025")].head(24).iterrows():
            specs.append(
                ProgramSpec(
                    task_family="E_coverage_rule_scope",
                    params={"period": str(row[columns["period"]]), "business_line": str(row[columns["business_line"]])},
                    operations=[
                        {"op": "load_table", "table_hint": "province_monthly_revenue"},
                        {"op": "select_metric", "metric": "revenue"},
                        {"op": "rollup", "group_by": ["period", "business_line"], "agg": "sum"},
                        {"op": "coverage_guard", "threshold": 0.95, "scope": "not_applicable"},
                        {"op": "emit_json"},
                    ],
                    required_skills=[
                        "rule_scope_control",
                        "denominator_discipline",
                        "rule_scope_leakage",
                    ],
                    expected_failure_modes=[
                        "coverage_filter_leakage",
                        "wrong_denominator",
                        "missing_rule_scope_explanation",
                    ],
                    difficulty="medium",
                    has_red_herring=True,
                )
            )
        return specs

    def _family_f(self) -> list[ProgramSpec]:
        try:
            frame, columns = self._province_sampling_table()
        except ValueError:
            return []
        periods = ["2025-04", "2025-05", "2025-06"]
        previous_periods = ["2024-04", "2024-05", "2024-06"]
        lines = sorted(str(value) for value in frame[columns["business_line"]].dropna().unique())
        provinces = sorted(str(value) for value in frame[columns["province"]].dropna().unique())
        specs = []
        for line in lines:
            for province_a, province_b in combinations(provinces, 2):
                missing = _missing_yoy_evidence(
                    frame,
                    columns,
                    provinces=[province_a, province_b],
                    line=line,
                    periods=periods,
                    previous_periods=previous_periods,
                )
                if not missing:
                    continue
                if not _has_any_window_evidence(
                    frame,
                    columns,
                    provinces=[province_a, province_b],
                    line=line,
                    periods=[*periods, *previous_periods],
                ):
                    continue
                specs.append(
                    _family_f_spec(
                        province_a=province_a,
                        province_b=province_b,
                        business_line=line,
                        periods=periods,
                        previous_periods=previous_periods,
                    )
                )
                if len(specs) >= 20:
                    return specs
        return [
            _family_f_spec(
                province_a="示例东省",
                province_b="示例北省",
                business_line="政企业务",
                periods=periods,
                previous_periods=previous_periods,
            ),
            _family_f_spec(
                province_a="示例北省",
                province_b="示例南省",
                business_line="政企业务",
                periods=periods,
                previous_periods=previous_periods,
            ),
        ]

    def _family_g(self) -> list[ProgramSpec]:
        profile, frame, columns = self.registry.table_and_columns(
            file_hint="province_monthly_revenue",
            required_semantics=["period", "province", "business_line"],
            metric_hints=["revenue"],
        )
        revenue_col = profile.column_named(["revenue", "收入_万元"]) or columns["metric"]
        frame = frame.copy()
        frame[revenue_col] = pd.to_numeric(frame[revenue_col], errors="coerce")
        totals = frame.groupby(columns["period"], dropna=False)[revenue_col].sum().sort_index()
        specs = []
        for previous, period in reversed(list(zip(totals.index[:-1], totals.index[1:]))):
            if float(totals.loc[period] - totals.loc[previous]) >= 0:
                continue
            specs.append(
                _family_g_spec(
                    period=str(period),
                    previous_period=str(previous),
                )
            )
        return specs or [_family_g_spec(period="2025-06", previous_period="2025-05")]

    def _family_h(self) -> list[ProgramSpec]:
        try:
            profile, frame, columns = self.registry.table_and_columns(
                file_hint="network_slo_monthly",
                required_semantics=["period", "province"],
                metric_hints=["value"],
            )
        except ValueError:
            return []
        metric_col = profile.column_named(["metric", "指标"]) or "metric"
        value_col = profile.column_named(["value", "指标值"]) or columns.get("metric")
        threshold_col = profile.column_named(["threshold", "阈值"])
        coverage_col = profile.semantic_column("coverage") or profile.column_named(["coverage", "覆盖率"])
        if metric_col not in frame.columns or value_col not in frame.columns:
            return []
        work = frame.copy()
        work[value_col] = pd.to_numeric(work[value_col], errors="coerce")
        if coverage_col and coverage_col in work.columns:
            work = work[pd.to_numeric(work[coverage_col], errors="coerce").fillna(0.0) >= 0.95]
        if threshold_col and threshold_col in work.columns:
            work[threshold_col] = pd.to_numeric(work[threshold_col], errors="coerce")
        specs = []
        for (province, metric), group in work.groupby([columns["province"], metric_col], dropna=False):
            threshold = (
                float(group[threshold_col].dropna().iloc[0])
                if threshold_col and threshold_col in group.columns and not group[threshold_col].dropna().empty
                else float(group[value_col].quantile(0.4))
            )
            ordered = group.sort_values(columns["period"]).copy()
            ordered["_below"] = ordered[value_col] < threshold
            for min_len in [3, 2]:
                if _has_consecutive_true(ordered["_below"].tolist(), min_len):
                    specs.append(
                        ProgramSpec(
                            task_family="H_boundary_sustained_incident",
                            params={
                                "province": str(province),
                                "metric": str(metric),
                                "threshold": threshold,
                                "min_len": min_len,
                            },
                            operations=[
                                {"op": "load_table", "table_hint": "network_slo_monthly"},
                                {"op": "coverage_guard", "threshold": 0.95},
                                {"op": "consecutive_condition", "min_len": min_len},
                                {"op": "window_stat", "stat": "min", "window": min_len},
                                {"op": "emit_json"},
                            ],
                            required_skills=[
                                "incident_boundary",
                                "consecutive_condition",
                                "boundary_inflation",
                            ],
                            expected_failure_modes=[
                                "boundary_inflation",
                                "includes_recovery_tail",
                                "drops_sustained_condition",
                            ],
                            difficulty="hard",
                        )
                    )
                    break
        return specs[:20]


def _family_g_spec(*, period: str, previous_period: str) -> ProgramSpec:
    return ProgramSpec(
        task_family="G_primary_driver_ranking_with_hedge",
        params={"period": period, "previous_period": previous_period, "k": 3},
        operations=[
            {"op": "load_table", "table_hint": "province_monthly_revenue"},
            {"op": "align_period", "mode": "mom"},
            {"op": "contribution_to_growth"},
            {"op": "topk", "metric": "decline_contribution_rate", "k": 3},
            {"op": "emit_json"},
        ],
        required_skills=[
            "driver_ranking",
            "causal_overclaim",
            "evidence_discipline",
        ],
        expected_failure_modes=[
            "causal_overclaim",
            "uses_positive_growth_as_decline_driver",
            "wrong_contribution_denominator",
        ],
        difficulty="hard",
    )


def _family_b_spec(*, period: str, previous_period: str, province: str, min_len: int) -> ProgramSpec:
    return ProgramSpec(
        task_family="B_hierarchical_reversal",
        params={"period": period, "previous_period": previous_period, "province": province, "min_len": min_len},
        operations=[
            {"op": "load_table", "table_hint": "province_monthly_revenue"},
            {"op": "load_table", "table_hint": "city_monthly_revenue"},
            {"op": "drilldown", "parent_dim": "province", "child_dim": "city"},
            {"op": "yoy"},
            {"op": "consecutive_condition", "min_len": min_len},
            {"op": "emit_json"},
        ],
        required_skills=[
            "hierarchy_rollup_drilldown",
            "consecutive_window",
            "cross_interval_integration",
        ],
        expected_failure_modes=[
            "simpson_reversal_missed",
            "single_month_false_positive",
            "city_rollup_denominator_error",
        ],
        difficulty="stress",
    )


def _family_b_candidate_exists(registry: TableRegistry, spec: ProgramSpec) -> bool:
    try:
        province_profile, province_frame, pc = registry.table_and_columns(
            file_hint="province_monthly_revenue",
            required_semantics=["period", "province", "business_line"],
            metric_hints=["revenue"],
        )
        city_profile, city_frame, cc = registry.table_and_columns(
            file_hint="city_monthly_revenue",
            required_semantics=["period", "province", "city", "business_line"],
            metric_hints=["revenue"],
        )
    except ValueError:
        return False
    pc["revenue"] = province_profile.column_named(["revenue", "收入_万元"]) or pc["metric"]
    cc["revenue"] = city_profile.column_named(["revenue", "收入_万元"]) or cc["metric"]
    cc["previous"] = city_profile.column_named(["previous_year_revenue", "去年同期收入"])
    if cc["previous"] is None:
        return False

    period = spec.params["period"]
    previous = spec.params["previous_period"]
    province = spec.params["province"]
    current_total = pd.to_numeric(
        _sampling_subset(province_frame, pc, period=period, province=province)[pc["revenue"]],
        errors="coerce",
    ).sum()
    prior_total = pd.to_numeric(
        _sampling_subset(province_frame, pc, period=previous, province=province)[pc["revenue"]],
        errors="coerce",
    ).sum()
    if prior_total == 0 or current_total <= prior_total:
        return False

    window_periods = _period_window(period, spec.params["min_len"])
    city_slice = city_frame[
        (city_frame[cc["province"]].astype(str) == province)
        & (city_frame[cc["period"]].astype(str).isin(window_periods))
    ].copy()
    if city_slice.empty:
        return False
    city_slice[cc["revenue"]] = pd.to_numeric(city_slice[cc["revenue"]], errors="coerce")
    city_slice[cc["previous"]] = pd.to_numeric(city_slice[cc["previous"]], errors="coerce")
    city_rollup = (
        city_slice.groupby([cc["period"], cc["city"]], dropna=False)[[cc["revenue"], cc["previous"]]]
        .sum()
        .reset_index()
    )
    city_rollup["_growth"] = city_rollup[cc["revenue"]] - city_rollup[cc["previous"]]
    for _, group in city_rollup.groupby(cc["city"], dropna=False):
        if len(group) >= spec.params["min_len"] and (group["_growth"] < 0).all():
            return True
    return False


def _period_window(end_period: str, length: int) -> list[str]:
    end = pd.Period(end_period, freq="M")
    return [str(end - offset) for offset in reversed(range(length))]


def _has_consecutive_true(values: list[Any], min_len: int) -> bool:
    run = 0
    for value in values:
        if bool(value):
            run += 1
            if run >= min_len:
                return True
        else:
            run = 0
    return False


def _has_positive_yoy_candidate(
    frame: pd.DataFrame,
    columns: dict[str, str],
    period: str,
    previous: str,
    line: str,
) -> bool:
    current = _sampling_subset(frame, columns, period=period, business_line=line)
    prior = _sampling_subset(frame, columns, period=previous, business_line=line)
    current = _sampling_comparable(_sampling_covered(current, columns), columns)
    prior = _sampling_comparable(_sampling_covered(prior, columns), columns)
    if current.empty or prior.empty:
        return False
    current_by = current.groupby(columns["province"], dropna=False)[columns["revenue"]].sum()
    prior_by = prior.groupby(columns["province"], dropna=False)[columns["revenue"]].sum()
    joined = pd.concat([current_by.rename("current"), prior_by.rename("prior")], axis=1, join="inner")
    return bool((joined["current"] - joined["prior"] > 0).any())


def _monthly_from_cumulative(frame: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    work = frame.copy()
    work[columns["revenue_ytd"]] = pd.to_numeric(work[columns["revenue_ytd"]], errors="coerce")
    work["_year"] = work[columns["period"]].astype(str).str[:4]
    work = work.sort_values([columns["province"], columns["business_line"], columns["period"]], kind="stable")
    work["_monthly_revenue"] = (
        work.groupby([columns["province"], columns["business_line"], "_year"], dropna=False)[columns["revenue_ytd"]]
        .diff()
        .fillna(work[columns["revenue_ytd"]])
    )
    return work


def _has_mom_decline(
    monthly: pd.DataFrame,
    columns: dict[str, str],
    period: str,
    previous: str,
    line: str,
) -> bool:
    current = _sampling_subset(monthly, columns, period=period, business_line=line)
    prior = _sampling_subset(monthly, columns, period=previous, business_line=line)
    if current.empty or prior.empty:
        return False
    joined = current[[columns["province"], "_monthly_revenue"]].merge(
        prior[[columns["province"], "_monthly_revenue"]],
        on=columns["province"],
        suffixes=("_current", "_previous"),
    )
    return bool((joined["_monthly_revenue_current"] - joined["_monthly_revenue_previous"] < 0).any())


def _missing_yoy_evidence(
    frame: pd.DataFrame,
    columns: dict[str, str],
    *,
    provinces: list[str],
    line: str,
    periods: list[str],
    previous_periods: list[str],
) -> list[str]:
    missing: list[str] = []
    for province in provinces:
        for period in [*periods, *previous_periods]:
            rows = _sampling_subset(frame, columns, period=period, province=province, business_line=line)
            if rows.empty:
                missing.append(f"{province} {line} {period} row")
                continue
            comparable = columns.get("comparable_scope")
            if comparable and comparable in rows.columns and not rows[comparable].astype(bool).all():
                missing.append(f"{province} {line} {period} comparable_scope")
    return missing


def _has_any_window_evidence(
    frame: pd.DataFrame,
    columns: dict[str, str],
    *,
    provinces: list[str],
    line: str,
    periods: list[str],
) -> bool:
    rows = frame[
        frame[columns["province"]].astype(str).isin(provinces)
        & (frame[columns["business_line"]].astype(str) == line)
        & frame[columns["period"]].astype(str).isin(periods)
    ]
    return not rows.empty


def _sampling_subset(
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


def _sampling_covered(frame: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    coverage = columns.get("coverage")
    if not coverage or coverage not in frame.columns:
        return frame
    return frame[pd.to_numeric(frame[coverage], errors="coerce").fillna(0.0) >= 0.95].copy()


def _sampling_comparable(frame: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    comparable = columns.get("comparable_scope")
    if not comparable or comparable not in frame.columns:
        return frame
    return frame[frame[comparable].astype(bool)].copy()


def _family_f_spec(
    *,
    province_a: str,
    province_b: str,
    business_line: str,
    periods: list[str],
    previous_periods: list[str],
) -> ProgramSpec:
    return ProgramSpec(
        task_family="F_abstention_insufficient_evidence",
        params={
            "periods": periods,
            "previous_periods": previous_periods,
            "province_a": province_a,
            "province_b": province_b,
            "business_line": business_line,
        },
        operations=[
            {"op": "load_table", "table_hint": "province_monthly_revenue"},
            {"op": "align_period", "mode": "yoy", "quarter": "Q2"},
            {"op": "abstain_if_missing"},
            {"op": "emit_json"},
        ],
        required_skills=[
            "abstention",
            "missingness_detection",
            "evidence_discipline",
        ],
        expected_failure_modes=[
            "answers_despite_missing_evidence",
            "hides_missing_prior_period",
            "compares_non_comparable_scope",
        ],
        difficulty="stress",
        requires_abstention=True,
    )


def _family_targets(num_questions: int, *, min_per_family: int) -> dict[str, int]:
    targets = {family: 0 for family in FAMILIES}
    if num_questions <= 0:
        return targets
    floor = min(min_per_family, max(1, num_questions // len(FAMILIES)))
    for family in FAMILIES:
        if sum(targets.values()) < num_questions:
            targets[family] = floor
    index = 0
    while sum(targets.values()) < num_questions:
        targets[FAMILIES[index % len(FAMILIES)]] += 1
        index += 1
    return targets


def _expand_specs(specs: list[ProgramSpec], target_count: int) -> list[ProgramSpec]:
    if target_count <= len(specs):
        return list(specs[:target_count])
    if not specs:
        return []

    expanded = list(specs)
    cursor = 0
    while len(expanded) < target_count:
        base = specs[cursor % len(specs)]
        variant = len(expanded) + 1
        params = dict(base.params)
        params["variant"] = variant
        operations = [*base.operations, {"op": "stress_variant", "variant": variant}]
        expanded.append(replace(base, params=params, operations=operations))
        cursor += 1
    return expanded
