from __future__ import annotations

from dataclasses import replace

import pytest

from public_mtts_generator.v2.static.contracts import OracleRun
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match


def _run() -> OracleRun:
    return OracleRun(
        full_answer={
            "entity_id": "entity-a",
            "window": {"start": "2020-01-01", "end": "2020-01-07"},
            "score": 1.5,
        },
        candidate_count=24,
        winner_key=("entity-a", "2020-01-01"),
        runner_up_key=("entity-b", "2020-01-01"),
        winner_margin=0.25,
        candidate_relation_sha256="a" * 64,
    )


def test_matching_oracle_runs_are_accepted() -> None:
    run = _run()

    assert_oracle_runs_match(run, run)


@pytest.mark.parametrize("side", ["primary", "oracle"])
@pytest.mark.parametrize("invalid_hash", ["A" * 64, "a" * 63, "g" * 64])
def test_oracle_agreement_rejects_invalid_candidate_relation_sha256(
    side: str,
    invalid_hash: str,
) -> None:
    primary = _run()
    oracle = _run()
    if side == "primary":
        primary = replace(primary, candidate_relation_sha256=invalid_hash)
    else:
        oracle = replace(oracle, candidate_relation_sha256=invalid_hash)

    with pytest.raises(
        AssertionError,
        match=rf"{side} candidate_relation_sha256 must be lowercase 64-character hex",
    ):
        assert_oracle_runs_match(primary, oracle)


@pytest.mark.parametrize(
    ("changed", "message"),
    [
        (replace(_run(), winner_key=("entity-z", "2020-01-01")), "winner_key"),
        (replace(_run(), runner_up_key=("entity-z", "2020-01-01")), "runner_up_key"),
        (replace(_run(), winner_margin=0.5), "winner_margin"),
        (replace(_run(), candidate_count=25), "candidate_count"),
        (
            replace(_run(), candidate_relation_sha256="b" * 64),
            "candidate_relation_sha256",
        ),
        (
            replace(
                _run(),
                full_answer={**_run().full_answer, "entity_id": "entity-z"},
            ),
            "full_answer",
        ),
    ],
)
def test_oracle_agreement_rejects_changed_selection_or_answer(
    changed: OracleRun,
    message: str,
) -> None:
    with pytest.raises(AssertionError, match=message):
        assert_oracle_runs_match(_run(), changed)
