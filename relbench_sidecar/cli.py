from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import shutil
import subprocess
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from relbench_sidecar.baselines import build_baseline_predictions
from relbench_sidecar.catalog import TASKS, get_task_definition
from relbench_sidecar.evaluator import evaluate_baseline, evaluate_predictions
from relbench_sidecar.prepare import PreparedTask, load_prepared_task
from relbench_sidecar.reporting import (
    ATTEMPT_STATUSES,
    create_run_manifest,
    extract_hard_cases,
    sha256_file,
    validate_resume_manifest,
    write_json,
    write_report,
)
from relbench_sidecar.runner import AgentResult, run_nanobot_authoring
from relbench_sidecar.submission_api import (
    SubmissionExecutionInput,
    SubmissionExecutionResult,
    execute_submission,
    validate_prediction_batch,
)


_DEFAULT_CACHE_DIR = Path("data/relbench_sidecar/cache")
_DEFAULT_OUTPUT_ROOT = Path("outputs/relbench_sidecar")
_DEFAULT_WORKSPACE_ROOT = Path("outputs/relbench_sidecar_workspaces")
_DEFAULT_TASKS = ",".join(TASKS)


@dataclass(frozen=True)
class PilotDependencies:
    load_prepared_task: Callable[..., PreparedTask]
    run_nanobot_authoring: Callable[..., AgentResult]
    execute_submission: Callable[..., SubmissionExecutionResult]


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return parsed


def _task_csv(value: str) -> str:
    names = value.split(",")
    if len(names) != len(set(names)):
        raise argparse.ArgumentTypeError("task names must be unique")
    unsupported = sorted(set(names) - set(TASKS))
    if unsupported:
        raise argparse.ArgumentTypeError(f"unsupported rel-f1 tasks: {unsupported}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m relbench_sidecar.cli")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--dataset", choices=("rel-f1",), default="rel-f1")
    prepare_parser.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)

    pilot_parser = subparsers.add_parser("pilot")
    pilot_parser.add_argument("--dataset", choices=("rel-f1",), default="rel-f1")
    pilot_parser.add_argument("--tasks", type=_task_csv, default=_DEFAULT_TASKS)
    pilot_parser.add_argument("--split", choices=("val",), default="val")
    pilot_parser.add_argument("--attempts", type=_positive_int, default=1)
    pilot_parser.add_argument("--nanobot-config", type=Path, required=True)
    pilot_parser.add_argument("--run-id", required=True)
    pilot_parser.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)
    pilot_parser.add_argument("--output-root", type=Path, default=_DEFAULT_OUTPUT_ROOT)
    pilot_parser.add_argument(
        "--workspace-root", type=Path, default=_DEFAULT_WORKSPACE_ROOT
    )
    pilot_parser.add_argument("--agent-timeout-s", type=_positive_int, default=900)
    pilot_parser.add_argument("--prediction-timeout-s", type=_positive_int, default=300)
    pilot_parser.add_argument("--resume", action="store_true")

    report_parser = subparsers.add_parser("report")
    report_parser.add_argument("--run-dir", type=Path, required=True)
    report_parser.add_argument("--cache-dir", type=Path, default=_DEFAULT_CACHE_DIR)

    return parser


_RELBENCH_SOURCE_PATHS = (
    "tasks/f1.py",
    "base/task_entity.py",
    "base/task_recommendation.py",
    "metrics.py",
)


def _hash_tree(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    excluded = {"prepare_manifest.json", "setup_error.json"}
    return {
        path.relative_to(root).as_posix(): sha256_file(path)
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name not in excluded
    }


def _relbench_version() -> str:
    try:
        return importlib.metadata.version("relbench")
    except importlib.metadata.PackageNotFoundError:
        return "unavailable"


def _relbench_source_hashes() -> dict[str, str]:
    spec = importlib.util.find_spec("relbench")
    if spec is None or not spec.submodule_search_locations:
        return {}
    package_root = Path(next(iter(spec.submodule_search_locations)))
    hashes: dict[str, str] = {}
    for relative in _RELBENCH_SOURCE_PATHS:
        path = package_root / relative
        if path.is_file():
            hashes[f"relbench/{relative}"] = sha256_file(path)
    return hashes


def _row_order_hash(prepared: PreparedTask) -> str:
    values = np.asarray(prepared.row_order, dtype=np.int64)
    return hashlib.sha256(values.tobytes()).hexdigest()


def _git_state() -> tuple[str, bool]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain"],
                check=True,
                text=True,
                capture_output=True,
            ).stdout.strip()
        )
        return commit, dirty
    except (OSError, subprocess.SubprocessError):
        return "unknown", True


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _write_setup_error(path: Path, exc: BaseException) -> None:
    write_json(
        path,
        {"status": "setup_error", "error": f"{type(exc).__name__}: {exc}"},
    )


def _require_equal(name: str, actual: object, expected: object) -> None:
    if actual != expected:
        raise ValueError(f"run manifest drift: {name}")


def run_prepare(
    args: argparse.Namespace,
    *,
    load_task: Callable[..., PreparedTask] = load_prepared_task,
) -> int:
    cache_dir = args.cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_dir / "prepare_manifest.json"
    try:
        task_rows: dict[str, int] = {}
        for definition in TASKS.values():
            prepared = load_task(definition, cache_dir, download=True)
            task_rows[definition.task_name] = len(prepared.validation_input)
        manifest = {
            "dataset": args.dataset,
            "relbench_version": _relbench_version(),
            "relbench_source_hashes": _relbench_source_hashes(),
            "task_rows": dict(sorted(task_rows.items())),
            "cache_hashes": _hash_tree(cache_dir),
        }
        write_json(manifest_path, manifest)
        (cache_dir / "setup_error.json").unlink(missing_ok=True)
        print(manifest_path)
        return 0
    except Exception as exc:
        _write_setup_error(cache_dir / "setup_error.json", exc)
        return 1


def _required_attempt_artifacts(status: str) -> set[str]:
    required = {"agent_result.json", "scores.json"}
    if status in {"agent_timeout", "agent_error", "missing_submission"}:
        return required
    if status not in ATTEMPT_STATUSES:
        raise ValueError(f"unsupported attempt status: {status}")
    required.update({"submission.py", "prediction_contract.json"})
    if status in {"evaluation_error", "scored"}:
        required.add("predictions.npy")
    return required


def _attempt_artifact_hashes(attempt_dir: Path, status: str) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name in sorted(_required_attempt_artifacts(status)):
        path = attempt_dir / name
        if not path.is_file():
            raise ValueError(f"missing required attempt artifact: {path}")
        hashes[name] = sha256_file(path)
    return hashes


def _attempt_is_hash_valid(
    manifest: dict[str, Any],
    *,
    task_name: str,
    attempt: int,
    attempt_dir: Path,
) -> bool:
    try:
        expected = manifest["attempt_artifact_hashes"][task_name][str(attempt)]
        scores = _read_json(attempt_dir / "scores.json")
        status = str(scores["status"])
        if set(expected) != _required_attempt_artifacts(status):
            return False
        if status == "scored":
            if not scores.get("scores"):
                return False
        elif scores.get("scores") != {}:
            return False
        if (
            status not in {"evaluation_error", "scored"}
            and (attempt_dir / "predictions.npy").exists()
        ):
            return False
        return all(
            (attempt_dir / name).is_file()
            and sha256_file(attempt_dir / name) == expected_hash
            for name, expected_hash in expected.items()
        )
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError):
        return False


def _validate_attempt_ledger(manifest: dict[str, Any], run_dir: Path) -> None:
    ledger = manifest.get("attempt_artifact_hashes")
    if not isinstance(ledger, dict):
        raise ValueError("run manifest drift: attempt_artifact_hashes")
    for task_name, attempts in ledger.items():
        if not isinstance(attempts, dict):
            raise ValueError("run manifest drift: attempt_artifact_hashes")
        for attempt_text in attempts:
            attempt = int(attempt_text)
            attempt_dir = run_dir / "attempts" / task_name / f"attempt_{attempt}"
            if not _attempt_is_hash_valid(
                manifest,
                task_name=task_name,
                attempt=attempt,
                attempt_dir=attempt_dir,
            ):
                raise ValueError(
                    f"attempt artifact drift: {task_name} attempt_{attempt}"
                )
    attempts_root = run_dir / "attempts"
    if attempts_root.exists():
        for attempt_dir in attempts_root.glob("*/attempt_*"):
            task_name = attempt_dir.parent.name
            attempt_text = attempt_dir.name.removeprefix("attempt_")
            if attempt_text not in ledger.get(task_name, {}):
                raise ValueError(
                    f"attempt artifact drift: {task_name} attempt_{attempt_text}"
                )


def _bounded_exception(exc: BaseException, *, include_traceback: bool = False) -> str:
    message = f"{type(exc).__name__}: {exc}"
    if include_traceback:
        message = f"{message}\n{traceback.format_exc(limit=8)}"
    return message[:4000]


def _run_attempt(
    *,
    prepared: PreparedTask,
    config_path: Path,
    workspace: Path,
    attempt_dir: Path,
    attempt: int,
    agent_timeout_s: int,
    prediction_timeout_s: int,
    dependencies: PilotDependencies,
) -> tuple[str, dict[str, float], dict[str, str]]:
    if workspace.exists():
        shutil.rmtree(workspace)
    if attempt_dir.exists():
        shutil.rmtree(attempt_dir)
    attempt_dir.mkdir(parents=True)
    try:
        agent_result = dependencies.run_nanobot_authoring(
            prepared=prepared,
            config_path=config_path,
            workspace=workspace,
            attempt=attempt,
            timeout_s=agent_timeout_s,
        )
    except Exception as exc:
        agent_result = AgentResult(
            status="agent_error",
            returncode=1,
            duration_s=0.0,
            stdout="",
            stderr=_bounded_exception(exc),
            timeout_s=agent_timeout_s,
            session_id=f"relbench:{prepared.definition.task_name}:attempt-{attempt}",
            submission_path="",
        )
    write_json(attempt_dir / "agent_result.json", agent_result.to_dict())

    if agent_result.status != "authored":
        status = (
            agent_result.status
            if agent_result.status
            in {"agent_timeout", "agent_error", "missing_submission"}
            else "agent_error"
        )
        scores: dict[str, float] = {}
        write_json(attempt_dir / "scores.json", {"status": status, "scores": scores})
        return status, scores, _attempt_artifact_hashes(attempt_dir, status)

    authored_submission = Path(agent_result.submission_path)
    if not authored_submission.is_file():
        status = "missing_submission"
        scores = {}
        write_json(attempt_dir / "scores.json", {"status": status, "scores": scores})
        return status, scores, _attempt_artifact_hashes(attempt_dir, status)

    submission_path = attempt_dir / "submission.py"
    shutil.copy2(authored_submission, submission_path)
    predictions_path = attempt_dir / "predictions.npy"
    execution_input = SubmissionExecutionInput(
        definition=prepared.definition,
        provider=prepared.provider,
        train_table=prepared.train_table,
        validation_input=prepared.validation_input,
        num_destination_nodes=prepared.num_destination_nodes,
        agent_cache_dir=workspace / "execution_cache",
    )
    try:
        execution = dependencies.execute_submission(
            submission_path,
            execution_input,
            timeout_s=prediction_timeout_s,
            predictions_path=predictions_path,
        )
        contract = {
            "status": execution.status,
            "duration_s": execution.duration_s,
            "error": execution.error[:4000],
        }
    except Exception as exc:
        execution = SubmissionExecutionResult(
            status="prediction_contract_error",
            duration_s=0.0,
            error=_bounded_exception(exc, include_traceback=True),
            predictions_path="",
        )
        contract = {
            "status": execution.status,
            "duration_s": execution.duration_s,
            "error": execution.error,
        }
    write_json(attempt_dir / "prediction_contract.json", contract)

    if execution.status != "prediction_ready":
        predictions_path.unlink(missing_ok=True)
        status = execution.status
        scores = {}
    else:
        try:
            predictions = np.load(predictions_path, allow_pickle=False)
            checked = validate_prediction_batch(
                predictions,
                prepared.definition,
                rows=len(prepared.validation_input),
                num_destination_nodes=prepared.num_destination_nodes,
            )
        except Exception as exc:
            status = "prediction_contract_error"
            scores = {}
            predictions_path.unlink(missing_ok=True)
            write_json(
                attempt_dir / "prediction_contract.json",
                {
                    "status": status,
                    "duration_s": execution.duration_s,
                    "error": _bounded_exception(exc),
                },
            )
        else:
            try:
                scores = evaluate_predictions(prepared, checked)
                status = "scored"
            except Exception as exc:
                status = "evaluation_error"
                scores = {}
                write_json(
                    attempt_dir / "prediction_contract.json",
                    {
                        "status": "prediction_ready",
                        "duration_s": execution.duration_s,
                        "error": _bounded_exception(exc),
                    },
                )
    write_json(attempt_dir / "scores.json", {"status": status, "scores": scores})
    return status, scores, _attempt_artifact_hashes(attempt_dir, status)


def _collect_attempts(
    run_dir: Path,
    task_names: list[str],
) -> dict[str, list[dict[str, Any]]]:
    attempts_by_task: dict[str, list[dict[str, Any]]] = {}
    for task_name in task_names:
        rows: list[dict[str, Any]] = []
        task_dir = run_dir / "attempts" / task_name
        if task_dir.exists():
            attempt_dirs = sorted(
                task_dir.glob("attempt_*"),
                key=lambda path: int(path.name.removeprefix("attempt_")),
            )
            for attempt_dir in attempt_dirs:
                attempt = int(attempt_dir.name.removeprefix("attempt_"))
                scores = _read_json(attempt_dir / "scores.json")
                rows.append(
                    {
                        "attempt": attempt,
                        "status": str(scores["status"]),
                        "scores": scores.get("scores", {}),
                    }
                )
        attempts_by_task[task_name] = rows
    return attempts_by_task


def _hard_cases(
    *,
    run_dir: Path,
    prepared_by_task: dict[str, PreparedTask],
    baseline_predictions: dict[str, np.ndarray],
    attempts_by_task: dict[str, list[dict[str, Any]]],
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for task_name, prepared in prepared_by_task.items():
        prediction_map = {
            int(attempt["attempt"]): np.load(
                run_dir
                / "attempts"
                / task_name
                / f"attempt_{attempt['attempt']}"
                / "predictions.npy",
                allow_pickle=False,
            )
            for attempt in attempts_by_task[task_name]
            if attempt["status"] == "scored"
        }
        target_series = prepared.validation_target_table.df[
            prepared.definition.target_col
        ]
        target: np.ndarray | list[list[int]]
        if prepared.definition.task_type == "link_prediction":
            target = target_series.tolist()
        else:
            target = target_series.to_numpy()
        rows.extend(
            extract_hard_cases(
                definition=prepared.definition,
                query_table=prepared.validation_input,
                target=target,
                baseline_predictions=baseline_predictions[task_name],
                attempts=attempts_by_task[task_name],
                predictions_by_attempt=prediction_map,
            )
        )
    return rows


def _regenerate_report(
    *,
    run_dir: Path,
    manifest: dict[str, Any],
    prepared_by_task: dict[str, PreparedTask],
    baseline_predictions: dict[str, np.ndarray],
    baseline_scores: dict[str, dict[str, float]],
) -> None:
    task_names = list(manifest["tasks"])
    attempts_by_task = _collect_attempts(run_dir, task_names)
    write_report(
        run_dir=run_dir,
        manifest=manifest,
        baseline_scores=baseline_scores,
        attempts_by_task=attempts_by_task,
        hard_cases=_hard_cases(
            run_dir=run_dir,
            prepared_by_task=prepared_by_task,
            baseline_predictions=baseline_predictions,
            attempts_by_task=attempts_by_task,
        ),
    )


def run_pilot(
    args: argparse.Namespace,
    dependencies: PilotDependencies,
) -> int:
    run_dir = args.output_root / args.run_id
    manifest_path = run_dir / "run_manifest.json"
    try:
        config_path = args.nanobot_config.resolve()
        if not config_path.is_file():
            raise FileNotFoundError(f"Nanobot config not found: {config_path}")
        if (
            dependencies.run_nanobot_authoring is run_nanobot_authoring
            and shutil.which("nanobot") is None
        ):
            raise FileNotFoundError("Nanobot executable not found")
        if run_dir.exists() and any(run_dir.iterdir()) and not args.resume:
            raise ValueError(f"run directory is not empty: {run_dir}")

        task_names = args.tasks.split(",")
        prepared_by_task: dict[str, PreparedTask] = {}
        for task_name in task_names:
            definition = get_task_definition(task_name)
            prepared_by_task[task_name] = dependencies.load_prepared_task(
                definition,
                args.cache_dir,
                download=False,
            )

        validation_rows = {
            task_name: len(prepared.validation_input)
            for task_name, prepared in prepared_by_task.items()
        }
        row_order_hashes = {
            task_name: _row_order_hash(prepared)
            for task_name, prepared in prepared_by_task.items()
        }
        git_commit, git_dirty = _git_state()
        expected = create_run_manifest(
            run_id=args.run_id,
            git_commit=git_commit,
            git_dirty=git_dirty,
            python_version=sys.version.split()[0],
            relbench_version=_relbench_version(),
            relbench_source_hashes=_relbench_source_hashes(),
            cache_hashes=_hash_tree(args.cache_dir),
            row_order_hashes=row_order_hashes,
            tasks=task_names,
            nanobot_config_path=config_path,
            agent_timeout_s=args.agent_timeout_s,
            prediction_timeout_s=args.prediction_timeout_s,
            attempts=args.attempts,
            output_root=args.output_root,
            workspace_root=args.workspace_root,
        )
        expected["validation_rows"] = dict(sorted(validation_rows.items()))
        expected["attempt_artifact_hashes"] = {}

        if args.resume:
            if not manifest_path.is_file():
                raise FileNotFoundError(f"run manifest not found: {manifest_path}")
            manifest = _read_json(manifest_path)
            validate_resume_manifest(manifest, expected)
            _require_equal(
                "validation_rows",
                manifest.get("validation_rows"),
                expected["validation_rows"],
            )
            previous_attempts = int(manifest.get("attempts_requested", 0))
            if args.attempts < previous_attempts:
                raise ValueError(
                    "run manifest drift: attempts_requested cannot decrease"
                )
            if not isinstance(manifest.get("attempt_artifact_hashes"), dict):
                raise ValueError("run manifest drift: attempt_artifact_hashes")
        else:
            run_dir.mkdir(parents=True, exist_ok=True)
            manifest = expected
            write_json(manifest_path, manifest)

        baseline_path = run_dir / "baseline_scores.json"
        baseline_predictions: dict[str, np.ndarray] = {}
        if args.resume:
            if not baseline_path.is_file():
                raise ValueError("run manifest drift: baseline_scores_hash")
            _require_equal(
                "baseline_scores_hash",
                manifest.get("baseline_scores_hash"),
                sha256_file(baseline_path),
            )
            raw_baselines = _read_json(baseline_path)
            baseline_scores = {
                task_name: {
                    metric: float(value) for metric, value in task_scores.items()
                }
                for task_name, task_scores in raw_baselines.items()
            }
            for task_name, prepared in prepared_by_task.items():
                baseline_predictions[task_name] = build_baseline_predictions(prepared)
        else:
            baseline_scores: dict[str, dict[str, float]] = {}
            for task_name, prepared in prepared_by_task.items():
                predictions, scores = evaluate_baseline(prepared)
                baseline_predictions[task_name] = predictions
                baseline_scores[task_name] = scores
            write_json(baseline_path, baseline_scores)
            manifest["baseline_scores_hash"] = sha256_file(baseline_path)

        _require_equal("baseline task set", set(baseline_scores), set(task_names))
        manifest["attempts_requested"] = args.attempts
        manifest["output_root"] = str(args.output_root)
        manifest["workspace_root"] = str(args.workspace_root)
        manifest["run_status"] = "ready"
        manifest.pop("run_error", None)
        write_json(manifest_path, manifest)
        (run_dir / "setup_error.json").unlink(missing_ok=True)

        ledger = manifest["attempt_artifact_hashes"]
        for task_name in task_names:
            prepared = prepared_by_task[task_name]
            task_ledger = ledger.setdefault(task_name, {})
            for attempt in range(1, args.attempts + 1):
                attempt_dir = run_dir / "attempts" / task_name / f"attempt_{attempt}"
                if args.resume and _attempt_is_hash_valid(
                    manifest,
                    task_name=task_name,
                    attempt=attempt,
                    attempt_dir=attempt_dir,
                ):
                    continue
                workspace = (
                    args.workspace_root / args.run_id / task_name / f"attempt_{attempt}"
                )
                _, _, artifact_hashes = _run_attempt(
                    prepared=prepared,
                    config_path=config_path,
                    workspace=workspace,
                    attempt_dir=attempt_dir,
                    attempt=attempt,
                    agent_timeout_s=args.agent_timeout_s,
                    prediction_timeout_s=args.prediction_timeout_s,
                    dependencies=dependencies,
                )
                task_ledger[str(attempt)] = artifact_hashes
                write_json(manifest_path, manifest)
                _regenerate_report(
                    run_dir=run_dir,
                    manifest=manifest,
                    prepared_by_task=prepared_by_task,
                    baseline_predictions=baseline_predictions,
                    baseline_scores=baseline_scores,
                )
        _regenerate_report(
            run_dir=run_dir,
            manifest=manifest,
            prepared_by_task=prepared_by_task,
            baseline_predictions=baseline_predictions,
            baseline_scores=baseline_scores,
        )
        return 0
    except Exception as exc:
        run_dir.mkdir(parents=True, exist_ok=True)
        if manifest_path.is_file():
            try:
                failed_manifest = _read_json(manifest_path)
                failed_manifest["run_status"] = "setup_error"
                failed_manifest["run_error"] = _bounded_exception(exc)
                write_json(manifest_path, failed_manifest)
            except Exception:
                pass
        _write_setup_error(run_dir / "setup_error.json", exc)
        return 1


def run_report(
    args: argparse.Namespace,
    *,
    load_task: Callable[..., PreparedTask] = load_prepared_task,
) -> int:
    run_dir = args.run_dir
    try:
        manifest = _read_json(run_dir / "run_manifest.json")
        _require_equal("dataset", manifest.get("dataset"), "rel-f1")
        _require_equal("split", manifest.get("split"), "val")
        _require_equal(
            "protocol", manifest.get("protocol"), "nanobot_relbench_sidecar_v1"
        )
        task_names = list(manifest["tasks"])
        if len(task_names) != len(set(task_names)) or set(task_names) - set(TASKS):
            raise ValueError("run manifest drift: tasks")

        prepared_by_task: dict[str, PreparedTask] = {}
        for task_name in task_names:
            definition = get_task_definition(task_name)
            prepared_by_task[task_name] = load_task(
                definition,
                args.cache_dir,
                download=False,
            )
        _require_equal(
            "relbench_version", manifest.get("relbench_version"), _relbench_version()
        )
        _require_equal(
            "relbench_source_hashes",
            manifest.get("relbench_source_hashes"),
            _relbench_source_hashes(),
        )
        _require_equal(
            "cache_hashes", manifest.get("cache_hashes"), _hash_tree(args.cache_dir)
        )
        _require_equal(
            "row_order_hashes",
            manifest.get("row_order_hashes"),
            {
                task_name: _row_order_hash(prepared)
                for task_name, prepared in prepared_by_task.items()
            },
        )
        _require_equal(
            "validation_rows",
            manifest.get("validation_rows"),
            {
                task_name: len(prepared.validation_input)
                for task_name, prepared in prepared_by_task.items()
            },
        )
        config_path = Path(str(manifest["nanobot_config_path"]))
        if not config_path.is_file():
            raise ValueError("run manifest drift: nanobot_config_hash")
        _require_equal(
            "nanobot_config_hash",
            manifest.get("nanobot_config_hash"),
            sha256_file(config_path),
        )
        baseline_path = run_dir / "baseline_scores.json"
        if not baseline_path.is_file():
            raise ValueError("run manifest drift: baseline_scores_hash")
        _require_equal(
            "baseline_scores_hash",
            manifest.get("baseline_scores_hash"),
            sha256_file(baseline_path),
        )
        _validate_attempt_ledger(manifest, run_dir)

        raw_baselines = _read_json(baseline_path)
        _require_equal("baseline task set", set(raw_baselines), set(task_names))
        baseline_scores = {
            task_name: {metric: float(value) for metric, value in task_scores.items()}
            for task_name, task_scores in raw_baselines.items()
        }
        baseline_predictions = {
            task_name: build_baseline_predictions(prepared)
            for task_name, prepared in prepared_by_task.items()
        }
        _regenerate_report(
            run_dir=run_dir,
            manifest=manifest,
            prepared_by_task=prepared_by_task,
            baseline_predictions=baseline_predictions,
            baseline_scores=baseline_scores,
        )
        (run_dir / "setup_error.json").unlink(missing_ok=True)
        return 0
    except Exception as exc:
        run_dir.mkdir(parents=True, exist_ok=True)
        _write_setup_error(run_dir / "setup_error.json", exc)
        return 1


_PRODUCTION_DEPENDENCIES = PilotDependencies(
    load_prepared_task=load_prepared_task,
    run_nanobot_authoring=run_nanobot_authoring,
    execute_submission=execute_submission,
)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "prepare":
        return run_prepare(args)
    if args.command == "pilot":
        return run_pilot(args, _PRODUCTION_DEPENDENCIES)
    return run_report(args)


if __name__ == "__main__":
    raise SystemExit(main())
