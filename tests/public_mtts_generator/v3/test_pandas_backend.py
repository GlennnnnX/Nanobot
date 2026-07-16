from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v3.backends.common import canonical_relation_hash
from public_mtts_generator.v3.backends.pandas_backend import execute_program_pandas
from public_mtts_generator.v3.models import TaskProgramIR


def _parameter(
    name: str,
    value: object,
    *,
    kind: str = "literal",
    value_type: str = "json",
) -> dict[str, object]:
    return {
        "name": name,
        "kind": kind,
        "value_type": value_type,
        "value": value,
    }


def _program_payload() -> dict[str, object]:
    nodes = [
        {
            "id": "window",
            "op": "WINDOW_SELECT",
            "inputs": [{"kind": "source", "ref": "visits"}],
            "parameters": [
                _parameter("date_column", "event_date", kind="column", value_type="identifier"),
                _parameter("start", "window_start", kind="context", value_type="date"),
                _parameter("end", "window_end", kind="context", value_type="date"),
                _parameter("boundary", "half_open", kind="semantic", value_type="boundary"),
            ],
        },
        {
            "id": "genre_scope",
            "op": "FILTER",
            "inputs": [{"kind": "source", "ref": "stores"}],
            "parameters": [
                _parameter("mode", "predicate", kind="semantic"),
                _parameter("column", "genre", kind="column", value_type="identifier"),
                _parameter("predicate", "eq", kind="semantic", value_type="predicate"),
                _parameter("value", "genre", kind="context", value_type="string"),
            ],
        },
        {
            "id": "scoped_visits",
            "op": "FILTER",
            "inputs": [
                {"kind": "node", "ref": "window"},
                {"kind": "node", "ref": "genre_scope", "dependency": "scope"},
            ],
            "parameters": [
                _parameter("mode", "scope_match", kind="semantic"),
                _parameter(
                    "scope_pairs",
                    [{"data_column": "air_store_id", "scope_column": "air_store_id"}],
                ),
            ],
        },
        {
            "id": "shifted_calendar",
            "op": "CALENDAR_SHIFT",
            "inputs": [{"kind": "source", "ref": "calendar"}],
            "parameters": [
                _parameter("date_column", "event_date", kind="column", value_type="identifier"),
                _parameter("output_column", "shifted_date", kind="column", value_type="identifier"),
                _parameter("days", 1, value_type="duration"),
            ],
        },
        {
            "id": "calendar_join",
            "op": "KEY_JOIN",
            "inputs": [
                {"kind": "node", "ref": "scoped_visits"},
                {"kind": "node", "ref": "shifted_calendar", "dependency": "data"},
            ],
            "parameters": [
                _parameter("left_on", ["event_date"], kind="columns", value_type="identifier"),
                _parameter("right_on", ["shifted_date"], kind="columns", value_type="identifier"),
                _parameter("how", "inner", kind="semantic"),
            ],
        },
        {
            "id": "open_days",
            "op": "FILTER",
            "inputs": [{"kind": "node", "ref": "calendar_join"}],
            "parameters": [
                _parameter("mode", "predicate", kind="semantic"),
                _parameter("column", "holiday_flg", kind="column", value_type="identifier"),
                _parameter("predicate", "eq", kind="semantic", value_type="predicate"),
                _parameter("value", 0, value_type="integer"),
            ],
        },
        {
            "id": "segments",
            "op": "SEGMENT_CONTIGUOUS",
            "inputs": [{"kind": "node", "ref": "open_days"}],
            "parameters": [
                _parameter("group_by", ["air_store_id"], kind="columns", value_type="identifier"),
                _parameter("date_column", "event_date_left", kind="column", value_type="identifier"),
                _parameter("condition_column", "holiday_flg", kind="column", value_type="identifier"),
                _parameter("condition_value", 0, value_type="integer"),
                _parameter("output_prefix", "open", value_type="string"),
            ],
        },
        {
            "id": "followups",
            "op": "FIRST_AFTER",
            "inputs": [
                {"kind": "node", "ref": "window"},
                {"kind": "node", "ref": "segments", "dependency": "scope"},
            ],
            "parameters": [
                _parameter("group_by", ["air_store_id"], kind="columns", value_type="identifier"),
                _parameter("date_column", "event_date", kind="column", value_type="identifier"),
                _parameter("anchor_column", "open_end", kind="column", value_type="identifier"),
                _parameter("inclusive", False, value_type="boolean"),
                _parameter("tie_break_fields", ["visitors"], kind="columns", value_type="identifier"),
            ],
        },
        {
            "id": "store_join",
            "op": "KEY_JOIN",
            "inputs": [
                {"kind": "node", "ref": "followups"},
                {"kind": "source", "ref": "stores"},
            ],
            "parameters": [
                _parameter("left_on", ["air_store_id"], kind="columns", value_type="identifier"),
                _parameter("right_on", ["air_store_id"], kind="columns", value_type="identifier"),
                _parameter("how", "inner", kind="semantic"),
            ],
        },
        {
            "id": "aggregate",
            "op": "GROUP_AGG",
            "inputs": [{"kind": "node", "ref": "store_join"}],
            "parameters": [
                _parameter("group_by", ["genre"], kind="columns", value_type="identifier"),
                _parameter(
                    "aggregations",
                    {
                        "followup_mean": {"function": "mean", "column": "visitors"},
                        "support": {"function": "count_rows"},
                    },
                ),
            ],
        },
        {
            "id": "cohort_mean",
            "op": "MEAN",
            "inputs": [{"kind": "node", "ref": "aggregate"}],
            "parameters": [
                _parameter("group_by", ["genre"], kind="columns", value_type="identifier"),
                _parameter("value_column", "followup_mean", kind="column", value_type="identifier"),
                _parameter("output_column", "cohort_mean", kind="column", value_type="identifier"),
            ],
        },
        {
            "id": "mean_join",
            "op": "KEY_JOIN",
            "inputs": [
                {"kind": "node", "ref": "aggregate"},
                {"kind": "node", "ref": "cohort_mean"},
            ],
            "parameters": [
                _parameter("left_on", ["genre"], kind="columns", value_type="identifier"),
                _parameter("right_on", ["genre"], kind="columns", value_type="identifier"),
                _parameter("how", "inner", kind="semantic"),
            ],
        },
        {
            "id": "contrast",
            "op": "DIFFERENCE",
            "inputs": [{"kind": "node", "ref": "mean_join"}],
            "parameters": [
                _parameter("left_column", "followup_mean", kind="column", value_type="identifier"),
                _parameter("right_column", "cohort_mean", kind="column", value_type="identifier"),
                _parameter("output_column", "contrast", kind="column", value_type="identifier"),
            ],
        },
        {
            "id": "ratio",
            "op": "RATIO",
            "inputs": [{"kind": "node", "ref": "contrast"}],
            "parameters": [
                _parameter("numerator_column", "followup_mean", kind="column", value_type="identifier"),
                _parameter("denominator_column", "support", kind="column", value_type="identifier"),
                _parameter("output_column", "score", kind="column", value_type="identifier"),
                _parameter("zero_policy", "reject", kind="semantic"),
            ],
        },
        {
            "id": "supported",
            "op": "SUPPORT_GATE",
            "inputs": [{"kind": "node", "ref": "ratio"}],
            "parameters": [
                _parameter("support_column", "support", kind="column", value_type="identifier"),
                _parameter("minimum", 2, value_type="integer"),
            ],
        },
        {
            "id": "winner",
            "op": "SELECT_TOP",
            "inputs": [{"kind": "node", "ref": "supported"}],
            "parameters": [
                _parameter("score_fields", ["score"], kind="columns", value_type="identifier"),
                _parameter("directions", ["desc"], value_type="direction"),
                _parameter("tie_break_fields", ["genre"], kind="columns", value_type="identifier"),
                _parameter("limit", 1, value_type="integer"),
            ],
        },
    ]
    return {
        "protocol_version": "generator_v3_experimental_v1",
        "program_id": "pandas-all-ops",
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
        ],
        "nodes": nodes,
        "context_search": {
            "max_contexts": 24,
            "selection_policy": "canonical_hash",
            "parameters": [
                {"name": "window_start", "value_type": "date", "values": ["2016-01-01"]},
                {"name": "window_end", "value_type": "date", "values": ["2016-01-05"]},
                {"name": "genre", "value_type": "string", "values": ["G"]},
            ],
        },
        "candidate_contract": {
            "node_id": "supported",
            "minimum_count": 1,
            "finite_fields": ["score", "contrast"],
        },
        "ranking": {
            "node_id": "winner",
            "score_fields": ["score"],
            "directions": ["desc"],
            "tie_break_fields": ["genre"],
        },
        "answer_fields": [
            {"name": "genre", "node_id": "winner", "column": "genre", "value_type": "string"},
            {"name": "score", "node_id": "winner", "column": "score", "value_type": "number"},
        ],
        "checkpoint_fields": [
            {"name": "support", "node_id": "aggregate", "column": "support", "value_type": "integer"},
            {
                "name": "candidate_count",
                "node_id": "supported",
                "column": "candidate_count",
                "value_type": "integer",
            },
        ],
        "metamorphic_claims": [],
        "necessity_claims": [],
        "shortcut_hypotheses": [],
        "rationale": "Synthetic all-operator backend test.",
    }


def _write_sources(root: Path) -> dict[str, Path]:
    root.mkdir()
    tables = {
        "visits": pd.DataFrame(
            [
                {"air_store_id": "a", "visit_date": "2016-01-01", "visitors": 10},
                {"air_store_id": "a", "visit_date": "2016-01-02", "visitors": 20},
                {"air_store_id": "a", "visit_date": "2016-01-04", "visitors": 40},
                {"air_store_id": "b", "visit_date": "2016-01-01", "visitors": 5},
                {"air_store_id": "b", "visit_date": "2016-01-03", "visitors": 15},
                {"air_store_id": "c", "visit_date": "2016-01-02", "visitors": 999},
            ]
        ),
        "stores": pd.DataFrame(
            [
                {"air_store_id": "a", "air_genre_name": "G", "air_area_name": "x"},
                {"air_store_id": "b", "air_genre_name": "G", "air_area_name": "y"},
                {"air_store_id": "c", "air_genre_name": "Other", "air_area_name": "z"},
            ]
        ),
        "calendar": pd.DataFrame(
            [
                {"calendar_date": "2015-12-31", "day_of_week": "Thursday", "holiday_flg": 0},
                {"calendar_date": "2016-01-01", "day_of_week": "Friday", "holiday_flg": 0},
                {"calendar_date": "2016-01-02", "day_of_week": "Saturday", "holiday_flg": 1},
                {"calendar_date": "2016-01-03", "day_of_week": "Sunday", "holiday_flg": 0},
            ]
        ),
    }
    filenames = {
        "visits": "air_visit_data.csv",
        "stores": "air_store_info.csv",
        "calendar": "date_info.csv",
    }
    paths: dict[str, Path] = {}
    for role, frame in tables.items():
        path = root / filenames[role]
        frame.to_csv(path, index=False)
        paths[role] = path
    return paths


def test_execute_all_smoke_ops_and_scope_edges(tmp_path: Path) -> None:
    program = TaskProgramIR.from_dict(_program_payload())
    result = execute_program_pandas(
        program,
        {"window_start": "2016-01-01", "window_end": "2016-01-05", "genre": "G"},
        _write_sources(tmp_path / "sources"),
    )

    assert result.backend == "pandas"
    assert result.answer == {"genre": "G", "score": 13.75}
    assert result.checkpoints == {"support": 2, "candidate_count": 1}
    assert result.candidate_count == 1
    assert set(result.relation_hashes) == {node.node_id for node in program.nodes}
    assert result.node_relation_hashes == result.relation_hashes
    assert result.relations["segments"]["open_length"].tolist() == [2, 1, 1]
    assert result.relations["followups"]["visitors"].tolist() == [40, 15]


def test_ratio_zero_policy_and_canonical_hash_are_strict(tmp_path: Path) -> None:
    payload = _program_payload()
    ratio = next(node for node in payload["nodes"] if node["id"] == "ratio")
    denominator = next(
        item for item in ratio["parameters"] if item["name"] == "denominator_column"
    )
    denominator["value"] = "contrast"
    program = TaskProgramIR.from_dict(payload)

    with pytest.raises(ValueError, match="zero_policy=reject"):
        execute_program_pandas(
            program,
            {"window_start": "2016-01-01", "window_end": "2016-01-05", "genre": "G"},
            _write_sources(tmp_path / "sources"),
        )

    first = pd.DataFrame([{"x": 1.0, "y": "b"}, {"x": 2, "y": "a"}])
    second = pd.DataFrame([{"y": "a", "x": 2.0}, {"y": "b", "x": 1}])
    assert canonical_relation_hash(first) == canonical_relation_hash(second)
    assert canonical_relation_hash(pd.DataFrame([{"x": 1.0 / 3.0}])) == (
        canonical_relation_hash(pd.DataFrame([{"x": 0.3333333333334}]))
    )
    with pytest.raises(ValueError, match="non-finite"):
        canonical_relation_hash(pd.DataFrame([{"x": float("inf")}]))


def test_null_normalization_and_not_equal_match_sql_semantics() -> None:
    from public_mtts_generator.v3.backends.common import normalize_scalar
    from public_mtts_generator.v3.backends.pandas_backend import _filter

    assert normalize_scalar(pd.NA) is None
    frame = pd.DataFrame({"value": [1.0, 2.0, None]})
    observed = _filter(
        [frame],
        {"mode": "predicate", "column": "value", "predicate": "ne", "value": 1},
    )
    assert observed["value"].tolist() == [2.0]
