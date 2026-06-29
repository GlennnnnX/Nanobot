#!/usr/bin/env python3
"""Run a 20-case industrial time-series probe through nanobot."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "industrial_timeseries_probe.csv"
TASKS_PATH = ROOT / "tasks_20.jsonl"
DEFAULT_WORKSPACE = ROOT / "workspace"


PROVIDER_ENV = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "volcengine": ("VOLCENGINE_API_KEY", "VOLCENGINE_API_URL"),
    "custom": ("CUSTOM_API_BASE",),
}


def load_tasks(path: Path) -> list[dict]:
    tasks = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                tasks.append(json.loads(line))
    return tasks


def filter_tasks(tasks: list[dict], ids_csv: str | None) -> list[dict]:
    if not ids_csv:
        return tasks
    wanted = [item.strip() for item in ids_csv.split(",") if item.strip()]
    wanted_set = set(wanted)
    selected = [task for task in tasks if task["id"] in wanted_set]
    missing = [task_id for task_id in wanted if task_id not in {task["id"] for task in selected}]
    if missing:
        raise SystemExit(f"Unknown task id(s): {', '.join(missing)}")
    return selected


def csv_preview(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def build_message(
    task: dict,
    data_paths: list[Path],
    include_inline_csv: bool,
    force_final_json: bool,
    schema_path: Path | None,
) -> str:
    parts = [
        "You are evaluating an industrial multivariate time-series CSV.",
        "Answer the task using the table evidence. Prefer exact timestamps and metric names.",
        "Return compact JSON with keys: answer, evidence, calculations, confidence.",
    ]
    if force_final_json:
        parts.extend([
            "Important: always produce a final JSON answer. Do not stop after analysis or tool use.",
            "If uncertain, still return best-effort JSON and state uncertainty in confidence.",
            "Do not answer with an empty message or ask the user to narrow the task.",
        ])
    if schema_path:
        parts.extend([
            "Strict schema contract: your final answer must be raw valid JSON only.",
            "Do not wrap the final answer in markdown fences. Do not include prose outside JSON.",
            f"JSON Schema path: {schema_path}",
            "JSON Schema content:",
            schema_path.read_text(encoding="utf-8"),
        ])
    parts.extend([
        "Data files:",
        *[f"- {path.name}: {path}" for path in data_paths],
        f"Primary CSV path: {data_paths[0]}",
        f"Task id: {task['id']}",
        f"Tier: {task['tier']}",
        f"Question: {task['question']}",
    ])
    if include_inline_csv:
        for path in data_paths:
            parts.extend([f"CSV content for {path.name}:", csv_preview(path)])
    return "\n".join(parts)


def env_missing(provider: str) -> list[str]:
    return [name for name in PROVIDER_ENV.get(provider, ()) if not os.environ.get(name)]


def model_required(provider: str) -> bool:
    return provider in {"openai", "anthropic", "openrouter", "custom", "volcengine"}


def make_config(provider: str, model: str, workspace: Path, config_path: Path) -> Path:
    missing = env_missing(provider)
    if missing:
        raise RuntimeError(
            f"Missing env vars for provider {provider}: {', '.join(missing)}. "
            "Pass --config to use an existing nanobot config, or export provider env vars."
        )
    if model_required(provider) and not model:
        raise RuntimeError(f"--model is required for provider {provider}.")

    provider_block: dict[str, str] = {}
    if provider == "custom":
        provider_block["apiBase"] = "${CUSTOM_API_BASE}"
        if os.environ.get("CUSTOM_API_KEY"):
            provider_block["apiKey"] = "${CUSTOM_API_KEY}"
    elif provider == "volcengine":
        provider_block = {"apiKey": "${VOLCENGINE_API_KEY}", "apiBase": "${VOLCENGINE_API_URL}"}
    else:
        env_name = PROVIDER_ENV[provider][0]
        provider_block = {"apiKey": "${" + env_name + "}"}

    config = {
        "providers": {provider: provider_block},
        "modelPresets": {
            "probe": {
                "provider": provider,
                "model": model,
                "maxTokens": 1200,
                "contextWindowTokens": 65536,
                "temperature": 0.0,
            }
        },
        "agents": {
            "defaults": {
                "workspace": str(workspace),
                "modelPreset": "probe",
                "timezone": "Asia/Shanghai",
                "botName": "NanobotProbe",
                "botIcon": "NB",
                "maxToolIterations": 20,
                "maxMessages": 0,
                "dream": {"enabled": False},
            }
        },
        "channels": {"showReasoning": False, "sendProgress": False, "sendToolHints": True},
        "tools": {"restrictToWorkspace": True},
        "transcription": {"enabled": False},
    }
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return config_path


def prepare_workspace_inputs(workspace: Path, data_paths: list[Path]) -> list[Path]:
    input_dir = workspace / "probe_input"
    input_dir.mkdir(parents=True, exist_ok=True)
    workspace_paths = []
    for data_path in data_paths:
        workspace_data_path = input_dir / data_path.name
        shutil.copyfile(data_path, workspace_data_path)
        workspace_paths.append(workspace_data_path)
    return workspace_paths


def run_one(
    task: dict,
    args: argparse.Namespace,
    config_path: Path,
    workspace: Path,
    workspace_data_paths: list[Path],
) -> dict:
    message = build_message(
        task,
        workspace_data_paths,
        include_inline_csv=args.inline_csv,
        force_final_json=args.force_final_json,
        schema_path=args.schema_path.expanduser().resolve() if args.schema_path else None,
    )
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        f"probe:{task['id']}",
        "--no-markdown",
        "-m",
        message,
    ]
    env = os.environ.copy()
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"

    start = time.time()
    proc = subprocess.run(
        cmd,
        cwd=str(Path.cwd()),
        env=env,
        text=True,
        capture_output=True,
        timeout=args.timeout_s,
    )
    return {
        "id": task["id"],
        "tier": task["tier"],
        "skill_tags": task["skill_tags"],
        "question": task["question"],
        "gold_facts": task["gold_facts"],
        "expected_failure_modes": task["failure_modes"],
        "returncode": proc.returncode,
        "duration_s": round(time.time() - start, 2),
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks-path", type=Path, default=TASKS_PATH)
    parser.add_argument("--data-path", type=Path, default=DATA_PATH)
    parser.add_argument(
        "--extra-data-path",
        type=Path,
        action="append",
        default=[],
        help="Additional CSV/data files copied into the probe workspace.",
    )
    parser.add_argument("--config", type=Path, help="Existing nanobot config.json")
    parser.add_argument("--provider", choices=sorted(PROVIDER_ENV), default="openai")
    parser.add_argument("--model", default=os.environ.get("NANOBOT_PROBE_MODEL", ""))
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--ids", help="Comma-separated task ids to run, e.g. T3-001,T3-006")
    parser.add_argument("--timeout-s", type=int, default=180)
    parser.add_argument("--inline-csv", action="store_true", help="Include the CSV in the prompt.")
    parser.add_argument("--force-final-json", action="store_true")
    parser.add_argument("--schema-path", type=Path, help="JSON Schema file for strict final answer tasks.")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()

    tasks_path = args.tasks_path.expanduser().resolve()
    data_paths = [args.data_path.expanduser().resolve()]
    data_paths.extend(path.expanduser().resolve() for path in args.extra_data_path)
    for data_path in data_paths:
        if not data_path.exists():
            raise SystemExit(f"Data file not found: {data_path}")
    tasks = filter_tasks(load_tasks(tasks_path), args.ids)[: args.limit]
    args.workspace.mkdir(parents=True, exist_ok=True)
    workspace_data_paths = prepare_workspace_inputs(args.workspace, data_paths)

    out_dir = args.out_dir or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.config:
        config_path = args.config.expanduser().resolve()
        if not config_path.exists():
            raise SystemExit(f"Config not found: {config_path}")
    else:
        try:
            config_path = make_config(args.provider, args.model, args.workspace, out_dir / "config.json")
        except RuntimeError as exc:
            manifest = {
                "status": "blocked",
                "reason": str(exc),
                "tasks_ready": len(tasks),
                "source_data_path": str(data_paths[0]),
                "workspace_data_path": str(workspace_data_paths[0]),
                "source_data_paths": [str(path) for path in data_paths],
                "workspace_data_paths": [str(path) for path in workspace_data_paths],
                "tasks_path": str(tasks_path),
            }
            (out_dir / "run_manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            latest_dir = ROOT / "results" / "latest"
            latest_dir.mkdir(parents=True, exist_ok=True)
            (latest_dir / "run_manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            print(json.dumps(manifest, ensure_ascii=False, indent=2))
            return 2

    manifest = {
        "status": "ready" if args.check_only else "running",
        "config": str(config_path),
        "workspace": str(args.workspace),
        "task_count": len(tasks),
        "source_data_path": str(data_paths[0]),
        "workspace_data_path": str(workspace_data_paths[0]),
        "source_data_paths": [str(path) for path in data_paths],
        "workspace_data_paths": [str(path) for path in workspace_data_paths],
        "tasks_path": str(tasks_path),
        "inline_csv": args.inline_csv,
        "force_final_json": args.force_final_json,
        "schema_path": str(args.schema_path.expanduser().resolve()) if args.schema_path else None,
    }
    (out_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if args.check_only:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return 0

    results_path = out_dir / "results.jsonl"
    latest_dir = ROOT / "results" / "latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    with results_path.open("w", encoding="utf-8") as f:
        for i, task in enumerate(tasks, 1):
            print(f"[{i}/{len(tasks)}] {task['id']} tier={task['tier']}", file=sys.stderr)
            try:
                result = run_one(task, args, config_path, args.workspace, workspace_data_paths)
            except subprocess.TimeoutExpired as exc:
                result = {
                    "id": task["id"],
                    "tier": task["tier"],
                    "skill_tags": task["skill_tags"],
                    "question": task["question"],
                    "gold_facts": task["gold_facts"],
                    "expected_failure_modes": task["failure_modes"],
                    "returncode": 124,
                    "duration_s": args.timeout_s,
                    "stdout": exc.stdout or "",
                    "stderr": f"timeout after {args.timeout_s}s",
                }
            f.write(json.dumps(result, ensure_ascii=False) + "\n")
            f.flush()

    manifest["status"] = "complete"
    manifest["results_path"] = str(results_path)
    (out_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    latest_results = latest_dir / "results.jsonl"
    latest_manifest = latest_dir / "run_manifest.json"
    latest_results.write_text(results_path.read_text(encoding="utf-8"), encoding="utf-8")
    latest_manifest.write_text((out_dir / "run_manifest.json").read_text(encoding="utf-8"), encoding="utf-8")
    print(results_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
