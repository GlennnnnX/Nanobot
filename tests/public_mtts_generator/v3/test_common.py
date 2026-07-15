from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from public_mtts_generator.v3.backends.common import (
    canonical_relation_payload,
    extract_bound_fields,
    normalize_scalar,
)
from public_mtts_generator.v3.models import FieldBinding


def _binding(name: str, value_type: str, column: str | None = None) -> FieldBinding:
    return FieldBinding(
        name=name,
        node_id="result",
        column=column or name,
        value_type=value_type,
    )


def test_extract_bound_fields_enforces_every_output_runtime_type() -> None:
    relations = {
        "result": pd.DataFrame(
            [
                {
                    "label": "plain text",
                    "entity_id": "air_001",
                    "count": 2,
                    "metric": 2.5,
                    "flag": True,
                    "event_date": pd.Timestamp("2024-01-02"),
                    "event_time": pd.Timestamp("2024-01-02 03:04:05"),
                }
            ]
        )
    }
    bindings = (
        _binding("label", "string"),
        _binding("entity_id", "identifier"),
        _binding("count", "integer"),
        _binding("metric", "number"),
        _binding("flag", "boolean"),
        _binding("event_date", "date"),
        _binding("event_time", "timestamp"),
    )

    assert extract_bound_fields(relations, bindings) == {
        "label": "plain text",
        "entity_id": "air_001",
        "count": 2,
        "metric": 2.5,
        "flag": True,
        "event_date": "2024-01-02",
        "event_time": "2024-01-02T03:04:05.000000",
    }


@pytest.mark.parametrize(
    ("value", "value_type", "message"),
    [
        (2.0, "integer", "integer field has wrong type"),
        (1, "boolean", "boolean field has wrong type"),
        (1, "string", "string field has wrong type"),
        ("", "identifier", "identifier field is empty"),
        (True, "number", "number field has wrong type"),
        (dt.date(2024, 1, 2), "timestamp", "timestamp field has wrong type"),
        ("2024-01-02", "timestamp", "not ISO-8601 date-time"),
        (pd.Timestamp("2024-01-02 12:00:00"), "date", "non-midnight timestamp"),
    ],
)
def test_extract_bound_fields_rejects_type_coercion(
    value: object, value_type: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        extract_bound_fields(
            {"result": pd.DataFrame([{"value": value}])},
            (_binding("output", value_type, "value"),),
        )


def test_nulls_are_hashable_but_never_valid_visible_values() -> None:
    assert normalize_scalar(pd.NA) is None
    assert canonical_relation_payload(pd.DataFrame([{"value": pd.NA}])) == {
        "columns": ["value"],
        "rows": [[None]],
    }
    with pytest.raises(ValueError, match="bound field is null"):
        extract_bound_fields(
            {"result": pd.DataFrame([{"value": pd.NA}])},
            (_binding("output", "string", "value"),),
        )
