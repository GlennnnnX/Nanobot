from __future__ import annotations

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import OracleRun


def assert_oracle_runs_match(primary: OracleRun, oracle: OracleRun) -> None:
    for field in (
        "candidate_count",
        "winner_key",
        "runner_up_key",
        "winner_margin",
        "candidate_relation_sha256",
    ):
        if getattr(primary, field) != getattr(oracle, field):
            raise AssertionError(f"oracle {field} mismatch")
    if canonical_sha256(primary.full_answer) != canonical_sha256(oracle.full_answer):
        raise AssertionError("oracle full_answer mismatch")
