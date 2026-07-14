from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from hybrid_benchmark.stable_hard import (
    RunEvidence,
    build_repeat_queue,
    select_stable_hard,
)


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _result(task_id: str, *, status: str = "ok", error: str = "") -> dict[str, Any]:
    return {
        "task_id": task_id,
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "run_id": "baseline-r1",
        "manifest_identity_sha256": _sha("baseline-manifest"),
        "run_status": status,
        "run_error": error,
    }


def _score(
    task_id: str,
    *,
    status: str = "fail",
    failure_type: str = "numeric_mismatch",
) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "status": status,
        "failure_type": failure_type if status == "fail" else None,
        "failure_types": [failure_type] if status == "fail" else [],
        "evaluation_trust": "manifest_bound",
        "run_id": "baseline-r1",
        "manifest_identity_sha256": _sha("baseline-manifest"),
        "source": "public_mtts",
        "track": "business_multi_table_ts",
    }


def test_repeat_queue_keeps_only_runner_valid_reasoning_failures() -> None:
    results = [
        _result("numeric"),
        _result("selection"),
        _result("temporal"),
        _result("passed"),
        _result("timeout", status="failed", error="timeout"),
        _result("provider", status="failed", error="provider_error: 503"),
        _result("parse"),
        _result("schema"),
        _result("evidence"),
        _result("unmanifested"),
        _result("cross-run-join"),
    ]
    scores = [
        _score("numeric", failure_type="numeric_mismatch"),
        _score("selection", failure_type="selection_mismatch"),
        _score("temporal", failure_type="temporal_window_mismatch"),
        _score("passed", status="pass"),
        _score("timeout", failure_type="numeric_mismatch"),
        _score("provider", failure_type="numeric_mismatch"),
        _score("parse", failure_type="parse_mismatch"),
        _score("schema", failure_type="schema_mismatch"),
        _score("evidence", failure_type="evidence_column_mismatch"),
        {
            **_score("unmanifested", failure_type="numeric_mismatch"),
            "evaluation_trust": "unmanifested_auxiliary",
        },
        {
            **_score("cross-run-join", failure_type="numeric_mismatch"),
            "run_id": "different-run",
        },
        _score("missing-result", failure_type="numeric_mismatch"),
    ]

    queue = build_repeat_queue(results, scores)

    assert [row["task_id"] for row in queue] == [
        "numeric",
        "selection",
        "temporal",
    ]
    assert [row["failure_type"] for row in queue] == [
        "numeric_mismatch",
        "selection_mismatch",
        "temporal_window_mismatch",
    ]


def test_repeat_queue_rejects_duplicate_task_rows() -> None:
    with pytest.raises(ValueError, match="duplicate result task_id"):
        build_repeat_queue(
            [_result("duplicate"), _result("duplicate")],
            [_score("duplicate")],
        )
    with pytest.raises(ValueError, match="duplicate score task_id"):
        build_repeat_queue(
            [_result("duplicate")],
            [_score("duplicate"), _score("duplicate")],
        )


def test_repeat_queue_excludes_date_format_only_selection_failures() -> None:
    format_only = _score("date-format", failure_type="selection_mismatch")
    format_only["failures"] = [
        {
            "component": "selection",
            "failure_type": "selection_mismatch",
            "path": "week_a_start",
            "reason": (
                "selection mismatch at week_a_start: expected '2017-04-10', "
                "observed '2017-04-10 00:00:00'"
            ),
            "status": "fail",
        },
        {
            "component": "selection",
            "failure_type": "selection_mismatch",
            "path": "week_b_start",
            "reason": (
                "selection mismatch at week_b_start: expected '2017-05-01', "
                "observed '2017-05-01 00:00:00'"
            ),
            "status": "fail",
        },
    ]
    true_selection = _score("wrong-entity", failure_type="selection_mismatch")
    true_selection["failures"] = [
        {
            "component": "selection",
            "failure_type": "selection_mismatch",
            "path": "building_id",
            "reason": (
                "selection mismatch at building_id: expected 'building-a', "
                "observed 'building-b'"
            ),
            "status": "fail",
        }
    ]

    queue = build_repeat_queue(
        [_result("date-format"), _result("wrong-entity")],
        [format_only, true_selection],
    )

    assert [row["task_id"] for row in queue] == ["wrong-entity"]


def _manifest(task_id: str, run_number: int) -> dict[str, Any]:
    prompt_sha = _sha(f"prompt:{task_id}")
    return {
        "run_id": f"repeat-r{run_number}",
        "identity_sha256": _sha(f"manifest:{task_id}:{run_number}"),
        "selected_task_ids": [task_id],
        "agent_task_slice_sha256": _sha(f"agent-task:{task_id}"),
        "evaluator_sha256": _sha("evaluator"),
        "git": {
            "commit_sha": _sha("repository-commit"),
            "dirty_sha256": _sha("repository-dirty-state"),
            "tracked_diff_sha256": _sha("repository-tracked-diff"),
            "untracked": [],
        },
        "task_index": {
            "by_task": {
                task_id: {
                    "source": "public_mtts",
                    "track": "business_multi_table_ts",
                }
            }
        },
        "inputs": {
            "by_task": {
                task_id: [
                    {
                        "path": f"task_data/{task_id}/table.csv",
                        "sha256": _sha(f"input:{task_id}"),
                        "size": 17,
                    }
                ]
            }
        },
        "config": {
            "file_sha256": _sha("config-file"),
            "effective_runtime_sha256": _sha("effective-runtime"),
            "effective_runtime": {
                "provider": "fixture",
                "model": "fixture-model",
            },
        },
        "prompts": {"by_task": {task_id: prompt_sha}},
        "skills": {
            "profile": "v0",
            "effective_card_names": [],
            "cards_sha256": _sha("no-cards"),
            "rendered_prompt_sha256": _sha("empty-skill-prompt"),
        },
        "runtime_plan": {
            "by_task": {
                task_id: {
                    "prompt_sha256": prompt_sha,
                    "source": "public_mtts",
                    "track": "business_multi_table_ts",
                }
            }
        },
        "artifacts": {
            "agent_tasks": {"sha256": _sha(f"agent-file:{task_id}")},
            "source_manifests": [
                {
                    "sha256": _sha("generator-manifest"),
                    "versions": {"generator_version": "static-v2.1"},
                }
            ],
        },
    }


def _evidence(
    task_id: str,
    run_number: int,
    *,
    score_status: str = "fail",
    failure_type: str = "numeric_mismatch",
    dataset: str = "dataset-a",
    family: str = "family-a",
    episode: str | None = None,
) -> RunEvidence:
    manifest = _manifest(task_id, run_number)
    evaluation_manifest = {
        "run_id": manifest["run_id"],
        "run_manifest_identity_sha256": manifest["identity_sha256"],
        "evaluator_sha256": manifest["evaluator_sha256"],
    }
    result = _result(task_id)
    result.update(
        {
            "run_id": manifest["run_id"],
            "manifest_identity_sha256": manifest["identity_sha256"],
            "prompt_sha256": manifest["prompts"]["by_task"][task_id],
        }
    )
    score = _score(
        task_id,
        status=score_status,
        failure_type=failure_type,
    )
    score.update(
        {
            "run_id": manifest["run_id"],
            "manifest_identity_sha256": manifest["identity_sha256"],
            "evaluator_sha256": manifest["evaluator_sha256"],
        }
    )
    gold = {
        "task_id": task_id,
        "provenance": {
            "dataset": dataset,
            "family": family,
            "semantic_episode_key": episode or f"episode:{task_id}",
        },
    }
    return RunEvidence(
        run_manifest=manifest,
        evaluation_manifest=evaluation_manifest,
        result=result,
        score=score,
        gold=gold,
    )


def _three_runs(
    task_id: str,
    statuses: tuple[str, str, str],
    *,
    dataset: str = "dataset-a",
    family: str = "family-a",
    failure_type: str = "numeric_mismatch",
    episode: str | None = None,
) -> list[RunEvidence]:
    return [
        _evidence(
            task_id,
            run_number,
            score_status=status,
            failure_type=failure_type,
            dataset=dataset,
            family=family,
            episode=episode,
        )
        for run_number, status in enumerate(statuses, start=1)
    ]


def _unit_select(runs: list[RunEvidence]) -> list[dict[str, Any]]:
    return select_stable_hard(
        runs,
        minimum_portfolio_size=1,
        maximum_portfolio_size=1,
        minimum_datasets=1,
        minimum_families=1,
    )


@pytest.mark.parametrize(
    ("statuses", "qualified"),
    [
        (("fail", "fail", "fail"), True),
        (("pass", "fail", "fail"), True),
        (("pass", "pass", "fail"), False),
    ],
)
def test_three_repeat_admission_requires_at_least_two_reasoning_failures(
    statuses: tuple[str, str, str], qualified: bool
) -> None:
    selected = _unit_select(_three_runs("candidate", statuses))
    assert bool(selected) is qualified
    if selected:
        assert selected[0]["reasoning_failure_count"] == statuses.count("fail")
        assert selected[0]["pass_count"] == statuses.count("pass")


@pytest.mark.parametrize(
    ("drift_name", "mutate"),
    [
        (
            "source manifest",
            lambda evidence: evidence.run_manifest["artifacts"][
                "source_manifests"
            ][0].__setitem__("sha256", _sha("changed-generator-manifest")),
        ),
        (
            "repository",
            lambda evidence: evidence.run_manifest["git"].__setitem__(
                "commit_sha", _sha("changed-repository-commit")
            ),
        ),
        (
            "evaluator",
            lambda evidence: (
                evidence.run_manifest.__setitem__(
                    "evaluator_sha256", _sha("changed-evaluator")
                ),
                evidence.evaluation_manifest.__setitem__(
                    "evaluator_sha256", _sha("changed-evaluator")
                ),
                evidence.score.__setitem__(
                    "evaluator_sha256", _sha("changed-evaluator")
                ),
            ),
        ),
        (
            "task",
            lambda evidence: evidence.run_manifest["task_index"]["by_task"][
                "candidate"
            ].__setitem__(
                "track", "changed-track"
            ),
        ),
        (
            "input",
            lambda evidence: evidence.run_manifest["inputs"]["by_task"][
                "candidate"
            ][0].__setitem__("sha256", _sha("changed-input")),
        ),
        (
            "model/config",
            lambda evidence: evidence.run_manifest["config"].__setitem__(
                "file_sha256", _sha("changed-config")
            ),
        ),
        (
            "prompt",
            lambda evidence: (
                evidence.run_manifest["prompts"]["by_task"].__setitem__(
                    "candidate", _sha("changed-prompt")
                ),
                evidence.run_manifest["runtime_plan"]["by_task"][
                    "candidate"
                ].__setitem__("prompt_sha256", _sha("changed-prompt")),
                evidence.result.__setitem__("prompt_sha256", _sha("changed-prompt")),
            ),
        ),
        (
            "skill profile",
            lambda evidence: evidence.run_manifest["skills"].__setitem__(
                "profile", "public_mtts_general_v1"
            ),
        ),
    ],
)
def test_three_repeat_lineage_drift_rejects_group(
    drift_name: str, mutate: Any
) -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    mutated = deepcopy(runs[2])
    mutate(mutated)
    runs[2] = mutated

    assert _unit_select(runs) == [], drift_name


def test_three_repeat_requires_baseline_profile_even_without_drift() -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    for evidence in runs:
        evidence.run_manifest["skills"]["profile"] = "public_mtts_general_v1"

    assert _unit_select(runs) == []


def test_three_repeat_requires_manifest_bound_scores() -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    runs[2].score["evaluation_trust"] = "unmanifested_auxiliary"

    assert _unit_select(runs) == []


def test_replacement_attempt_may_use_a_single_task_manifest_slice() -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    for evidence in runs[:2]:
        evidence.run_manifest["selected_task_ids"].append("another-candidate")
        evidence.run_manifest["agent_task_slice_sha256"] = _sha("full-repeat-queue")
        evidence.run_manifest["artifacts"]["agent_tasks"]["sha256"] = _sha(
            "full-repeat-agent-file"
        )

    assert [row["task_id"] for row in _unit_select(runs)] == ["candidate"]


def test_three_repeat_rejects_runner_or_contract_failures() -> None:
    runner_runs = _three_runs("runner", ("fail", "fail", "fail"))
    runner_runs[2].result["run_status"] = "failed"
    runner_runs[2].result["run_error"] = "provider_error"
    assert _unit_select(runner_runs) == []

    contract_runs = _three_runs("contract", ("fail", "fail", "fail"))
    contract_runs[2].score["failure_type"] = "schema_mismatch"
    contract_runs[2].score["failure_types"] = ["schema_mismatch"]
    assert _unit_select(contract_runs) == []


def test_runner_invalid_attempt_may_be_replaced_without_rerolling_valid_results() -> None:
    runs = _three_runs("candidate", ("fail", "pass", "fail"))
    runs[0].result["run_status"] = "failed"
    runs[0].result["run_error"] = "timeout"
    runs.append(
        _evidence(
            "candidate",
            4,
            score_status="fail",
            failure_type="selection_mismatch",
        )
    )

    selected = _unit_select(runs)

    assert len(selected) == 1
    assert selected[0]["attempt_count"] == 4
    assert selected[0]["valid_attempt_count"] == 3
    assert selected[0]["runner_invalid_attempt_count"] == 1
    assert selected[0]["contract_invalid_attempt_count"] == 0
    assert selected[0]["pass_count"] == 1
    assert selected[0]["reasoning_failure_count"] == 2


def test_legacy_v21_semantic_task_group_id_is_an_episode_key() -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    for attempt in runs:
        provenance = attempt.gold["provenance"]
        provenance["semantic_task_group_id"] = provenance.pop(
            "semantic_episode_key"
        )

    selected = _unit_select(runs)

    assert len(selected) == 1
    assert selected[0]["semantic_episode_key"] == "episode:candidate"


def test_extra_runner_valid_attempt_cannot_be_used_to_cherry_pick_results() -> None:
    runs = _three_runs("candidate", ("fail", "pass", "fail"))
    runs.append(_evidence("candidate", 4, score_status="fail"))

    assert _unit_select(runs) == []


def test_contract_invalid_attempt_may_be_replaced_but_remains_reported() -> None:
    runs = _three_runs("candidate", ("fail", "fail", "fail"))
    runs[0].score["failure_type"] = "parse_mismatch"
    runs[0].score["failure_types"] = ["parse_mismatch"]
    runs.append(_evidence("candidate", 4, score_status="pass"))

    selected = _unit_select(runs)

    assert len(selected) == 1
    assert selected[0]["attempt_count"] == 4
    assert selected[0]["valid_attempt_count"] == 3
    assert selected[0]["runner_invalid_attempt_count"] == 0
    assert selected[0]["contract_invalid_attempt_count"] == 1
    assert selected[0]["pass_count"] == 1
    assert selected[0]["reasoning_failure_count"] == 2


def test_portfolio_enforces_coverage_caps_episode_uniqueness_and_failure_diversity() -> None:
    runs: list[RunEvidence] = []
    layout = [
        ("dataset-a", "family-a"),
        ("dataset-a", "family-b"),
        ("dataset-b", "family-c"),
        ("dataset-c", "family-d"),
        ("dataset-c", "family-e"),
    ]
    failure_types = [
        "numeric_mismatch",
        "selection_mismatch",
        "temporal_mismatch",
        "causal_mismatch",
    ]
    for family_index, (dataset, family) in enumerate(layout):
        for index in range(5):
            task_id = f"{family}-{index}"
            runs.extend(
                _three_runs(
                    task_id,
                    ("fail", "fail", "fail"),
                    dataset=dataset,
                    family=family,
                    failure_type=failure_types[(family_index + index) % 4],
                )
            )
    runs.extend(
        _three_runs(
            "family-a-duplicate-episode",
            ("fail", "fail", "fail"),
            dataset="dataset-a",
            family="family-a",
            failure_type="temporal_mismatch",
            episode="episode:family-a-0",
        )
    )

    selected = select_stable_hard(runs)

    assert len(selected) == 20
    assert len({row["dataset"] for row in selected}) >= 3
    assert len({row["family"] for row in selected}) >= 4
    assert max(
        sum(row["family"] == family for row in selected)
        for family in {row["family"] for row in selected}
    ) <= 4
    assert len({row["semantic_episode_key"] for row in selected}) == len(selected)
    assert max(
        sum(row["primary_failure_type"] == failure for row in selected)
        for failure in {row["primary_failure_type"] for row in selected}
    ) <= len(selected) / 2
    assert [row["task_id"] for row in selected] == [
        row["task_id"] for row in select_stable_hard(list(reversed(runs)))
    ]


def test_portfolio_rejects_pool_that_cannot_meet_coverage() -> None:
    runs: list[RunEvidence] = []
    for index in range(12):
        runs.extend(
            _three_runs(
                f"one-family-{index}",
                ("fail", "fail", "fail"),
                dataset="dataset-a",
                family="family-a",
            )
        )

    with pytest.raises(ValueError, match="cannot satisfy stable-hard portfolio"):
        select_stable_hard(runs)


def test_portfolio_shrinks_to_a_valid_failure_mix_when_full_pool_is_skewed() -> None:
    runs: list[RunEvidence] = []
    layout = [
        ("dataset-a", "family-a"),
        ("dataset-a", "family-b"),
        ("dataset-b", "family-c"),
        ("dataset-c", "family-d"),
        ("dataset-c", "family-e"),
    ]
    ordinal = 0
    for dataset, family in layout:
        for index in range(4):
            failure_type = (
                "temporal_mismatch" if ordinal < 6 else "numeric_mismatch"
            )
            runs.extend(
                _three_runs(
                    f"{family}-skew-{index}",
                    ("fail", "fail", "fail"),
                    dataset=dataset,
                    family=family,
                    failure_type=failure_type,
                )
            )
            ordinal += 1

    selected = select_stable_hard(runs)
    failure_counts = {
        failure: sum(row["primary_failure_type"] == failure for row in selected)
        for failure in {row["primary_failure_type"] for row in selected}
    }

    assert 12 <= len(selected) <= 20
    assert max(failure_counts.values()) <= len(selected) / 2
    assert len({row["dataset"] for row in selected}) >= 3
    assert len({row["family"] for row in selected}) >= 4


def test_odd_portfolio_does_not_oscillate_between_equally_skewed_mixes() -> None:
    runs: list[RunEvidence] = []
    layout = [
        ("dataset-a", "family-a", 4),
        ("dataset-a", "family-b", 4),
        ("dataset-b", "family-c", 4),
        ("dataset-c", "family-d", 4),
        ("dataset-c", "family-e", 4),
    ]
    ordinal = 0
    for dataset, family, count in layout:
        for index in range(count):
            failure_type = (
                "numeric_mismatch" if ordinal < 10 else "temporal_mismatch"
            )
            runs.extend(
                _three_runs(
                    f"{family}-odd-{index}",
                    ("fail", "fail", "fail"),
                    dataset=dataset,
                    family=family,
                    failure_type=failure_type,
                )
            )
            ordinal += 1

    selected = select_stable_hard(runs, maximum_portfolio_size=19)

    assert 12 <= len(selected) <= 19
    assert max(
        sum(row["primary_failure_type"] == failure for row in selected)
        for failure in {row["primary_failure_type"] for row in selected}
    ) <= len(selected) / 2


def test_portfolio_finds_balanced_set_requiring_a_neutral_preparatory_swap() -> None:
    records = [
        ("t00", "dataset-c", "family-d", "episode-0", "selection_mismatch"),
        ("t01", "dataset-a", "family-d", "episode-2", "numeric_mismatch"),
        ("t02", "dataset-c", "family-b", "episode-2", "temporal_mismatch"),
        ("t03", "dataset-b", "family-b", "episode-4", "selection_mismatch"),
        ("t05", "dataset-b", "family-d", "episode-5", "selection_mismatch"),
        ("t04", "dataset-b", "family-d", "episode-4", "numeric_mismatch"),
    ]
    runs = [
        evidence
        for task_id, dataset, family, episode, failure_type in records
        for evidence in _three_runs(
            task_id,
            ("fail", "fail", "fail"),
            dataset=dataset,
            family=family,
            episode=episode,
            failure_type=failure_type,
        )
    ]

    selected = select_stable_hard(
        runs,
        minimum_portfolio_size=4,
        maximum_portfolio_size=6,
        minimum_datasets=2,
        minimum_families=2,
        maximum_per_family=3,
    )

    assert [row["task_id"] for row in selected] == ["t00", "t02", "t04", "t05"]
    assert max(
        sum(row["primary_failure_type"] == failure for row in selected)
        for failure in {row["primary_failure_type"] for row in selected}
    ) <= len(selected) / 2


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row) + "\n" for row in rows),
        encoding="utf-8",
    )


def test_repeat_queue_cli_writes_only_reasoning_failures(tmp_path: Path) -> None:
    from hybrid_benchmark.scripts.select_stable_hard import main

    results = tmp_path / "results.jsonl"
    scores = tmp_path / "scores.jsonl"
    output = tmp_path / "repeat_queue.jsonl"
    _write_jsonl(results, [_result("hard"), _result("parse")])
    _write_jsonl(
        scores,
        [
            _score("hard", failure_type="numeric_mismatch"),
            _score("parse", failure_type="parse_mismatch"),
        ],
    )

    assert (
        main(
            [
                "repeat-queue",
                "--results",
                str(results),
                "--scores",
                str(scores),
                "--out",
                str(output),
            ]
        )
        == 0
    )
    assert [json.loads(line) for line in output.read_text().splitlines()] == [
        {
            "failure_type": "numeric_mismatch",
            "failure_types": ["numeric_mismatch"],
            "manifest_identity_sha256": _sha("baseline-manifest"),
            "run_id": "baseline-r1",
            "source": "public_mtts",
            "task_id": "hard",
            "track": "business_multi_table_ts",
        }
    ]


def test_select_cli_loads_three_manifest_bound_run_directories(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hybrid_benchmark.scripts import select_stable_hard as module

    monkeypatch.setattr(
        module,
        "load_and_validate_manifest",
        lambda path: module._read_json(path),
    )
    monkeypatch.setattr(
        module,
        "validate_evaluation_manifest",
        lambda *args, **kwargs: None,
    )

    task_id = "candidate"
    gold_path = tmp_path / "gold_key.jsonl"
    _write_jsonl(
        gold_path,
        [
            {
                "task_id": task_id,
                "provenance": {
                    "dataset": "dataset-a",
                    "family": "family-a",
                    "semantic_episode_key": "episode:candidate",
                },
            }
        ],
    )
    run_dirs: list[Path] = []
    for run_number in range(1, 4):
        evidence = _evidence(task_id, run_number)
        run_dir = tmp_path / f"repeat-r{run_number}"
        run_dirs.append(run_dir)
        _write_json(run_dir / "experiment_manifest.json", evidence.run_manifest)
        _write_json(
            run_dir / "evaluation_manifest.json", evidence.evaluation_manifest
        )
        _write_jsonl(run_dir / "results.jsonl", [dict(evidence.result)])
        _write_jsonl(run_dir / "scores.jsonl", [dict(evidence.score)])

    output = tmp_path / "stable_hard.jsonl"
    argv = ["select", "--gold-key", str(gold_path), "--out", str(output)]
    for run_dir in run_dirs:
        argv.extend(["--run-dir", str(run_dir)])
    argv.extend(
        [
            "--minimum-portfolio-size",
            "1",
            "--maximum-portfolio-size",
            "1",
            "--minimum-datasets",
            "1",
            "--minimum-families",
            "1",
        ]
    )

    assert module.main(argv) == 0
    selected = [json.loads(line) for line in output.read_text().splitlines()]
    assert [row["task_id"] for row in selected] == [task_id]


def test_select_cli_rejects_tampered_stored_manifest(tmp_path: Path) -> None:
    from hybrid_benchmark.scripts.select_stable_hard import main

    task_id = "candidate"
    gold_path = tmp_path / "gold_key.jsonl"
    _write_jsonl(
        gold_path,
        [
            {
                "task_id": task_id,
                "provenance": {
                    "dataset": "dataset-a",
                    "family": "family-a",
                    "semantic_episode_key": "episode:candidate",
                },
            }
        ],
    )
    run_dirs: list[Path] = []
    for run_number in range(1, 4):
        evidence = _evidence(task_id, run_number)
        run_dir = tmp_path / f"tampered-r{run_number}"
        run_dirs.append(run_dir)
        _write_json(run_dir / "experiment_manifest.json", evidence.run_manifest)
        _write_json(
            run_dir / "evaluation_manifest.json", evidence.evaluation_manifest
        )
        _write_jsonl(run_dir / "results.jsonl", [dict(evidence.result)])
        _write_jsonl(run_dir / "scores.jsonl", [dict(evidence.score)])
    argv = [
        "select",
        "--gold-key",
        str(gold_path),
        "--out",
        str(tmp_path / "must-not-exist.jsonl"),
    ]
    for run_dir in run_dirs:
        argv.extend(["--run-dir", str(run_dir)])
    argv.extend(
        [
            "--minimum-portfolio-size",
            "1",
            "--maximum-portfolio-size",
            "1",
            "--minimum-datasets",
            "1",
            "--minimum-families",
            "1",
        ]
    )

    with pytest.raises(ValueError, match="stored manifest|unsupported manifest"):
        main(argv)
