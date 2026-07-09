from __future__ import annotations

from typing import Any


EFFECTIVE_POLICY_FIELDS = frozenset({"headline_eligible", "exclusion_reason"})
REGISTRY_POLICY_FIELDS = EFFECTIVE_POLICY_FIELDS | {"task_family_policies"}
MISSING_POLICY_REASON = "reporting_policy_missing_or_invalid"


def normalize_effective_policy(value: Any, *, owner: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{owner}: reporting policy must be an object")
    missing = sorted(EFFECTIVE_POLICY_FIELDS - set(value))
    extra = sorted(set(value) - EFFECTIVE_POLICY_FIELDS)
    if missing:
        raise ValueError(f"{owner}: reporting policy missing fields: {', '.join(missing)}")
    if extra:
        raise ValueError(
            f"{owner}: reporting policy has unsupported fields: {', '.join(extra)}"
        )

    eligible = value["headline_eligible"]
    reason = value["exclusion_reason"]
    if not isinstance(eligible, bool):
        raise ValueError(f"{owner}: headline_eligible must be a boolean")
    if not isinstance(reason, str):
        raise ValueError(f"{owner}: exclusion_reason must be a string")
    reason = reason.strip()
    if eligible and reason:
        raise ValueError(f"{owner}: headline-eligible policy requires empty exclusion_reason")
    if not eligible and not reason:
        raise ValueError(f"{owner}: headline-ineligible policy requires exclusion_reason")
    return {"headline_eligible": eligible, "exclusion_reason": reason}


def normalize_registry_policy(
    source: str,
    config: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    raw = config.get("reporting")
    if not isinstance(raw, dict):
        raise ValueError(f"{source}: reporting must be an object")
    extra = sorted(set(raw) - REGISTRY_POLICY_FIELDS)
    if extra:
        raise ValueError(f"{source}: reporting has unsupported fields: {', '.join(extra)}")

    base_raw = {key: raw[key] for key in EFFECTIVE_POLICY_FIELDS if key in raw}
    base = normalize_effective_policy(base_raw, owner=f"{source} source policy")
    if "task_family_policies" not in raw:
        return base, {}

    family_rows = raw["task_family_policies"]
    if not isinstance(family_rows, dict) or not family_rows:
        raise ValueError(f"{source}: task_family_policies must be a non-empty object")
    families: dict[str, dict[str, Any]] = {}
    for raw_family, raw_policy in family_rows.items():
        if not isinstance(raw_family, str) or not raw_family.strip():
            raise ValueError(f"{source}: task family policy key must be a non-empty string")
        family = raw_family.strip()
        if family != raw_family:
            raise ValueError(
                f"{source}: task family policy key must not contain edge whitespace"
            )
        families[family] = normalize_effective_policy(
            raw_policy,
            owner=f"{source} family {family}",
        )
    return base, families


def canonical_task_family(source: str, task: dict[str, Any]) -> str | None:
    metadata_value = task.get("metadata")
    if metadata_value is not None and not isinstance(metadata_value, dict):
        raise ValueError(f"{source}: task {task.get('task_id')} metadata must be an object")
    metadata = metadata_value or {}
    raw_candidates = {
        "task_family": task.get("task_family"),
        "metadata.task_family": metadata.get("task_family"),
        "metadata.family": metadata.get("family"),
        "metadata.recipe_family": metadata.get("recipe_family"),
    }
    candidates: dict[str, str] = {}
    for location, value in raw_candidates.items():
        if value is None or value == "":
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"{source}: task {task.get('task_id')} {location} "
                "must be a non-empty string"
            )
        candidates[location] = value.strip()

    distinct = sorted(set(candidates.values()))
    if len(distinct) > 1:
        details = ", ".join(
            f"{location}={family}" for location, family in sorted(candidates.items())
        )
        raise ValueError(
            f"{source}: task {task.get('task_id')} has conflicting task families: {details}"
        )
    return distinct[0] if distinct else None


def effective_task_policy(
    source: str,
    task: dict[str, Any],
    base: dict[str, Any],
    family_policies: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if not family_policies:
        return dict(base)

    family = canonical_task_family(source, task)
    if family is None:
        raise ValueError(
            f"{source}: task {task.get('task_id')} missing task_family "
            "required by exhaustive reporting policy"
        )
    if family not in family_policies:
        raise ValueError(
            f"{source}: task {task.get('task_id')} has unreviewed task_family: {family}"
        )
    if not base["headline_eligible"]:
        return dict(base)
    return dict(family_policies[family])


def read_effective_policy(row: dict[str, Any]) -> dict[str, Any]:
    try:
        return normalize_effective_policy(
            row.get("reporting"),
            owner=f"task/result {row.get('task_id', 'unknown')}",
        )
    except ValueError:
        return {
            "headline_eligible": False,
            "exclusion_reason": MISSING_POLICY_REASON,
        }

