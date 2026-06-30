from __future__ import annotations

from dataclasses import dataclass, replace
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

    def _province_periods_and_lines(self) -> tuple[list[str], list[str], list[str]]:
        profile, frame, columns = self.registry.table_and_columns(
            file_hint="province_monthly_revenue",
            required_semantics=["period", "province", "business_line"],
            metric_hints=["revenue"],
        )
        del profile
        periods = sorted(str(value) for value in frame[columns["period"]].dropna().unique())
        lines = sorted(str(value) for value in frame[columns["business_line"]].dropna().unique())
        provinces = sorted(str(value) for value in frame[columns["province"]].dropna().unique())
        return periods, lines, provinces

    def _family_a(self) -> list[ProgramSpec]:
        periods, lines, _ = self._province_periods_and_lines()
        specs = []
        for period in periods:
            if not period.startswith("2025"):
                continue
            previous = f"{int(period[:4]) - 1}-{period[5:7]}"
            if previous not in periods:
                continue
            for line in lines:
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
        return [
            ProgramSpec(
                task_family="B_hierarchical_reversal",
                params={"period": "2025-04", "previous_period": "2024-04", "province": "示例东省", "min_len": 2},
                operations=[
                    {"op": "load_table", "table_hint": "province_monthly_revenue"},
                    {"op": "load_table", "table_hint": "city_monthly_revenue"},
                    {"op": "drilldown", "parent_dim": "province", "child_dim": "city"},
                    {"op": "yoy"},
                    {"op": "consecutive_condition", "min_len": 2},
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
        ]

    def _family_c(self) -> list[ProgramSpec]:
        periods, lines, _ = self._province_periods_and_lines()
        specs = []
        for period in periods:
            if not period.startswith("2025") or period.endswith("-01"):
                continue
            previous = str(__import__("pandas").Period(period, freq="M") - 1)
            if previous not in periods:
                continue
            for line in lines:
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
        for period, province in [
            ("2025-03", "示例东省"),
            ("2025-04", "示例西省"),
            ("2025-05", "示例南省"),
        ]:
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
        periods, lines, _ = self._province_periods_and_lines()
        specs = []
        for period in [period for period in periods if period.startswith("2025")][:6]:
            for line in lines[:2]:
                specs.append(
                    ProgramSpec(
                        task_family="E_coverage_rule_scope",
                        params={"period": period, "business_line": line},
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
        return [
            ProgramSpec(
                task_family="F_abstention_insufficient_evidence",
                params={
                    "periods": ["2025-04", "2025-05", "2025-06"],
                    "previous_periods": ["2024-04", "2024-05", "2024-06"],
                    "province_a": "示例东省",
                    "province_b": "示例北省",
                    "business_line": "政企业务",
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
            ),
            ProgramSpec(
                task_family="F_abstention_insufficient_evidence",
                params={
                    "periods": ["2025-04", "2025-05", "2025-06"],
                    "previous_periods": ["2024-04", "2024-05", "2024-06"],
                    "province_a": "示例北省",
                    "province_b": "示例南省",
                    "business_line": "政企业务",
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
        return [
            ProgramSpec(
                task_family="H_boundary_sustained_incident",
                params={"province": "示例东省", "metric": "service_success_rate", "threshold": 0.985, "min_len": 3},
                operations=[
                    {"op": "load_table", "table_hint": "network_slo_monthly"},
                    {"op": "coverage_guard", "threshold": 0.95},
                    {"op": "consecutive_condition", "min_len": 3},
                    {"op": "window_stat", "stat": "min", "window": 3},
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
            ),
            ProgramSpec(
                task_family="H_boundary_sustained_incident",
                params={"province": "示例南省", "metric": "service_success_rate", "threshold": 0.985, "min_len": 2},
                operations=[
                    {"op": "load_table", "table_hint": "network_slo_monthly"},
                    {"op": "coverage_guard", "threshold": 0.95},
                    {"op": "consecutive_condition", "min_len": 2},
                    {"op": "window_stat", "stat": "min", "window": 2},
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
            ),
        ]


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
