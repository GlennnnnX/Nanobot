from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v3.backends.duckdb_backend import (
    DuckDBExecutionError,
    execute_program_duckdb,
)
from public_mtts_generator.v3.backends.pandas_backend import execute_program_pandas
from public_mtts_generator.v3.models import TaskProgramIR


def _parameter(
    name: str,
    value: object,
    *,
    kind: str = "semantic",
    value_type: str = "json",
) -> dict[str, object]:
    return {
        "name": name,
        "kind": kind,
        "value_type": value_type,
        "value": value,
    }


def _input(kind: str, ref: str, dependency: str = "data") -> dict[str, str]:
    return {"kind": kind, "ref": ref, "dependency": dependency}


def _node(
    node_id: str,
    op: str,
    inputs: list[dict[str, str]],
    parameters: list[dict[str, object]],
) -> dict[str, object]:
    return {"id": node_id, "op": op, "inputs": inputs, "parameters": parameters}


def _all_ops_program(*, ratio_denominator: str = "open_length") -> TaskProgramIR:
    nodes = [
        _node(
            "visit_window",
            "WINDOW_SELECT",
            [_input("source", "visits")],
            [
                _parameter("date_column", "event_date", kind="column", value_type="string"),
                _parameter("start", "window_start", kind="context", value_type="date"),
                _parameter("end", "window_end", kind="context", value_type="date"),
                _parameter("boundary", "half_open", value_type="boundary"),
            ],
        ),
        _node(
            "genre_scope",
            "FILTER",
            [_input("source", "stores")],
            [
                _parameter("mode", "predicate", value_type="string"),
                _parameter("column", "genre", kind="column", value_type="string"),
                _parameter("predicate", "eq", value_type="predicate"),
                _parameter("value", "genre", kind="context", value_type="string"),
            ],
        ),
        _node(
            "scoped_visits",
            "FILTER",
            [
                _input("node", "visit_window"),
                _input("node", "genre_scope", "scope"),
            ],
            [
                _parameter("mode", "scope_match", value_type="string"),
                _parameter(
                    "scope_pairs",
                    [
                        {
                            "data_column": "air_store_id",
                            "scope_column": "air_store_id",
                        }
                    ],
                ),
            ],
        ),
        _node(
            "with_store",
            "KEY_JOIN",
            [_input("node", "scoped_visits"), _input("node", "genre_scope")],
            [
                _parameter("left_on", ["air_store_id"], kind="columns"),
                _parameter("right_on", ["air_store_id"], kind="columns"),
                _parameter("how", "inner", value_type="string"),
            ],
        ),
        _node(
            "events",
            "KEY_JOIN",
            [_input("node", "with_store"), _input("source", "calendar")],
            [
                _parameter("left_on", ["event_date"], kind="columns"),
                _parameter("right_on", ["event_date"], kind="columns"),
                _parameter("how", "inner", value_type="string"),
            ],
        ),
        _node(
            "reservation_window",
            "WINDOW_SELECT",
            [_input("source", "air_reservations")],
            [
                _parameter("date_column", "event_date", kind="column", value_type="string"),
                _parameter("start", "window_start", kind="context", value_type="date"),
                _parameter("end", "window_end", kind="context", value_type="date"),
                _parameter("boundary", "half_open", value_type="boundary"),
            ],
        ),
        _node(
            "shifted_anchors",
            "CALENDAR_SHIFT",
            [_input("node", "reservation_window")],
            [
                _parameter("date_column", "event_date", kind="column", value_type="string"),
                _parameter("output_column", "anchor_date", kind="column", value_type="string"),
                _parameter("days", 1, kind="literal", value_type="integer"),
            ],
        ),
        _node(
            "first_after",
            "FIRST_AFTER",
            [
                _input("node", "events"),
                _input("node", "shifted_anchors", "scope"),
            ],
            [
                _parameter("group_by", ["air_store_id"], kind="columns"),
                _parameter("date_column", "event_date", kind="column", value_type="string"),
                _parameter("anchor_column", "anchor_date", kind="column", value_type="string"),
                _parameter("inclusive", False, kind="literal", value_type="boolean"),
                _parameter("tie_break_fields", ["visitors"], kind="columns"),
            ],
        ),
        _node(
            "open_segments",
            "SEGMENT_CONTIGUOUS",
            [_input("node", "events")],
            [
                _parameter("group_by", ["air_store_id"], kind="columns"),
                _parameter("date_column", "event_date", kind="column", value_type="string"),
                _parameter("condition_column", "holiday_flg", kind="column", value_type="string"),
                _parameter("condition_value", 0, kind="literal", value_type="integer"),
                _parameter("output_prefix", "open", value_type="string"),
            ],
        ),
        _node(
            "longest_open",
            "GROUP_AGG",
            [_input("node", "open_segments")],
            [
                _parameter("group_by", ["air_store_id"], kind="columns"),
                _parameter(
                    "aggregations",
                    {
                        "open_length": {
                            "function": "max",
                            "column": "open_length",
                        }
                    },
                ),
            ],
        ),
        _node(
            "event_support",
            "GROUP_AGG",
            [_input("node", "events")],
            [
                _parameter("group_by", ["air_store_id"], kind="columns"),
                _parameter(
                    "aggregations",
                    {
                        "day_count": {"function": "count_rows"},
                        "total_visitors": {
                            "function": "sum",
                            "column": "visitors",
                        },
                    },
                ),
            ],
        ),
        _node(
            "event_mean",
            "MEAN",
            [_input("node", "events")],
            [
                _parameter("group_by", ["air_store_id"], kind="columns"),
                _parameter("value_column", "visitors", kind="column", value_type="string"),
                _parameter("output_column", "mean_visitors", kind="column", value_type="string"),
            ],
        ),
        _node(
            "first_with_segment",
            "KEY_JOIN",
            [_input("node", "first_after"), _input("node", "longest_open")],
            [
                _parameter("left_on", ["air_store_id"], kind="columns"),
                _parameter("right_on", ["air_store_id"], kind="columns"),
                _parameter("how", "inner", value_type="string"),
            ],
        ),
        _node(
            "with_mean",
            "KEY_JOIN",
            [_input("node", "first_with_segment"), _input("node", "event_mean")],
            [
                _parameter("left_on", ["air_store_id"], kind="columns"),
                _parameter("right_on", ["air_store_id"], kind="columns"),
                _parameter("how", "inner", value_type="string"),
            ],
        ),
        _node(
            "candidate_base",
            "KEY_JOIN",
            [_input("node", "with_mean"), _input("node", "event_support")],
            [
                _parameter("left_on", ["air_store_id"], kind="columns"),
                _parameter("right_on", ["air_store_id"], kind="columns"),
                _parameter("how", "inner", value_type="string"),
            ],
        ),
        _node(
            "centered",
            "DIFFERENCE",
            [_input("node", "candidate_base")],
            [
                _parameter("left_column", "visitors", kind="column", value_type="string"),
                _parameter("right_column", "mean_visitors", kind="column", value_type="string"),
                _parameter("output_column", "excess", kind="column", value_type="string"),
            ],
        ),
        _node(
            "scored",
            "RATIO",
            [_input("node", "centered")],
            [
                _parameter("numerator_column", "excess", kind="column", value_type="string"),
                _parameter("denominator_column", ratio_denominator, kind="column", value_type="string"),
                _parameter("output_column", "score", kind="column", value_type="string"),
                _parameter("zero_policy", "reject", value_type="string"),
            ],
        ),
        _node(
            "supported",
            "SUPPORT_GATE",
            [_input("node", "scored")],
            [
                _parameter("support_column", "day_count", kind="column", value_type="string"),
                _parameter("minimum", 5, kind="literal", value_type="integer"),
                _parameter("maximum", 5, kind="literal", value_type="integer"),
            ],
        ),
        _node(
            "winner",
            "SELECT_TOP",
            [_input("node", "supported")],
            [
                _parameter("score_fields", ["score"], kind="columns"),
                _parameter("directions", ["desc"]),
                _parameter("tie_break_fields", ["air_store_id", "anchor_date"], kind="columns"),
                _parameter("limit", 1, kind="literal", value_type="integer"),
            ],
        ),
    ]
    return TaskProgramIR.from_dict(
        {
            "program_id": "duckdb_all_12_ops",
            "source_roles": [
                {
                    "role": "visits",
                    "required_columns": ["air_store_id", "event_date", "visitors"],
                    "entity_keys": ["air_store_id"],
                    "temporal_axis": {"column": "event_date", "grain": "day"},
                },
                {
                    "role": "stores",
                    "required_columns": ["air_store_id", "genre"],
                    "entity_keys": ["air_store_id"],
                },
                {
                    "role": "calendar",
                    "required_columns": ["event_date", "holiday_flg"],
                    "temporal_axis": {"column": "event_date", "grain": "day"},
                },
                {
                    "role": "air_reservations",
                    "required_columns": ["air_store_id", "event_date"],
                    "entity_keys": ["air_store_id"],
                    "temporal_axis": {"column": "event_date", "grain": "day"},
                },
            ],
            "nodes": nodes,
            "context_search": {
                "max_contexts": 1,
                "selection_policy": "canonical_hash",
                "parameters": [
                    {
                        "name": "window_start",
                        "value_type": "date",
                        "values": ["2020-01-01"],
                    },
                    {
                        "name": "window_end",
                        "value_type": "date",
                        "values": ["2020-01-06"],
                    },
                    {
                        "name": "genre",
                        "value_type": "string",
                        "values": ["Dining bar"],
                    },
                ],
            },
            "candidate_contract": {
                "node_id": "supported",
                "minimum_count": 3,
                "finite_fields": ["score", "day_count"],
            },
            "ranking": {
                "node_id": "winner",
                "score_fields": ["score"],
                "directions": ["desc"],
                "tie_break_fields": ["air_store_id", "anchor_date"],
            },
            "answer_fields": [
                {
                    "name": "winner_store",
                    "node_id": "winner",
                    "column": "air_store_id",
                    "value_type": "identifier",
                },
                {
                    "name": "anchor_date",
                    "node_id": "winner",
                    "column": "anchor_date",
                    "value_type": "timestamp",
                },
                {
                    "name": "first_visitors",
                    "node_id": "winner",
                    "column": "visitors",
                    "value_type": "integer",
                },
                {
                    "name": "score",
                    "node_id": "winner",
                    "column": "score",
                    "value_type": "number",
                },
            ],
            "checkpoint_fields": [
                {
                    "name": "candidate_count",
                    "node_id": "supported",
                    "column": "candidate_count",
                    "value_type": "integer",
                }
            ],
            "metamorphic_claims": [],
            "necessity_claims": [],
            "shortcut_hypotheses": [],
            "rationale": "Synthetic micro-database coverage for the SQL backend.",
        }
    )


def _write_sources(root: Path) -> dict[str, Path]:
    frames = {
        "visits": pd.DataFrame(
            [
                {"air_store_id": store, "event_date": f"2020-01-0{day}", "visitors": value}
                for store, values in {
                    "A": [10, 20, 30, 40, 50],
                    "B": [9, 12, 15, 18, 21],
                    "C": [100, 100, 100, 100, 100],
                }.items()
                for day, value in enumerate(values, start=1)
            ]
        ),
        "stores": pd.DataFrame(
            [
                {"air_store_id": "A", "genre": "Dining bar"},
                {"air_store_id": "B", "genre": "Dining bar"},
                {"air_store_id": "C", "genre": "Izakaya"},
            ]
        ),
        "calendar": pd.DataFrame(
            [
                {"event_date": f"2020-01-0{day}", "holiday_flg": holiday}
                for day, holiday in enumerate([0, 0, 1, 0, 0], start=1)
            ]
        ),
        "air_reservations": pd.DataFrame(
            [
                {"air_store_id": "A", "event_date": "2020-01-01"},
                {"air_store_id": "A", "event_date": "2020-01-02"},
                {"air_store_id": "B", "event_date": "2020-01-01"},
            ]
        ),
    }
    paths: dict[str, Path] = {}
    for role, frame in frames.items():
        path = root / f"{role}.csv"
        frame.to_csv(path, index=False)
        paths[role] = path
    return paths


def test_duckdb_executes_all_smoke_ops_with_per_anchor_first_after(tmp_path: Path) -> None:
    program = _all_ops_program()
    context = {
        "window_start": "2020-01-01",
        "window_end": "2020-01-06",
        "genre": "Dining bar",
    }
    paths = _write_sources(tmp_path)
    result = execute_program_duckdb(program, context, paths)
    independent = execute_program_pandas(program, context, paths)

    assert result.backend == "duckdb"
    assert result.candidate_count == 3
    assert result.checkpoints == {"candidate_count": 3}
    assert result.answer == {
        "winner_store": "A",
        "anchor_date": "2020-01-03T00:00:00.000000",
        "first_visitors": 40,
        "score": 5.0,
    }
    assert len(result.relations["scoped_visits"]) == 10
    assert len(result.relations["first_after"]) == 3
    assert len(result.relations["open_segments"]) == 4
    assert set(result.relations["open_segments"]["open_length"]) == {2}
    assert set(result.relation_hashes) == {item.node_id for item in program.nodes}
    assert all(len(value) == 64 for value in result.relation_hashes.values())
    assert result.answer == independent.answer
    assert result.checkpoints == independent.checkpoints
    assert result.relation_hashes == independent.relation_hashes


def test_duckdb_rejects_ratio_with_zero_denominator(tmp_path: Path) -> None:
    paths = _write_sources(tmp_path)
    # Several centered values are exactly zero. The backend must reject the
    # episode rather than silently emitting Infinity/NaN.
    program = _all_ops_program(ratio_denominator="excess")
    with pytest.raises(DuckDBExecutionError, match="zero_policy=reject"):
        execute_program_duckdb(
            program,
            {
                "window_start": "2020-01-01",
                "window_end": "2020-01-06",
                "genre": "Dining bar",
            },
            paths,
        )
