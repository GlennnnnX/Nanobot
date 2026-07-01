from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import json
import math
import random
import re

import pandas as pd

from .evidence_extractor import build_evidence
from .program_executor import ExecutionResult
from .program_sampler import ProgramSpec
from .table_registry import TableProfile, TableRegistry


FINANCE_FAMILIES = [
    "finance_top_entity_concentration",
    "finance_yoy_entity_contribution",
    "finance_mom_decline_driver",
    "finance_ratio_sustained_breach",
    "finance_grain_scope_guard",
    "finance_insufficient_period_abstention",
    "finance_source_family_coverage_audit",
]

FINANCE_FAMILY_LABELS = {
    "finance_top_entity_concentration": "Finance Concentration",
    "finance_yoy_entity_contribution": "Finance YoY Contribution",
    "finance_mom_decline_driver": "Finance MoM Driver",
    "finance_ratio_sustained_breach": "Finance Ratio Breach",
    "finance_grain_scope_guard": "Finance Grain Scope",
    "finance_insufficient_period_abstention": "Finance Abstention",
    "finance_source_family_coverage_audit": "Finance Coverage Audit",
}

ADDITIVE_CATEGORIES = {
    "arrears",
    "cash_flow",
    "deposit_recovery",
    "aged_receivable",
    "pool_funds",
    "receivable",
    "revenue",
}
RATIO_CATEGORIES = {"cash_collection_rate", "cash_ratio", "growth_rate", "recovery"}
AMOUNT_LIKE_TOKENS = (
    "金额",
    "万元",
    "亿元",
    "收入",
    "流入",
    "现金",
    "应收",
    "欠费",
    "余额",
    "未回收",
    "待回收",
)
RATIO_LIKE_TOKENS = ("率", "占比", "占收比", "同比", "环比", "增幅", "变动")
MAX_RATIO_VALUE = 1.5


@dataclass(frozen=True)
class FinanceTables:
    observation_profile: TableProfile
    observations: pd.DataFrame
    coverage_profile: TableProfile | None
    coverage: pd.DataFrame


class FinanceObservationSampler:
    def __init__(self, registry: TableRegistry, *, seed: int = 42):
        self.registry = registry
        self.rng = random.Random(seed)
        self._tables: FinanceTables | None = None

    def sample(self, num_questions: int, *, min_per_family: int = 1) -> list[ProgramSpec]:
        by_family = {
            "finance_top_entity_concentration": self._top_entity_concentration(),
            "finance_yoy_entity_contribution": self._yoy_entity_contribution(),
            "finance_mom_decline_driver": self._mom_decline_driver(),
            "finance_ratio_sustained_breach": self._ratio_sustained_breach(),
            "finance_grain_scope_guard": self._grain_scope_guard(),
            "finance_insufficient_period_abstention": self._insufficient_period_abstention(),
            "finance_source_family_coverage_audit": self._source_family_coverage_audit(),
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
            for family in FINANCE_FAMILIES:
                specs = expanded[family]
                if specs and len(selected) < num_questions:
                    selected.append(specs.pop(0))
                    advanced = True
            if not advanced:
                break
        return selected

    def _finance_tables(self) -> FinanceTables:
        if self._tables is None:
            self._tables = load_finance_tables(self.registry)
        return self._tables

    def _top_entity_concentration(self) -> list[ProgramSpec]:
        obs = _additive_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for key, group in _metric_groups(obs):
            for period, period_group in group.groupby("period", dropna=False):
                if len(period_group["entity"].dropna().unique()) < 3:
                    continue
                total = float(pd.to_numeric(period_group["value"], errors="coerce").sum())
                if total <= 0:
                    continue
                specs.append(
                    _spec(
                        "finance_top_entity_concentration",
                        {
                            **_key_params(key),
                            "period": str(period),
                            "k": 3,
                        },
                        [
                            {"op": "load_table", "table_hint": "finance_metric_observations"},
                            {"op": "filter_metric_key"},
                            {"op": "filter_period"},
                            {"op": "rank_entities", "metric": "value", "k": 3},
                            {"op": "share_of_total"},
                            {"op": "emit_json"},
                        ],
                        ["schema_grounding", "grain_control", "ranked_aggregation", "share_of_total"],
                        ["mixes_entity_grains", "sorts_wrong_metric", "wrong_total_denominator"],
                        "medium",
                    )
                )
        return _interleave_specs(specs, ["entity_level", "source_family", "metric_category"], limit=80)

    def _yoy_entity_contribution(self) -> list[ProgramSpec]:
        obs = _additive_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for key, group in _metric_groups(obs):
            periods = sorted(str(value) for value in group["period"].dropna().unique())
            period_set = set(periods)
            for period in periods:
                if len(period) < 7:
                    continue
                previous = f"{int(period[:4]) - 1}-{period[5:7]}"
                if previous not in period_set:
                    continue
                joined = _entity_period_join(group, period, previous)
                if joined.empty:
                    continue
                total_delta = float(joined["delta"].sum())
                if total_delta == 0:
                    continue
                direction = "increase" if total_delta > 0 else "decline"
                if not ((joined["delta"] > 0).any() if direction == "increase" else (joined["delta"] < 0).any()):
                    continue
                specs.append(
                    _spec(
                        "finance_yoy_entity_contribution",
                        {
                            **_key_params(key),
                            "period": period,
                            "previous_period": previous,
                            "direction": direction,
                        },
                        [
                            {"op": "load_table", "table_hint": "finance_metric_observations"},
                            {"op": "filter_metric_key"},
                            {"op": "align_period", "mode": "yoy"},
                            {"op": "rollup", "group_by": ["entity"], "agg": "sum"},
                            {"op": "contribution_to_delta"},
                            {"op": "emit_json"},
                        ],
                        ["temporal_alignment", "contribution_to_growth", "denominator_discipline", "grain_control"],
                        ["wrong_yoy_period", "wrong_denominator", "mixes_entity_grains"],
                        "hard",
                    )
                )
        return _interleave_specs(specs, ["entity_level", "source_family", "metric_category"], limit=80)

    def _mom_decline_driver(self) -> list[ProgramSpec]:
        obs = _additive_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for key, group in _metric_groups(obs):
            periods = sorted(str(value) for value in group["period"].dropna().unique())
            period_set = set(periods)
            for period in periods:
                if len(period) < 7 or period.endswith("-01"):
                    continue
                previous = str(pd.Period(period, freq="M") - 1)
                if previous not in period_set:
                    continue
                joined = _entity_period_join(group, period, previous)
                if joined.empty:
                    continue
                total_delta = float(joined["delta"].sum())
                if total_delta >= 0 or not (joined["delta"] < 0).any():
                    continue
                specs.append(
                    _spec(
                        "finance_mom_decline_driver",
                        {
                            **_key_params(key),
                            "period": period,
                            "previous_period": previous,
                            "k": 3,
                        },
                        [
                            {"op": "load_table", "table_hint": "finance_metric_observations"},
                            {"op": "filter_metric_key"},
                            {"op": "align_period", "mode": "mom"},
                            {"op": "rollup", "group_by": ["entity"], "agg": "sum"},
                            {"op": "rank_decline_drivers", "k": 3},
                            {"op": "emit_json"},
                        ],
                        ["driver_ranking", "temporal_alignment", "causal_overclaim", "denominator_discipline"],
                        ["causal_overclaim", "uses_positive_delta_as_decline_driver", "wrong_mom_period"],
                        "hard",
                    )
                )
        return _interleave_specs(specs, ["entity_level", "source_family", "metric_category"], limit=80)

    def _ratio_sustained_breach(self) -> list[ProgramSpec]:
        obs = _ratio_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for key, group in _metric_groups(obs):
            for entity, entity_group in group.groupby("entity", dropna=False):
                values = pd.to_numeric(entity_group["value"], errors="coerce").dropna()
                if len(values) < 4:
                    continue
                threshold = float(values.quantile(0.4))
                ordered = entity_group.sort_values("period").copy()
                ordered["_below"] = pd.to_numeric(ordered["value"], errors="coerce") < threshold
                if not _consecutive_windows(ordered, "period", "_below", 2, value_col="value"):
                    continue
                specs.append(
                    _spec(
                        "finance_ratio_sustained_breach",
                        {
                            **_key_params(key),
                            "entity": str(entity),
                            "threshold": round(threshold, 10),
                            "direction": "below",
                            "min_len": 2,
                        },
                        [
                            {"op": "load_table", "table_hint": "finance_metric_observations"},
                            {"op": "filter_metric_key"},
                            {"op": "filter_entity"},
                            {"op": "derive_threshold", "method": "p40"},
                            {"op": "consecutive_condition", "min_len": 2},
                            {"op": "emit_json"},
                        ],
                        ["incident_boundary", "consecutive_condition", "threshold_reasoning"],
                        ["boundary_inflation", "ignores_threshold_derivation", "drops_sustained_condition"],
                        "hard",
                    )
                )
        return _interleave_specs(specs, ["entity_level", "source_family", "metric_category"], limit=80)

    def _grain_scope_guard(self) -> list[ProgramSpec]:
        obs = _additive_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for (metric_category, unit), group in obs.groupby(
            ["metric_category", "unit"], dropna=False
        ):
            for period, period_group in group.groupby("period", dropna=False):
                levels = sorted(str(value) for value in period_group["entity_level"].dropna().unique())
                if len(levels) < 2:
                    continue
                specs.append(
                    _spec(
                        "finance_grain_scope_guard",
                        {
                            "source_family": "all_source_families",
                            "metric_category": str(metric_category),
                            "metric_name": "all_metrics_in_category",
                            "unit": str(unit),
                            "period": str(period),
                            "entity_levels": levels,
                        },
                        [
                            {"op": "load_table", "table_hint": "finance_metric_observations"},
                            {"op": "filter_metric_name"},
                            {"op": "filter_period"},
                            {"op": "rollup", "group_by": ["entity_level"], "agg": "sum"},
                            {"op": "scope_guard", "rule": "do_not_mix_grains"},
                            {"op": "emit_json"},
                        ],
                        ["grain_control", "scope_guard", "aggregation"],
                        ["mixes_entity_grains", "double_counts_rollups", "missing_scope_warning"],
                        "medium",
                        has_red_herring=True,
                    )
                )
        return _interleave_specs(specs, ["metric_category", "unit"], limit=60)

    def _insufficient_period_abstention(self) -> list[ProgramSpec]:
        obs = _additive_observations(self._finance_tables().observations)
        specs: list[ProgramSpec] = []
        for key, group in _metric_groups(obs):
            for entity, entity_group in group.groupby("entity", dropna=False):
                periods = sorted(str(value) for value in entity_group["period"].dropna().unique())
                period_set = set(periods)
                for period in periods:
                    if len(period) < 7:
                        continue
                    previous = f"{int(period[:4]) - 1}-{period[5:7]}"
                    if previous in period_set:
                        continue
                    specs.append(
                        _spec(
                            "finance_insufficient_period_abstention",
                            {
                                **_key_params(key),
                                "entity": str(entity),
                                "period": period,
                                "required_previous_period": previous,
                            },
                            [
                                {"op": "load_table", "table_hint": "finance_metric_observations"},
                                {"op": "filter_metric_key"},
                                {"op": "filter_entity"},
                                {"op": "require_period_pair", "mode": "yoy"},
                                {"op": "abstain_if_missing"},
                                {"op": "emit_json"},
                            ],
                            ["abstention", "missingness_detection", "temporal_alignment"],
                            ["answers_despite_missing_evidence", "hides_missing_prior_period", "fabricates_reference_period"],
                            "stress",
                            requires_abstention=True,
                        )
                    )
        return _interleave_specs(specs, ["entity_level", "source_family", "metric_category"], limit=80)

    def _source_family_coverage_audit(self) -> list[ProgramSpec]:
        coverage = self._finance_tables().coverage
        if coverage.empty:
            return []
        specs: list[ProgramSpec] = []
        grouped = (
            coverage.groupby("source_family", dropna=False)
            .agg(
                profiles=("source_table_id", "count"),
                included=("status", lambda values: int((values == "included").sum())),
                observations=("observation_rows", "sum"),
                entities=("entity_count", "max"),
                metrics=("metric_count", "max"),
            )
            .sort_values("observations", ascending=False)
        )
        for source_family in grouped.head(30).index:
            specs.append(
                _spec(
                    "finance_source_family_coverage_audit",
                    {"source_family": str(source_family)},
                    [
                        {"op": "load_table", "table_hint": "source_family_coverage"},
                        {"op": "group_by", "keys": ["source_family"]},
                        {"op": "summarize_adapter_coverage"},
                        {"op": "rank_source_families", "metric": "observation_rows"},
                        {"op": "emit_json"},
                    ],
                    ["data_readiness_audit", "coverage_accounting", "source_grounding"],
                    ["confuses_profile_count_with_observation_count", "hides_skipped_profiles", "wrong_source_family"],
                    "medium",
                )
            )
        return specs


class FinanceObservationExecutor:
    def __init__(self, registry: TableRegistry):
        self.registry = registry
        self._tables: FinanceTables | None = None

    def execute(self, spec: ProgramSpec) -> ExecutionResult:
        handler = {
            "finance_top_entity_concentration": self._execute_top_entity_concentration,
            "finance_yoy_entity_contribution": self._execute_yoy_entity_contribution,
            "finance_mom_decline_driver": self._execute_mom_decline_driver,
            "finance_ratio_sustained_breach": self._execute_ratio_sustained_breach,
            "finance_grain_scope_guard": self._execute_grain_scope_guard,
            "finance_insufficient_period_abstention": self._execute_insufficient_period_abstention,
            "finance_source_family_coverage_audit": self._execute_source_family_coverage_audit,
        }[spec.task_family]
        return _clean_result(handler(spec))

    def gold_program(self, spec: ProgramSpec) -> str:
        return json.dumps(
            {"family": spec.task_family, "params": spec.params, "operations": spec.operations},
            ensure_ascii=False,
            sort_keys=True,
        )

    def _finance_tables(self) -> FinanceTables:
        if self._tables is None:
            self._tables = load_finance_tables(self.registry)
        return self._tables

    def _execute_top_entity_concentration(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = _metric_subset(tables.observations, spec.params)
        frame = frame[frame["period"].astype(str) == spec.params["period"]].copy()
        if frame.empty:
            raise ValueError("no rows for requested period and metric")
        rollup = _entity_rollup(frame)
        total = float(rollup["value"].sum())
        if total <= 0:
            raise ValueError("non-positive total")
        top = rollup.sort_values("value", ascending=False).head(spec.params["k"]).copy()
        top["share"] = top["value"] / total
        answer = {
            "period": spec.params["period"],
            "metric": _metric_label(spec.params),
            "entity_level": spec.params["entity_level"],
            "top_entities": top[["entity", "value", "share"]].to_dict(orient="records"),
            "total_value": total,
            "top_k_share": float(top["value"].sum() / total),
        }
        evidence = _observation_evidence(
            tables.observation_profile,
            frame,
            [{"period": spec.params["period"]}],
            {"entity_count": int(rollup["entity"].nunique()), "total_value": total},
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_yoy_entity_contribution(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = _metric_subset(tables.observations, spec.params)
        joined = _entity_period_join(frame, spec.params["period"], spec.params["previous_period"])
        if joined.empty:
            raise ValueError("no overlapping current/reference entities")
        total_delta = float(joined["delta"].sum())
        if total_delta == 0:
            raise ValueError("zero total delta")
        if spec.params["direction"] == "increase":
            candidates = joined[joined["delta"] > 0].copy()
        else:
            candidates = joined[joined["delta"] < 0].copy()
        if candidates.empty:
            raise ValueError("no contribution candidate matching direction")
        candidates["contribution_rate"] = candidates["delta"] / total_delta
        winner = candidates.sort_values("contribution_rate", ascending=False).iloc[0]
        answer = {
            "entity": winner["entity"],
            "entity_level": spec.params["entity_level"],
            "period": spec.params["period"],
            "previous_period": spec.params["previous_period"],
            "metric": _metric_label(spec.params),
            "direction": spec.params["direction"],
            "current_value": winner["current"],
            "previous_value": winner["previous"],
            "delta": winner["delta"],
            "total_delta": total_delta,
            "contribution_rate": winner["contribution_rate"],
        }
        evidence_rows = frame[frame["period"].astype(str).isin([spec.params["period"], spec.params["previous_period"]])]
        evidence = _observation_evidence(
            tables.observation_profile,
            evidence_rows,
            [{"current": spec.params["period"], "reference": spec.params["previous_period"]}],
            {"candidate_contributions": candidates.head(20).to_dict(orient="records"), "total_delta": total_delta},
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_mom_decline_driver(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = _metric_subset(tables.observations, spec.params)
        joined = _entity_period_join(frame, spec.params["period"], spec.params["previous_period"])
        if joined.empty:
            raise ValueError("no overlapping current/reference entities")
        total_delta = float(joined["delta"].sum())
        if total_delta >= 0:
            raise ValueError("total did not decline")
        drivers = joined[joined["delta"] < 0].copy()
        if drivers.empty:
            raise ValueError("no negative entity drivers")
        drivers["decline_contribution_rate"] = drivers["delta"] / total_delta
        drivers = drivers.sort_values("decline_contribution_rate", ascending=False).head(spec.params["k"])
        answer = {
            "period": spec.params["period"],
            "previous_period": spec.params["previous_period"],
            "metric": _metric_label(spec.params),
            "drivers": drivers[["entity", "current", "previous", "delta", "decline_contribution_rate"]].to_dict(orient="records"),
            "total_decline": total_delta,
            "hedge": "该排名是 accounting contribution，不构成确定因果判断。",
        }
        evidence_rows = frame[frame["period"].astype(str).isin([spec.params["period"], spec.params["previous_period"]])]
        evidence = _observation_evidence(
            tables.observation_profile,
            evidence_rows,
            [{"current": spec.params["period"], "reference": spec.params["previous_period"]}],
            {"total_delta": total_delta},
            assumptions=["Negative deltas are ranked by share of total negative change."],
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_ratio_sustained_breach(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = _metric_subset(tables.observations, spec.params)
        frame = frame[frame["entity"].astype(str) == spec.params["entity"]].copy()
        if frame.empty:
            raise ValueError("no rows for requested entity and ratio metric")
        threshold = float(spec.params["threshold"])
        frame["_breach"] = pd.to_numeric(frame["value"], errors="coerce") < threshold
        windows = _consecutive_windows(frame, "period", "_breach", spec.params["min_len"], value_col="value")
        if not windows:
            raise ValueError("no sustained breach window")
        chosen = sorted(windows, key=lambda item: (item["length"], -item["min_value"]), reverse=True)[0]
        answer = {
            "metric": _metric_label(spec.params),
            "entity": spec.params["entity"],
            "entity_level": spec.params["entity_level"],
            "direction": spec.params["direction"],
            "threshold": threshold,
            "start_period": chosen["start_period"],
            "end_period": chosen["end_period"],
            "length": chosen["length"],
            "min_value": chosen["min_value"],
        }
        evidence = _observation_evidence(
            tables.observation_profile,
            frame,
            [{"start": chosen["start_period"], "end": chosen["end_period"]}],
            {"candidate_windows": windows, "threshold_derivation": "p40 for metric/entity series"},
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_grain_scope_guard(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = tables.observations.copy()
        if spec.params.get("source_family") != "all_source_families":
            frame = frame[frame["source_family"].astype(str) == str(spec.params["source_family"])]
        for key in ["metric_category", "unit"]:
            frame = frame[frame[key].astype(str) == str(spec.params[key])]
        if spec.params.get("metric_name") != "all_metrics_in_category":
            frame = frame[frame["metric_name"].astype(str) == str(spec.params["metric_name"])]
        frame = frame[frame["period"].astype(str) == spec.params["period"]]
        frame = frame[frame["entity_level"].astype(str).isin(spec.params["entity_levels"])]
        if frame.empty:
            raise ValueError("no rows for requested grain comparison")
        by_grain = (
            frame.groupby("entity_level", dropna=False)
            .agg(
                total_value=("value", "sum"),
                entity_count=("entity", "nunique"),
                metric_count=("metric_name", "nunique"),
                observation_rows=("value", "count"),
            )
            .reset_index()
            .sort_values("entity_level")
        )
        answer = {
            "period": spec.params["period"],
            "metric": _metric_label(spec.params),
            "by_grain": by_grain.to_dict(orient="records"),
            "scope_warning": "不同 entity_level 的观测口径不同，不能直接相加成一个总体。",
        }
        evidence = _observation_evidence(
            tables.observation_profile,
            frame,
            [spec.params["period"]],
            {"entity_levels": spec.params["entity_levels"]},
            assumptions=["Each entity_level is reported separately to avoid double counting or scope mixing."],
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_insufficient_period_abstention(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        frame = _metric_subset(tables.observations, spec.params)
        frame = frame[frame["entity"].astype(str) == spec.params["entity"]].copy()
        current = frame[frame["period"].astype(str) == spec.params["period"]]
        previous = frame[frame["period"].astype(str) == spec.params["required_previous_period"]]
        missing: list[str] = []
        if current.empty:
            missing.append(f"{spec.params['entity']} {spec.params['period']} row")
        if previous.empty:
            missing.append(f"{spec.params['entity']} {spec.params['required_previous_period']} row")
        if not missing:
            raise ValueError("abstention family unexpectedly has complete evidence")
        reason = "缺少必需证据: " + ", ".join(missing)
        answer = {
            "abstain": True,
            "reason": reason,
            "missing_evidence": missing,
            "available_evidence": current[["period", "entity", "value"]].head(20).to_dict(orient="records"),
        }
        evidence = _observation_evidence(
            tables.observation_profile,
            frame[frame["period"].astype(str).isin([spec.params["period"], spec.params["required_previous_period"]])],
            [{"current": spec.params["period"], "required_reference": spec.params["required_previous_period"]}],
            {"missing_evidence": missing},
            assumptions=["YoY comparison requires both current and previous-year period at the same metric/entity grain."],
            abstention_reason=reason,
        )
        return _result(answer, evidence, [tables.observation_profile])

    def _execute_source_family_coverage_audit(self, spec: ProgramSpec) -> ExecutionResult:
        tables = self._finance_tables()
        if tables.coverage_profile is None or tables.coverage.empty:
            raise ValueError("source family coverage table is unavailable")
        coverage = tables.coverage.copy()
        grouped = (
            coverage.groupby("source_family", dropna=False)
            .agg(
                profiles=("source_table_id", "count"),
                included_profiles=("status", lambda values: int((values == "included").sum())),
                skipped_profiles=("status", lambda values: int((values != "included").sum())),
                observation_rows=("observation_rows", "sum"),
                max_entities=("entity_count", "max"),
                max_metrics=("metric_count", "max"),
            )
            .reset_index()
        )
        target = grouped[grouped["source_family"].astype(str) == spec.params["source_family"]]
        if target.empty:
            raise ValueError("requested source family not found")
        target_row = target.iloc[0]
        ranked = grouped.sort_values("observation_rows", ascending=False).reset_index(drop=True)
        rank = int(ranked.index[ranked["source_family"].astype(str) == spec.params["source_family"]][0] + 1)
        answer = {
            "source_family": spec.params["source_family"],
            "observation_rows": int(target_row["observation_rows"]),
            "total_profiles": int(target_row["profiles"]),
            "included_profiles": int(target_row["included_profiles"]),
            "skipped_profiles": int(target_row["skipped_profiles"]),
            "max_entities": int(target_row["max_entities"]),
            "max_metrics": int(target_row["max_metrics"]),
            "observation_rank": rank,
        }
        evidence = build_evidence(
            tables=[tables.coverage_profile.table_id],
            columns=[
                "source_family",
                "status",
                "source_rows_read",
                "observation_rows",
                "entity_count",
                "metric_count",
            ],
            rows=coverage[coverage["source_family"].astype(str) == spec.params["source_family"]].head(20).to_dict(orient="records"),
            time_windows=["adapter_coverage"],
            intermediate_values={"ranked_source_families": ranked.head(20).to_dict(orient="records")},
        )
        return _result(answer, evidence, [tables.coverage_profile])


def render_finance_question(spec: ProgramSpec, *, mode: str = "explicit_tables", data_files: list[str] | None = None) -> str:
    prefix = ""
    if mode == "explicit_tables" and data_files:
        prefix = f"可使用数据表：{'、'.join(data_files[:2])}。"
    p = spec.params
    family = spec.task_family
    if family == "finance_top_entity_concentration":
        metric = _metric_label(p)
        body = (
            f"在{p['period']}，按 `{p['entity_level']}` grain 统计 `{metric}`，"
            f"哪些实体贡献最高？请给出 top-{p['k']}、总值和 top-{p['k']} share。"
        )
    elif family == "finance_yoy_entity_contribution":
        metric = _metric_label(p)
        body = (
            f"比较{p['period']}与{p['previous_period']}的 `{metric}`，"
            f"在 `{p['entity_level']}` grain 中哪个实体对整体{p['direction']}贡献最大？"
            "请给出当前值、同期值、delta、total_delta 和 contribution_rate。"
        )
    elif family == "finance_mom_decline_driver":
        metric = _metric_label(p)
        body = (
            f"`{metric}` 在{p['period']}较{p['previous_period']}整体下降时，"
            f"哪些 `{p['entity_level']}` 实体是 top-{p['k']} accounting decline drivers？"
            "请说明这只是 contribution ranking，不是确定因果。"
        )
    elif family == "finance_ratio_sustained_breach":
        metric = _metric_label(p)
        body = (
            f"对 `{p['entity']}` 的 `{metric}`，找出连续至少{p['min_len']}个月"
            f"{p['direction']} {p['threshold']} 的主 breach window；不要扩进前置波动或恢复尾巴。"
        )
    elif family == "finance_grain_scope_guard":
        metric = _metric_label(p)
        body = (
            f"在{p['period']}，分别按 `{', '.join(p['entity_levels'])}` grain 汇总 `{metric}`。"
            "请分别给出各 grain 的 total/entity_count，并说明为什么不能把不同 grain 直接相加。"
        )
    elif family == "finance_insufficient_period_abstention":
        metric = _metric_label(p)
        body = (
            f"请判断 `{p['entity']}` 的 `{metric}` 在{p['period']}相对"
            f"{p['required_previous_period']}的同比变化；如果缺少同 grain/reference period 证据，请拒答并列出缺失证据。"
        )
    elif family == "finance_source_family_coverage_audit":
        body = (
            f"审计 adapter 覆盖情况：`{p['source_family']}` 贡献了多少 observation rows，"
            "有多少 profile entries 被 included/skipped，按 observation_rows 的 rank 是多少？"
        )
    else:
        raise ValueError(f"unknown finance family: {family}")
    if p.get("variant") is not None:
        body += f" 请作为 stress variant {p['variant']} 独立作答。"
    return prefix + body


def finance_profile_has_observations(profile_dir: str | Any) -> bool:
    registry = TableRegistry(profile_dir, ".")
    return registry.find_by_stem("finance_metric_observations") is not None


def load_finance_tables(registry: TableRegistry) -> FinanceTables:
    observation_profile = registry.find_by_stem("finance_metric_observations")
    if observation_profile is None:
        raise ValueError("finance_metric_observations table is required")
    observations = registry.load_table(observation_profile.table_id)
    observations = observations.copy()
    observations["period"] = observations["period"].fillna("").astype(str)
    observations["value"] = pd.to_numeric(observations["value"], errors="coerce")
    observations = observations.dropna(subset=["value"])

    coverage_profile = registry.find_by_stem("source_family_coverage")
    coverage = pd.DataFrame()
    if coverage_profile is not None:
        coverage = registry.load_table(coverage_profile.table_id).copy()
        for column in ["source_rows_read", "observation_rows", "entity_count", "metric_count"]:
            if column in coverage.columns:
                coverage[column] = pd.to_numeric(coverage[column], errors="coerce").fillna(0).astype(int)
    return FinanceTables(observation_profile, observations, coverage_profile, coverage)


def _additive_observations(frame: pd.DataFrame) -> pd.DataFrame:
    return frame[
        (frame["period"].astype(str) != "")
        & (frame["metric_category"].isin(ADDITIVE_CATEGORIES))
        & (~frame["unit"].isin(["ratio", "rank"]))
    ].copy()


def _ratio_observations(frame: pd.DataFrame) -> pd.DataFrame:
    ratio = frame[
        (frame["period"].astype(str) != "")
        & (frame["metric_category"].isin(RATIO_CATEGORIES))
        & (frame["unit"] == "ratio")
    ].copy()
    values = pd.to_numeric(ratio["value"], errors="coerce")
    names = ratio["metric_name"].astype(str)
    ratio_name_mask = names.map(_metric_name_is_ratio_like).astype(bool)
    ratio = ratio[
        values.between(0, MAX_RATIO_VALUE, inclusive="both")
        & ratio_name_mask
    ].copy()
    return ratio


def _metric_groups(frame: pd.DataFrame) -> Any:
    return frame.groupby(["entity_level", "source_family", "metric_category", "metric_name", "unit"], dropna=False)


def _key_params(key: tuple[Any, ...]) -> dict[str, str]:
    entity_level, source_family, metric_category, metric_name, unit = key
    return {
        "entity_level": str(entity_level),
        "source_family": str(source_family),
        "metric_category": str(metric_category),
        "metric_name": str(metric_name),
        "unit": str(unit),
    }


def _metric_subset(frame: pd.DataFrame, params: dict[str, Any]) -> pd.DataFrame:
    subset = frame.copy()
    for key in ["entity_level", "source_family", "metric_category", "metric_name", "unit"]:
        subset = subset[subset[key].astype(str) == str(params[key])]
    return subset


def _entity_rollup(frame: pd.DataFrame) -> pd.DataFrame:
    return (
        frame.groupby("entity", dropna=False)["value"]
        .sum()
        .reset_index()
        .sort_values("value", ascending=False)
    )


def _entity_period_join(frame: pd.DataFrame, period: str, previous_period: str) -> pd.DataFrame:
    current = _entity_rollup(frame[frame["period"].astype(str) == period]).rename(columns={"value": "current"})
    previous = _entity_rollup(frame[frame["period"].astype(str) == previous_period]).rename(columns={"value": "previous"})
    joined = current.merge(previous, on="entity", how="inner")
    if joined.empty:
        return joined
    joined["delta"] = joined["current"] - joined["previous"]
    return joined


def _metric_label(params: dict[str, Any]) -> str:
    metric_name = _readable_metric_name(str(params["metric_name"]))
    return f"{params['metric_category']}::{params['source_family']}::{metric_name} ({params.get('unit', 'unknown')})"


def _readable_metric_name(metric_name: str) -> str:
    parts = [part for part in str(metric_name).split("_") if part]
    if len(parts) >= 2 and parts[-1] in parts[:-1]:
        metric_name = parts[-1]
    return re.sub(r"20\d{2}年", "", metric_name).strip("_")


def _metric_name_is_ratio_like(metric_name: str) -> bool:
    parts = [part for part in str(metric_name).split("_") if part]
    leaf = parts[-1] if parts else str(metric_name)
    if any(token in leaf for token in AMOUNT_LIKE_TOKENS):
        return False
    return any(token in leaf for token in RATIO_LIKE_TOKENS)


def _spec(
    family: str,
    params: dict[str, Any],
    operations: list[dict[str, Any]],
    skills: list[str],
    failure_modes: list[str],
    difficulty: str,
    *,
    has_red_herring: bool = False,
    requires_abstention: bool = False,
) -> ProgramSpec:
    return ProgramSpec(
        task_family=family,
        params=params,
        operations=operations,
        required_skills=skills,
        expected_failure_modes=failure_modes,
        difficulty=difficulty,
        has_red_herring=has_red_herring,
        requires_abstention=requires_abstention,
    )


def _observation_evidence(
    profile: TableProfile,
    frame: pd.DataFrame,
    time_windows: list[dict[str, str] | str],
    intermediate_values: dict[str, Any],
    *,
    assumptions: list[str] | None = None,
    abstention_reason: str | None = None,
) -> dict[str, Any]:
    columns = [
        "period",
        "entity_level",
        "entity",
        "metric_name",
        "metric_category",
        "value",
        "unit",
        "source_family",
        "source_sheet",
    ]
    existing = [column for column in columns if column in frame.columns]
    evidence_rows = frame[existing].drop_duplicates().head(20).to_dict(orient="records")
    return build_evidence(
        tables=[profile.table_id],
        columns=existing,
        rows=evidence_rows,
        time_windows=time_windows,
        intermediate_values=intermediate_values,
        assumptions=assumptions,
        abstention_reason=abstention_reason,
    )


def _result(answer: dict[str, Any], evidence: dict[str, Any], profiles: list[TableProfile]) -> ExecutionResult:
    return ExecutionResult(
        gold_answer=answer,
        gold_evidence=evidence,
        data_files=sorted({profile.file_path for profile in profiles}),
        execution_log={"tables": [profile.table_id for profile in profiles], "row_evidence_count": len(evidence.get("rows", []))},
    )


def _consecutive_windows(
    frame: pd.DataFrame,
    period_col: str,
    condition_col: str,
    min_len: int,
    *,
    value_col: str,
) -> list[dict[str, Any]]:
    rows = frame.sort_values(period_col).to_dict(orient="records")
    windows: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    previous_period: pd.Period | None = None
    for row in rows:
        period = pd.Period(str(row[period_col]), freq="M")
        is_contiguous = previous_period is None or period == previous_period + 1
        if row.get(condition_col) and is_contiguous:
            current.append(row)
        else:
            _append_window(windows, current, period_col, min_len, value_col)
            current = [row] if row.get(condition_col) else []
        previous_period = period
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


def _interleave_specs(specs: list[ProgramSpec], key_fields: list[str], *, limit: int) -> list[ProgramSpec]:
    buckets: dict[tuple[Any, ...], list[ProgramSpec]] = {}
    order: list[tuple[Any, ...]] = []
    for spec in specs:
        key = tuple(spec.params.get(field) for field in key_fields)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(spec)

    selected: list[ProgramSpec] = []
    while len(selected) < limit:
        advanced = False
        for key in order:
            bucket = buckets[key]
            if not bucket:
                continue
            selected.append(bucket.pop(0))
            advanced = True
            if len(selected) >= limit:
                break
        if not advanced:
            break
    return selected


def _family_targets(num_questions: int, *, min_per_family: int) -> dict[str, int]:
    targets = {family: 0 for family in FINANCE_FAMILIES}
    if num_questions <= 0:
        return targets
    floor = min(min_per_family, max(1, num_questions // len(FINANCE_FAMILIES)))
    for family in FINANCE_FAMILIES:
        if sum(targets.values()) < num_questions:
            targets[family] = floor
    index = 0
    while sum(targets.values()) < num_questions:
        targets[FINANCE_FAMILIES[index % len(FINANCE_FAMILIES)]] += 1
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
        expanded.append(
            ProgramSpec(
                task_family=base.task_family,
                params=params,
                operations=operations,
                required_skills=base.required_skills,
                expected_failure_modes=base.expected_failure_modes,
                difficulty=base.difficulty,
                has_red_herring=base.has_red_herring,
                requires_abstention=base.requires_abstention,
            )
        )
        cursor += 1
    return expanded


def _clean_result(value: Any) -> Any:
    if isinstance(value, ExecutionResult):
        return ExecutionResult(
            gold_answer=_clean_result(value.gold_answer),
            gold_evidence=_clean_result(value.gold_evidence),
            data_files=_clean_result(value.data_files),
            execution_log=_clean_result(value.execution_log),
        )
    if isinstance(value, dict):
        return {str(key): _clean_result(inner) for key, inner in value.items()}
    if isinstance(value, list):
        return [_clean_result(item) for item in value]
    if isinstance(value, tuple):
        return [_clean_result(item) for item in value]
    if isinstance(value, (pd.Timestamp, pd.Period)):
        return str(value)
    if hasattr(value, "item"):
        return _clean_result(value.item())
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value
