from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Mapping

from hybrid_benchmark.experiment_manifest import canonical_sha256


REASONING_FAILURES = {
    "selection_mismatch",
    "numeric_mismatch",
    "temporal_mismatch",
    "temporal_window_mismatch",
    "causal_mismatch",
}

_BASELINE_PROFILES = {"baseline", "v0"}
_DATE_FORMAT_ONLY_REASON = re.compile(
    r"^selection mismatch at [^:]+: expected '(?P<date>\d{4}-\d{2}-\d{2})', "
    r"observed '(?P=date)[ T]00:00:00(?:\.0+)?(?:Z|[+-]\d{2}:\d{2})?'$"
)


@dataclass(frozen=True)
class RunEvidence:
    """One manifest-bound result/score attempt for one evaluator-only task."""

    run_manifest: Mapping[str, Any]
    evaluation_manifest: Mapping[str, Any]
    result: Mapping[str, Any]
    score: Mapping[str, Any]
    gold: Mapping[str, Any]


def _index_rows(rows: list[dict[str, Any]], *, side: str) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"{side} row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = row
    return indexed


def _is_date_format_only_selection_failure(score: Mapping[str, Any]) -> bool:
    failures = score.get("failures")
    return (
        score.get("failure_type") == "selection_mismatch"
        and isinstance(failures, list)
        and bool(failures)
        and all(
            isinstance(failure, Mapping)
            and failure.get("failure_type") == "selection_mismatch"
            and isinstance(failure.get("reason"), str)
            and _DATE_FORMAT_ONLY_REASON.fullmatch(failure["reason"]) is not None
            for failure in failures
        )
    )


def build_repeat_queue(
    results: list[dict[str, Any]], scores: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Return first-pass tasks that failed for reasoning, not harness reasons."""

    result_by_id = _index_rows(results, side="result")
    score_by_id = _index_rows(scores, side="score")
    queue: list[dict[str, Any]] = []
    for task_id, result in result_by_id.items():
        score = score_by_id.get(task_id)
        lineage_matches = score is not None and all(
            isinstance(result.get(field), str)
            and bool(result.get(field))
            and result.get(field) == score.get(field)
            for field in (
                "run_id",
                "manifest_identity_sha256",
                "source",
                "track",
            )
        )
        if (
            score is None
            or not lineage_matches
            or result.get("run_status") != "ok"
            or score.get("evaluation_trust") != "manifest_bound"
        ):
            continue
        failure_type = score.get("failure_type")
        if score.get("status") != "fail" or failure_type not in REASONING_FAILURES:
            continue
        if _is_date_format_only_selection_failure(score):
            continue
        queue.append(
            {
                "task_id": task_id,
                "source": result.get("source", score.get("source")),
                "track": result.get("track", score.get("track")),
                "failure_type": failure_type,
                "failure_types": list(score.get("failure_types") or [failure_type]),
                "run_id": result.get("run_id", score.get("run_id")),
                "manifest_identity_sha256": result.get(
                    "manifest_identity_sha256",
                    score.get("manifest_identity_sha256"),
                ),
            }
        )
    return queue


def _nested(value: Mapping[str, Any], *path: str) -> Any:
    current: Any = value
    for key in path:
        if not isinstance(current, Mapping) or key not in current:
            raise KeyError(".".join(path))
        current = current[key]
    return current


def _task_provenance(evidence: RunEvidence) -> tuple[str, str, str]:
    task_id = evidence.result.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("run evidence result missing task_id")
    if evidence.score.get("task_id") != task_id or evidence.gold.get("task_id") != task_id:
        raise ValueError(f"run evidence task_id mismatch: {task_id}")
    provenance = _nested(evidence.gold, "provenance")
    dataset = provenance.get("dataset")
    family = provenance.get("family")
    episode = provenance.get("semantic_episode_key")
    if episode is None:
        episode = provenance.get("semantic_task_group_id")
    if not all(isinstance(item, str) and item for item in (dataset, family, episode)):
        raise ValueError(f"{task_id}: gold provenance is incomplete")
    return dataset, family, episode


def _source_manifest_identity(manifest: Mapping[str, Any]) -> str:
    entries = _nested(manifest, "artifacts", "source_manifests")
    if not isinstance(entries, list) or not entries:
        raise KeyError("artifacts.source_manifests")
    normalized = [
        {
            "sha256": _nested(entry, "sha256"),
            "versions": entry.get("versions", {}),
        }
        for entry in entries
        if isinstance(entry, Mapping)
    ]
    if len(normalized) != len(entries):
        raise ValueError("source manifest entries must be objects")
    return canonical_sha256(normalized)


def _lineage_fingerprint(evidence: RunEvidence, task_id: str) -> dict[str, str]:
    manifest = evidence.run_manifest
    selected = _nested(manifest, "selected_task_ids")
    if not isinstance(selected, list) or task_id not in selected:
        raise ValueError(f"{task_id}: task is not selected by run manifest")
    task_payload = {
        "task_index": _nested(manifest, "task_index", "by_task", task_id),
    }
    input_payload = _nested(manifest, "inputs", "by_task", task_id)
    config_payload = {
        "file_sha256": _nested(manifest, "config", "file_sha256"),
        "effective_runtime_sha256": _nested(
            manifest, "config", "effective_runtime_sha256"
        ),
        "effective_runtime": _nested(manifest, "config", "effective_runtime"),
    }
    prompt_sha = _nested(manifest, "prompts", "by_task", task_id)
    runtime_prompt_sha = _nested(
        manifest, "runtime_plan", "by_task", task_id, "prompt_sha256"
    )
    if prompt_sha != runtime_prompt_sha:
        raise ValueError(f"{task_id}: manifest prompt hashes disagree")
    skills = _nested(manifest, "skills")
    if skills.get("profile") not in _BASELINE_PROFILES:
        raise ValueError(f"{task_id}: stable-hard evidence must use baseline profile")
    return {
        "source_manifest": _source_manifest_identity(manifest),
        "repository": canonical_sha256(_nested(manifest, "git")),
        "evaluator": str(_nested(manifest, "evaluator_sha256")),
        "task": canonical_sha256(task_payload),
        "input": canonical_sha256(input_payload),
        "config": canonical_sha256(config_payload),
        "prompt": str(prompt_sha),
        "skills": canonical_sha256(skills),
    }


def _attempt_is_bound(evidence: RunEvidence, task_id: str) -> bool:
    manifest = evidence.run_manifest
    evaluation = evidence.evaluation_manifest
    result = evidence.result
    score = evidence.score
    try:
        run_id = _nested(manifest, "run_id")
        identity = _nested(manifest, "identity_sha256")
        evaluator = _nested(manifest, "evaluator_sha256")
        prompt = _nested(manifest, "prompts", "by_task", task_id)
        if task_id not in _nested(manifest, "selected_task_ids"):
            return False
        if evaluation.get("run_id") != run_id:
            return False
        if evaluation.get("run_manifest_identity_sha256") != identity:
            return False
        if evaluation.get("evaluator_sha256") != evaluator:
            return False
        for row in (result, score):
            if row.get("task_id") != task_id:
                return False
            if row.get("run_id") != run_id:
                return False
            if row.get("manifest_identity_sha256") != identity:
                return False
        if score.get("evaluator_sha256") != evaluator:
            return False
        if score.get("evaluation_trust") != "manifest_bound":
            return False
        if result.get("prompt_sha256") != prompt:
            return False
    except (KeyError, TypeError):
        return False
    return True


def _qualify_group(
    task_id: str,
    attempts: list[RunEvidence],
    *,
    minimum_reasoning_failures: int,
    maximum_passes: int,
) -> dict[str, Any] | None:
    if not 3 <= len(attempts) <= 5:
        return None
    try:
        provenance = {_task_provenance(attempt) for attempt in attempts}
        if len(provenance) != 1:
            return None
        fingerprints = [
            _lineage_fingerprint(attempt, task_id) for attempt in attempts
        ]
    except (KeyError, TypeError, ValueError):
        return None
    if any(fingerprint != fingerprints[0] for fingerprint in fingerprints[1:]):
        return None
    if any(not _attempt_is_bound(attempt, task_id) for attempt in attempts):
        return None
    run_ids = [str(attempt.run_manifest.get("run_id")) for attempt in attempts]
    identities = [
        str(attempt.run_manifest.get("identity_sha256")) for attempt in attempts
    ]
    if len(set(run_ids)) != len(attempts) or len(set(identities)) != len(attempts):
        return None

    scoreable_attempts: list[RunEvidence] = []
    runner_invalid_attempts = 0
    contract_invalid_attempts = 0
    for attempt in attempts:
        if attempt.result.get("run_status") != "ok":
            runner_invalid_attempts += 1
            continue
        status = attempt.score.get("status")
        failure_type = attempt.score.get("failure_type")
        if status == "pass" or (
            status == "fail" and failure_type in REASONING_FAILURES
        ):
            scoreable_attempts.append(attempt)
        else:
            contract_invalid_attempts += 1
    if len(scoreable_attempts) != 3:
        return None

    passes = 0
    failures: list[str] = []
    for attempt in scoreable_attempts:
        status = attempt.score.get("status")
        if status == "pass":
            passes += 1
            continue
        failure_type = attempt.score.get("failure_type")
        if status != "fail" or failure_type not in REASONING_FAILURES:
            return None
        failures.append(str(failure_type))
    if passes > maximum_passes or len(failures) < minimum_reasoning_failures:
        return None

    dataset, family, episode = next(iter(provenance))
    counts = Counter(failures)
    primary_failure = sorted(counts, key=lambda name: (-counts[name], name))[0]
    return {
        "task_id": task_id,
        "dataset": dataset,
        "family": family,
        "semantic_episode_key": episode,
        "attempt_count": len(attempts),
        "valid_attempt_count": len(scoreable_attempts),
        "runner_invalid_attempt_count": runner_invalid_attempts,
        "contract_invalid_attempt_count": contract_invalid_attempts,
        "pass_count": passes,
        "reasoning_failure_count": len(failures),
        "failure_type_counts": dict(sorted(counts.items())),
        "primary_failure_type": primary_failure,
        "run_ids": sorted(run_ids),
        "lineage": dict(sorted(fingerprints[0].items())),
    }


def _record_rank(record: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        int(record["pass_count"]),
        -int(record["reasoning_failure_count"]),
        str(record["task_id"]),
    )


def _coverage_seed(
    records: list[dict[str, Any]],
    *,
    minimum_datasets: int,
    minimum_families: int,
) -> list[dict[str, Any]] | None:
    if minimum_families < 1 or minimum_datasets < 1:
        raise ValueError("portfolio coverage minima must be positive")
    if minimum_datasets > minimum_families:
        raise ValueError("minimum_datasets cannot exceed minimum_families")
    best: tuple[tuple[Any, ...], tuple[dict[str, Any], ...]] | None = None
    for group in combinations(records, minimum_families):
        if len({row["family"] for row in group}) != minimum_families:
            continue
        if len({row["dataset"] for row in group}) < minimum_datasets:
            continue
        if len({row["semantic_episode_key"] for row in group}) != len(group):
            continue
        key = tuple(_record_rank(row) for row in sorted(group, key=_record_rank))
        if best is None or key < best[0]:
            best = (key, group)
    return list(best[1]) if best is not None else None


def _fill_portfolio(
    records: list[dict[str, Any]],
    selected: list[dict[str, Any]],
    *,
    maximum_size: int,
    maximum_per_family: int,
) -> list[dict[str, Any]]:
    selected_ids = {str(row["task_id"]) for row in selected}
    episodes = {str(row["semantic_episode_key"]) for row in selected}
    family_counts = Counter(str(row["family"]) for row in selected)
    failure_counts = Counter(str(row["primary_failure_type"]) for row in selected)
    while len(selected) < maximum_size:
        candidates = [
            row
            for row in records
            if row["task_id"] not in selected_ids
            and row["semantic_episode_key"] not in episodes
            and family_counts[str(row["family"])] < maximum_per_family
        ]
        if not candidates:
            break

        def fill_rank(row: Mapping[str, Any]) -> tuple[Any, ...]:
            failure = str(row["primary_failure_type"])
            family = str(row["family"])
            prospective = failure_counts.copy()
            prospective[failure] += 1
            return (
                max(prospective.values()),
                failure_counts[failure],
                family_counts[family],
                *_record_rank(row),
            )

        chosen = min(candidates, key=fill_rank)
        selected.append(chosen)
        selected_ids.add(str(chosen["task_id"]))
        episodes.add(str(chosen["semantic_episode_key"]))
        family_counts[str(chosen["family"])] += 1
        failure_counts[str(chosen["primary_failure_type"])] += 1
    return selected


def _swap_for_failure_diversity(
    records: list[dict[str, Any]],
    selected: list[dict[str, Any]],
    *,
    minimum_datasets: int,
    minimum_families: int,
    maximum_per_family: int,
) -> list[dict[str, Any]]:
    while selected:
        counts = Counter(str(row["primary_failure_type"]) for row in selected)
        dominant, count = max(counts.items(), key=lambda item: (item[1], item[0]))
        if count * 2 <= len(selected):
            break
        selected_ids = {str(row["task_id"]) for row in selected}
        alternatives = sorted(
            (
                row
                for row in records
                if row["task_id"] not in selected_ids
                and row["primary_failure_type"] != dominant
            ),
            key=_record_rank,
        )
        changed = False
        for replacement in alternatives:
            for removed in sorted(
                (
                    row
                    for row in selected
                    if row["primary_failure_type"] == dominant
                ),
                key=_record_rank,
                reverse=True,
            ):
                trial = [row for row in selected if row is not removed] + [replacement]
                if len({row["semantic_episode_key"] for row in trial}) != len(trial):
                    continue
                family_counts = Counter(str(row["family"]) for row in trial)
                if max(family_counts.values()) > maximum_per_family:
                    continue
                if len({row["dataset"] for row in trial}) < minimum_datasets:
                    continue
                if len(family_counts) < minimum_families:
                    continue
                trial_failure_counts = Counter(
                    str(row["primary_failure_type"]) for row in trial
                )
                if max(trial_failure_counts.values()) >= count:
                    continue
                selected = trial
                changed = True
                break
            if changed:
                break
        if not changed:
            break
    return selected


def _shrink_for_failure_diversity(
    selected: list[dict[str, Any]],
    *,
    minimum_size: int,
    minimum_datasets: int,
    minimum_families: int,
) -> list[dict[str, Any]]:
    while len(selected) > minimum_size:
        failure_counts = Counter(
            str(row["primary_failure_type"]) for row in selected
        )
        dominant, count = max(
            failure_counts.items(), key=lambda item: (item[1], item[0])
        )
        if count * 2 <= len(selected):
            break
        family_counts = Counter(str(row["family"]) for row in selected)
        dataset_counts = Counter(str(row["dataset"]) for row in selected)
        removable = sorted(
            (
                row
                for row in selected
                if row["primary_failure_type"] == dominant
            ),
            key=lambda row: (
                family_counts[str(row["family"])],
                dataset_counts[str(row["dataset"])],
                _record_rank(row),
            ),
            reverse=True,
        )
        changed = False
        for removed in removable:
            trial = [row for row in selected if row is not removed]
            if len({row["dataset"] for row in trial}) < minimum_datasets:
                continue
            if len({row["family"] for row in trial}) < minimum_families:
                continue
            selected = trial
            changed = True
            break
        if not changed:
            break
    return selected


def _exact_balanced_portfolio(
    records: list[dict[str, Any]],
    *,
    minimum_size: int,
    maximum_size: int,
    minimum_datasets: int,
    minimum_families: int,
    maximum_per_family: int,
) -> list[dict[str, Any]] | None:
    ordered = sorted(records, key=_record_rank)
    for target_size in range(min(maximum_size, len(ordered)), minimum_size - 1, -1):
        failure_cap = target_size // 2
        if len({row["semantic_episode_key"] for row in ordered}) < target_size:
            continue
        if len({row["dataset"] for row in ordered}) < minimum_datasets:
            continue
        if len({row["family"] for row in ordered}) < minimum_families:
            continue
        total_failure_capacity = sum(
            min(count, failure_cap)
            for count in Counter(
                str(row["primary_failure_type"]) for row in ordered
            ).values()
        )
        if total_failure_capacity < target_size:
            continue
        total_family_capacity = sum(
            min(count, maximum_per_family)
            for count in Counter(str(row["family"]) for row in ordered).values()
        )
        if total_family_capacity < target_size:
            continue

        chosen: list[dict[str, Any]] = []
        episodes: set[str] = set()
        datasets: set[str] = set()
        family_counts: Counter[str] = Counter()
        failure_counts: Counter[str] = Counter()
        failed_states: set[tuple[Any, ...]] = set()

        def search(index: int) -> list[dict[str, Any]] | None:
            slots = target_size - len(chosen)
            if slots == 0:
                if len(datasets) < minimum_datasets:
                    return None
                if len(family_counts) < minimum_families:
                    return None
                return list(chosen)
            if len(ordered) - index < slots:
                return None

            remaining = ordered[index:]
            available_episodes = {
                str(row["semantic_episode_key"])
                for row in remaining
                if str(row["semantic_episode_key"]) not in episodes
            }
            if len(available_episodes) < slots:
                return None
            if len(datasets | {str(row["dataset"]) for row in remaining}) < minimum_datasets:
                return None
            if (
                len(set(family_counts) | {str(row["family"]) for row in remaining})
                < minimum_families
            ):
                return None
            remaining_failures = Counter(
                str(row["primary_failure_type"]) for row in remaining
            )
            if (
                sum(
                    min(
                        count,
                        failure_cap - failure_counts[failure],
                    )
                    for failure, count in remaining_failures.items()
                    if failure_counts[failure] < failure_cap
                )
                < slots
            ):
                return None
            remaining_families = Counter(str(row["family"]) for row in remaining)
            if (
                sum(
                    min(
                        count,
                        maximum_per_family - family_counts[family],
                    )
                    for family, count in remaining_families.items()
                    if family_counts[family] < maximum_per_family
                )
                < slots
            ):
                return None

            state = (
                index,
                slots,
                tuple(sorted(episodes)),
                tuple(sorted(datasets)),
                tuple(sorted(family_counts.items())),
                tuple(sorted(failure_counts.items())),
            )
            if state in failed_states:
                return None

            row = ordered[index]
            episode = str(row["semantic_episode_key"])
            dataset = str(row["dataset"])
            family = str(row["family"])
            failure = str(row["primary_failure_type"])
            if (
                episode not in episodes
                and family_counts[family] < maximum_per_family
                and failure_counts[failure] < failure_cap
            ):
                chosen.append(row)
                episodes.add(episode)
                dataset_was_present = dataset in datasets
                datasets.add(dataset)
                family_counts[family] += 1
                failure_counts[failure] += 1
                found = search(index + 1)
                if found is not None:
                    return found
                chosen.pop()
                episodes.remove(episode)
                if not dataset_was_present and not any(
                    str(item["dataset"]) == dataset for item in chosen
                ):
                    datasets.remove(dataset)
                family_counts[family] -= 1
                if family_counts[family] == 0:
                    del family_counts[family]
                failure_counts[failure] -= 1
                if failure_counts[failure] == 0:
                    del failure_counts[failure]

            found = search(index + 1)
            if found is not None:
                return found
            failed_states.add(state)
            return None

        found = search(0)
        if found is not None:
            return found
    return None


def select_stable_hard(
    runs: list[RunEvidence],
    *,
    minimum_reasoning_failures: int = 2,
    maximum_passes: int = 1,
    minimum_portfolio_size: int = 12,
    maximum_portfolio_size: int = 20,
    minimum_datasets: int = 3,
    minimum_families: int = 4,
    maximum_per_family: int = 4,
) -> list[dict[str, Any]]:
    """Admit stable reasoning failures and build a deterministic portfolio."""

    if minimum_reasoning_failures < 1 or maximum_passes < 0:
        raise ValueError("stable-hard repeat thresholds are invalid")
    if not 1 <= minimum_portfolio_size <= maximum_portfolio_size:
        raise ValueError("stable-hard portfolio size bounds are invalid")
    if maximum_per_family < 1:
        raise ValueError("maximum_per_family must be positive")

    grouped: dict[str, list[RunEvidence]] = defaultdict(list)
    for evidence in runs:
        task_id = evidence.result.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            continue
        grouped[task_id].append(evidence)
    qualified = [
        record
        for task_id, attempts in sorted(grouped.items())
        if (
            record := _qualify_group(
                task_id,
                attempts,
                minimum_reasoning_failures=minimum_reasoning_failures,
                maximum_passes=maximum_passes,
            )
        )
        is not None
    ]
    qualified.sort(key=_record_rank)
    if not qualified:
        return []

    seed = _coverage_seed(
        qualified,
        minimum_datasets=minimum_datasets,
        minimum_families=minimum_families,
    )
    if seed is None:
        raise ValueError(
            "cannot satisfy stable-hard portfolio dataset/family coverage"
        )
    selected = _fill_portfolio(
        qualified,
        seed,
        maximum_size=maximum_portfolio_size,
        maximum_per_family=maximum_per_family,
    )
    selected = _swap_for_failure_diversity(
        qualified,
        selected,
        minimum_datasets=minimum_datasets,
        minimum_families=minimum_families,
        maximum_per_family=maximum_per_family,
    )
    selected = _shrink_for_failure_diversity(
        selected,
        minimum_size=minimum_portfolio_size,
        minimum_datasets=minimum_datasets,
        minimum_families=minimum_families,
    )
    selected_failure_counts = Counter(
        str(row["primary_failure_type"]) for row in selected
    )
    if selected_failure_counts and max(selected_failure_counts.values()) * 2 > len(
        selected
    ):
        exact = _exact_balanced_portfolio(
            qualified,
            minimum_size=minimum_portfolio_size,
            maximum_size=maximum_portfolio_size,
            minimum_datasets=minimum_datasets,
            minimum_families=minimum_families,
            maximum_per_family=maximum_per_family,
        )
        if exact is not None:
            selected = exact
    if len(selected) < minimum_portfolio_size:
        raise ValueError(
            "cannot satisfy stable-hard portfolio minimum size: "
            f"required={minimum_portfolio_size} available={len(selected)}"
        )
    return sorted(selected, key=lambda row: str(row["task_id"]))
