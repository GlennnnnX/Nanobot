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
}


def expected_output_schema(family: str) -> dict[str, Any]:
    return deepcopy(FAMILY_SCHEMAS[family])


def scoring_template() -> dict[str, Any]:
    return deepcopy(BASE_SCORING)
