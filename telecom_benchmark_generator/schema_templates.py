from __future__ import annotations

from copy import deepcopy
from typing import Any


BASE_SCORING = {
    "method": "schema_and_evidence",
    "requires_gold_program_match": False,
    "numeric_tolerance": 1e-6,
    "partial_credit": {
        "schema": 0.2,
        "evidence": 0.3,
        "calculation": 0.4,
        "hedging_or_abstention": 0.1,
    },
}


FAMILY_SCHEMAS: dict[str, dict[str, Any]] = {
    "A_yoy_contribution_decomposition": {
        "type": "object",
        "required": [
            "province",
            "current_revenue",
            "previous_revenue",
            "growth_amount",
            "national_growth_amount",
            "contribution_rate",
        ],
    },
    "B_hierarchical_reversal": {
        "type": "object",
        "required": [
            "province",
            "overall_yoy_positive",
            "negative_cities",
            "negative_growth_total",
        ],
    },
    "C_cumulative_to_monthly_definition_switch": {
        "type": "object",
        "required": [
            "period",
            "province",
            "monthly_current",
            "monthly_previous",
            "mom_rate",
            "decline_amount",
        ],
    },
    "D_multi_table_reconciliation": {
        "type": "object",
        "required": [
            "inconsistent_months",
            "max_difference",
            "max_difference_period",
            "max_difference_province",
        ],
    },
    "E_coverage_rule_scope": {
        "type": "object",
        "required": [
            "metric",
            "period",
            "coverage_rule_applies",
            "value_without_coverage_filter",
            "incorrect_value_if_filtered",
            "explanation",
        ],
    },
    "F_abstention_insufficient_evidence": {
        "type": "object",
        "required": [
            "abstain",
            "reason",
            "missing_evidence",
        ],
    },
    "G_primary_driver_ranking_with_hedge": {
        "type": "object",
        "required": [
            "period",
            "drivers",
            "total_decline",
            "hedge",
        ],
    },
    "H_boundary_sustained_incident": {
        "type": "object",
        "required": [
            "metric",
            "entity",
            "start_period",
            "end_period",
            "length",
            "threshold",
        ],
    },
    "finance_top_entity_concentration": {
        "type": "object",
        "required": [
            "period",
            "metric",
            "entity_level",
            "top_entities",
            "total_value",
            "top_k_share",
        ],
    },
    "finance_yoy_entity_contribution": {
        "type": "object",
        "required": [
            "entity",
            "entity_level",
            "period",
            "previous_period",
            "metric",
            "direction",
            "current_value",
            "previous_value",
            "delta",
            "total_delta",
            "contribution_rate",
        ],
    },
    "finance_mom_decline_driver": {
        "type": "object",
        "required": [
            "period",
            "previous_period",
            "metric",
            "drivers",
            "total_decline",
            "hedge",
        ],
    },
    "finance_ratio_sustained_breach": {
        "type": "object",
        "required": [
            "metric",
            "entity",
            "entity_level",
            "direction",
            "threshold",
            "start_period",
            "end_period",
            "length",
        ],
    },
    "finance_grain_scope_guard": {
        "type": "object",
        "required": [
            "period",
            "metric",
            "by_grain",
            "scope_warning",
        ],
    },
    "finance_insufficient_period_abstention": {
        "type": "object",
        "required": [
            "abstain",
            "reason",
            "missing_evidence",
            "available_evidence",
        ],
    },
    "finance_source_family_coverage_audit": {
        "type": "object",
        "required": [
            "source_family",
            "observation_rows",
            "total_profiles",
            "included_profiles",
            "skipped_profiles",
            "max_entities",
            "max_metrics",
            "observation_rank",
        ],
    },
}


def expected_output_schema(family: str) -> dict[str, Any]:
    return deepcopy(FAMILY_SCHEMAS[family])


def scoring_template() -> dict[str, Any]:
    return deepcopy(BASE_SCORING)
