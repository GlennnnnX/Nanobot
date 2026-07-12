from __future__ import annotations

from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256
from public_mtts_generator.v2.static.contracts import OracleRun


_LOWERCASE_HEX = frozenset("0123456789abcdef")


def validate_static_output_schema(
    schema: dict[str, Any],
    *,
    owner: str,
) -> tuple[list[str], dict[str, Any]]:
    if (
        schema.get("type") != "object"
        or schema.get("additionalProperties") is not False
    ):
        raise ValueError(f"{owner}: output schema must be a closed object")
    required = schema.get("required")
    if not isinstance(required, list) or not 3 <= len(required) <= 5:
        raise ValueError(f"{owner}: output schema must contain three to five fields")
    if (
        not all(isinstance(field, str) and field for field in required)
        or len(set(required)) != len(required)
    ):
        raise ValueError(
            f"{owner}: output schema required must contain unique string fields"
        )
    properties = schema.get("properties")
    if not isinstance(properties, dict) or list(properties) != required:
        raise ValueError(
            f"{owner}: output schema properties must match required fields in order"
        )
    return required, properties


def _assert_candidate_relation_sha256(run: OracleRun, *, side: str) -> None:
    value = run.candidate_relation_sha256
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in _LOWERCASE_HEX for character in value)
    ):
        raise AssertionError(
            f"{side} candidate_relation_sha256 must be lowercase 64-character hex"
        )


def assert_oracle_runs_match(primary: OracleRun, oracle: OracleRun) -> None:
    _assert_candidate_relation_sha256(primary, side="primary")
    _assert_candidate_relation_sha256(oracle, side="oracle")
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
