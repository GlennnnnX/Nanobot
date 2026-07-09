from __future__ import annotations

from copy import deepcopy
from json import dumps

from hybrid_benchmark.evaluator import evaluate_one


def _task() -> dict:
    return {
        "task_id": "validity-gate",
        "answer_contract": "raw_json",
        "expected_output_schema": {
            "type": "object",
            "required": ["answer", "evidence", "causal_language"],
            "properties": {
                "answer": {
                    "type": "object",
                    "required": ["entity", "value", "window"],
                    "properties": {
                        "entity": {"type": "string"},
                        "value": {"type": "number"},
                        "window": {
                            "type": "object",
                            "required": ["start", "end"],
                            "properties": {
                                "start": {"type": "string"},
                                "end": {"type": "string"},
                            },
                            "additionalProperties": False,
                        },
                    },
                    "additionalProperties": False,
                },
                "evidence": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["tables", "columns"],
                        "properties": {
                            "tables": {"type": "array", "items": {"type": "string"}},
                            "columns": {"type": "array", "items": {"type": "string"}},
                        },
                        "additionalProperties": False,
                    },
                },
                "causal_language": {
                    "type": "string",
                    "enum": ["descriptive_association_only"],
                },
            },
            "additionalProperties": False,
        },
        "gold_answer": {
            "exact_answers": [
                {"path": "answer.entity", "expected": "store-1"},
                {
                    "path": "causal_language",
                    "expected": "descriptive_association_only",
                },
            ],
            "numeric_answers": [
                {
                    "path": "answer.value",
                    "expected": 100.0,
                    "absolute_tolerance": 0.001,
                    "relative_tolerance": 0.0,
                }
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
                "required_tables": ["sales.csv"],
                "required_columns": ["sales.csv.value"],
            },
        },
        "gold_evidence": [],
        "validation": {},
    }


def _valid_answer() -> dict:
    return {
        "answer": {
            "entity": "store-1",
            "value": 100.0,
            "window": {"start": "2026-01-01", "end": "2026-01-07"},
        },
        "evidence": [
            {"tables": ["sales.csv"], "columns": ["sales.csv.value"]}
        ],
        "causal_language": "descriptive_association_only",
    }


def test_validity_gate_rejects_all_known_mutations_and_non_finite_exploits() -> None:
    task = _task()
    valid = evaluate_one(task, {"final_answer": dumps(_valid_answer())})

    assert valid["status"] == "pass"
    assert valid["components"] == {
        "parse": {"status": "pass"},
        "schema": {"status": "pass"},
        "selection": {"status": "pass"},
        "numeric": {"status": "pass"},
        "temporal": {"status": "pass"},
        "evidence": {"status": "pass"},
    }

    mutations: list[str] = []
    wrong_selection = deepcopy(_valid_answer())
    wrong_selection["answer"]["entity"] = "store-2"
    mutations.append(dumps(wrong_selection))
    wrong_numeric = deepcopy(_valid_answer())
    wrong_numeric["answer"]["value"] = 110.0
    mutations.append(dumps(wrong_numeric))
    shifted_window = deepcopy(_valid_answer())
    shifted_window["answer"]["window"] = {
        "start": "2026-01-02",
        "end": "2026-01-08",
    }
    mutations.append(dumps(shifted_window))
    missing_table = deepcopy(_valid_answer())
    missing_table["evidence"][0]["tables"] = []
    mutations.append(dumps(missing_table))
    missing_column = deepcopy(_valid_answer())
    missing_column["evidence"][0]["columns"] = []
    mutations.append(dumps(missing_column))
    causal_overclaim = deepcopy(_valid_answer())
    causal_overclaim["causal_language"] = "causal_effect"
    mutations.append(dumps(causal_overclaim))
    mutations.append(
        dumps(_valid_answer()).replace('"value": 100.0', '"value": NaN')
    )

    scores = [evaluate_one(task, {"final_answer": answer}) for answer in mutations]

    assert len(scores) == 7
    assert sum(score["status"] == "pass" for score in scores) == 0
    assert {score["failure_type"] for score in scores} >= {
        "selection_mismatch",
        "numeric_mismatch",
        "temporal_window_mismatch",
        "evidence_table_mismatch",
        "evidence_column_mismatch",
        "schema_mismatch",
        "parse_mismatch",
    }
