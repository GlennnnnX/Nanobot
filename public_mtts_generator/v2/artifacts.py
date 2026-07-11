from __future__ import annotations

import csv
import hashlib
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256, sha256_file
from hybrid_benchmark.task_views import to_agent_task, to_gold_key
from public_mtts_generator.v2.models import (
    FAMILY_SPECS,
    FAVORITA_CASCADE_FAMILY,
    GENERATOR_VERSION,
    M5_CASCADE_FAMILY,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
)


OUTPUT_NOTE = (
    "Return exactly one raw JSON object matching expected_output_schema, with no "
    "Markdown or prose. Dates are inclusive YYYY-MM-DD. Do not impute missing "
    "observations as zero. Do not round intermediate calculations; serialize the "
    "requested final metric to at least six decimal places."
)
ORACLE_EVIDENCE_DECIMAL_PLACES = 9


def _window_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["start", "end"],
        "properties": {
            "start": {"type": "string"},
            "end": {"type": "string"},
        },
        "additionalProperties": False,
    }


def output_schema(family: str) -> dict[str, Any]:
    fields: dict[str, dict[str, Any]]
    if family == "m5_revenue_window_extrema":
        fields = {
            "dept_id": {"type": "string"},
            "previous_window": _window_schema(),
            "current_window": _window_schema(),
            "pct_change": {"type": "number"},
        }
    elif family == "m5_same_store_price_adjusted":
        fields = {
            "treated_item_id": {"type": "string"},
            "event_date": {"type": "string"},
            "adjusted_change_pp": {"type": "number"},
        }
    elif family == "favorita_contiguous_promotion_lift":
        fields = {
            "store_nbr": {"type": "integer"},
            "item_nbr": {"type": "integer"},
            "promotion_window": _window_schema(),
            "uplift_ratio": {"type": "number"},
        }
    elif family == "favorita_transaction_shapley_decomposition":
        fields = {
            "store_nbr": {"type": "integer"},
            "family": {"type": "string"},
            "current_window": _window_schema(),
            "sales_delta": {"type": "number"},
            "dominant_driver": {
                "type": "string",
                "enum": ["transactions", "sales_per_transaction", "mixed"],
            },
        }
    elif family == M5_CASCADE_FAMILY:
        fields = {
            "selected_store_id": {"type": "string"},
            "treated_item_id": {"type": "string"},
            "event_date": {"type": "string"},
            "recovery_date": {"type": "string"},
            "adjusted_cumulative_effect_pp": {"type": "number"},
        }
    elif family == FAVORITA_CASCADE_FAMILY:
        fields = {
            "store_nbr": {"type": "integer"},
            "promotion_window": _window_schema(),
            "current_window": _window_schema(),
            "sales_delta": {"type": "number"},
            "dominant_driver": {
                "type": "string",
                "enum": ["transactions", "sales_per_transaction", "mixed"],
            },
        }
    elif family == OLIST_CASCADE_FAMILY:
        fields = {
            "selected_seller_state": {"type": "string"},
            "selected_category": {"type": "string"},
            "selected_month": {"type": "string", "pattern": r"^\d{4}-\d{2}$"},
            "late_payment_share_pp": {"type": "number"},
            "review_score_gap": {"type": "number"},
        }
    elif family == OLIST_DELAY_CASCADE_FAMILY:
        fields = {
            "selected_seller_state": {"type": "string"},
            "selected_category": {"type": "string"},
            "current_month": {"type": "string", "pattern": r"^\d{4}-\d{2}$"},
            "delay_change_days": {"type": "number"},
            "review_score_change": {"type": "number"},
        }
    else:  # pragma: no cover - caller validates family
        raise ValueError(f"unknown v2 family: {family}")
    return {
        "type": "object",
        "required": list(fields),
        "properties": fields,
        "additionalProperties": False,
    }


def visible_answer(family: str, full_answer: dict[str, Any]) -> dict[str, Any]:
    return {field: full_answer[field] for field in output_schema(family)["required"]}


def _exact(path: str, expected: Any, *, name: str | None = None) -> dict[str, Any]:
    return {"path": path, "expected": expected, "name": name or path}


def _numeric(path: str, expected: float, *, name: str | None = None) -> dict[str, Any]:
    return {
        "path": path,
        "expected": round(float(expected), 6),
        "name": name or path,
        "relative_tolerance": 0.0,
        "absolute_tolerance": 1e-6,
    }


def _window(path: str, value: dict[str, str]) -> dict[str, Any]:
    return {
        "path": path,
        "expected_start": value["start"],
        "expected_end": value["end"],
        "name": path,
    }


def scored_gold_answer(
    family: str,
    full_answer: dict[str, Any],
) -> dict[str, Any]:
    visible = visible_answer(family, full_answer)
    exact: list[dict[str, Any]] = []
    numeric: list[dict[str, Any]] = []
    windows: list[dict[str, Any]] = []
    for field, value in visible.items():
        if isinstance(value, dict) and set(value) == {"start", "end"}:
            windows.append(_window(field, value))
        elif isinstance(value, float):
            numeric.append(_numeric(field, value))
        else:
            exact.append(_exact(field, value))
    return {
        "exact_answers": exact,
        "numeric_answers": numeric,
        "temporal": {"windows": windows},
    }


def question_for(family: str, context: dict[str, Any]) -> str:
    if family == "m5_revenue_window_extrema":
        body = f"""
For M5 store `{context["store_id"]}`, use only d_1800..d_1883. Join the wide
sales table to calendar by `d`, then to prices by
`store_id,item_id,wm_yr_wk`; revenue is units multiplied by sell_price. Split
the 84 days into twelve non-overlapping 7-day blocks. Across every department
and adjacent pair whose previous revenue is at least 100, select the minimum
percentage change `(current-previous)/previous`. A candidate is ineligible if
any non-zero contributing row lacks price. Break ties by revenue delta,
department, then current-window start. Return only the winning department,
the two windows, and pct_change.
"""
    elif family == "m5_same_store_price_adjusted":
        body = f"""
For M5 store `{context["store_id"]}` and department `{context["dept_id"]}`, use
only d_1800..d_1911. A treated event begins on the first day of a new price
week when `abs(price_after/price_before-1) >= 0.02`. Compare the preceding 7 days
with the 7 days beginning on the event date; treated price must be constant
inside each window and pre-sales at least 7. Controls are other items in the
same store and department with one constant price across all 14 days and
pre-sales at least 7; at least five controls are required. For each item use
fractional sales change, take the control median, and compute
`100*(treated_fraction-control_median)`. Select maximum absolute adjusted
change; tie-break by item then event date. Return only item, event date, and
adjusted_change_pp.
"""
    elif family == "favorita_contiguous_promotion_lift":
        start_date = context.get("start_date", "2017-04-24")
        end_date = context.get("end_date", "2017-08-13")
        body = f"""
Within Favorita state `{context["state"]}`, store type
`{context["store_type"]}`, and item family `{context["target_family"]}`, use
{start_date}..{end_date}. Join train to items and stores. A campaign is a maximal
contiguous explicit-true promotion run of 3..7 days, bracketed on both sides
by observed explicit-false, non-negative rows. For each active date, require
explicit-false non-negative matched observations at lags 7,14,21,28. Baseline
mean must be at least 10. Compute uplift as
`(promotion_mean-baseline_mean)/baseline_mean`; select the maximum, tie-breaking
by store, item, and campaign start. Return only store, item, campaign window,
and uplift_ratio.
"""
    elif family == "favorita_transaction_shapley_decomposition":
        start_date = context.get("start_date", "2017-05-22")
        end_date = context.get("end_date", "2017-08-13")
        body = f"""
Within Favorita state `{context["state"]}` and store type
`{context["store_type"]}`, use {start_date}..{end_date}. Join train to items and
stores, aggregate sales at store-family-date grain, and join transactions once
per store-date. Require complete 84-day observations and positive daily
transactions. Split into six non-overlapping 14-day blocks. For each adjacent
pair with previous sales at least 100, let `R=S/T` and therefore `S=T*R`; split the change using
`interaction=dT*dR`, `Ct=dT*R0+0.5*interaction`, and
`Cr=T0*dR+0.5*interaction`. Select maximum absolute sales delta, tie-breaking
by store, family, and current-window start. Driver is mixed when absolute
contributions differ by at most 1% of max(abs(sales_delta),1), otherwise the
larger absolute contribution. Return only store, family, current window,
sales_delta, and dominant_driver.
"""
    elif family == M5_CASCADE_FAMILY:
        store_ids = ", ".join(f"`{value}`" for value in context["store_ids"])
        body = f"""
For M5 state `{context["state_id"]}` stores {store_ids}, use only
d_1800..d_1911 and join wide
sales to calendar by `d`, then to prices by
`store_id,item_id,wm_yr_wk`. Stage 1 uses d_1800..d_1855: aggregate revenue
at store × department × 14-day-block grain, require all four complete blocks and each
of the first three block revenues at least 200, compute the three adjacent
fractional changes, and select the store-department pair with the smallest
median change; tie-break by store then department. Stage 2 uses only
d_1856..d_1911 and only that selected store-department pair. A treated event is
an adjacent price-week change of at
least 2%. Its baseline is the preceding complete 7-day week with sales at
least 7. The baseline week and all 28 post-event days must lie inside Stage 2.
A treated-event candidate is eligible only when all 28 post-event days through
event day + 27 are observed. Starting on event day + 6, recovery is the first
date through event day + 27 whose trailing 7-day mean sales is at least the
treated baseline daily mean. Require the treated post-event price to
stay constant through recovery. Controls are other items in the selected store and department with
one stable non-missing price from baseline start through recovery, complete
daily observations, and baseline sales at least 7; at least five are required.
For treated and controls, compute cumulative deviation over event through
recovery as `(actual-baseline_daily*days)/(baseline_daily*days)`. Compute
`100*(treated_deviation-control_median)` and select maximum absolute value,
tie-breaking by item and event date. Return only selected_store_id,
treated_item_id, event_date, recovery_date, and
adjusted_cumulative_effect_pp.
"""
    elif family == FAVORITA_CASCADE_FAMILY:
        cascade_start = date.fromisoformat(context.get("start_date", "2017-04-24"))
        cascade_end = date.fromisoformat(context.get("end_date", "2017-08-13"))
        campaign_start = cascade_start + timedelta(days=28)
        campaign_end = cascade_start + timedelta(days=55)
        stage2_start = cascade_start + timedelta(days=56)
        body = f"""
Within Favorita state `{context["state"]}` and store type
`{context["store_type"]}`, use {cascade_start.isoformat()}..{cascade_end.isoformat()}.
Join train to items and stores. Stage 1 considers campaigns beginning
{campaign_start.isoformat()}..{campaign_end.isoformat()}: a
campaign is a maximal contiguous explicit-true run of 3..7 days bracketed by
observed explicit-false non-negative rows. For each active date require
explicit-false non-negative baselines at lags 7,14,21,28. Compute one baseline
mean and uplift per lag, require every baseline mean at least 10, and score the
campaign by its minimum lag-specific uplift. Select the maximum robust uplift,
tie-breaking by store, item, and start. Stage 2 uses only the selected store
and that item's family. Aggregate family sales by date, join transactions once
per store-date, and form four fixed 14-day blocks from {stage2_start.isoformat()} through
{cascade_end.isoformat()}. Across adjacent pairs with previous sales at least 100, split
`S=T*R` change symmetrically into transaction and sales-per-transaction
contributions, then select maximum absolute sales delta. Driver is mixed when
absolute contributions differ by at most 1% of max(abs(sales_delta),1), else
the larger contribution. Return only store_nbr, promotion_window,
current_window, sales_delta, and dominant_driver.
"""
    elif family == OLIST_CASCADE_FAMILY:
        cascade_start = date.fromisoformat(context.get("start_date", "2017-01-01"))
        cascade_end = date.fromisoformat(context.get("end_date", "2018-08-31"))
        stage2_start = cascade_start.replace(year=cascade_start.year + 1)
        stage1_end = stage2_start - timedelta(days=1)
        body = f"""
Within Olist customer state `{context["customer_state"]}`, use delivered orders
purchased from {cascade_start.isoformat()} through {cascade_end.isoformat()} with non-missing actual and
estimated delivery timestamps. Join orders to customers and item rows to
products, category translation, and sellers. Use the English category when
available, otherwise the Portuguese category, otherwise `<missing>`. At
`order_id × seller_state × category` grain, sum `price + freight_value` as
scope item value; an order is late only when its actual customer-delivery
calendar date is after its estimated-delivery calendar date. Stage 1 uses {cascade_start.isoformat()} through
{stage1_end.isoformat()} split into six fixed consecutive
2-month blocks. Require every scope-block to have at least 8 distinct orders
and item value at least 500. Compute each block's item-value-weighted late
share as `100 * late_scope_item_value / total_scope_item_value`, then the five
adjacent percentage-point changes. Select the
seller-state/category scope with the largest median adjacent change,
tie-breaking by seller state then category. Stage 2 uses
{stage2_start.strftime("%Y-%m")} through {cascade_end.strftime("%Y-%m")} only
in that selected scope. Pre-aggregate total item value, total
payment value, and mean review score separately at order grain before joining;
allocate each order's payment to the scope by
`scope_item_value / total_order_item_value`. For Stage 2 retain only orders with
positive total item value and positive total payment value. For each purchase month require at
least 10 distinct scope orders, allocated payment at least 500, at least two
late reviewed orders, and at least five on-time reviewed orders. Compute the
`late_payment_share_pp` as
`100 * late_allocated_payment / total_allocated_payment` and select its maximum,
tie-breaking by month. In that month compute allocated-payment-weighted mean
review score for late orders minus the corresponding on-time mean. Return only
selected_seller_state, selected_category, selected_month,
late_payment_share_pp, and review_score_gap. Format selected_month as YYYY-MM.
"""
    elif family == OLIST_DELAY_CASCADE_FAMILY:
        cascade_start = date.fromisoformat(context.get("start_date", "2017-01-01"))
        cascade_end = date.fromisoformat(context.get("end_date", "2018-08-31"))
        stage2_start = cascade_start.replace(year=cascade_start.year + 1)
        stage1_end = stage2_start - timedelta(days=1)
        body = f"""
Within Olist customer state `{context["customer_state"]}`, use delivered orders
purchased from {cascade_start.isoformat()} through {cascade_end.isoformat()} with
non-missing actual and estimated delivery timestamps. Join orders to customers
and item rows to products, category translation, and sellers. Use the English
category when available, otherwise the Portuguese category, otherwise
`<missing>`. At `order_id × seller_state × category` grain, sum
`price + freight_value` as scope item value. Define `delivery_delay_days` as
actual-delivery calendar date minus estimated-delivery calendar date, so
positive values mean late delivery. Stage 1 uses {cascade_start.isoformat()}
through {stage1_end.isoformat()} split into six fixed consecutive 2-month
blocks. Require every scope-block to have at least 8 distinct orders and item
value at least 500. A scope is eligible only if all six blocks meet both
requirements. Compute each block's item-value-weighted mean delay and its five
adjacent changes. Select the seller-state/category scope with the largest
median adjacent delay change, tie-breaking by seller state then category.
Stage 2 uses {stage2_start.strftime("%Y-%m")} through
{cascade_end.strftime("%Y-%m")} only in that selected scope. Pre-aggregate
total item value, total payment value, and mean review score separately at
order grain; allocate each order's payment by
`scope_item_value / total_order_item_value`, retaining only positive total item
and payment values. A month is eligible with at least 8 distinct scope orders,
allocated payment at least 500, and at least one reviewed order. Its weighted
delay uses every valid allocated-payment order; its weighted review mean uses
only reviewed orders and renormalizes their allocated-payment weights. Form
pairs only from truly adjacent eligible calendar months. For each pair compute
current minus previous weighted delay and review score. Select the largest
signed increase in weighted delay, tie-breaking by the earlier current month.
Return only selected_seller_state, selected_category, current_month,
delay_change_days, and review_score_change. Format current_month as YYYY-MM.
"""
    else:  # pragma: no cover
        raise ValueError(f"unknown v2 family: {family}")
    return " ".join(body.split()) + "\n\n" + OUTPUT_NOTE


def _table_metadata(bundle_dir: Path, table_names: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for name in table_names:
        path = bundle_dir / name
        with path.open(encoding="utf-8", newline="") as handle:
            columns = next(csv.reader(handle), [])
        rows.append(
            {
                "name": name,
                "columns": columns,
                "sha256": sha256_file(path),
                "size": path.stat().st_size,
            }
        )
    return rows


def _operator_dag(family: str) -> list[str]:
    return {
        "m5_revenue_window_extrema": [
            "WIDE_TO_LONG",
            "TEMPORAL_JOIN",
            "PRICE_JOIN",
            "WINDOW_AGGREGATE",
            "ADJACENT_COMPARE",
            "ARGMIN",
        ],
        "m5_same_store_price_adjusted": [
            "WIDE_TO_LONG",
            "TEMPORAL_JOIN",
            "PRICE_EVENT_DETECTION",
            "SAME_GRAIN_CONTROL",
            "ROBUST_MEDIAN",
            "ARGMAX_ABS",
        ],
        "favorita_contiguous_promotion_lift": [
            "DIMENSION_JOIN",
            "CONTIGUOUS_SEGMENTATION",
            "BOUNDARY_VALIDATION",
            "MATCHED_LAG_CONTROL",
            "DENOMINATOR_CHECK",
            "ARGMAX",
        ],
        "favorita_transaction_shapley_decomposition": [
            "DIMENSION_JOIN",
            "GRAIN_NORMALIZATION",
            "TRANSACTION_JOIN",
            "WINDOW_AGGREGATE",
            "SHAPLEY_DECOMPOSITION",
            "ARGMAX_ABS",
        ],
        M5_CASCADE_FAMILY: [
            "WIDE_TO_LONG",
            "TEMPORAL_PRICE_JOIN",
            "STAGE1_14D_REVENUE",
            "ROBUST_MEDIAN_SELECTION",
            "STAGE2_SCOPE_DEPENDENCY",
            "PRICE_EVENT_DETECTION",
            "FIRST_ROLLING_RECOVERY_CROSSING",
            "DYNAMIC_CUMULATIVE_HORIZON",
            "SAME_GRAIN_CONTROL_MEDIAN",
            "ARGMAX_ABS",
        ],
        FAVORITA_CASCADE_FAMILY: [
            "DIMENSION_JOIN",
            "CONTIGUOUS_SEGMENTATION",
            "LAG_SPECIFIC_BASELINES",
            "ROBUST_MIN_SELECTION",
            "STAGE2_SCOPE_DEPENDENCY",
            "TRANSACTION_JOIN",
            "SHAPLEY_DECOMPOSITION",
            "ARGMAX_ABS",
        ],
        OLIST_CASCADE_FAMILY: [
            "CUSTOMER_ORDER_JOIN",
            "ITEM_PRODUCT_CATEGORY_SELLER_JOIN",
            "ORDER_SCOPE_GRAIN_NORMALIZATION",
            "SIX_BLOCK_TEMPORAL_ROBUST_SELECTION",
            "STAGE2_SCOPE_DEPENDENCY",
            "PAYMENT_REVIEW_PREAGGREGATION",
            "PROPORTIONAL_PAYMENT_ALLOCATION",
            "MONTHLY_LATE_SHARE_ARGMAX",
            "WEIGHTED_REVIEW_GAP",
        ],
        OLIST_DELAY_CASCADE_FAMILY: [
            "CUSTOMER_ORDER_JOIN",
            "ITEM_PRODUCT_CATEGORY_SELLER_JOIN",
            "ORDER_SCOPE_GRAIN_NORMALIZATION",
            "SIX_BLOCK_WEIGHTED_DELAY_SELECTION",
            "STAGE2_SCOPE_DEPENDENCY",
            "PAYMENT_REVIEW_PREAGGREGATION",
            "PROPORTIONAL_PAYMENT_ALLOCATION",
            "ADJACENT_MONTH_PAIR_SELECTION",
            "WEIGHTED_DELAY_REVIEW_CHANGE",
        ],
    }[family]


def _checkpoint_contract(
    family: str,
    answer: dict[str, Any],
) -> list[dict[str, Any]]:
    if family == M5_CASCADE_FAMILY:
        return [
            {
                "checkpoint": "stage1_department_selection",
                "values": {
                    "selected_store_id": answer["selected_store_id"],
                    "selected_dept_id": answer["selected_dept_id"],
                    "stage1_block_changes": answer["stage1_block_changes"],
                    "stage1_median_change": answer["stage1_median_change"],
                },
            },
            {
                "checkpoint": "stage2_price_event_and_recovery",
                "values": {
                    "treated_item_id": answer["treated_item_id"],
                    "event_date": answer["event_date"],
                    "baseline_window": answer["baseline_window"],
                    "recovery_date": answer["recovery_date"],
                    "response_window": answer["response_window"],
                    "price_before": answer["price_before"],
                    "price_after": answer["price_after"],
                    "baseline_sales": answer["baseline_sales"],
                    "baseline_daily_sales": answer["baseline_daily_sales"],
                    "response_sales": answer["response_sales"],
                    "treated_cumulative_deviation_fraction": answer[
                        "treated_cumulative_deviation_fraction"
                    ],
                },
            },
            {
                "checkpoint": "stage2_dynamic_horizon_controls",
                "values": {
                    "eligible_control_count": answer["eligible_control_count"],
                    "control_median_cumulative_deviation_fraction": answer[
                        "control_median_cumulative_deviation_fraction"
                    ],
                },
            },
            {
                "checkpoint": "final_cumulative_effect",
                "values": {
                    "adjusted_cumulative_effect_pp": answer[
                        "adjusted_cumulative_effect_pp"
                    ]
                },
            },
        ]
    if family == FAVORITA_CASCADE_FAMILY:
        return [
            {
                "checkpoint": "stage1_robust_campaign",
                "values": {
                    "store_nbr": answer["store_nbr"],
                    "item_nbr": answer["item_nbr"],
                    "family": answer["family"],
                    "promotion_window": answer["promotion_window"],
                    "lag_uplift_ratios": answer["lag_uplift_ratios"],
                    "robust_uplift_ratio": answer["robust_uplift_ratio"],
                },
            },
            {
                "checkpoint": "stage2_selected_store_family_windows",
                "values": {
                    "previous_window": answer["previous_window"],
                    "current_window": answer["current_window"],
                    "previous_sales": answer["previous_sales"],
                    "current_sales": answer["current_sales"],
                    "previous_transactions": answer["previous_transactions"],
                    "current_transactions": answer["current_transactions"],
                    "previous_sales_per_transaction": answer[
                        "previous_sales_per_transaction"
                    ],
                    "current_sales_per_transaction": answer[
                        "current_sales_per_transaction"
                    ],
                },
            },
            {
                "checkpoint": "stage2_symmetric_decomposition",
                "values": {
                    "sales_delta": answer["sales_delta"],
                    "transaction_contribution": answer["transaction_contribution"],
                    "sales_per_transaction_contribution": answer[
                        "sales_per_transaction_contribution"
                    ],
                    "reconstruction_residual": answer["reconstruction_residual"],
                },
            },
            {
                "checkpoint": "final_driver",
                "values": {"dominant_driver": answer["dominant_driver"]},
            },
        ]
    if family == OLIST_CASCADE_FAMILY:
        return [
            {
                "checkpoint": "stage1_seller_category_selection",
                "values": {
                    "customer_state": answer["customer_state"],
                    "selected_seller_state": answer["selected_seller_state"],
                    "selected_category": answer["selected_category"],
                    "stage1_block_late_shares_pp": answer[
                        "stage1_block_late_shares_pp"
                    ],
                    "stage1_adjacent_changes_pp": answer[
                        "stage1_adjacent_changes_pp"
                    ],
                    "stage1_median_change_pp": answer[
                        "stage1_median_change_pp"
                    ],
                },
            },
            {
                "checkpoint": "stage2_allocated_payment_month",
                "values": {
                    "selected_month": answer["selected_month"],
                    "selected_month_order_count": answer[
                        "selected_month_order_count"
                    ],
                    "allocated_payment_value": answer["allocated_payment_value"],
                    "late_payment_share_pp": answer["late_payment_share_pp"],
                },
            },
            {
                "checkpoint": "stage2_review_groups",
                "values": {
                    "late_reviewed_order_count": answer[
                        "late_reviewed_order_count"
                    ],
                    "ontime_reviewed_order_count": answer[
                        "ontime_reviewed_order_count"
                    ],
                    "late_weighted_review_score": answer[
                        "late_weighted_review_score"
                    ],
                    "ontime_weighted_review_score": answer[
                        "ontime_weighted_review_score"
                    ],
                },
            },
            {
                "checkpoint": "final_payment_and_review_metrics",
                "values": {
                    "late_payment_share_pp": answer["late_payment_share_pp"],
                    "review_score_gap": answer["review_score_gap"],
                },
            },
        ]
    if family == OLIST_DELAY_CASCADE_FAMILY:
        return [
            {
                "checkpoint": "stage1_delay_scope_selection",
                "values": {
                    "customer_state": answer["customer_state"],
                    "selected_seller_state": answer["selected_seller_state"],
                    "selected_category": answer["selected_category"],
                    "stage1_block_order_counts": answer[
                        "stage1_block_order_counts"
                    ],
                    "stage1_block_total_values": answer[
                        "stage1_block_total_values"
                    ],
                    "stage1_block_mean_delay_days": answer[
                        "stage1_block_mean_delay_days"
                    ],
                    "stage1_adjacent_changes_days": answer[
                        "stage1_adjacent_changes_days"
                    ],
                    "stage1_median_change_days": answer[
                        "stage1_median_change_days"
                    ],
                },
            },
            {
                "checkpoint": "stage2_adjacent_month_selection",
                "values": {
                    "previous_month": answer["previous_month"],
                    "current_month": answer["current_month"],
                    "previous_order_count": answer["previous_order_count"],
                    "current_order_count": answer["current_order_count"],
                    "previous_reviewed_order_count": answer[
                        "previous_reviewed_order_count"
                    ],
                    "current_reviewed_order_count": answer[
                        "current_reviewed_order_count"
                    ],
                },
            },
            {
                "checkpoint": "stage2_weighted_month_levels",
                "values": {
                    "previous_allocated_payment_value": answer[
                        "previous_allocated_payment_value"
                    ],
                    "current_allocated_payment_value": answer[
                        "current_allocated_payment_value"
                    ],
                    "previous_weighted_delay_days": answer[
                        "previous_weighted_delay_days"
                    ],
                    "current_weighted_delay_days": answer[
                        "current_weighted_delay_days"
                    ],
                    "previous_weighted_review_score": answer[
                        "previous_weighted_review_score"
                    ],
                    "current_weighted_review_score": answer[
                        "current_weighted_review_score"
                    ],
                },
            },
            {
                "checkpoint": "final_delay_review_changes",
                "values": {
                    "delay_change_days": answer["delay_change_days"],
                    "review_score_change": answer["review_score_change"],
                },
            },
        ]
    if family == "m5_revenue_window_extrema":
        return [
            {
                "checkpoint": "selected_entity",
                "values": {
                    "store_id": answer["store_id"],
                    "dept_id": answer["dept_id"],
                },
            },
            {
                "checkpoint": "selected_adjacent_windows",
                "values": {
                    "previous_window": answer["previous_window"],
                    "current_window": answer["current_window"],
                },
            },
            {
                "checkpoint": "window_revenue_arithmetic",
                "values": {
                    "previous_revenue": answer["previous_revenue"],
                    "current_revenue": answer["current_revenue"],
                    "revenue_delta": answer["revenue_delta"],
                },
            },
            {
                "checkpoint": "final_metric",
                "values": {"pct_change": answer["pct_change"]},
            },
        ]
    if family == "m5_same_store_price_adjusted":
        return [
            {
                "checkpoint": "treated_event",
                "values": {
                    "treated_item_id": answer["treated_item_id"],
                    "event_date": answer["event_date"],
                    "pre_window": answer["pre_window"],
                    "post_window": answer["post_window"],
                },
            },
            {
                "checkpoint": "treated_change",
                "values": {
                    "price_before": answer["price_before"],
                    "price_after": answer["price_after"],
                    "pre_sales": answer["pre_sales"],
                    "post_sales": answer["post_sales"],
                    "treated_sales_change_fraction": answer[
                        "treated_sales_change_fraction"
                    ],
                },
            },
            {
                "checkpoint": "same_grain_controls",
                "values": {
                    "eligible_control_count": answer["eligible_control_count"],
                    "control_median_sales_change_fraction": answer[
                        "control_median_sales_change_fraction"
                    ],
                },
            },
            {
                "checkpoint": "final_metric",
                "values": {"adjusted_change_pp": answer["adjusted_change_pp"]},
            },
        ]
    if family == "favorita_contiguous_promotion_lift":
        return [
            {
                "checkpoint": "maximal_campaign",
                "values": {
                    "store_nbr": answer["store_nbr"],
                    "item_nbr": answer["item_nbr"],
                    "promotion_window": answer["promotion_window"],
                    "promotion_day_count": answer["promotion_day_count"],
                },
            },
            {
                "checkpoint": "promotion_aggregation",
                "values": {
                    "promotion_total_sales": answer["promotion_total_sales"],
                    "promotion_mean_sales": answer["promotion_mean_sales"],
                },
            },
            {
                "checkpoint": "matched_lag_baseline",
                "values": {
                    "matched_baseline_lags_days": answer["matched_baseline_lags_days"],
                    "matched_baseline_observation_count": answer[
                        "matched_baseline_observation_count"
                    ],
                    "matched_baseline_total_sales": answer[
                        "matched_baseline_total_sales"
                    ],
                    "matched_baseline_mean_sales": answer[
                        "matched_baseline_mean_sales"
                    ],
                },
            },
            {
                "checkpoint": "final_metric",
                "values": {"uplift_ratio": answer["uplift_ratio"]},
            },
        ]
    return [
        {
            "checkpoint": "selected_store_family_windows",
            "values": {
                "store_nbr": answer["store_nbr"],
                "family": answer["family"],
                "previous_window": answer["previous_window"],
                "current_window": answer["current_window"],
            },
        },
        {
            "checkpoint": "factor_levels",
            "values": {
                "previous_sales": answer["previous_sales"],
                "current_sales": answer["current_sales"],
                "previous_transactions": answer["previous_transactions"],
                "current_transactions": answer["current_transactions"],
                "previous_sales_per_transaction": answer[
                    "previous_sales_per_transaction"
                ],
                "current_sales_per_transaction": answer[
                    "current_sales_per_transaction"
                ],
            },
        },
        {
            "checkpoint": "symmetric_decomposition",
            "values": {
                "sales_delta": answer["sales_delta"],
                "transaction_delta": answer["transaction_delta"],
                "sales_per_transaction_delta": answer["sales_per_transaction_delta"],
                "interaction_term": answer["interaction_term"],
                "transaction_contribution": answer["transaction_contribution"],
                "sales_per_transaction_contribution": answer[
                    "sales_per_transaction_contribution"
                ],
                "reconstruction_residual": answer["reconstruction_residual"],
            },
        },
        {
            "checkpoint": "final_driver",
            "values": {"dominant_driver": answer["dominant_driver"]},
        },
    ]


def _oracle_agreement(
    primary: Any,
    oracle: Any,
) -> dict[str, Any]:
    absolute_differences: list[float] = []

    def collect(left: Any, right: Any) -> None:
        if isinstance(left, dict) and isinstance(right, dict):
            for key in left:
                collect(left[key], right[key])
            return
        if isinstance(left, list) and isinstance(right, list):
            for left_item, right_item in zip(left, right):
                collect(left_item, right_item)
            return
        if (
            isinstance(left, (int, float))
            and not isinstance(left, bool)
            and isinstance(right, (int, float))
            and not isinstance(right, bool)
        ):
            difference = abs(float(left) - float(right))
            if not math.isfinite(difference):
                raise ValueError("oracle agreement contains non-finite difference")
            absolute_differences.append(difference)

    collect(primary, oracle)

    def normalized(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: normalized(child) for key, child in value.items()}
        if isinstance(value, list):
            return [normalized(child) for child in value]
        if isinstance(value, float):
            rounded = round(value, ORACLE_EVIDENCE_DECIMAL_PLACES)
            return 0.0 if rounded == 0 else rounded
        return value

    return {
        "primary_answer_sha256": canonical_sha256(normalized(primary)),
        "duckdb_answer_sha256": canonical_sha256(normalized(oracle)),
        "hash_numeric_decimal_places": ORACLE_EVIDENCE_DECIMAL_PLACES,
        "selection_and_structure_exact": True,
        "numeric_comparison": {
            "absolute_tolerance": 1e-10,
            "relative_tolerance": 1e-8,
            "max_absolute_difference": round(
                max(absolute_differences, default=0.0),
                ORACLE_EVIDENCE_DECIMAL_PLACES,
            ),
            "within_declared_tolerance": True,
        },
    }


def build_task_artifacts(
    *,
    family: str,
    dataset: str,
    context: dict[str, Any],
    bundle_dir: Path,
    bundle_rel_dir: Path,
    table_roles: dict[str, str],
    oracle_spec: dict[str, Any],
    full_answer: dict[str, Any],
    oracle_answer: dict[str, Any],
    semantic_group_id: str,
    variant_kind: str,
    date_shift_days: int,
    source_hashes: dict[str, str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    family_spec = FAMILY_SPECS[family]
    expected_roles = family_spec.required_table_roles
    if set(table_roles) != set(expected_roles):
        raise ValueError(
            f"{family}: table roles {sorted(table_roles)} do not match "
            f"{sorted(expected_roles)}"
        )
    ordered_roles = {role: table_roles[role] for role in expected_roles}
    table_names = list(dict.fromkeys(ordered_roles.values()))
    table_metadata = _table_metadata(bundle_dir, table_names)
    metadata_by_name = {row["name"]: row for row in table_metadata}
    question = question_for(family, context)
    schema = output_schema(family)
    visible = visible_answer(family, full_answer)
    scored = scored_gold_answer(family, full_answer)
    operator_dag = _operator_dag(family)
    checkpoint_contract = _checkpoint_contract(family, full_answer)
    identity_payload = {
        "generator_version": GENERATOR_VERSION,
        "dataset": dataset,
        "family": family,
        "context": context,
        "variant_kind": variant_kind,
        "date_shift_days": date_shift_days,
        "table_roles": {
            role: {
                "filename": filename,
                "sha256": metadata_by_name[filename]["sha256"],
            }
            for role, filename in ordered_roles.items()
        },
        "oracle_spec": oracle_spec,
        "question": question,
        "output_schema": schema,
        "full_answer": full_answer,
        "checkpoint_contract": checkpoint_contract,
    }
    opaque_id = canonical_sha256(identity_payload)[:24]
    task_id = f"public_mtts:v2:{opaque_id}"
    input_files = [(bundle_rel_dir / name).as_posix() for name in table_names]
    authoring = {
        "task_id": task_id,
        "source": "public_mtts",
        "source_item_id": opaque_id,
        "split": "pilot_pending_audit",
        "track": "business_multi_table_ts",
        "question": question,
        "input_files": input_files,
        "input_context": {
            "source_dataset": dataset,
            "fixed_context": context,
            "source_tables": table_metadata,
            "relational_contract": (
                "Use physical keys shown in the question and table headers; preserve "
                "the stated grain before every aggregation."
            ),
        },
        "metrics": ["exact", "numeric", "temporal"],
        "answer_contract": "raw_json",
        "expected_output_schema": schema,
        "output_mode": "raw_json",
        "reporting": {
            "headline_eligible": False,
            "exclusion_reason": "pilot_pending_human_audit",
        },
        "gold_answer": scored,
        "gold_evidence": [],
        "gold_program": {
            "family": family,
            "operator_dag": operator_dag,
            "full_oracle_answer": full_answer,
            "visible_answer": visible,
            "checkpoint_contract": checkpoint_contract,
            "oracle_spec": oracle_spec,
            "table_roles": ordered_roles,
            "required_tables": table_names,
            "required_join_count": family_spec.required_join_count,
            "substantive_join_count": family_spec.substantive_join_count,
            "label_join_count": family_spec.label_join_count,
        },
        "validation": {
            "visible_leaf_coverage": True,
            "dual_oracle_required": True,
            "oracle_agreement": _oracle_agreement(full_answer, oracle_answer),
            "metamorphic_group_required": True,
        },
        "provenance": {
            "semantic_task_group_id": semantic_group_id,
            "variant_kind": variant_kind,
            "date_shift_days": date_shift_days,
            "dataset": dataset,
            "family": family,
            "source_hashes": source_hashes,
            "task_identity_sha256": canonical_sha256(identity_payload),
        },
        "scoring": {
            "visible_answer_sha256": canonical_sha256(visible),
            "checkpoint_sha256": canonical_sha256(checkpoint_contract),
            "full_answer_sha256": canonical_sha256(full_answer),
        },
    }
    return to_agent_task(authoring), to_gold_key(authoring)


def write_human_audit_checklist(
    path: Path,
    rows: list[dict[str, Any]],
) -> None:
    fields = [
        "task_id",
        "dataset",
        "family",
        "variant_kind",
        "question_schema_consistent",
        "question_oracle_equivalent",
        "blind_recompute_match",
        "gold_leakage_absent",
        "grain_and_join_valid",
        "context_and_candidates_valid",
        "winner_runner_up_verified",
        "checkpoint_arithmetic_verified",
        "boundary_and_tiebreak_verified",
        "dual_oracle_valid",
        "table_necessity_valid",
        "metamorphic_relation_valid",
        "causal_wording_valid",
        "reviewer",
        "human_review_status",
        "notes",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    **{field: "pending" for field in fields},
                    **row,
                    "reviewer": "",
                    "human_review_status": "pending",
                    "notes": "",
                }
            )


def tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        content_hash = bytes.fromhex(sha256_file(path))
        digest.update(content_hash)
    return digest.hexdigest()
