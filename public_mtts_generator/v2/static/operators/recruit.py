from __future__ import annotations

from typing import Any

from public_mtts_generator.v2.static.contracts import (
    DifficultyPolicy,
    JoinEdge,
    OperatorMetadata,
    TemporalAxis,
)
from public_mtts_generator.v2.static.datasets.recruit import (
    CROSS_TABLE_ROLES,
    RecruitAdapter,
    TABLE_ROLES,
)
from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
    register_dataset,
    register_operator,
)


RECRUIT_CROSS_PLATFORM = "recruit_cross_platform_disagreement"
RECRUIT_HOLIDAY_LEADTIME = "recruit_holiday_genre_leadtime_cascade"


def _output_schema(fields: tuple[tuple[str, str], ...]) -> dict[str, Any]:
    required = [name for name, _ in fields]
    return {
        "type": "object",
        "required": required,
        "properties": {name: {"type": kind} for name, kind in fields},
        "additionalProperties": False,
    }


def _cross_output_schema() -> dict[str, Any]:
    schema = _output_schema(
        (
            ("air_store_id", "string"),
            ("event_date", "string"),
            ("platform_gap", "number"),
            ("aligned_source", "string"),
        )
    )
    schema["properties"]["aligned_source"]["enum"] = [
        "air",
        "hpg",
        "neither",
    ]
    return schema


RECRUIT_CROSS_PLATFORM_METADATA = OperatorMetadata(
    family=RECRUIT_CROSS_PLATFORM,
    dataset="recruit",
    version="2.1.0",
    required_table_roles=CROSS_TABLE_ROLES,
    join_edges=(
        JoinEdge("hpg_reserve", "store_relation", ("hpg_store_id",)),
        JoinEdge("store_relation", "air_store", ("air_store_id",)),
        JoinEdge("air_reserve", "air_store", ("air_store_id",)),
        JoinEdge("visits", "air_store", ("air_store_id",)),
    ),
    temporal_axes=(
        TemporalAxis("visits", "visit_date", "day", "Asia/Tokyo"),
        TemporalAxis("air_reserve", "visit_datetime", "event", "Asia/Tokyo"),
        TemporalAxis("hpg_reserve", "visit_datetime", "event", "Asia/Tokyo"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "map_hpg_to_air",
        "filter_fixed_genre_and_window",
        "aggregate_store_date_platform",
        "join_four_same_weekday_lags",
        "apply_platform_support_gates",
        "join_actual_visits",
        "filter_opposite_sign_changes",
        "rank_platform_gap",
        "align_actual_visit_sign",
    ),
    checkpoint_names=(
        "candidate_count",
        "candidate_store_count",
        "candidate_date_count",
        "winner_margin",
        "winner_support",
        "actual_visit_change",
        "candidate_relation_sha256",
    ),
    output_schema=_cross_output_schema(),
    difficulty_policy=DifficultyPolicy(3, 0.5, 3, 3),
    date_shift_days=364,
)


RECRUIT_HOLIDAY_LEADTIME_METADATA = OperatorMetadata(
    family=RECRUIT_HOLIDAY_LEADTIME,
    dataset="recruit",
    version="2.1.0",
    required_table_roles=TABLE_ROLES,
    join_edges=(
        JoinEdge("hpg_reserve", "store_relation", ("hpg_store_id",)),
        JoinEdge("store_relation", "air_store", ("air_store_id",)),
        JoinEdge("air_reserve", "air_store", ("air_store_id",)),
        JoinEdge("visits", "air_store", ("air_store_id",)),
        JoinEdge(
            "air_reserve",
            "calendar",
            ("visit_datetime::date=calendar_date",),
        ),
        JoinEdge(
            "hpg_reserve",
            "calendar",
            ("visit_datetime::date=calendar_date",),
        ),
    ),
    temporal_axes=(
        TemporalAxis("calendar", "calendar_date", "day", "Asia/Tokyo"),
        TemporalAxis("air_reserve", "visit_datetime", "event", "Asia/Tokyo"),
        TemporalAxis("air_reserve", "reserve_datetime", "event", "Asia/Tokyo"),
        TemporalAxis("hpg_reserve", "visit_datetime", "event", "Asia/Tokyo"),
        TemporalAxis("hpg_reserve", "reserve_datetime", "event", "Asia/Tokyo"),
        TemporalAxis("visits", "visit_date", "day", "Asia/Tokyo"),
    ),
    operator_dag=(
        "read_source_shaped_tables",
        "map_both_booking_platforms_to_air",
        "join_store_genre_and_holiday_calendar",
        "compute_booking_lead_days",
        "join_four_same_weekday_lags",
        "apply_pooled_platform_support_gates",
        "enumerate_stage2_eligible_stores",
        "rank_genre_holiday_leadtime_increase",
        "rank_winning_group_visit_uplift",
        "emit_compact_answer",
    ),
    checkpoint_names=(
        "stage1_candidate_count",
        "stage1_winner_margin_days",
        "stage1_winner_support",
        "stage2_eligible_store_count",
        "stage2_winner_margin",
        "stage_relations_sha256",
    ),
    output_schema=_output_schema(
        (
            ("air_genre_name", "string"),
            ("holiday_date", "string"),
            ("air_store_id", "string"),
            ("lead_time_increase_days", "number"),
            ("visit_uplift", "number"),
        )
    ),
    difficulty_policy=DifficultyPolicy(3, 0.5, 3, 3),
    date_shift_days=364,
)


def register_recruit(adapter: RecruitAdapter) -> None:
    existing_dataset = DATASET_REGISTRY.get("recruit")
    if existing_dataset is None:
        register_dataset("recruit", adapter)
    elif existing_dataset is not adapter:
        raise ValueError("recruit dataset is already registered with another adapter")
    for metadata in (
        RECRUIT_CROSS_PLATFORM_METADATA,
        RECRUIT_HOLIDAY_LEADTIME_METADATA,
    ):
        existing = OPERATOR_REGISTRY.get(metadata.family)
        if existing is None:
            register_operator(metadata)
        elif existing is not metadata:
            raise ValueError(
                f"{metadata.family} is already registered with different metadata"
            )


def recruit_question(operator_family: str, context: dict[str, Any]) -> str:
    if operator_family == RECRUIT_CROSS_PLATFORM:
        return f"""Use the five source-shaped CSV tables and no pre-joined cache. For air genre {context['air_genre_name']!r}, search event dates from {context['window_start']} through {context['window_end']} inclusive. Map hpg_reserve to air stores through store_relation and retain air versus hpg as separate platforms. Define R_p(s,t) = SUM(reserve_visitors) over every raw booking row for platform p, store s, and visit date t. For p in air,hpg, define g_p = R_p(s,t) / (SUM(four lag totals) / 4) - 1 using t-7, t-14, t-21, and t-28; a missing platform-day contributes zero only after applying the support gates. Require each platform on at least three lag dates, a four-lag SUM of at least ten reserved visitors, and at least two current raw booking rows. Require all five actual visit rows and define actual_visit_change = current_visitors / (SUM(four lag visitors) / 4) - 1. Define platform_gap = abs(g_air - g_hpg). Keep strict opposite-sign platform changes and rank by platform_gap DESC, air_store_id ASC, event_date ASC. aligned_source must be one of air, hpg, or neither: use the platform whose g_p sign matches actual_visit_change, and use neither when actual change is zero. Return only one JSON object with exactly these fields: air_store_id, event_date, platform_gap, aligned_source."""
    if operator_family == RECRUIT_HOLIDAY_LEADTIME:
        return f"""Use the six source-shaped CSV tables and no pre-joined cache. Within {context['window_start']} through {context['window_end']} inclusive, enumerate calendar holidays. Across mapped stores and both platforms, compute each raw booking's unweighted lead_days as exact timestamp seconds from reserve_datetime to visit_datetime divided by 86400; preserve duplicate rows, take the pooled median, and do not visitor-weight or deduplicate. Compare each holiday with exactly t-7, t-14, t-21, and t-28, and define lead_time_increase_days = median(current lead_days) - median(pooled four-lag lead_days). Current support is at least 20 rows and three rows per platform; baseline support is at least 20 rows and each platform on three distinct lag dates. Before Stage-1 ranking, require at least three mapped stores in the genre with at least one current booking from either platform and all five visit rows. Keep positive lead-time increases and rank by lead_time_increase_days DESC, air_genre_name ASC, holiday_date ASC. For the winning group/date, compute current visitors divided by the mean of four lag visitors minus one for every complete store, then rank by visit_uplift DESC, air_store_id ASC; only the winning uplift must be positive, so retain non-positive runners. Return only one JSON object with exactly these fields: air_genre_name, holiday_date, air_store_id, lead_time_increase_days, visit_uplift."""
    raise ValueError(f"unknown Recruit operator family: {operator_family}")
