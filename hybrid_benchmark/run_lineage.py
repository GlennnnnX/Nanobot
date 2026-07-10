from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path
import re
from typing import Any

from hybrid_benchmark.experiment_manifest import canonical_sha256
from hybrid_benchmark.reporting_policy import normalize_effective_policy


EVALUATION_MANIFEST_SCHEMA_VERSION = "1"

_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_HEX_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_UNSAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_UNSAFE_SESSION_RE = re.compile(r"[<>:\"/\\|?*]")

_RESULT_LINEAGE_FIELDS = (
    "run_id",
    "manifest_identity_sha256",
    "task_slug",
    "task_workspace_relpath",
    "workspace_isolated",
    "session_id",
    "session_file",
    "prompt_sha256",
    "source",
    "track",
    "reporting",
)
_SCORE_LINEAGE_FIELDS = (
    "run_id",
    "manifest_identity_sha256",
    "evaluator_sha256",
    "source",
    "track",
    "reporting",
)
_EVALUATION_MANIFEST_FIELDS = {
    "evaluation_manifest_schema_version",
    "run_id",
    "run_manifest_identity_sha256",
    "evaluator_sha256",
    "selected_task_ids",
    "agent_task_slice_sha256",
    "gold_key_slice_sha256",
    "results_slice_sha256",
    "scores_slice_sha256",
    "identity_sha256",
}


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and _HEX_SHA256_RE.fullmatch(value) is not None


def _exact_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            _exact_equal(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _exact_equal(left_item, right_item)
            for left_item, right_item in zip(left, right, strict=True)
        )
    return left == right


def _task_ids(tasks: list[dict[str, Any]], *, side: str) -> list[str]:
    indexed = index_unique_rows(tasks, side=side)
    return list(indexed)


def _manifest_contract(
    manifest: dict[str, Any],
) -> tuple[str, str, str, list[str], dict[str, dict[str, Any]]]:
    if not isinstance(manifest, dict):
        raise ValueError("run manifest must be an object")
    run_id = validate_run_id(manifest.get("run_id"))
    identity = manifest.get("identity_sha256")
    evaluator_sha256 = manifest.get("evaluator_sha256")
    if not _is_sha256(identity):
        raise ValueError("run manifest identity_sha256 must be a SHA256 hex string")
    if not _is_sha256(evaluator_sha256):
        raise ValueError("run manifest evaluator_sha256 must be a SHA256 hex string")

    selected = manifest.get("selected_task_ids")
    if not isinstance(selected, list) or not selected:
        raise ValueError("run manifest selected_task_ids must be a non-empty array")
    if not all(isinstance(task_id, str) and task_id for task_id in selected):
        raise ValueError(
            "run manifest selected_task_ids must contain non-empty strings"
        )
    if len(selected) != len(set(selected)):
        raise ValueError("run manifest selected_task_ids contains duplicates")

    raw_runtime = manifest.get("runtime_plan")
    runtime = raw_runtime.get("by_task") if isinstance(raw_runtime, dict) else None
    if not isinstance(runtime, dict):
        raise ValueError("run manifest runtime_plan.by_task must be an object")
    if set(runtime) != set(selected):
        raise ValueError("run manifest runtime_plan task_id mismatch")
    return run_id, identity, evaluator_sha256, list(selected), runtime


def _set_mismatch(
    *,
    expected: set[str],
    observed: set[str],
    side: str,
    require_complete: bool,
) -> None:
    details: list[str] = []
    if require_complete:
        missing = sorted(expected - observed)
        if missing:
            details.append(f"missing {side}={','.join(missing)}")
    unknown = sorted(observed - expected)
    if unknown:
        details.append(f"unknown {side}={','.join(unknown)}")
    if details:
        raise ValueError(f"task/{side} task_id mismatch: {'; '.join(details)}")


def _ordered_rows(
    rows: list[dict[str, Any]],
    *,
    selected_task_ids: list[str],
    side: str,
) -> list[dict[str, Any]]:
    indexed = index_unique_rows(rows, side=side)
    _set_mismatch(
        expected=set(selected_task_ids),
        observed=set(indexed),
        side=side,
        require_complete=True,
    )
    return [indexed[task_id] for task_id in selected_task_ids]


def _ordered_sha256(
    rows: list[dict[str, Any]],
    *,
    selected_task_ids: list[str],
    side: str,
) -> str:
    return canonical_sha256(
        _ordered_rows(rows, selected_task_ids=selected_task_ids, side=side)
    )


def _evaluation_identity(evaluation_manifest: dict[str, Any]) -> str:
    return canonical_sha256(
        {
            key: value
            for key, value in evaluation_manifest.items()
            if key != "identity_sha256"
        }
    )


def _validate_evaluation_envelope(
    evaluation_manifest: dict[str, Any],
    *,
    run_manifest: dict[str, Any],
) -> list[str]:
    if not isinstance(evaluation_manifest, dict):
        raise ValueError("evaluation manifest must be an object")
    missing = sorted(_EVALUATION_MANIFEST_FIELDS - set(evaluation_manifest))
    extra = sorted(set(evaluation_manifest) - _EVALUATION_MANIFEST_FIELDS)
    if missing:
        raise ValueError("evaluation manifest missing fields: " + ", ".join(missing))
    if extra:
        raise ValueError(
            "evaluation manifest has unsupported fields: " + ", ".join(extra)
        )
    if (
        evaluation_manifest["evaluation_manifest_schema_version"]
        != EVALUATION_MANIFEST_SCHEMA_VERSION
    ):
        raise ValueError("unsupported evaluation manifest schema version")
    declared = evaluation_manifest["identity_sha256"]
    computed = _evaluation_identity(evaluation_manifest)
    if not _is_sha256(declared) or declared != computed:
        raise ValueError(
            "evaluation manifest identity integrity failure: "
            f"declared={declared} computed={computed}"
        )

    run_id, run_identity, evaluator_sha256, selected, _ = _manifest_contract(
        run_manifest
    )
    expected = {
        "run_id": run_id,
        "run_manifest_identity_sha256": run_identity,
        "evaluator_sha256": evaluator_sha256,
        "selected_task_ids": selected,
        "agent_task_slice_sha256": run_manifest.get("agent_task_slice_sha256"),
    }
    for field, value in expected.items():
        if not _exact_equal(evaluation_manifest.get(field), value):
            raise ValueError(f"evaluation manifest {field} mismatch")
    return selected


def validate_run_id(run_id: str) -> str:
    if (
        not isinstance(run_id, str)
        or _RUN_ID_RE.fullmatch(run_id) is None
        or run_id.endswith(".")
    ):
        raise ValueError(
            "run_id must be one portable path component using letters, digits, '.', '_', or '-'"
        )
    return run_id


def stable_task_slug(task_id: str, *, prefix_limit: int = 48) -> str:
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("task_id must be a non-empty string")
    if not isinstance(prefix_limit, int) or prefix_limit < 1:
        raise ValueError("prefix_limit must be a positive integer")
    prefix = _UNSAFE_SLUG_RE.sub("_", task_id).strip("._-")
    prefix = prefix[:prefix_limit].rstrip("._-") or "task"
    digest = hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}--{digest}"


def build_runtime_plan(
    *,
    run_id: str,
    tasks: list[dict[str, Any]],
    exposed_paths_by_task: dict[str, list[Path]],
    prompt_hashes: dict[str, str],
) -> dict[str, dict[str, Any]]:
    run_id = validate_run_id(run_id)
    if not tasks:
        raise ValueError("runtime plan requires at least one task")
    task_ids = _task_ids(tasks, side="runtime task")
    expected = set(task_ids)
    for name, mapping in (
        ("exposed paths", exposed_paths_by_task),
        ("prompt hashes", prompt_hashes),
    ):
        if not isinstance(mapping, dict) or set(mapping) != expected:
            observed = set(mapping) if isinstance(mapping, dict) else set()
            missing = sorted(expected - observed)
            unknown = sorted(observed - expected)
            details: list[str] = []
            if missing:
                details.append(f"missing {name}={','.join(missing)}")
            if unknown:
                details.append(f"unknown {name}={','.join(unknown)}")
            raise ValueError("runtime plan task_id mismatch: " + "; ".join(details))

    tasks_by_id = {str(task["task_id"]): task for task in tasks}
    plan: dict[str, dict[str, Any]] = {}
    unique_fields = {
        "task_slug": set(),
        "task_workspace_relpath": set(),
        "session_id": set(),
        "session_file": set(),
    }
    for task_id in task_ids:
        task = tasks_by_id[task_id]
        source = task.get("source")
        track = task.get("track")
        if not isinstance(source, str) or not source:
            raise ValueError(f"runtime task {task_id} source must be non-empty")
        if not isinstance(track, str) or not track:
            raise ValueError(f"runtime task {task_id} track must be non-empty")
        reporting = normalize_effective_policy(
            task.get("reporting"), owner=f"runtime task {task_id}"
        )
        prompt_hash = prompt_hashes[task_id]
        if not _is_sha256(prompt_hash):
            raise ValueError(f"runtime task {task_id} prompt hash must be SHA256")

        exposed_paths: list[str] = []
        for raw_path in exposed_paths_by_task[task_id]:
            path = Path(raw_path)
            path_text = path.as_posix()
            if (
                path.is_absolute()
                or not path_text
                or path_text == "."
                or ".." in path.parts
                or "\\" in path_text
            ):
                raise ValueError(
                    f"runtime task {task_id} exposed input path must be relative and portable: {raw_path}"
                )
            exposed_paths.append(path_text)
        if len(exposed_paths) != len(set(exposed_paths)):
            raise ValueError(
                f"runtime task {task_id} has duplicate exposed input paths"
            )

        slug = stable_task_slug(task_id)
        workspace = f"runs/{run_id}/tasks/{slug}"
        session_id = f"hybrid:{run_id}:{slug}"
        safe_session_name = _UNSAFE_SESSION_RE.sub("_", session_id.replace(":", "_"))
        session_file = f"sessions/{safe_session_name}.jsonl"
        entry = {
            "task_slug": slug,
            "task_workspace_relpath": workspace,
            "session_id": session_id,
            "session_file": session_file,
            "exposed_input_paths": exposed_paths,
            "prompt_sha256": prompt_hash,
            "source": source,
            "track": track,
            "reporting": deepcopy(reporting),
        }
        for field, observed in unique_fields.items():
            value = entry[field]
            if value in observed:
                raise ValueError(f"runtime plan collision for {field}: {value}")
            observed.add(value)
        plan[task_id] = entry
    return plan


def index_unique_rows(
    rows: list[dict[str, Any]], *, side: str
) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for row_number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"{side} row {row_number} must be an object")
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"{side} row {row_number} missing task_id")
        if task_id in indexed:
            raise ValueError(f"duplicate {side} task_id: {task_id}")
        indexed[task_id] = row
    return indexed


def expected_result_lineage(manifest: dict[str, Any], task_id: str) -> dict[str, Any]:
    run_id, identity, _, selected, runtime = _manifest_contract(manifest)
    if task_id not in selected:
        raise ValueError(f"unknown result task_id: {task_id}")
    entry = runtime[task_id]
    if not isinstance(entry, dict):
        raise ValueError(f"runtime plan for {task_id} must be an object")
    required = {
        "task_slug",
        "task_workspace_relpath",
        "session_id",
        "session_file",
        "prompt_sha256",
        "source",
        "track",
        "reporting",
    }
    missing = sorted(required - set(entry))
    if missing:
        raise ValueError(
            f"runtime plan for {task_id} missing fields: {', '.join(missing)}"
        )
    reporting = normalize_effective_policy(
        entry["reporting"], owner=f"runtime plan task {task_id}"
    )
    return {
        "task_id": task_id,
        "run_id": run_id,
        "manifest_identity_sha256": identity,
        "task_slug": entry["task_slug"],
        "task_workspace_relpath": entry["task_workspace_relpath"],
        "workspace_isolated": True,
        "session_id": entry["session_id"],
        "session_file": entry["session_file"],
        "prompt_sha256": entry["prompt_sha256"],
        "source": entry["source"],
        "track": entry["track"],
        "reporting": deepcopy(reporting),
    }


def bind_result_lineage(
    result: dict[str, Any],
    *,
    manifest: dict[str, Any],
    task_id: str,
) -> dict[str, Any]:
    expected = expected_result_lineage(manifest, task_id)
    observed_task_id = result.get("task_id")
    if observed_task_id != task_id:
        raise ValueError(
            f"result task_id mismatch: expected={task_id} observed={observed_task_id}"
        )
    for field, expected_value in expected.items():
        if field in result and not _exact_equal(result[field], expected_value):
            raise ValueError(f"result {task_id} conflicting {field}")
    bound = deepcopy(result)
    bound.update(expected)
    return bound


def validate_result_rows(
    results: list[dict[str, Any]],
    *,
    manifest: dict[str, Any],
    require_complete: bool,
) -> dict[str, dict[str, Any]]:
    _, _, _, selected, _ = _manifest_contract(manifest)
    indexed = index_unique_rows(results, side="result")
    _set_mismatch(
        expected=set(selected),
        observed=set(indexed),
        side="results",
        require_complete=require_complete,
    )
    for task_id, result in indexed.items():
        expected = expected_result_lineage(manifest, task_id)
        for field in ("task_id", *_RESULT_LINEAGE_FIELDS):
            if field not in result or not _exact_equal(result[field], expected[field]):
                raise ValueError(
                    f"result {task_id} lineage mismatch for {field}: "
                    f"expected={expected[field]!r} observed={result.get(field)!r}"
                )
    return indexed


def validate_score_rows(
    scores: list[dict[str, Any]],
    *,
    manifest: dict[str, Any],
    evaluation_manifest: dict[str, Any] | None,
    require_complete: bool,
) -> dict[str, dict[str, Any]]:
    run_id, identity, evaluator_sha256, selected, runtime = _manifest_contract(manifest)
    indexed = index_unique_rows(scores, side="score")
    _set_mismatch(
        expected=set(selected),
        observed=set(indexed),
        side="scores",
        require_complete=require_complete,
    )
    for task_id, score in indexed.items():
        entry = runtime[task_id]
        expected = {
            "run_id": run_id,
            "manifest_identity_sha256": identity,
            "evaluator_sha256": evaluator_sha256,
            "source": entry["source"],
            "track": entry["track"],
            "reporting": normalize_effective_policy(
                entry["reporting"], owner=f"runtime plan task {task_id}"
            ),
        }
        for field in _SCORE_LINEAGE_FIELDS:
            if field not in score or not _exact_equal(score[field], expected[field]):
                raise ValueError(
                    f"score {task_id} lineage mismatch for {field}: "
                    f"expected={expected[field]!r} observed={score.get(field)!r}"
                )

    if evaluation_manifest is not None:
        evaluation_selected = _validate_evaluation_envelope(
            evaluation_manifest, run_manifest=manifest
        )
        if require_complete:
            observed_hash = _ordered_sha256(
                scores,
                selected_task_ids=evaluation_selected,
                side="score",
            )
            if evaluation_manifest["scores_slice_sha256"] != observed_hash:
                raise ValueError("evaluation manifest scores_slice_sha256 mismatch")
    return indexed


def build_evaluation_manifest(
    *,
    run_manifest: dict[str, Any],
    agent_tasks: list[dict[str, Any]],
    gold_rows: list[dict[str, Any]],
    results: list[dict[str, Any]],
    scores: list[dict[str, Any]],
) -> dict[str, Any]:
    run_id, identity, evaluator_sha256, selected, _ = _manifest_contract(run_manifest)
    agent_hash = _ordered_sha256(
        agent_tasks,
        selected_task_ids=selected,
        side="agent task",
    )
    if agent_hash != run_manifest.get("agent_task_slice_sha256"):
        raise ValueError("run manifest agent_task_slice_sha256 mismatch")
    gold_hash = _ordered_sha256(
        gold_rows,
        selected_task_ids=selected,
        side="gold row",
    )
    validate_result_rows(results, manifest=run_manifest, require_complete=True)
    validate_score_rows(
        scores,
        manifest=run_manifest,
        evaluation_manifest=None,
        require_complete=True,
    )
    payload: dict[str, Any] = {
        "evaluation_manifest_schema_version": EVALUATION_MANIFEST_SCHEMA_VERSION,
        "run_id": run_id,
        "run_manifest_identity_sha256": identity,
        "evaluator_sha256": evaluator_sha256,
        "selected_task_ids": selected,
        "agent_task_slice_sha256": agent_hash,
        "gold_key_slice_sha256": gold_hash,
        "results_slice_sha256": _ordered_sha256(
            results, selected_task_ids=selected, side="result"
        ),
        "scores_slice_sha256": _ordered_sha256(
            scores, selected_task_ids=selected, side="score"
        ),
    }
    payload["identity_sha256"] = canonical_sha256(payload)
    return payload


def validate_evaluation_manifest(
    evaluation_manifest: dict[str, Any],
    *,
    run_manifest: dict[str, Any],
    agent_tasks: list[dict[str, Any]] | None,
    gold_rows: list[dict[str, Any]] | None,
    results: list[dict[str, Any]],
    scores: list[dict[str, Any]],
) -> None:
    selected = _validate_evaluation_envelope(
        evaluation_manifest, run_manifest=run_manifest
    )
    if agent_tasks is not None:
        agent_hash = _ordered_sha256(
            agent_tasks,
            selected_task_ids=selected,
            side="agent task",
        )
        if agent_hash != evaluation_manifest["agent_task_slice_sha256"]:
            raise ValueError("evaluation manifest agent_task_slice_sha256 mismatch")
    if gold_rows is not None:
        gold_hash = _ordered_sha256(
            gold_rows,
            selected_task_ids=selected,
            side="gold row",
        )
        if gold_hash != evaluation_manifest["gold_key_slice_sha256"]:
            raise ValueError("evaluation manifest gold_key_slice_sha256 mismatch")

    validate_result_rows(results, manifest=run_manifest, require_complete=True)
    result_hash = _ordered_sha256(results, selected_task_ids=selected, side="result")
    if result_hash != evaluation_manifest["results_slice_sha256"]:
        raise ValueError("evaluation manifest results_slice_sha256 mismatch")

    validate_score_rows(
        scores,
        manifest=run_manifest,
        evaluation_manifest=None,
        require_complete=True,
    )
    score_hash = _ordered_sha256(scores, selected_task_ids=selected, side="score")
    if score_hash != evaluation_manifest["scores_slice_sha256"]:
        raise ValueError("evaluation manifest scores_slice_sha256 mismatch")


def resolve_lineage_artifact(
    *,
    base_workspace: Path,
    relative_path: str,
    expected_parent: Path,
) -> Path:
    if not isinstance(relative_path, str) or not relative_path:
        raise ValueError("lineage artifact path must be a non-empty relative path")
    raw_path = Path(relative_path)
    if raw_path.is_absolute():
        raise ValueError("lineage artifact path must be relative to base_workspace")
    if ".." in raw_path.parts:
        raise ValueError("lineage artifact path escapes expected parent")

    base_absolute = base_workspace.absolute()
    expected_absolute = expected_parent.absolute()
    if base_absolute.is_symlink():
        raise ValueError("base_workspace must not be a symlink")
    try:
        expected_relative = expected_absolute.relative_to(base_absolute)
    except ValueError as exc:
        raise ValueError("expected parent escapes base_workspace") from exc

    current = base_absolute
    for part in expected_relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("lineage artifact expected parent contains a symlink")

    candidate_absolute = base_absolute / raw_path
    current = base_absolute
    for part in raw_path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("lineage artifact path contains a symlink")

    base_resolved = base_absolute.resolve()
    expected_resolved = expected_absolute.resolve()
    candidate_resolved = candidate_absolute.resolve()
    try:
        expected_resolved.relative_to(base_resolved)
        candidate_resolved.relative_to(expected_resolved)
    except ValueError as exc:
        raise ValueError("lineage artifact path escapes expected parent") from exc
    return candidate_resolved
