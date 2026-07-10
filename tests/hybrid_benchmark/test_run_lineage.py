from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from hybrid_benchmark.experiment_manifest import canonical_sha256
from hybrid_benchmark.run_lineage import (
    bind_result_lineage,
    build_evaluation_manifest,
    build_runtime_plan,
    resolve_lineage_artifact,
    stable_task_slug,
    validate_evaluation_manifest,
    validate_result_rows,
    validate_run_id,
    validate_score_rows,
)


def _reporting() -> dict[str, object]:
    return {
        "headline_eligible": False,
        "exclusion_reason": "pilot_pending_human_audit",
    }


def _task(task_id: str) -> dict[str, object]:
    return {
        "task_id": task_id,
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "question": "Compute the requested metric.",
        "input_files": [],
        "input_context": {},
        "metrics": ["raw_json"],
        "answer_contract": "raw_json",
        "reporting": _reporting(),
    }


def _manifest(tasks: list[dict[str, object]]) -> dict[str, object]:
    task_ids = [str(task["task_id"]) for task in tasks]
    exposed = {
        task_id: [Path("benchmark_input") / stable_task_slug(task_id) / "sales.csv"]
        for task_id in task_ids
    }
    prompt_hashes = {
        task_id: f"{index + 1:064x}" for index, task_id in enumerate(task_ids)
    }
    runtime_plan = build_runtime_plan(
        run_id="pilot-run-01",
        tasks=tasks,
        exposed_paths_by_task=exposed,
        prompt_hashes=prompt_hashes,
    )
    return {
        "manifest_schema_version": "1",
        "run_id": "pilot-run-01",
        "identity_sha256": "a" * 64,
        "selected_task_ids": task_ids,
        "agent_task_slice_sha256": canonical_sha256(tasks),
        "evaluator_sha256": "b" * 64,
        "runtime_plan": {"by_task": runtime_plan},
    }


def _bound_result(manifest: dict[str, object], task_id: str) -> dict[str, object]:
    return bind_result_lineage(
        {"task_id": task_id, "run_status": "ok", "run_error": ""},
        manifest=manifest,
        task_id=task_id,
    )


def _score(manifest: dict[str, object], task_id: str) -> dict[str, object]:
    runtime = manifest["runtime_plan"]["by_task"][task_id]  # type: ignore[index]
    return {
        "task_id": task_id,
        "status": "pass",
        "reason": "fixture",
        "run_id": manifest["run_id"],
        "manifest_identity_sha256": manifest["identity_sha256"],
        "evaluator_sha256": manifest["evaluator_sha256"],
        "source": runtime["source"],
        "track": runtime["track"],
        "reporting": deepcopy(runtime["reporting"]),
    }


@pytest.mark.parametrize(
    "run_id",
    ["", " ", ".", "..", "../pilot", "pilot/run", r"pilot\run", "pilot:run"],
)
def test_validate_run_id_rejects_unsafe_path_components(run_id: str) -> None:
    with pytest.raises(ValueError, match="run_id"):
        validate_run_id(run_id)


def test_validate_run_id_accepts_one_portable_component() -> None:
    assert validate_run_id("pilot-run_20260710.v1") == "pilot-run_20260710.v1"


def test_stable_task_slug_prevents_sanitization_collisions() -> None:
    task_ids = ["a:b", "a/b", "a_b"]
    slugs = [stable_task_slug(task_id) for task_id in task_ids]

    assert len(set(slugs)) == len(task_ids)
    assert all(slug.startswith("a_b--") for slug in slugs)
    assert slugs == [stable_task_slug(task_id) for task_id in task_ids]


def test_build_runtime_plan_records_unique_workspace_session_and_prompt_contract() -> (
    None
):
    tasks = [_task("public_mtts:m5/001"), _task("public_mtts:m5_001")]
    task_ids = [str(task["task_id"]) for task in tasks]
    exposed = {
        task_ids[0]: [Path("benchmark_input/first/sales.csv")],
        task_ids[1]: [Path("benchmark_input/second/sales.csv")],
    }
    prompt_hashes = {task_ids[0]: "1" * 64, task_ids[1]: "2" * 64}

    plan = build_runtime_plan(
        run_id="pilot-run-01",
        tasks=tasks,
        exposed_paths_by_task=exposed,
        prompt_hashes=prompt_hashes,
    )

    assert list(plan) == task_ids
    assert len({entry["task_slug"] for entry in plan.values()}) == 2
    assert len({entry["task_workspace_relpath"] for entry in plan.values()}) == 2
    assert len({entry["session_id"] for entry in plan.values()}) == 2
    for task in tasks:
        task_id = str(task["task_id"])
        entry = plan[task_id]
        slug = stable_task_slug(task_id)
        assert entry == {
            "task_slug": slug,
            "task_workspace_relpath": f"runs/pilot-run-01/tasks/{slug}",
            "session_id": f"hybrid:pilot-run-01:{slug}",
            "session_file": f"sessions/hybrid_pilot-run-01_{slug}.jsonl",
            "exposed_input_paths": [str(path) for path in exposed[task_id]],
            "prompt_sha256": prompt_hashes[task_id],
            "source": task["source"],
            "track": task["track"],
            "reporting": task["reporting"],
        }


def test_build_runtime_plan_requires_exact_prompt_and_input_keys() -> None:
    tasks = [_task("public_mtts:m5:001")]

    with pytest.raises(ValueError, match="runtime plan task_id mismatch"):
        build_runtime_plan(
            run_id="pilot-run-01",
            tasks=tasks,
            exposed_paths_by_task={"unknown": []},
            prompt_hashes={"public_mtts:m5:001": "1" * 64},
        )


def test_bind_result_lineage_adds_authoritative_fields_without_mutating_input() -> None:
    tasks = [_task("public_mtts:m5:001")]
    manifest = _manifest(tasks)
    raw = {"task_id": "public_mtts:m5:001", "run_status": "ok"}

    bound = bind_result_lineage(
        raw,
        manifest=manifest,
        task_id="public_mtts:m5:001",
    )

    assert raw == {"task_id": "public_mtts:m5:001", "run_status": "ok"}
    assert bound["run_id"] == "pilot-run-01"
    assert bound["manifest_identity_sha256"] == "a" * 64
    assert bound["workspace_isolated"] is True
    assert bound["source"] == "public_mtts"
    assert bound["reporting"] == _reporting()


def test_bind_result_lineage_rejects_conflicting_existing_lineage() -> None:
    manifest = _manifest([_task("public_mtts:m5:001")])

    with pytest.raises(ValueError, match="conflicting run_id"):
        bind_result_lineage(
            {
                "task_id": "public_mtts:m5:001",
                "run_id": "another-run",
            },
            manifest=manifest,
            task_id="public_mtts:m5:001",
        )


def test_validate_result_rows_accepts_resume_subset_and_requires_complete_set() -> None:
    tasks = [_task("public_mtts:m5:001"), _task("public_mtts:m5:002")]
    manifest = _manifest(tasks)
    first = _bound_result(manifest, "public_mtts:m5:001")

    assert validate_result_rows([first], manifest=manifest, require_complete=False) == {
        "public_mtts:m5:001": first
    }

    with pytest.raises(ValueError, match="missing results=public_mtts:m5:002"):
        validate_result_rows([first], manifest=manifest, require_complete=True)


def test_validate_result_rows_rejects_duplicates_unknown_ids_and_lineage_drift() -> (
    None
):
    manifest = _manifest([_task("public_mtts:m5:001")])
    result = _bound_result(manifest, "public_mtts:m5:001")

    with pytest.raises(ValueError, match="duplicate result task_id"):
        validate_result_rows(
            [result, deepcopy(result)], manifest=manifest, require_complete=False
        )

    unknown = deepcopy(result)
    unknown["task_id"] = "public_mtts:m5:unknown"
    with pytest.raises(ValueError, match="unknown results=public_mtts:m5:unknown"):
        validate_result_rows([unknown], manifest=manifest, require_complete=False)

    drifted = deepcopy(result)
    drifted["session_id"] = "hybrid:wrong"
    with pytest.raises(ValueError, match="lineage mismatch.*session_id"):
        validate_result_rows([drifted], manifest=manifest, require_complete=True)


def test_evaluation_manifest_binds_gold_results_scores_and_validates_exact_content() -> (
    None
):
    agent_tasks = [_task("public_mtts:m5:001"), _task("public_mtts:m5:002")]
    manifest = _manifest(agent_tasks)
    gold_rows = [
        {"task_id": "public_mtts:m5:002", "gold_answer": {"value": 2}},
        {"task_id": "public_mtts:m5:001", "gold_answer": {"value": 1}},
    ]
    results = [
        _bound_result(manifest, "public_mtts:m5:002"),
        _bound_result(manifest, "public_mtts:m5:001"),
    ]
    scores = [
        _score(manifest, "public_mtts:m5:001"),
        _score(manifest, "public_mtts:m5:002"),
    ]

    evaluation = build_evaluation_manifest(
        run_manifest=manifest,
        agent_tasks=agent_tasks,
        gold_rows=gold_rows,
        results=results,
        scores=scores,
    )

    assert evaluation["run_manifest_identity_sha256"] == "a" * 64
    assert evaluation["evaluator_sha256"] == "b" * 64
    assert evaluation["selected_task_ids"] == [
        "public_mtts:m5:001",
        "public_mtts:m5:002",
    ]
    assert evaluation["identity_sha256"] == canonical_sha256(
        {key: value for key, value in evaluation.items() if key != "identity_sha256"}
    )
    validate_evaluation_manifest(
        evaluation,
        run_manifest=manifest,
        agent_tasks=agent_tasks,
        gold_rows=gold_rows,
        results=results,
        scores=scores,
    )
    assert validate_score_rows(
        scores,
        manifest=manifest,
        evaluation_manifest=evaluation,
        require_complete=True,
    ) == {score["task_id"]: score for score in scores}


def test_evaluation_manifest_rejects_agent_gold_result_or_score_drift() -> None:
    agent_tasks = [_task("public_mtts:m5:001")]
    manifest = _manifest(agent_tasks)
    gold_rows = [{"task_id": "public_mtts:m5:001", "gold_answer": {"value": 1}}]
    results = [_bound_result(manifest, "public_mtts:m5:001")]
    scores = [_score(manifest, "public_mtts:m5:001")]
    evaluation = build_evaluation_manifest(
        run_manifest=manifest,
        agent_tasks=agent_tasks,
        gold_rows=gold_rows,
        results=results,
        scores=scores,
    )

    changed_gold = deepcopy(gold_rows)
    changed_gold[0]["gold_answer"] = {"value": 999}
    with pytest.raises(ValueError, match="gold_key_slice_sha256"):
        validate_evaluation_manifest(
            evaluation,
            run_manifest=manifest,
            agent_tasks=agent_tasks,
            gold_rows=changed_gold,
            results=results,
            scores=scores,
        )

    changed_scores = deepcopy(scores)
    changed_scores[0]["status"] = "fail"
    with pytest.raises(ValueError, match="scores_slice_sha256"):
        validate_evaluation_manifest(
            evaluation,
            run_manifest=manifest,
            agent_tasks=agent_tasks,
            gold_rows=gold_rows,
            results=results,
            scores=changed_scores,
        )


def test_resolve_lineage_artifact_rejects_absolute_parent_escape_and_symlink(
    tmp_path: Path,
) -> None:
    base = tmp_path / "workspace"
    task_workspace = base / "runs/pilot-run-01/tasks/task--123456789abc"
    sessions = task_workspace / "sessions"
    sessions.mkdir(parents=True)
    session = sessions / "hybrid_pilot.jsonl"
    session.write_text("{}\n", encoding="utf-8")

    assert (
        resolve_lineage_artifact(
            base_workspace=base,
            relative_path="runs/pilot-run-01/tasks/task--123456789abc/sessions/hybrid_pilot.jsonl",
            expected_parent=task_workspace,
        )
        == session.resolve()
    )

    with pytest.raises(ValueError, match="relative"):
        resolve_lineage_artifact(
            base_workspace=base,
            relative_path=str(session.resolve()),
            expected_parent=task_workspace,
        )

    with pytest.raises(ValueError, match="escapes"):
        resolve_lineage_artifact(
            base_workspace=base,
            relative_path="runs/pilot-run-01/tasks/task--123456789abc/../../../outside.jsonl",
            expected_parent=task_workspace,
        )

    outside = tmp_path / "outside.jsonl"
    outside.write_text("{}\n", encoding="utf-8")
    link = sessions / "linked.jsonl"
    link.symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        resolve_lineage_artifact(
            base_workspace=base,
            relative_path="runs/pilot-run-01/tasks/task--123456789abc/sessions/linked.jsonl",
            expected_parent=task_workspace,
        )
