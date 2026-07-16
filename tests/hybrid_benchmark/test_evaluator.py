from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from hybrid_benchmark import evaluator
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.scripts.evaluate_results import main
from hybrid_benchmark.evaluator import evaluate_one


def numeric_task() -> dict:
    return {
        "task_id": "n1",
        "answer_contract": "numeric",
        "gold_answer": {"value": 10},
        "validation": {"numeric_tolerance": 0.1},
    }


def test_numeric_evaluator_with_tolerance() -> None:
    result = {"stdout": "final answer: 10.05"}

    assert evaluate_one(numeric_task(), result)["status"] == "pass"


def test_raw_json_evaluator_rejects_prose() -> None:
    task = {
        "task_id": "j1",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": 'Here is JSON: {"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "fail"
    assert "not raw JSON" in scored["reason"]


def test_raw_json_evaluator_accepts_parseable_json() -> None:
    task = {
        "task_id": "j2",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": '{"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_raw_json_evaluator_rejects_non_finite_numbers(token: str) -> None:
    task = {
        "task_id": "j2-non-finite",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"value": ' + token + "}"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "parse_mismatch"


def test_raw_json_evaluator_rejects_quoted_NaN_for_numeric_spec() -> None:
    task = {
        "task_id": "j2-quoted-NaN",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {"path": "answer.value", "expected": 10.0, "relative_tolerance": 0.0}
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"value": "NaN"}}'})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "numeric_mismatch"


@pytest.mark.parametrize("expected", [math.nan, math.inf, "NaN", "Infinity", "1e999"])
def test_raw_json_evaluator_rejects_non_finite_expected_gold(expected: object) -> None:
    task = {
        "task_id": "j2-invalid-gold",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.value",
                    "expected": expected,
                    "relative_tolerance": 0.0,
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"value": 10.0}}'})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "invalid_gold"


def test_raw_json_evaluator_rejects_non_finite_gold_tolerance() -> None:
    task = {
        "task_id": "j2-invalid-tolerance",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.value",
                    "expected": 10.0,
                    "relative_tolerance": math.nan,
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"value": 11.0}}'})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "invalid_gold"


def test_raw_json_evaluator_rejects_overflowing_gold_tolerance() -> None:
    task = {
        "task_id": "j2-overflowing-tolerance",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {"path": "answer.value", "expected": 1e308, "relative_tolerance": 1e308}
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"value": -1e308}}'})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "invalid_gold"


def test_numeric_evaluator_rejects_NaN_model_output() -> None:
    scored = evaluate_one(numeric_task(), {"final_answer": "NaN"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "numeric_mismatch"


def test_numeric_evaluator_rejects_non_finite_overflow_model_output() -> None:
    task = numeric_task()
    task["gold_answer"] = {"value": 1}

    scored = evaluate_one(task, {"final_answer": "1e999"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "numeric_mismatch"


def test_numeric_evaluator_rejects_leading_decimal_non_finite_overflow() -> None:
    task = numeric_task()
    task["gold_answer"] = {"value": 0.5}

    scored = evaluate_one(task, {"final_answer": ".5e999"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "numeric_mismatch"


def test_numeric_evaluator_rejects_non_finite_expected_gold() -> None:
    task = numeric_task()
    task["gold_answer"] = {"value": math.nan}

    scored = evaluate_one(task, {"final_answer": "10"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "invalid_gold"


def test_raw_json_evaluator_checks_numeric_specs() -> None:
    task = {
        "task_id": "j2b",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "name": "delta",
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                }
            ]
        },
        "validation": {},
    }

    passing = evaluate_one(task, {"final_answer": '{"answer": {"delta": -103.0}}'})
    failing = evaluate_one(task, {"final_answer": '{"answer": {"delta": -80.0}}'})

    assert passing["status"] == "pass"
    assert passing["reason"] == "raw JSON structured specs matched"
    assert failing["status"] == "fail"
    assert failing["failure_type"] == "numeric_mismatch"
    assert "numeric mismatch" in failing["reason"]


def test_raw_json_evaluator_checks_generator_v3_simple_fields_contract() -> None:
    task = {
        "task_id": "j2-v3-simple-fields",
        "answer_contract": "raw_json",
        "expected_output_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["store_id", "event_date", "value"],
            "properties": {
                "store_id": {"type": "string"},
                "event_date": {"type": "string"},
                "value": {"type": "number"},
            },
        },
        "gold_answer": {
            "store_id": "store_1",
            "event_date": "2026-07-16",
            "value": 12.5,
        },
        "scoring": {
            "contract": "generator_v3_simple_fields_v1",
            "require_exact_schema": True,
            "fields": {
                "store_id": {
                    "value_type": "identifier",
                    "absolute_tolerance": 0,
                },
                "event_date": {
                    "value_type": "date",
                    "absolute_tolerance": 0,
                },
                "value": {
                    "value_type": "number",
                    "absolute_tolerance": 1e-6,
                },
            },
        },
        "validation": {},
    }

    passing = evaluate_one(
        task,
        {
            "final_answer": (
                '{"store_id":"store_1","event_date":"2026-07-16","value":12.5}'
            )
        },
    )
    failing = evaluate_one(
        task,
        {
            "final_answer": (
                '{"store_id":"store_2","event_date":"2026-07-17","value":11.0}'
            )
        },
    )

    assert passing["status"] == "pass"
    assert passing["reason"] == "raw JSON structured specs matched"
    assert failing["status"] == "fail"
    assert failing["failure_types"] == [
        "selection_mismatch",
        "numeric_mismatch",
        "temporal_mismatch",
    ]
    assert failing["components"] == {
        "parse": {"status": "pass"},
        "schema": {"status": "pass"},
        "selection": {"status": "fail"},
        "numeric": {"status": "fail"},
        "temporal": {"status": "fail"},
        "evidence": {"status": "not_applicable"},
    }


def test_raw_json_evaluator_checks_expected_schema_required_fields() -> None:
    task = {
        "task_id": "j2schema",
        "answer_contract": "raw_json",
        "expected_output_schema": {
            "type": "object",
            "required": ["answer", "evidence", "causal_language"],
            "properties": {
                "answer": {"type": "object"},
                "evidence": {"type": "array"},
                "causal_language": {"type": "string"},
            },
        },
        "gold_answer": {
            "numeric_answers": [
                {
                    "name": "delta",
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(
        task, {"final_answer": '{"answer": {"delta": -100.0}, "evidence": []}'}
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "schema_mismatch"
    assert "schema validation failed" in scored["reason"]


def test_raw_json_evaluator_aggregates_multi_failure_components() -> None:
    task = {
        "task_id": "j2-multi-failure",
        "answer_contract": "raw_json",
        "expected_output_schema": {
            "type": "object",
            "required": ["answer", "evidence", "causal_language"],
            "properties": {
                "answer": {
                    "type": "object",
                    "required": ["delta", "ratio", "window", "summary"],
                    "properties": {
                        "delta": {"type": "number"},
                        "ratio": {"type": "number"},
                        "window": {"type": "object"},
                        "summary": {"type": "string"},
                    },
                },
                "evidence": {"type": "array"},
                "causal_language": {"type": "string"},
            },
        },
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                },
                {
                    "path": "answer.ratio",
                    "expected": 0.5,
                    "relative_tolerance": 0.05,
                },
            ],
            "temporal": {
                "windows": [
                    {
                        "path": "answer.window",
                        "expected_start": "2026-01-01",
                        "expected_end": "2026-01-07",
                    }
                ]
            },
            "evidence": {
                "required_tables": ["sales.csv", "calendar.csv"],
                "required_columns": ["date", "store_id"],
            },
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": (
                '{"answer": {"delta": -80.0, "ratio": 0.25, '
                '"window": {"start": "2026-01-02", "end": "2026-01-08"}}, '
                '"evidence": [{"tables": ["sales.csv"], "columns": ["date"]}], '
                '"causal_language": "descriptive only"}'
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "schema_mismatch"
    assert scored["failure_types"] == [
        "schema_mismatch",
        "numeric_mismatch",
        "temporal_window_mismatch",
        "evidence_table_mismatch",
        "evidence_column_mismatch",
    ]
    assert {failure["component"] for failure in scored["failures"]} == {
        "schema",
        "numeric",
        "temporal",
        "evidence",
    }
    assert any(
        failure["component"] == "schema" and failure["path"] == "answer.summary"
        for failure in scored["failures"]
    )
    assert [
        failure["path"]
        for failure in scored["failures"]
        if failure["component"] == "numeric"
    ] == ["answer.delta", "answer.ratio"]
    assert {
        failure["failure_type"]
        for failure in scored["failures"]
        if failure["component"] == "evidence"
    } == {"evidence_table_mismatch", "evidence_column_mismatch"}
    assert list(scored["components"]) == [
        "parse",
        "schema",
        "selection",
        "numeric",
        "temporal",
        "evidence",
    ]
    assert scored["components"]["parse"]["status"] == "pass"
    assert scored["components"]["schema"]["status"] == "fail"
    assert scored["components"]["selection"]["status"] == "not_applicable"
    assert scored["components"]["numeric"]["status"] == "fail"
    assert scored["components"]["temporal"]["status"] == "fail"
    assert scored["components"]["evidence"]["status"] == "fail"


def test_raw_json_component_parse_failure_marks_later_components_not_evaluated() -> (
    None
):
    task = {
        "task_id": "j2-component-parse-failure",
        "answer_contract": "raw_json",
        "expected_output_schema": {"type": "object", "required": ["answer"]},
        "gold_answer": {
            "numeric_answers": [{"path": "answer.delta", "expected": 1.0}],
            "temporal": {
                "windows": [
                    {
                        "path": "answer.window",
                        "expected_start": "2026-01-01",
                        "expected_end": "2026-01-07",
                    }
                ]
            },
            "evidence": {"required_tables": ["sales.csv"]},
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "not JSON"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "parse_mismatch"
    assert scored["failure_types"] == ["parse_mismatch"]
    assert [failure["component"] for failure in scored["failures"]] == ["parse"]
    assert scored["components"]["parse"]["status"] == "fail"
    assert {
        component: scored["components"][component]["status"]
        for component in ("schema", "selection", "numeric", "temporal", "evidence")
    } == {
        "schema": "not_evaluated",
        "selection": "not_evaluated",
        "numeric": "not_evaluated",
        "temporal": "not_evaluated",
        "evidence": "not_evaluated",
    }


def test_raw_json_evaluator_accepts_percent_and_comma_numeric_specs() -> None:
    task = {
        "task_id": "j2percent",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "name": "ratio",
                    "path": "answer.ratio",
                    "expected": 0.3764,
                    "relative_tolerance": 0.001,
                    "normalize_percentage": True,
                },
                {
                    "name": "count",
                    "path": "answer.count",
                    "expected": 15153,
                    "relative_tolerance": 0.0,
                },
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {"final_answer": '{"answer": {"ratio": "37.64%", "count": "15,153"}}'},
    )

    assert scored["status"] == "pass"
    assert scored["reason"] == "raw JSON structured specs matched"


def test_raw_json_evaluator_checks_evidence_required_tables_and_columns() -> None:
    task = {
        "task_id": "j2evidence",
        "answer_contract": "raw_json",
        "expected_output_schema": {
            "type": "object",
            "required": ["answer", "evidence", "causal_language"],
            "properties": {
                "answer": {"type": "object"},
                "evidence": {"type": "array"},
                "causal_language": {"type": "string"},
            },
        },
        "gold_answer": {
            "evidence": {
                "required_tables": ["sales_train_validation.csv", "calendar.csv"],
                "required_columns": ["store_id", "date", "sales"],
            },
            "numeric_answers": [
                {
                    "name": "delta",
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                }
            ],
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": (
                '{"answer": {"delta": -100.0}, '
                '"evidence": ["Used sales_train_validation.csv store_id and sales"], '
                '"causal_language": "descriptive only"}'
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "evidence_table_mismatch"
    assert scored["failure_types"] == [
        "evidence_table_mismatch",
        "evidence_column_mismatch",
    ]
    assert "evidence missing required terms" in scored["reason"]
    assert "calendar.csv" in scored["reason"]
    assert "date" in scored["reason"]


def test_raw_json_evaluator_passes_when_evidence_terms_are_present() -> None:
    task = {
        "task_id": "j2evidence-pass",
        "answer_contract": "raw_json",
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv", "transactions.csv"],
                "required_columns": ["date", "transactions"],
            },
            "numeric_answers": [
                {
                    "name": "sales_delta",
                    "path": "answer.sales_delta",
                    "expected": 50.0,
                    "relative_tolerance": 0.05,
                }
            ],
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": (
                '{"answer": {"sales_delta": 50.0}, '
                '"evidence": [{"tables": ["train.csv", "transactions.csv"], '
                '"columns": ["date", "transactions"]}], '
                '"causal_language": "descriptive only"}'
            )
        },
    )

    assert scored["status"] == "pass"
    assert scored["reason"] == "raw JSON structured specs matched"


def test_raw_json_structured_evidence_rejects_cross_table_column_bindings() -> None:
    task = {
        "task_id": "structured-evidence-cross-binding",
        "answer_contract": "raw_json",
        "input_context": {
            "source_tables": [
                {"file": "train.csv", "columns": ["date", "unit_sales"]},
                {"file": "transactions.csv", "columns": ["date", "transactions"]},
            ]
        },
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv", "transactions.csv"],
                "required_columns": [
                    "train.csv.unit_sales",
                    "transactions.csv.transactions",
                ],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": json.dumps(
                {
                    "evidence": [
                        {
                            "tables": ["train.csv"],
                            "columns": ["transactions.csv.transactions"],
                        },
                        {
                            "tables": ["transactions.csv"],
                            "columns": ["train.csv.unit_sales"],
                        },
                    ]
                }
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "evidence_column_mismatch"
    assert "wrong table binding" in scored["reason"]


def test_raw_json_structured_evidence_rejects_fabricated_visible_refs() -> None:
    task = {
        "task_id": "structured-evidence-fabricated",
        "answer_contract": "raw_json",
        "input_context": {
            "source_tables": [
                {"file": "train.csv", "columns": ["date", "unit_sales"]},
            ]
        },
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv"],
                "required_columns": ["train.csv.unit_sales"],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": json.dumps(
                {
                    "evidence": [
                        {
                            "tables": ["train.csv", "train.csv.bak"],
                            "columns": ["train.csv.unit_sales", "train.csv.fabricated"],
                        }
                    ]
                }
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_types"] == [
        "evidence_table_mismatch",
        "evidence_column_mismatch",
    ]
    assert "fabricated tables: train.csv.bak" in scored["reason"]
    assert any(
        "fabricated columns: train.csv.fabricated" in failure["reason"]
        for failure in scored["failures"]
    )


def test_raw_json_structured_evidence_checks_both_singular_and_plural_refs() -> None:
    task = {
        "task_id": "structured-evidence-singular-plural",
        "answer_contract": "raw_json",
        "input_context": {
            "source_tables": [
                {"file": "train.csv", "columns": ["unit_sales"]},
            ]
        },
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv"],
                "required_columns": ["train.csv.unit_sales"],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": json.dumps(
                {
                    "evidence": [
                        {
                            "tables": ["train.csv"],
                            "table": "fabricated.csv",
                            "columns": ["train.csv.unit_sales"],
                            "column": "train.csv.fabricated",
                        }
                    ]
                }
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_types"] == [
        "evidence_table_mismatch",
        "evidence_column_mismatch",
    ]


def test_raw_json_structured_evidence_uses_exact_normalized_tokens() -> None:
    task = {
        "task_id": "structured-evidence-normalized",
        "answer_contract": "raw_json",
        "input_context": {
            "source_tables": [
                {"file": "Train.CSV", "columns": ["Date", "Unit_Sales"]},
            ]
        },
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv"],
                "required_columns": ["train.csv.unit_sales"],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": json.dumps(
                {
                    "evidence": [
                        {
                            "tables": ["  TRAIN.CSV  "],
                            "columns": ["  TRAIN.CSV.UNIT_SALES  "],
                        }
                    ]
                }
            )
        },
    )

    assert scored["status"] == "pass"
    assert scored["components"]["evidence"]["status"] == "pass"


def test_raw_json_structured_evidence_uses_gold_allowed_refs_without_visible_schema() -> (
    None
):
    task = {
        "task_id": "structured-evidence-gold-allowlist",
        "answer_contract": "raw_json",
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv"],
                "required_columns": ["train.csv.unit_sales"],
                "allowed_tables": ["train.csv"],
                "allowed_columns": ["train.csv.unit_sales"],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": json.dumps(
                {
                    "evidence": [
                        {
                            "tables": ["train.csv"],
                            "columns": ["train.csv.unit_sales", "train.csv.fabricated"],
                        }
                    ]
                }
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "evidence_column_mismatch"
    assert "fabricated columns: train.csv.fabricated" in scored["reason"]


def test_raw_json_evidence_keeps_legacy_free_text_substring_matching() -> None:
    task = {
        "task_id": "legacy-free-text-evidence",
        "answer_contract": "raw_json",
        "gold_answer": {
            "evidence": {
                "required_tables": ["train.csv"],
                "required_columns": ["unit_sales"],
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {"final_answer": '{"evidence": ["Used train.csv and unit_sales"]}'},
    )

    assert scored["status"] == "pass"
    assert scored["components"]["evidence"]["status"] == "pass"


def test_raw_json_evaluator_keeps_missing_path_strict_by_default() -> None:
    task = {
        "task_id": "j2strict-alias",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "name": "delta",
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"drop_units": -100.0}}'})

    assert scored["status"] == "fail"
    assert scored["reason"] == "numeric path missing: answer.delta"
    assert scored["failure_type"] == "numeric_mismatch"


def test_raw_json_evaluator_can_route_configured_alias_matches_to_review() -> None:
    task = {
        "task_id": "j2alias-review",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "name": "delta",
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                }
            ]
        },
        "validation": {
            "semantic_alias_review": True,
            "semantic_aliases": {"answer.delta": ["answer.drop_units"]},
        },
    }

    scored = evaluate_one(task, {"final_answer": '{"answer": {"drop_units": -100.0}}'})

    assert scored["status"] == "needs_review"
    assert scored["failure_type"] == "semantic_alias_review"
    assert scored["failure_types"] == ["semantic_alias_review"]
    assert "semantic alias candidate" in scored["reason"]
    assert "answer.drop_units" in scored["reason"]


def test_raw_json_component_alias_review_does_not_override_real_failure() -> None:
    task = {
        "task_id": "j2-component-alias-and-failure",
        "answer_contract": "raw_json",
        "expected_output_schema": {},
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.delta",
                    "expected": -100.0,
                    "relative_tolerance": 0.05,
                },
                {
                    "path": "answer.ratio",
                    "expected": 0.5,
                    "relative_tolerance": 0.05,
                },
            ]
        },
        "validation": {
            "semantic_alias_review": True,
            "semantic_aliases": {"answer.delta": ["answer.drop_units"]},
        },
    }

    scored = evaluate_one(
        task,
        {"final_answer": '{"answer": {"drop_units": -100.0, "ratio": 0.1}}'},
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "numeric_mismatch"
    assert scored["failure_types"] == ["semantic_alias_review", "numeric_mismatch"]
    assert scored["components"]["parse"]["status"] == "pass"
    assert scored["components"]["schema"]["status"] == "not_applicable"
    assert scored["components"]["selection"]["status"] == "not_applicable"
    assert scored["components"]["numeric"]["status"] == "fail"
    assert scored["components"]["temporal"]["status"] == "not_applicable"
    assert scored["components"]["evidence"]["status"] == "not_applicable"
    assert any(failure["status"] == "needs_review" for failure in scored["failures"])
    assert any(
        failure["status"] == "fail" and failure["path"] == "answer.ratio"
        for failure in scored["failures"]
    )
    assert [
        (
            failure["component"],
            failure["status"],
            failure["failure_type"],
            failure["path"],
            failure["reason"],
        )
        for failure in scored["failures"]
    ] == [
        (
            "numeric",
            "needs_review",
            "semantic_alias_review",
            "answer.delta",
            (
                "semantic alias candidate: answer.drop_units matches expected value "
                "for missing strict path answer.delta"
            ),
        ),
        (
            "numeric",
            "fail",
            "numeric_mismatch",
            "answer.ratio",
            "numeric mismatch at answer.ratio: expected 0.5, observed 0.1",
        ),
    ]
    assert "answer.ratio" in scored["reason"]


def test_raw_json_component_precedence_drives_overall_status() -> None:
    components = {
        "parse": {"status": "pass"},
        "schema": {"status": "not_applicable"},
        "numeric": {"status": "needs_review"},
        "temporal": {"status": "fail"},
        "evidence": {"status": "pass"},
    }
    failures = [
        {
            "component": "numeric",
            "status": "needs_review",
            "failure_type": "semantic_alias_review",
            "path": "answer.delta",
            "reason": "review numeric alias",
        },
        {
            "component": "temporal",
            "status": "fail",
            "failure_type": "temporal_window_mismatch",
            "path": "answer.window",
            "reason": "failed temporal window",
        },
    ]

    scored = evaluator._finalize_raw_json_score(
        {"task_id": "component-precedence"},
        components=components,
        failures=failures,
        pass_reason="raw JSON structured specs matched",
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "temporal_window_mismatch"
    assert scored["failure_types"] == [
        "semantic_alias_review",
        "temporal_window_mismatch",
    ]
    assert scored["reason"] == "failed temporal window"


def test_raw_json_evaluator_checks_temporal_window_specs() -> None:
    task = {
        "task_id": "j2c",
        "answer_contract": "raw_json",
        "gold_answer": {
            "temporal": {
                "windows": [
                    {
                        "name": "target_window",
                        "path": "answer.window",
                        "expected_start": "2026-01-01",
                        "expected_end": "2026-01-07",
                    }
                ]
            }
        },
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "final_answer": (
                '{"answer": {"window": {"start": "2026-01-01", "end": "2026-01-06"}}}'
            )
        },
    )

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "temporal_window_mismatch"
    assert "temporal mismatch" in scored["reason"]


def test_raw_json_evaluator_accepts_final_answer_json() -> None:
    task = {
        "task_id": "j3",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": 'Reasoning\nFinal answer: {"a": 1}\n'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


def test_raw_json_evaluator_prefers_result_final_answer_field() -> None:
    task = {
        "task_id": "j4",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": "Wrapper text without JSON", "final_answer": '{"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


def test_raw_json_evaluator_uses_last_final_answer_marker() -> None:
    task = {
        "task_id": "j5",
        "answer_contract": "raw_json",
        "gold_answer": {},
        "validation": {},
    }
    result = {"stdout": 'Final answer: not json\nRetry\nFinal answer: {"a": 1}'}

    scored = evaluate_one(task, result)

    assert scored["status"] == "pass"


def test_ranked_list_evaluator_top1() -> None:
    task = {
        "task_id": "r1",
        "answer_contract": "ranked_list",
        "gold_answer": ["checkout", "db"],
        "validation": {},
    }
    result = {"stdout": "1. checkout\n2. db"}

    assert evaluate_one(task, result)["status"] == "pass"


def test_interval_evaluator_matches_evidence_terms() -> None:
    task = {
        "task_id": "i1",
        "answer_contract": "interval",
        "gold_answer": {},
        "gold_evidence": ["2026-01-01", "2026-01-03"],
        "validation": {},
    }
    result = {"stdout": "The incident lasted from 2026-01-01 to 2026-01-03."}

    assert evaluate_one(task, result)["status"] == "pass"


def test_interval_evaluator_matches_gold_answer_terms() -> None:
    task = {
        "task_id": "i2",
        "answer_contract": "interval",
        "gold_answer": {
            "anomaly_type": "bursty_input",
            "root_cause_window": [1527535260.0, 1527536189.0],
            "effect_window": [1527536189.0, 1527536250.0],
        },
        "gold_evidence": [],
        "validation": {},
    }
    result = {
        "final_answer": (
            "root cause: 1527535260.0 to 1527536189.0; "
            "effect: 1527536189.0 to 1527536250.0"
        )
    }

    assert evaluate_one(task, result)["status"] == "pass"


def test_sql_evaluator_passes_normalized_exact_match() -> None:
    task = {
        "task_id": "s1",
        "answer_contract": "sql",
        "gold_answer": "select 1",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "SELECT 1;"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "sql normalized exact match"


def test_sql_evaluator_still_needs_review_without_exact_match() -> None:
    task = {
        "task_id": "s2",
        "answer_contract": "sql",
        "gold_answer": "select 1",
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "select 2"})

    assert scored["status"] == "needs_review"
    assert "sql execution evaluator not wired" in scored["reason"]


def test_free_form_evaluator_needs_review() -> None:
    task = {
        "task_id": "f1",
        "answer_contract": "free_form",
        "gold_answer": {"expected": "review manually"},
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "review manually"})

    assert scored["status"] == "needs_review"
    assert "free-form" in scored["reason"]


def test_free_form_scalar_evaluator_passes_exact_tablebench_answer() -> None:
    task = {
        "task_id": "tb1",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "58.31",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "58.31"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "scalar numeric matched"


def test_free_form_scalar_evaluator_accepts_close_numeric_answer() -> None:
    task = {
        "task_id": "tb1b",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "1.57",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "1.571"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "scalar numeric matched"


def test_free_form_scalar_evaluator_accepts_percent_and_comma_format() -> None:
    percent_task = {
        "task_id": "tb1p",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "37.64%",
        "validation": {},
    }
    comma_task = {
        "task_id": "tb1k",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "15153",
        "validation": {},
    }

    assert evaluate_one(percent_task, {"final_answer": "37.635%"})["status"] == "pass"
    assert evaluate_one(comma_task, {"final_answer": "15,153"})["status"] == "pass"


def test_free_form_scalar_evaluator_fails_numeric_mismatch() -> None:
    task = {
        "task_id": "tb1c",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "115.7",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "1157"})

    assert scored["status"] == "fail"
    assert scored["reason"] == "scalar numeric mismatch"


def test_free_form_yes_no_evaluator_detects_mismatch() -> None:
    task = {
        "task_id": "yn1",
        "answer_contract": "free_form",
        "question": "Does the series show a recurring cycle?",
        "gold_answer": "Yes, the series exhibits a clear periodic pattern.",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "No"})

    assert scored["status"] == "fail"
    assert scored["reason"] == "yes-no label mismatch"


def test_free_form_count_evaluator_detects_mismatch() -> None:
    task = {
        "task_id": "ct1",
        "answer_contract": "free_form",
        "question": "How many sharp downward changes occurred?",
        "gold_answer": "There were 6 distinct sharp downward changes.",
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "4"})

    assert scored["status"] == "fail"
    assert scored["reason"] == "count answer mismatch"


def test_free_form_scalar_evaluator_does_not_pass_first_number_in_prose() -> None:
    task = {
        "task_id": "tb2",
        "source": "tablebench",
        "answer_contract": "free_form",
        "gold_answer": "58.31",
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {"final_answer": "58.31 was an intermediate value; final answer is 60"},
    )

    assert scored["status"] == "needs_review"
    assert scored["reason"] == "free-form heuristic review"


def test_free_form_multiple_choice_accepts_underscore_question_type() -> None:
    task = {
        "task_id": "mc0",
        "answer_contract": "free_form",
        "gold_answer": "Increase",
        "input_context": {
            "question_type": "multiple_choice",
            "options": ["Increase", "Remain the same", "Decrease"],
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "Increase"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "multiple-choice option matched"


def test_free_form_binary_option_strips_markdown_suffix() -> None:
    task = {
        "task_id": "mc0b",
        "answer_contract": "free_form",
        "gold_answer": "No, they have different underlying distribution",
        "input_context": {
            "question_type": "binary",
            "options": [
                "No, they have different underlying distribution",
                "Yes, they have the same underlying distribution",
            ],
        },
        "validation": {},
    }

    scored = evaluate_one(
        task, {"final_answer": "No, they have different underlying distribution**"}
    )

    assert scored["status"] == "pass"
    assert scored["reason"] == "multiple-choice option matched"


def test_free_form_multiple_choice_evaluator_fails_wrong_option() -> None:
    task = {
        "task_id": "mc1",
        "answer_contract": "free_form",
        "gold_answer": "Decrease",
        "input_context": {
            "question_type": "multiple-choice",
            "options": ["Increase", "Remain the same", "Decrease"],
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "Reasoning\nFinal answer: Increase"})

    assert scored["status"] == "fail"
    assert scored["reason"] == "multiple-choice option mismatch"


def test_free_form_multiple_choice_evaluator_passes_correct_option() -> None:
    task = {
        "task_id": "mc2",
        "answer_contract": "free_form",
        "gold_answer": "Decrease",
        "input_context": {
            "question_type": "multiple-choice",
            "options": ["Increase", "Remain the same", "Decrease"],
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"stdout": "Final answer: Decrease"})

    assert scored["status"] == "pass"
    assert scored["reason"] == "multiple-choice option matched"


def test_evaluator_fails_runner_failures_before_contract_review() -> None:
    task = {
        "task_id": "f2",
        "answer_contract": "free_form",
        "gold_answer": "review manually",
        "validation": {},
    }

    scored = evaluate_one(
        task,
        {
            "stdout": "I completed the tool steps but couldn't produce a final answer.",
            "run_status": "failed",
            "run_error": "missing_final_answer",
        },
    )

    assert scored["status"] == "fail"
    assert "runner failed: missing_final_answer" in scored["reason"]


def test_cli_writes_matching_scores(monkeypatch, tmp_path: Path, capsys) -> None:
    pool_path = tmp_path / "pool.jsonl"
    results_path = tmp_path / "results.jsonl"
    out_path = tmp_path / "scores.jsonl"
    write_jsonl(
        pool_path,
        [
            {
                **numeric_task(),
                "source": "fixture",
                "source_item_id": "n1",
                "split": "test",
                "track": "business_multi_table_ts",
                "question": "Return the value.",
                "input_files": [],
                "input_context": {},
                "metrics": ["numeric"],
            },
        ],
    )
    write_jsonl(
        results_path,
        [{"task_id": "n1", "stdout": "10.05"}],
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "evaluate_results.py",
            "--allow-unmanifested",
            "--pool",
            str(pool_path),
            "--results",
            str(results_path),
            "--out",
            str(out_path),
        ],
    )

    assert main() == 0

    rows = read_jsonl(out_path)
    assert [row["task_id"] for row in rows] == ["n1"]
    assert rows[0]["status"] == "pass"
    assert "wrote 1 scores" in capsys.readouterr().out


def test_evaluate_results_script_direct_help_works() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "hybrid_benchmark/scripts/evaluate_results.py"

    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "usage:" in result.stdout


def test_raw_json_evaluator_checks_type_sensitive_exact_answers() -> None:
    task = {
        "task_id": "selection-exact",
        "answer_contract": "raw_json",
        "gold_answer": {
            "exact_answers": [
                {"path": "answer.entity", "expected": "store-1"},
                {"path": "answer.rank", "expected": 1},
            ]
        },
        "validation": {},
    }

    passing = evaluate_one(
        task,
        {"final_answer": '{"answer":{"entity":"store-1","rank":1}}'},
    )
    wrong_value = evaluate_one(
        task,
        {"final_answer": '{"answer":{"entity":"store-2","rank":1}}'},
    )
    wrong_type = evaluate_one(
        task,
        {"final_answer": '{"answer":{"entity":"store-1","rank":1.0}}'},
    )

    assert passing["status"] == "pass"
    assert passing["components"]["selection"]["status"] == "pass"
    assert wrong_value["failure_type"] == "selection_mismatch"
    assert wrong_value["failures"][0]["path"] == "answer.entity"
    assert wrong_type["failure_type"] == "selection_mismatch"
    assert wrong_type["failures"][0]["path"] == "answer.rank"


def test_raw_json_exact_answer_can_route_to_typed_causal_component() -> None:
    task = {
        "task_id": "causal-exact",
        "answer_contract": "raw_json",
        "gold_answer": {
            "exact_answers": [
                {
                    "component": "causal",
                    "path": "causal_language",
                    "expected": "descriptive_association_only",
                }
            ]
        },
        "validation": {},
    }

    passing = evaluate_one(
        task,
        {"final_answer": '{"causal_language":"descriptive_association_only"}'},
    )
    overclaim = evaluate_one(
        task,
        {"final_answer": '{"causal_language":"causal_effect"}'},
    )

    assert passing["status"] == "pass"
    assert passing["components"]["selection"]["status"] == "not_applicable"
    assert passing["components"]["causal"]["status"] == "pass"
    assert overclaim["status"] == "fail"
    assert overclaim["failure_type"] == "causal_mismatch"
    assert overclaim["failures"] == [
        {
            "component": "causal",
            "failure_type": "causal_mismatch",
            "path": "causal_language",
            "reason": (
                "causal mismatch at causal_language: expected "
                "'descriptive_association_only', observed 'causal_effect'"
            ),
            "status": "fail",
        }
    ]


def test_raw_json_parse_failure_marks_typed_causal_component_not_evaluated() -> None:
    task = {
        "task_id": "causal-parse-failure",
        "answer_contract": "raw_json",
        "gold_answer": {
            "exact_answers": [
                {
                    "component": "causal",
                    "path": "causal_language",
                    "expected": "descriptive_association_only",
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": "not JSON"})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "parse_mismatch"
    assert scored["components"]["causal"]["status"] == "not_evaluated"


def test_raw_json_evaluator_supports_absolute_numeric_tolerance() -> None:
    task = {
        "task_id": "absolute-tolerance",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.value",
                    "expected": 0.0,
                    "absolute_tolerance": 0.01,
                    "relative_tolerance": 0.0,
                }
            ]
        },
        "validation": {},
    }

    assert (
        evaluate_one(task, {"final_answer": '{"answer":{"value":0.009}}'})["status"]
        == "pass"
    )
    assert (
        evaluate_one(task, {"final_answer": '{"answer":{"value":0.02}}'})[
            "failure_type"
        ]
        == "numeric_mismatch"
    )


@pytest.mark.parametrize("field", ["relative_tolerance", "absolute_tolerance"])
@pytest.mark.parametrize("value", [-0.1, math.nan, math.inf])
def test_raw_json_evaluator_rejects_invalid_numeric_tolerances(
    field: str, value: float
) -> None:
    task = {
        "task_id": "invalid-numeric-tolerance",
        "answer_contract": "raw_json",
        "gold_answer": {
            "numeric_answers": [
                {
                    "path": "answer.value",
                    "expected": 1.0,
                    field: value,
                }
            ]
        },
        "validation": {},
    }

    scored = evaluate_one(task, {"final_answer": '{"answer":{"value":1.0}}'})

    assert scored["status"] == "fail"
    assert scored["failure_type"] == "invalid_gold"
