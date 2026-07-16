from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from public_mtts_generator.v3 import validate
from public_mtts_generator.v3.backends.common import ExecutionResult
from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.semantics import parameter_values


def _program() -> SimpleNamespace:
    return SimpleNamespace(context_search=SimpleNamespace(max_contexts=1))


def _contexts() -> list[dict[str, str]]:
    return [
        {
            "context_sha256": "context-1",
            "window_start": "2016-04-01",
            "window_end": "2016-06-01",
            "genre": "Dining bar",
        }
    ]


def _ranking_result(
    *, duplicate_node: str | None = None
) -> tuple[object, ExecutionResult]:
    program = manual_recruit_holiday_cascade_program()
    context = validate.execution_context(_contexts()[0])
    relations: dict[str, pd.DataFrame] = {}
    for index, node in enumerate(
        (item for item in program.nodes if item.op == "SELECT_TOP"), start=1
    ):
        values = parameter_values(node, context)
        fields = list(
            dict.fromkeys([*values["score_fields"], *values["tie_break_fields"]])
        )
        row = {field: index for field in fields}
        input_rows = [row, dict(row)] if node.node_id == duplicate_node else [row]
        relations[node.inputs[0].ref] = pd.DataFrame(input_rows)
        relations[node.node_id] = pd.DataFrame([row])
    result = ExecutionResult(
        backend="pandas",
        relations=relations,
        relation_hashes={},
        answer={},
        checkpoints={},
        candidate_count=1,
    )
    return program, result


def test_select_top_total_order_gate_records_unique_winners() -> None:
    program, result = _ranking_result()

    records = validate._validate_select_top_total_order(program, _contexts()[0], result)

    assert len(records) == 3
    assert all(record["top_tie_count"] == 1 for record in records)


def test_select_top_total_order_gate_rejects_ambiguous_winner() -> None:
    program, result = _ranking_result(duplicate_node="final_answer")

    with pytest.raises(
        validate.GoldValidationError, match="select_top_not_total:final_answer:2"
    ):
        validate._validate_select_top_total_order(program, _contexts()[0], result)


def test_find_valid_episodes_records_candidate_domain_value_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = ValueError("invalid candidate")

    def reject_candidate(*args, **kwargs):
        raise error

    monkeypatch.setattr(validate, "validate_episode", reject_candidate)

    accepted, rejections = validate.find_valid_episodes(
        _program(), _contexts(), {}, episode_limit=1
    )

    assert accepted == []
    assert rejections == [
        {
            "context": {
                "window_start": "2016-04-01",
                "window_end": "2016-06-01",
                "genre": "Dining bar",
            },
            "failure_domain": "candidate",
            "error_type": type(error).__name__,
            "error": str(error),
        }
    ]


def test_find_valid_episodes_records_candidate_domain_type_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = TypeError("cannot subtract DatetimeArray from ndarray[object]")

    def reject_candidate(*args, **kwargs):
        raise error

    monkeypatch.setattr(validate, "validate_episode", reject_candidate)

    accepted, rejections = validate.find_valid_episodes(
        _program(), _contexts(), {}, episode_limit=1
    )

    assert accepted == []
    assert rejections == [
        {
            "context": {
                "window_start": "2016-04-01",
                "window_end": "2016-06-01",
                "genre": "Dining bar",
            },
            "failure_domain": "candidate",
            "error_type": type(error).__name__,
            "error": str(error),
        }
    ]


def test_find_valid_episodes_rejects_program_on_verification_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = validate.GoldValidationError("dual_backend_mismatch:checkpoints")

    def reject_verification(*args, **kwargs):
        raise error

    monkeypatch.setattr(validate, "validate_episode", reject_verification)

    accepted, rejections = validate.find_valid_episodes(
        _program(), _contexts(), {}, episode_limit=1
    )

    assert accepted == []
    assert rejections == [
        {
            "context": {
                "window_start": "2016-04-01",
                "window_end": "2016-06-01",
                "genre": "Dining bar",
            },
            "failure_domain": "verification",
            "error_type": "GoldValidationError",
            "error": "dual_backend_mismatch:checkpoints",
        }
    ]


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("engine unavailable"),
        FileNotFoundError("source view missing"),
        AssertionError("oracle invariant broken"),
    ],
)
def test_find_valid_episodes_fails_fast_on_control_errors(
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    def fail_control(*args, **kwargs):
        raise error

    monkeypatch.setattr(validate, "validate_episode", fail_control)

    with pytest.raises(type(error), match=str(error)):
        validate.find_valid_episodes(_program(), _contexts(), {}, episode_limit=1)


def test_source_necessity_does_not_treat_io_failure_as_sensitivity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "visits.csv"
    source.write_text("air_store_id\nstore-1\n", encoding="utf-8")
    program = SimpleNamespace(
        source_roles=(SimpleNamespace(role="visits"),),
    )
    baseline = SimpleNamespace(answer={})

    def missing_engine_input(*args, **kwargs):
        raise FileNotFoundError("engine input disappeared")

    monkeypatch.setattr(validate, "execute_program_pandas", missing_engine_input)

    with pytest.raises(FileNotFoundError, match="engine input disappeared"):
        validate._validate_source_necessity(
            program,
            _contexts()[0],
            {"visits": source},
            baseline,
        )


def test_dual_oracle_uses_canonical_float_comparison_for_bound_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pandas_result = ExecutionResult(
        backend="pandas",
        relations={},
        relation_hashes={"final": "same"},
        answer={"score": 0.2727272727272727},
        checkpoints={"mean": 3.5032127594627607},
        candidate_count=1,
    )
    duckdb_result = ExecutionResult(
        backend="duckdb",
        relations={},
        relation_hashes={"final": "same"},
        answer={"score": 0.2727272727272727},
        checkpoints={"mean": 3.5032127594627624},
        candidate_count=1,
    )
    monkeypatch.setattr(validate, "execute_program_pandas", lambda *args: pandas_result)
    monkeypatch.setattr(validate, "execute_program_duckdb", lambda *args: duckdb_result)

    observed = validate.execute_dual_oracle(SimpleNamespace(), _contexts()[0], {})

    assert observed is pandas_result


def test_dual_oracle_rejects_material_bound_field_disagreement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pandas_result = ExecutionResult(
        backend="pandas",
        relations={},
        relation_hashes={"final": "same"},
        answer={"date": "2016-01-01"},
        checkpoints={},
        candidate_count=1,
    )
    duckdb_result = ExecutionResult(
        backend="duckdb",
        relations={},
        relation_hashes={"final": "same"},
        answer={"date": "2016-01-02"},
        checkpoints={},
        candidate_count=1,
    )
    monkeypatch.setattr(validate, "execute_program_pandas", lambda *args: pandas_result)
    monkeypatch.setattr(validate, "execute_program_duckdb", lambda *args: duckdb_result)

    with pytest.raises(
        validate.GoldValidationError, match="dual_backend_mismatch:answer"
    ):
        validate.execute_dual_oracle(SimpleNamespace(), _contexts()[0], {})
