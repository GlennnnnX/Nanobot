from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable, Mapping

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    OperatorMetadata,
    TemporalAxis,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)


BDG2_POST_SHOCK_DEVIATION = "bdg2_post_shock_load_deviation"
BDG2_LOAD_SHAPE_DIVERGENCE = "bdg2_temperature_matched_load_shape_divergence"
BDG2_WEATHER_SHOCK_RECOVERY = "bdg2_weather_shock_recovery_cascade"

_SHAPE_INPUT_FIELDS = {
    "week_a_start",
    "week_b_start",
    "primaryspaceusage",
    "temperature_diff",
    "site_tv",
    "group_tv",
    "group_sqm_share",
    "group_meter_count",
}
_FIXED_NUMERIC_FIELDS = (
    "temperature_diff",
    "site_tv",
    "group_tv",
    "group_sqm_share",
)


BDG2_POST_SHOCK_METADATA = OperatorMetadata(
    family=BDG2_POST_SHOCK_DEVIATION,
    dataset="bdg2",
    version="2.1.0",
    required_table_roles=("electricity", "metadata", "weather"),
    join_edges=(
        JoinEdge("electricity", "metadata", ("wide_column=building_id",)),
        JoinEdge("electricity", "weather", ("timestamp", "site_id=context")),
    ),
    temporal_axes=(
        TemporalAxis("electricity", "timestamp", "hour", "nominal_local"),
        TemporalAxis("weather", "timestamp", "hour", "nominal_local"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "derive_quality_cohort",
        "select_complete_weather_shock",
        "construct_three_disjoint_response_days",
        "join_four_same_weekday_baselines",
        "apply_daily_quality_and_reference_median_gates",
        "apply_baseline_cv_and_support_gates",
        "rank_absolute_signed_deviation",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "raw_meter_count",
        "cohort_size",
        "meter_retention",
        "sqm_retention",
        "cohort_exclusion_counts",
        "shock_score",
        "shock_tie_count",
        "lag_support",
        "candidate_exclusion_counts",
        "candidate_count",
        "winner_margin",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": [
            "building_id",
            "shock_date",
            "lag_hours",
            "load_deviation_ratio",
        ],
        "properties": {
            "building_id": {"type": "string"},
            "shock_date": {"type": "string"},
            "lag_hours": {"type": "integer"},
            "load_deviation_ratio": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(54, 0.01, 30, 3),
    date_shift_days=364,
)


BDG2_LOAD_SHAPE_METADATA = OperatorMetadata(
    family=BDG2_LOAD_SHAPE_DIVERGENCE,
    dataset="bdg2",
    version="2.1.0",
    required_table_roles=("electricity", "metadata", "weather"),
    join_edges=(
        JoinEdge("electricity", "metadata", ("wide_column=building_id",)),
        JoinEdge("electricity", "weather", ("timestamp", "site_id=context")),
    ),
    temporal_axes=(
        TemporalAxis("electricity", "timestamp", "hour", "nominal_local"),
        TemporalAxis("weather", "timestamp", "hour", "nominal_local"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "derive_fixed_quality_cohort",
        "derive_fixed_primary_use_groups",
        "split_twelve_context_aligned_weeks",
        "drop_incomplete_meter_or_weather_weeks",
        "match_unordered_weeks_by_mean_temperature",
        "normalize_site_and_group_hour_of_week_profiles",
        "apply_total_variation_shape_gates",
        "rank_excess_group_divergence",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "raw_meter_count",
        "cohort_size",
        "meter_retention",
        "sqm_retention",
        "cohort_exclusion_counts",
        "valid_week_count",
        "week_exclusion_counts",
        "supported_group_count",
        "temperature_matched_pair_count",
        "shape_exclusion_counts",
        "candidate_count",
        "winner_margin",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": [
            "site_id",
            "week_a_start",
            "week_b_start",
            "primaryspaceusage",
            "excess_tv",
        ],
        "properties": {
            "site_id": {"type": "string"},
            "week_a_start": {"type": "string"},
            "week_b_start": {"type": "string"},
            "primaryspaceusage": {"type": "string"},
            "excess_tv": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(10, 0.001, 30, 5),
    date_shift_days=364,
)


BDG2_RECOVERY_METADATA = OperatorMetadata(
    family=BDG2_WEATHER_SHOCK_RECOVERY,
    dataset="bdg2",
    version="2.1.0",
    required_table_roles=("electricity", "metadata", "weather"),
    join_edges=(
        JoinEdge("electricity", "metadata", ("wide_column=building_id",)),
        JoinEdge("electricity", "weather", ("timestamp", "site_id=context")),
    ),
    temporal_axes=(
        TemporalAxis("electricity", "timestamp", "hour", "nominal_local"),
        TemporalAxis("weather", "timestamp", "hour", "nominal_local"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "derive_fixed_quality_cohort",
        "construct_complete_daily_weather",
        "select_robust_weather_shock",
        "construct_eight_day_building_trajectories",
        "join_four_pre_shock_same_weekday_baselines",
        "apply_daily_quality_reference_and_cv_gates",
        "derive_acute_impact_groups",
        "rank_stage1_impact_group",
        "detect_sustained_half_recovery_in_selected_group",
        "rank_stage2_recovery_burden",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "raw_meter_count",
        "cohort_size",
        "meter_retention",
        "sqm_retention",
        "cohort_exclusion_counts",
        "weather_candidate_count",
        "shock_score",
        "shock_tie_count",
        "valid_trajectory_count",
        "trajectory_exclusion_counts",
        "supported_group_count",
        "impact_group_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_margin",
        "selected_group_recovery_count",
        "recovery_exclusion_counts",
        "candidate_count",
        "winner_margin",
        "candidate_relation_sha256",
    ),
    output_schema={
        "type": "object",
        "required": [
            "shock_date",
            "primaryspaceusage",
            "building_id",
            "recovery_lag_days",
            "recovery_burden",
        ],
        "properties": {
            "shock_date": {"type": "string"},
            "primaryspaceusage": {"type": "string"},
            "building_id": {"type": "string"},
            "recovery_lag_days": {"type": "integer"},
            "recovery_burden": {"type": "number"},
        },
        "additionalProperties": False,
    },
    difficulty_policy=DifficultyPolicy(20, 0.02, 30, 8),
    date_shift_days=364,
)


def bdg2_question(operator_family: str, context: Mapping[str, Any]) -> str:
    if operator_family == BDG2_POST_SHOCK_DEVIATION:
        return f"""Use the three source-shaped CSV tables and no pre-joined cache. Treat timestamps as timezone-naive nominal-local time for site {context['site_id']!r} over the half-open horizon [{context['start']}, {context['end']}). Derive the fixed meter cohort from every raw site electricity meter: require at least 1996/2016 finite values, exact_zero_count / finite_count <= 0.01, every identical finite run shorter than 168 hours with non-finite values breaking runs, non-empty primaryspaceusage, and finite positive sqm. Require at least 30 cohort meters and retain at least 90% of both all raw site meters and their total sqm using unrounded ratios. Search weather shock dates only from start+27 days through end-4 days inclusive and require all 8x24 temperatures across each date and its previous seven dates. Round every daily mean to 12 decimals, define previous_seven_mean = round(mean(the previous seven daily means), 12), and define shock_score = round(abs(shock_day_daily_mean - previous_seven_mean), 12). Rank shock_score DESC, shock_date ASC. For every cohort building and lag_hours in {{0,24,48}}, use the complete calendar day beginning shock_date+1 day+lag_hours and compare it with t-7, t-14, t-21, and t-28. Require the post day to have 24/24 non-null and at least 23/24 positive values; require the four baseline days together to have 96/96 non-null and at least 92/96 positive values. Each baseline-day mean must be at least 50% of the 84-day reference median over complete positive-mean days, and the four baseline daily means must have stddev_pop / mean <= 0.25. Round derived daily means, reference median, baseline_mean, baseline CV, and load_deviation_ratio to 12 decimals before gates and ranking. Define baseline_mean as the arithmetic mean of the four baseline daily means and load_deviation_ratio = post_shock_mean / baseline_mean - 1. Preserve its sign, but rank by absolute load_deviation_ratio DESC, building_id ASC, lag_hours ASC. Each lag must retain max(10, ceil(0.5 * cohort_size)) candidates, the full relation must retain ceil(0.6 * 3 * cohort_size), with a winner margin of at least 0.01 between the top two absolute scores. This statistic describes a temporal load deviation and does not establish a causal response. Return only one JSON object with exactly these fields: building_id, shock_date, lag_hours, load_deviation_ratio."""
    if operator_family == BDG2_LOAD_SHAPE_DIVERGENCE:
        return f"""Use the three source-shaped CSV tables and no pre-joined cache. Treat timestamps as timezone-naive nominal-local time for site {context['site_id']!r} over the half-open horizon [{context['start']}, {context['end']}). Derive one fixed meter cohort from every raw site electricity meter: require at least 1996/2016 finite values, exact_zero_count / finite_count <= 0.01, every identical finite run shorter than 168 hours with non-finite values breaking runs, non-empty primaryspaceusage, and finite positive sqm. Require at least 30 cohort meters and retain at least 90% of both all raw site meters and their total sqm using unrounded ratios. Split the horizon into twelve non-overlapping seven-day weeks aligned to context start and nominal-local hour_of_week 0..167. A week is valid only when every fixed-cohort meter has 168/168 finite loads and a positive weekly total and weather has exactly 168/168 finite hourly temperatures with no duplicate timestamp; drop the entire week otherwise and never interpolate. Compute primaryspaceusage support once over the fixed cohort and retain only groups with at least three meters and 5% of fixed-cohort sqm. For each valid week, define site and group intensity_w(h)=sum(load_b,h)/sum(sqm_b), then profile_w(h)=intensity_w(h)/sum_h intensity_w(h). Consider every unordered pair of valid weeks, canonicalized as week_a_start < week_b_start. Define temperature_diff = round(abs(raw week_a temperature mean - raw week_b temperature mean), 12), then retain pairs with temperature_diff <= 1 degree C; require at least five distinct temperature-matched pairs before shape gates. Define site_tv=0.5*sum_h(abs(site_profile_a(h)-site_profile_b(h))), group_tv analogously, and excess_tv=group_tv-site_tv. Round site_tv, group_tv, group_sqm_share, and then excess_tv from the rounded TVs to 12 decimals. Retain rows with site_tv <= 0.15, group_tv >= 0.03, and excess_tv >= 0.015, and require at least ten final rows. Rank by excess_tv DESC, group_tv DESC, week_a_start ASC, week_b_start ASC, primaryspaceusage ASC. Require the top-two excess_tv margin to be at least 0.001. Return only one JSON object with exactly these fields: site_id, week_a_start, week_b_start, primaryspaceusage, excess_tv."""
    if operator_family == BDG2_WEATHER_SHOCK_RECOVERY:
        return f"""Use the three source-shaped CSV tables and no pre-joined cache. Treat timestamps as timezone-naive nominal-local time for site {context['site_id']!r} over the half-open horizon [{context['start']}, {context['end']}). Derive one fixed meter cohort from every raw site electricity meter: require at least 1996/2016 finite values, exact_zero_count / finite_count <= 0.01, every identical finite run shorter than 168 hours with non-finite values breaking runs, non-empty primaryspaceusage, and finite positive sqm. Require at least 30 cohort meters and retain at least 90% of both all raw site meters and their total sqm using unrounded ratios. Search only shock_date in [start+35 days, end-9 days], inclusive. Each candidate date and its previous seven dates require 24 unique finite hourly temperatures. Round every derived numeric to 12 decimals. Define the daily weather mean T(d), the previous-seven-day weather median prior_median(d) = median(T(d-1), ..., T(d-7)), and shock_score = abs(T(d) - prior_median(d)); rank shock_score DESC, shock_date ASC and freeze the winner before constructing load trajectories. For every fixed-cohort building, construct response days 1..8 after shock_date. For each response day t, compare its mean load with the four same-weekday baselines t-14, t-21, t-28, and t-35. Each response day requires 24/24 finite loads and at least 23/24 positive values; its baselines together require 96/96 finite values and at least 92/96 positive values. Each baseline-day mean must be at least 50% of the building's complete-positive 84-day daily median, and the four baseline means require stddev_pop / mean <= 0.25. Define residual(j) = response_mean(j) / mean(the four baseline-day means) - 1 and acute_ratio = max(abs(residual(1)), abs(residual(2))). A building must pass all eight response days. No interpolation or partial trajectory is allowed. Supported primaryspaceusage groups require at least three cohort meters and 5% of cohort sqm. Impacted buildings have acute_ratio >= 0.05; a group requires impacted_count >= max(3, ceil(0.25 * group_meter_count)), and group_impact_score is the median acute_ratio of impacted buildings. Require at least two impact groups, then rank Stage 1 by group_impact_score DESC, impacted_count DESC, primaryspaceusage ASC and require a top-two score margin of at least 0.005. Freeze the Stage-1 winning group. Among impacted buildings in the frozen Stage-1 winning group, use the building-specific recovery_threshold = 0.5 * acute_ratio. Define recovery_lag_days as the earliest k in {{3,4,5,6,7}} for which both day k and day k+1 have abs(residual) <= recovery_threshold. Retain impacted buildings without such a sustained recovery in the full relation, but exclude them from final ranking. For each recovered building define recovery_burden = sum(abs(residual(j)) for j=1..recovery_lag_days). Require at least two recovered buildings and rank Stage 2 by recovery_lag_days DESC, recovery_burden DESC, acute_ratio DESC, building_id ASC. When the top-two lags tie, require a recovery_burden margin of at least 0.02; different integer lags provide discrete separation. Return only one JSON object with exactly these fields: shock_date, primaryspaceusage, building_id, recovery_lag_days, recovery_burden."""
    raise ValueError(f"unknown or unsupported BDG2 operator family: {operator_family}")


def register_bdg2(adapter: Any) -> None:
    existing_dataset = DATASET_REGISTRY.get("bdg2")
    if existing_dataset is None:
        register_dataset("bdg2", adapter)
    elif existing_dataset is not adapter:
        raise ValueError("bdg2 dataset is already registered with another adapter")
    for metadata in (
        BDG2_POST_SHOCK_METADATA,
        BDG2_LOAD_SHAPE_METADATA,
        BDG2_RECOVERY_METADATA,
    ):
        existing = OPERATOR_REGISTRY.get(metadata.family)
        if existing is None:
            register_operator(metadata)
        elif existing is not metadata:
            raise ValueError(
                f"{metadata.family} is already registered with different metadata"
            )


def _fixed12(value: Any, *, field: str) -> str:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number")
    try:
        numeric = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not math.isfinite(numeric):
        raise ValueError(f"{field} must be finite")
    return f"{numeric:.12f}"


def ndjson_fixed12_v1(
    rows: Iterable[Mapping[str, Any]],
) -> tuple[bytes, str]:
    """Serialize the frozen BDG2 load-shape candidate relation.

    Input rows contain eight source/derived fields. The serializer rounds the
    four primitive derived numerics first, derives ``excess_tv`` from the two
    rounded TV values, emits five fixed-12 JSON strings, sorts by the frozen
    identity, and joins rows with one newline and no trailing newline.
    """

    normalized: list[dict[str, Any]] = []
    for source in rows:
        if set(source) != _SHAPE_INPUT_FIELDS:
            raise ValueError(
                "ndjson_fixed12_v1 rows require exact input fields"
            )
        fixed = {
            field: _fixed12(source[field], field=field)
            for field in _FIXED_NUMERIC_FIELDS
        }
        meter_count = source["group_meter_count"]
        if (
            isinstance(meter_count, bool)
            or not isinstance(meter_count, int)
            or meter_count < 0
        ):
            raise ValueError("group_meter_count must be a non-negative integer")
        for field in ("week_a_start", "week_b_start", "primaryspaceusage"):
            if not isinstance(source[field], str) or not source[field]:
                raise ValueError(f"{field} must be a non-empty string")
        group_tv = float(fixed["group_tv"])
        site_tv = float(fixed["site_tv"])
        normalized.append(
            {
                "excess_tv": f"{group_tv - site_tv:.12f}",
                "group_meter_count": meter_count,
                "group_sqm_share": fixed["group_sqm_share"],
                "group_tv": fixed["group_tv"],
                "primaryspaceusage": source["primaryspaceusage"],
                "site_tv": fixed["site_tv"],
                "temperature_diff": fixed["temperature_diff"],
                "week_a_start": source["week_a_start"],
                "week_b_start": source["week_b_start"],
            }
        )
    normalized.sort(
        key=lambda row: (
            row["week_a_start"],
            row["week_b_start"],
            row["primaryspaceusage"],
        )
    )
    payload = "\n".join(
        json.dumps(
            row,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        for row in normalized
    ).encode("utf-8")
    return payload, hashlib.sha256(payload).hexdigest()
