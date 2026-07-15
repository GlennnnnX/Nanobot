from __future__ import annotations

from typing import Any

from .models import PROTOCOL_VERSION, TaskProgramIR
from .profiles import recruit_smoke_contexts


def manual_recruit_holiday_cascade_program() -> TaskProgramIR:
    """Infrastructure control program; never count it as an LLM proposal."""

    contexts = recruit_smoke_contexts()
    window_starts = list(dict.fromkeys(item["window_start"] for item in contexts))
    window_ends = list(dict.fromkeys(item["window_end"] for item in contexts))
    genres = list(dict.fromkeys(item["air_genre_name"] for item in contexts))
    nodes = [
        _node(
            "windowed_visits",
            "WINDOW_SELECT",
            [_input("source", "visits")],
            date_column=_column("event_date"),
            start=_context("window_start", "date"),
            end=_context("window_end", "date"),
            boundary=_semantic("half_open"),
        ),
        _node(
            "visits_with_store",
            "KEY_JOIN",
            [_input("node", "windowed_visits"), _input("source", "stores")],
            left_on=_columns(["air_store_id"]),
            right_on=_columns(["air_store_id"]),
            how=_semantic("inner"),
        ),
        _node(
            "genre_visits",
            "FILTER",
            [_input("node", "visits_with_store")],
            mode=_semantic("predicate"),
            column=_column("genre"),
            predicate=_semantic("eq", "predicate"),
            value=_context("genre", "string"),
        ),
        _node(
            "daily",
            "KEY_JOIN",
            [_input("node", "genre_visits"), _input("source", "calendar")],
            left_on=_columns(["event_date"]),
            right_on=_columns(["event_date"]),
            how=_semantic("inner"),
        ),
        _node(
            "holiday_days",
            "FILTER",
            [_input("node", "daily")],
            mode=_semantic("predicate"),
            column=_column("holiday_flg"),
            predicate=_semantic("eq", "predicate"),
            value=_literal(1, "integer"),
        ),
        _node(
            "holiday_by_store",
            "GROUP_AGG",
            [_input("node", "holiday_days")],
            group_by=_columns(["air_store_id"]),
            aggregations=_semantic(
                {
                    "holiday_mean": {"column": "visitors", "function": "mean"},
                    "holiday_support": {"function": "count_rows"},
                },
                "json",
            ),
        ),
        _node(
            "ordinary_days",
            "FILTER",
            [_input("node", "daily")],
            mode=_semantic("predicate"),
            column=_column("holiday_flg"),
            predicate=_semantic("eq", "predicate"),
            value=_literal(0, "integer"),
        ),
        _node(
            "ordinary_by_store",
            "GROUP_AGG",
            [_input("node", "ordinary_days")],
            group_by=_columns(["air_store_id"]),
            aggregations=_semantic(
                {
                    "ordinary_mean": {"column": "visitors", "function": "mean"},
                    "ordinary_support": {"function": "count_rows"},
                },
                "json",
            ),
        ),
        _node(
            "store_contrasts",
            "KEY_JOIN",
            [_input("node", "holiday_by_store"), _input("node", "ordinary_by_store")],
            left_on=_columns(["air_store_id"]),
            right_on=_columns(["air_store_id"]),
            how=_semantic("inner"),
        ),
        _node(
            "store_differences",
            "DIFFERENCE",
            [_input("node", "store_contrasts")],
            left_column=_column("holiday_mean"),
            right_column=_column("ordinary_mean"),
            output_column=_column("holiday_difference"),
        ),
        _node(
            "store_ratios",
            "RATIO",
            [_input("node", "store_differences")],
            numerator_column=_column("holiday_difference"),
            denominator_column=_column("ordinary_mean"),
            output_column=_column("holiday_uplift_ratio"),
            zero_policy=_semantic("reject"),
        ),
        _node(
            "holiday_supported",
            "SUPPORT_GATE",
            [_input("node", "store_ratios")],
            support_column=_column("holiday_support"),
            minimum=_literal(3, "integer"),
        ),
        _node(
            "eligible_stores",
            "SUPPORT_GATE",
            [_input("node", "holiday_supported")],
            support_column=_column("ordinary_support"),
            minimum=_literal(10, "integer"),
        ),
        _node(
            "selected_store",
            "SELECT_TOP",
            [_input("node", "eligible_stores")],
            score_fields=_columns(["holiday_uplift_ratio"]),
            directions=_semantic(["desc"], "json"),
            tie_break_fields=_columns(["air_store_id"]),
            limit=_literal(1, "integer"),
        ),
        _node(
            "selected_store_days",
            "FILTER",
            [
                _input("node", "daily"),
                _input("node", "selected_store", dependency="scope"),
            ],
            mode=_semantic("scope_match"),
            scope_pairs=_semantic(
                [{"data_column": "air_store_id", "scope_column": "air_store_id"}],
                "json",
            ),
        ),
        _node(
            "selected_store_holidays",
            "FILTER",
            [_input("node", "selected_store_days")],
            mode=_semantic("predicate"),
            column=_column("holiday_flg"),
            predicate=_semantic("eq", "predicate"),
            value=_literal(1, "integer"),
        ),
        _node(
            "peak_holiday",
            "SELECT_TOP",
            [_input("node", "selected_store_holidays")],
            score_fields=_columns(["visitors"]),
            directions=_semantic(["desc"], "json"),
            tie_break_fields=_columns(["event_date", "air_store_id"]),
            limit=_literal(1, "integer"),
        ),
        _node(
            "first_observation_after_peak",
            "FIRST_AFTER",
            [
                _input("node", "selected_store_days"),
                _input("node", "peak_holiday", dependency="scope"),
            ],
            group_by=_columns(["air_store_id"]),
            date_column=_column("event_date"),
            anchor_column=_column("event_date"),
            inclusive=_literal(False, "boolean"),
            tie_break_fields=_columns(["event_date"]),
        ),
        _node(
            "aftermath_change",
            "DIFFERENCE",
            [_input("node", "first_observation_after_peak")],
            left_column=_column("visitors"),
            right_column=_column("scope_visitors"),
            output_column=_column("visitor_change_after_peak"),
        ),
        _node(
            "final_answer",
            "SELECT_TOP",
            [_input("node", "aftermath_change")],
            score_fields=_columns(["visitor_change_after_peak"]),
            directions=_semantic(["desc"], "json"),
            tie_break_fields=_columns(["event_date", "air_store_id"]),
            limit=_literal(1, "integer"),
        ),
    ]
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "program_id": "control_manual_recruit_holiday_cascade_v1",
        "source_roles": [
            {
                "role": "visits",
                "required_columns": ["air_store_id", "event_date", "visitors"],
                "entity_keys": ["air_store_id"],
                "temporal_axis": {"column": "event_date", "grain": "day", "timezone": "naive"},
            },
            {
                "role": "stores",
                "required_columns": ["air_store_id", "genre"],
                "entity_keys": ["air_store_id"],
            },
            {
                "role": "calendar",
                "required_columns": ["event_date", "holiday_flg"],
                "entity_keys": ["event_date"],
                "temporal_axis": {"column": "event_date", "grain": "day", "timezone": "naive"},
            },
        ],
        "nodes": nodes,
        "context_search": {
            "max_contexts": 24,
            "selection_policy": "canonical_hash",
            "parameters": [
                {"name": "window_start", "value_type": "date", "values": window_starts},
                {"name": "window_end", "value_type": "date", "values": window_ends},
                {"name": "genre", "value_type": "string", "values": genres},
            ],
        },
        "candidate_contract": {
            "node_id": "aftermath_change",
            "minimum_count": 1,
            "finite_fields": ["visitor_change_after_peak"],
        },
        "ranking": {
            "node_id": "final_answer",
            "score_fields": ["visitor_change_after_peak"],
            "directions": ["desc"],
            "tie_break_fields": ["event_date", "air_store_id"],
        },
        "answer_fields": [
            {"name": "store_id", "node_id": "final_answer", "column": "air_store_id", "value_type": "string"},
            {"name": "peak_holiday_date", "node_id": "final_answer", "column": "scope_event_date", "value_type": "date"},
            {"name": "first_observation_date", "node_id": "final_answer", "column": "event_date", "value_type": "date"},
            {"name": "visitor_change", "node_id": "final_answer", "column": "visitor_change_after_peak", "value_type": "number"},
        ],
        "checkpoint_fields": [
            {"name": "selected_store", "node_id": "selected_store", "column": "air_store_id", "value_type": "string"},
            {"name": "holiday_uplift_ratio", "node_id": "selected_store", "column": "holiday_uplift_ratio", "value_type": "number"},
            {"name": "peak_holiday", "node_id": "peak_holiday", "column": "event_date", "value_type": "date"},
        ],
        "metamorphic_claims": [
            {"claim_type": "row_order_invariant", "target_kind": "program", "parameters": []},
            {"claim_type": "column_order_invariant", "target_kind": "program", "parameters": []},
        ],
        "necessity_claims": [
            {"claim_type": "source_answer_influence", "target_kind": "source", "target_ref": role, "parameters": []}
            for role in ("visits", "stores", "calendar")
        ],
        "shortcut_hypotheses": [
            {"claim_type": "stage1_winner_not_final_answer", "target_kind": "node", "target_ref": "selected_store", "parameters": []}
        ],
        "rationale": "Manual infrastructure control: holiday uplift selects a store; its peak holiday then scopes the first later observation.",
    }
    return TaskProgramIR.from_dict(payload)


def _input(kind: str, ref: str, dependency: str = "data") -> dict[str, str]:
    return {"kind": kind, "ref": ref, "dependency": dependency}


def _node(node_id: str, op: str, inputs: list[dict[str, str]], **parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node_id,
        "op": op,
        "inputs": inputs,
        "parameters": [dict(name=name, **value) for name, value in parameters.items()],
    }


def _column(value: str) -> dict[str, Any]:
    return {"kind": "column", "value_type": "string", "value": value}


def _columns(value: list[str]) -> dict[str, Any]:
    return {"kind": "columns", "value_type": "json", "value": value}


def _semantic(value: Any, value_type: str = "string") -> dict[str, Any]:
    return {"kind": "semantic", "value_type": value_type, "value": value}


def _context(value: str, value_type: str) -> dict[str, Any]:
    return {"kind": "context", "value_type": value_type, "value": value}


def _literal(value: Any, value_type: str) -> dict[str, Any]:
    return {"kind": "literal", "value_type": value_type, "value": value}


__all__ = ["manual_recruit_holiday_cascade_program"]
