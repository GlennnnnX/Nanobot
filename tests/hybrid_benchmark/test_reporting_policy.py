from __future__ import annotations

from pathlib import Path

import pytest

from hybrid_benchmark.registry import load_registry
from hybrid_benchmark.reporting_policy import (
    MISSING_POLICY_REASON,
    canonical_task_family,
    effective_task_policy,
    normalize_effective_policy,
    normalize_registry_policy,
    read_effective_policy,
)


LEGACY_PUBLIC_MTTS_FAMILIES = {
    "m5_rolling_window_extrema",
    "m5_hierarchy_reversal",
    "m5_price_lag_control",
    "favorita_promotion_uplift_control",
    "favorita_transaction_normalization",
    "favorita_oil_holiday_event_window",
}
V2_PUBLIC_MTTS_FAMILIES = {
    "m5_revenue_window_extrema",
    "m5_same_store_price_adjusted",
    "favorita_contiguous_promotion_lift",
    "favorita_transaction_shapley_decomposition",
}


def _policy(eligible: bool, reason: str = "") -> dict[str, object]:
    return {"headline_eligible": eligible, "exclusion_reason": reason}


def test_shipped_registry_has_explicit_exhaustive_headline_policy() -> None:
    root = Path(__file__).resolve().parents[2]
    sources = load_registry(root / "hybrid_benchmark/configs/source_registry.yaml")["sources"]

    expected_source_eligibility = {
        "ts_skill": False,
        "timeseries_exam": True,
        "tablebench": True,
        "bird_interact": False,
        "exathlon": False,
        "petshop": False,
        "public_mtts": True,
        "private_telecom": False,
    }
    assert set(sources) == set(expected_source_eligibility)
    for source, eligible in expected_source_eligibility.items():
        base, _ = normalize_registry_policy(source, sources[source])
        assert base["headline_eligible"] is eligible

    _, family_policies = normalize_registry_policy("public_mtts", sources["public_mtts"])
    assert set(family_policies) == LEGACY_PUBLIC_MTTS_FAMILIES | V2_PUBLIC_MTTS_FAMILIES
    assert all(policy["headline_eligible"] is False for policy in family_policies.values())
    assert {
        family_policies[family]["exclusion_reason"] for family in V2_PUBLIC_MTTS_FAMILIES
    } == {"pilot_pending_human_audit"}


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "must be an object"),
        ({"headline_eligible": True}, "missing fields"),
        (_policy(False), "requires exclusion_reason"),
        (_policy(True, "unexpected"), "requires empty exclusion_reason"),
        (
            {**_policy(True), "task_family_policies": {}},
            "unsupported fields",
        ),
    ],
)
def test_normalize_effective_policy_is_strict(value: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        normalize_effective_policy(value, owner="fixture")


def test_family_policy_is_exhaustive_and_detects_conflicting_identity() -> None:
    config = {
        "reporting": {
            **_policy(True),
            "task_family_policies": {
                "known": _policy(False, "pending_review"),
            },
        }
    }
    base, families = normalize_registry_policy("public_mtts", config)
    task = {
        "task_id": "public_mtts:known",
        "task_family": "known",
        "metadata": {"family": "known"},
        "reporting": _policy(True),
    }

    assert effective_task_policy("public_mtts", task, base, families) == _policy(
        False, "pending_review"
    )
    assert canonical_task_family("public_mtts", task) == "known"

    with pytest.raises(ValueError, match="unreviewed task_family"):
        effective_task_policy(
            "public_mtts",
            {**task, "task_family": "new", "metadata": {"family": "new"}},
            base,
            families,
        )
    with pytest.raises(ValueError, match="conflicting task families"):
        canonical_task_family(
            "public_mtts",
            {**task, "metadata": {"family": "different"}},
        )


def test_result_policy_reader_fails_closed_for_missing_or_invalid_policy() -> None:
    missing = read_effective_policy({"task_id": "legacy:1"})
    malformed = read_effective_policy(
        {"task_id": "legacy:2", "reporting": {"headline_eligible": True}}
    )

    assert missing == _policy(False, MISSING_POLICY_REASON)
    assert malformed == _policy(False, MISSING_POLICY_REASON)
