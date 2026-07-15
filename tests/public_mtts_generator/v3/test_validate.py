from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from public_mtts_generator.v3 import validate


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
