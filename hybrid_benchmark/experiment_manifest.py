from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from evaluation.scoring.json_utils import strict_json_dumps, strict_json_loads
from skills.skill_registry import get_profile_skill_names, normalize_profile


MANIFEST_SCHEMA_VERSION = "1"
REDACTED = "<redacted>"

EVALUATOR_RELATIVE_PATHS = (
    "hybrid_benchmark/evaluator.py",
    "hybrid_benchmark/scripts/evaluate_results.py",
    "hybrid_benchmark/task_views.py",
    "hybrid_benchmark/io_utils.py",
    "hybrid_benchmark/reporting_policy.py",
    "evaluation/scoring/schema_validator.py",
    "evaluation/scoring/json_utils.py",
    "public_mtts_generator/v3/score.py",
    "public_mtts_generator/v3/p2_hybrid.py",
    "public_mtts_generator/v3/llm/client.py",
)

# These paths are produced by benchmark execution rather than authored source.
# Excluding them prevents a freshly written manifest/output from changing its
# own resume identity. Git's normal ignore rules are applied in addition.
RUNTIME_ARTIFACT_EXCLUSIONS = (
    "outputs/",
    "experiment_manifest.json",
    ".pytest_cache/",
    "__pycache__/",
)

_ENV_REFERENCE_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_SENSITIVE_KEYS = {
    "apikey",
    "accesstoken",
    "refreshtoken",
    "token",
    "secret",
    "clientsecret",
    "password",
    "passwd",
    "credential",
    "credentials",
    "authorization",
    "cookie",
    "privatekey",
    "accesskey",
}
_API_BASE_KEYS = {"apibase", "baseurl", "endpointurl"}
_RUNTIME_CONFIG_KEYS = {"workspace"}
_SOURCE_VERSION_KEYS = (
    "dataset_version",
    "generator_version",
    "oracle_version",
    "source_version",
)


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_text(value: str) -> str:
    return _sha256_bytes(value.encode("utf-8"))


def sha256_file(path: Path) -> str:
    """Hash the exact bytes of one regular file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha256(value: Any) -> str:
    """Hash strict JSON with deterministic key order and separators."""
    serialized = strict_json_dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return _sha256_text(serialized)


def _normalized_key(key: Any) -> str:
    return _NON_ALNUM_RE.sub("", str(key).lower())


def _is_sensitive_key(key: Any) -> bool:
    normalized = _normalized_key(key)
    if normalized in _SENSITIVE_KEYS:
        return True
    return normalized.endswith(
        ("apikey", "accesstoken", "refreshtoken", "password", "secret", "credential")
    )


def sanitize_secrets(value: Any) -> Any:
    """Return a JSON-safe copy with recursively sensitive values redacted."""
    if isinstance(value, dict):
        return {
            key: REDACTED if _is_sensitive_key(key) else sanitize_secrets(child)
            for key, child in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_secrets(child) for child in value]
    return value


def _resolve_runtime_string(value: Any, *, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in os.environ:
            raise ValueError(
                f"environment variable {name!r} referenced by {field} is not set"
            )
        return os.environ[name]

    return _ENV_REFERENCE_RE.sub(replace, value)


def _value_source(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return "non_string"
    matches = list(_ENV_REFERENCE_RE.finditer(value))
    if not matches:
        return "literal"
    if len(matches) == 1 and matches[0].span() == (0, len(value)):
        return f"env:{matches[0].group(1)}"
    names = ",".join(sorted({match.group(1) for match in matches}))
    return f"template_env:{names}"


def _sanitize_resolved_config(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, child in value.items():
            normalized = _normalized_key(key)
            if _is_sensitive_key(key):
                sanitized[key] = REDACTED
            elif normalized in _API_BASE_KEYS:
                sanitized[key] = {
                    "redacted": True,
                    "value_source": _value_source(child),
                }
            elif normalized in _RUNTIME_CONFIG_KEYS:
                sanitized[key] = "<runtime-artifact>"
            else:
                sanitized[key] = _sanitize_resolved_config(child)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_resolved_config(child) for child in value]
    return value


def _mapping_value(mapping: dict[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        if name in mapping:
            return mapping[name]
    return default


def _load_nanobot_config(config_path: Path) -> dict[str, Any]:
    try:
        parsed = strict_json_loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(
            f"Nanobot JSON config is invalid: {config_path}: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Nanobot JSON config must contain one object: {config_path}")
    return parsed


def _effective_runtime(config: dict[str, Any]) -> dict[str, Any]:
    agents = config.get("agents") if isinstance(config.get("agents"), dict) else {}
    defaults = (
        agents.get("defaults") if isinstance(agents.get("defaults"), dict) else {}
    )
    preset_name = _mapping_value(defaults, "modelPreset", "model_preset")
    if preset_name not in {None, ""}:
        preset_name = _resolve_runtime_string(
            preset_name,
            field="effective Nanobot model preset",
        ).strip()
    if preset_name in {None, "", "default"}:
        preset_label = "default"
        effective = defaults
    else:
        presets = _mapping_value(config, "modelPresets", "model_presets", default={})
        if not isinstance(presets, dict) or preset_name not in presets:
            raise ValueError(f"Nanobot model preset {preset_name!r} is not defined")
        effective = presets[preset_name]
        if not isinstance(effective, dict):
            raise ValueError(f"Nanobot model preset {preset_name!r} must be an object")
        preset_label = str(preset_name)

    provider = _resolve_runtime_string(
        effective.get("provider", "auto"),
        field="effective Nanobot provider",
    ).strip()
    model = _resolve_runtime_string(
        effective.get("model", ""),
        field="effective Nanobot model",
    ).strip()
    if not provider:
        raise ValueError("effective Nanobot provider must be non-empty")
    if provider.lower() == "auto":
        raise ValueError("effective Nanobot provider must not be 'auto'")
    if not model:
        raise ValueError("effective Nanobot model must be non-empty")
    providers = (
        config.get("providers") if isinstance(config.get("providers"), dict) else {}
    )
    provider_config = providers.get(provider)
    if not isinstance(provider_config, dict):
        provider_config = {}
    api_base_key = next(
        (key for key in ("apiBase", "api_base") if key in provider_config),
        None,
    )
    raw_api_base = provider_config.get(api_base_key) if api_base_key else None
    resolved_api_base = None
    if raw_api_base is not None:
        resolved_api_base = _resolve_runtime_string(
            raw_api_base,
            field=f"effective Nanobot apiBase for provider {provider}",
        ).strip()
    api_base_present = bool(resolved_api_base)
    return {
        "preset": preset_label,
        "provider": provider,
        "model": model,
        "api_base_present": api_base_present,
        "api_base_source": f"providers.{provider}.{api_base_key}"
        if api_base_key is not None
        else None,
        "api_base_value_source": _value_source(raw_api_base),
        "api_base_sha256": _sha256_text(resolved_api_base)
        if api_base_present and resolved_api_base is not None
        else None,
    }


def _resolved_sanitized_config(
    config: dict[str, Any],
    effective_runtime: dict[str, Any],
) -> dict[str, Any]:
    sanitized = _sanitize_resolved_config(config)
    preset_name = effective_runtime["preset"]
    if preset_name == "default":
        agents = sanitized.get("agents")
        target = agents.get("defaults") if isinstance(agents, dict) else None
    else:
        presets = _mapping_value(sanitized, "modelPresets", "model_presets", default={})
        target = presets.get(preset_name) if isinstance(presets, dict) else None
    if not isinstance(target, dict):
        raise ValueError("effective Nanobot config section is not an object")
    target["provider"] = effective_runtime["provider"]
    target["model"] = effective_runtime["model"]
    return sanitized


def _portable_path(path: Path, *, root: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(root.resolve()).as_posix()
    except ValueError:
        return f"external:{resolved.name}"


def _resolve_under(base: Path, raw_path: Path) -> Path:
    candidate = (base / raw_path).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError as exc:
        raise ValueError(f"relative input path escapes input_root: {raw_path}") from exc
    return candidate


def _input_manifest(
    *,
    root: Path,
    tasks: list[dict[str, Any]],
    input_root: Path | None,
) -> dict[str, Any]:
    base = (input_root if input_root is not None else root).resolve()
    by_task: dict[str, list[dict[str, Any]]] = {}
    for task in tasks:
        task_id = str(task["task_id"])
        entries: list[dict[str, Any]] = []
        raw_files = task.get("input_files") or []
        if not isinstance(raw_files, list):
            raise ValueError(f"task {task_id} input_files must be a list")
        for raw_value in raw_files:
            raw_text = str(raw_value)
            raw_path = Path(raw_text).expanduser()
            if raw_path.is_absolute():
                resolved = raw_path.resolve()
                try:
                    display_path = resolved.relative_to(base).as_posix()
                except ValueError:
                    display_path = _portable_path(resolved, root=root)
            else:
                resolved = _resolve_under(base, raw_path)
                display_path = raw_path.as_posix()
            if not resolved.is_file():
                raise FileNotFoundError(
                    f"input file not found for task {task_id}: {resolved}"
                )
            entries.append(
                {
                    "declared_path": (
                        display_path if raw_path.is_absolute() else raw_text
                    ),
                    "path": display_path,
                    "size": resolved.stat().st_size,
                    "sha256": sha256_file(resolved),
                }
            )
        by_task[task_id] = entries
    return {
        "input_root": _portable_path(base, root=root),
        "by_task": by_task,
        "aggregate_sha256": canonical_sha256(by_task),
    }


def _prompt_manifest(
    *, tasks: list[dict[str, Any]], prompts: dict[str, str]
) -> dict[str, Any]:
    task_ids = [str(task["task_id"]) for task in tasks]
    expected = set(task_ids)
    observed = set(prompts)
    if expected != observed:
        missing = sorted(expected - observed)
        unknown = sorted(observed - expected)
        details: list[str] = []
        if missing:
            details.append(f"missing={','.join(missing)}")
        if unknown:
            details.append(f"unknown={','.join(unknown)}")
        raise ValueError(f"prompt/task task_id mismatch: {'; '.join(details)}")
    by_task = {task_id: _sha256_text(str(prompts[task_id])) for task_id in task_ids}
    return {
        "by_task": by_task,
        "aggregate_sha256": canonical_sha256(by_task),
    }


def _task_index(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    by_task = {
        str(task["task_id"]): {
            "source": task.get("source"),
            "track": task.get("track"),
            "reporting": task.get("reporting"),
        }
        for task in tasks
    }
    return {"by_task": by_task, "aggregate_sha256": canonical_sha256(by_task)}


def _runtime_plan_manifest(
    *,
    tasks: list[dict[str, Any]],
    prompts: dict[str, str],
    runtime_plan: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    task_ids = [str(task["task_id"]) for task in tasks]
    expected_ids = set(task_ids)
    observed_ids = set(runtime_plan)
    if expected_ids != observed_ids:
        missing = sorted(expected_ids - observed_ids)
        unknown = sorted(observed_ids - expected_ids)
        details = []
        if missing:
            details.append(f"missing={','.join(missing)}")
        if unknown:
            details.append(f"unknown={','.join(unknown)}")
        raise ValueError(f"runtime plan/task task_id mismatch: {'; '.join(details)}")

    tasks_by_id = {str(task["task_id"]): task for task in tasks}
    normalized: dict[str, dict[str, Any]] = {}
    for task_id in task_ids:
        entry = runtime_plan[task_id]
        if not isinstance(entry, dict):
            raise ValueError(f"runtime plan entry must be an object: {task_id}")
        prompt_hash = _sha256_text(prompts[task_id])
        if entry.get("prompt_sha256") != prompt_hash:
            raise ValueError(f"runtime prompt hash mismatch: {task_id}")
        task = tasks_by_id[task_id]
        for field in ("source", "track", "reporting"):
            if entry.get(field) != task.get(field):
                raise ValueError(f"runtime task metadata mismatch: {task_id}.{field}")
        normalized[task_id] = sanitize_secrets(entry)
    return {
        "by_task": normalized,
        "aggregate_sha256": canonical_sha256(normalized),
    }


def _artifact_entry(path: Path, *, root: Path) -> dict[str, Any]:
    resolved = path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"manifest artifact not found: {resolved}")
    return {
        "path": _portable_path(resolved, root=root),
        "size": resolved.stat().st_size,
        "sha256": sha256_file(resolved),
    }


def _source_manifest_entries(
    paths: list[Path],
    *,
    root: Path,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for path in paths:
        resolved = path if path.is_absolute() else root / path
        entry = _artifact_entry(resolved, root=root)
        try:
            payload = strict_json_loads(resolved.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"source manifest is invalid: {resolved}: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"source manifest must contain one object: {resolved}")
        entry["versions"] = {
            key: sanitize_secrets(payload[key])
            for key in _SOURCE_VERSION_KEYS
            if key in payload
        }
        entries.append(entry)
    return entries


def _skill_manifest(
    *,
    root: Path,
    skill_profile: str,
    skill_cards: list[str],
    skill_prompt: str,
) -> dict[str, Any]:
    profile = normalize_profile(skill_profile)
    names = list(skill_cards) if skill_cards else get_profile_skill_names(profile)
    if len(names) != len(set(names)):
        raise ValueError("duplicate effective skill card names")
    cards: list[dict[str, Any]] = []
    for name in names:
        path = root / "skills/skill_cards" / f"{name}.yaml"
        if not path.is_file():
            raise FileNotFoundError(f"effective skill card not found: {path}")
        cards.append(
            {
                "name": name,
                "path": path.relative_to(root).as_posix(),
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    return {
        "profile": profile,
        "effective_card_names": names,
        "cards": cards,
        "cards_sha256": canonical_sha256(cards),
        "rendered_prompt_sha256": _sha256_text(skill_prompt),
    }


def _evaluator_manifest(root: Path) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for relative_path in EVALUATOR_RELATIVE_PATHS:
        path = root / relative_path
        if path.is_file():
            entries.append(
                {
                    "path": relative_path,
                    "exists": True,
                    "sha256": sha256_file(path),
                    "size": path.stat().st_size,
                }
            )
        else:
            entries.append(
                {
                    "path": relative_path,
                    "exists": False,
                    "sha256": None,
                    "size": None,
                }
            )
    return {"files": entries, "aggregate_sha256": canonical_sha256(entries)}


def _is_runtime_artifact(relative_path: str) -> bool:
    normalized = relative_path.replace(os.sep, "/").lstrip("./")
    parts = normalized.split("/")
    if (
        normalized == "experiment_manifest.json"
        or parts[-1] == "experiment_manifest.json"
    ):
        return True
    if normalized == "outputs" or normalized.startswith("outputs/"):
        return True
    return ".pytest_cache" in parts or "__pycache__" in parts


def _git_bytes(root: Path, *args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=root,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError(f"unable to inspect git state under {root}: {exc}") from exc


def _git_manifest(root: Path) -> dict[str, Any]:
    repo_root = Path(
        os.fsdecode(_git_bytes(root, "rev-parse", "--show-toplevel").strip())
    ).resolve()
    commit_sha = os.fsdecode(_git_bytes(repo_root, "rev-parse", "HEAD").strip())
    tracked_paths = sorted(
        os.fsdecode(item)
        for item in _git_bytes(repo_root, "ls-files", "-z").split(b"\0")
        if item
    )
    forbidden_tracked = [path for path in tracked_paths if _is_runtime_artifact(path)]
    if forbidden_tracked:
        raise ValueError(
            "tracked runtime artifact path is forbidden: "
            + ", ".join(forbidden_tracked)
        )
    tracked_diff = _git_bytes(
        repo_root, "diff", "--binary", "--no-ext-diff", "HEAD", "--"
    )
    raw_untracked = _git_bytes(
        repo_root,
        "ls-files",
        "--others",
        "--exclude-standard",
        "-z",
    )
    relative_paths = sorted(
        os.fsdecode(item) for item in raw_untracked.split(b"\0") if item
    )
    untracked: list[dict[str, Any]] = []
    for relative_path in relative_paths:
        if _is_runtime_artifact(relative_path):
            continue
        path = repo_root / relative_path
        file_stat = path.lstat()
        if stat.S_ISLNK(file_stat.st_mode):
            target_bytes = os.fsencode(os.readlink(path))
            kind = "symlink"
            content_hash = _sha256_bytes(target_bytes)
            size = len(target_bytes)
        elif stat.S_ISREG(file_stat.st_mode):
            kind = "file"
            content_hash = sha256_file(path)
            size = file_stat.st_size
        else:
            kind = "other"
            content_hash = canonical_sha256(
                {"mode": stat.S_IFMT(file_stat.st_mode), "size": file_stat.st_size}
            )
            size = file_stat.st_size
        untracked.append(
            {
                "path": relative_path.replace(os.sep, "/"),
                "kind": kind,
                "mode": stat.S_IMODE(file_stat.st_mode),
                "size": size,
                "sha256": content_hash,
            }
        )

    tracked_diff_sha256 = _sha256_bytes(tracked_diff)
    dirty_payload = {
        "tracked_diff_sha256": tracked_diff_sha256,
        "untracked": untracked,
    }
    return {
        "commit_sha": commit_sha,
        "dirty": bool(tracked_diff or untracked),
        "dirty_sha256": canonical_sha256(dirty_payload),
        "tracked_diff_sha256": tracked_diff_sha256,
        "untracked": untracked,
        "runtime_artifact_exclusions": list(RUNTIME_ARTIFACT_EXCLUSIONS),
    }


def _validate_tasks(tasks: list[dict[str, Any]]) -> list[str]:
    task_ids: list[str] = []
    seen: set[str] = set()
    for row_number, task in enumerate(tasks, start=1):
        task_id = task.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise ValueError(f"selected agent task row {row_number} missing task_id")
        if task_id in seen:
            raise ValueError(f"duplicate selected agent task_id: {task_id}")
        seen.add(task_id)
        task_ids.append(task_id)
    return task_ids


def build_experiment_manifest(
    *,
    root: Path,
    run_id: str,
    tasks: list[dict[str, Any]],
    config_path: Path,
    skill_profile: str,
    skill_cards: list[str],
    skill_prompt: str,
    prompts: dict[str, str],
    timeout_s: int,
    parallel_workers: int,
    runtime_plan: dict[str, dict[str, Any]],
    agent_tasks_path: Path,
    source_manifest_paths: list[Path] | None = None,
    input_root: Path | None = None,
) -> dict[str, Any]:
    """Build a deterministic, secret-safe identity for one Nanobot run."""
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be a non-empty string")
    if timeout_s <= 0:
        raise ValueError("timeout_s must be > 0")
    if parallel_workers < 1:
        raise ValueError("parallel_workers must be >= 1")

    root = root.resolve()
    selected_task_ids = _validate_tasks(tasks)
    resolved_config_path = (
        config_path if config_path.is_absolute() else root / config_path
    )
    resolved_config_path = resolved_config_path.resolve()
    resolved_input_root = input_root
    if resolved_input_root is not None and not resolved_input_root.is_absolute():
        resolved_input_root = root / resolved_input_root
    resolved_agent_tasks_path = (
        agent_tasks_path if agent_tasks_path.is_absolute() else root / agent_tasks_path
    )

    config = _load_nanobot_config(resolved_config_path)
    effective_runtime = _effective_runtime(config)
    evaluator = _evaluator_manifest(root)
    tools = config.get("tools") if isinstance(config.get("tools"), dict) else {}
    restrict_value = _mapping_value(
        tools,
        "restrictToWorkspace",
        "restrict_to_workspace",
        default=False,
    )
    restrict_to_workspace = restrict_value is True

    payload: dict[str, Any] = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "run_id": run_id,
        "git": _git_manifest(root),
        "selected_task_ids": selected_task_ids,
        "agent_task_slice_sha256": canonical_sha256(tasks),
        "task_index": _task_index(tasks),
        "inputs": _input_manifest(
            root=root,
            tasks=tasks,
            input_root=resolved_input_root,
        ),
        "config": {
            "path": _portable_path(resolved_config_path, root=root),
            "file_sha256": sha256_file(resolved_config_path),
            "resolved_sanitized": _resolved_sanitized_config(
                config,
                effective_runtime,
            ),
            "runtime_artifact_fields": ["agents.defaults.workspace"],
            "effective_runtime": effective_runtime,
            "effective_runtime_sha256": canonical_sha256(effective_runtime),
        },
        "skills": _skill_manifest(
            root=root,
            skill_profile=skill_profile,
            skill_cards=skill_cards,
            skill_prompt=skill_prompt,
        ),
        "prompts": _prompt_manifest(tasks=tasks, prompts=prompts),
        "runtime_plan": _runtime_plan_manifest(
            tasks=tasks,
            prompts=prompts,
            runtime_plan=runtime_plan,
        ),
        "artifacts": {
            "agent_tasks": _artifact_entry(
                resolved_agent_tasks_path,
                root=root,
            ),
            "source_manifests": _source_manifest_entries(
                list(source_manifest_paths or []),
                root=root,
            ),
        },
        "runner": {
            "timeout_s": timeout_s,
            "parallel_workers": parallel_workers,
            "retries": 0,
            "seed": {
                "capability": "not_supported",
                "status": "not_supported",
                "value": None,
            },
            "workspace_access": {
                "enabled": restrict_to_workspace,
                "enforcement": "nanobot_application_guard",
                "os_enforced": False,
            },
            "process_sandbox": {
                "enabled": False,
                "enforcement": "none",
            },
        },
        "evaluator_sha256": evaluator["aggregate_sha256"],
        "evaluator": evaluator,
    }
    payload["identity_sha256"] = canonical_sha256(payload)
    return payload


def _identity_without_declared_hash(manifest: dict[str, Any]) -> str:
    return canonical_sha256(
        {key: value for key, value in manifest.items() if key != "identity_sha256"}
    )


def _validate_identity(manifest: dict[str, Any], *, label: str) -> str:
    declared = manifest.get("identity_sha256")
    if not isinstance(declared, str) or not declared:
        raise ValueError(
            f"{label} manifest identity integrity failure: identity_sha256 missing"
        )
    computed = _identity_without_declared_hash(manifest)
    if declared != computed:
        raise ValueError(
            f"{label} manifest identity integrity failure: "
            f"declared={declared} computed={computed}"
        )
    return declared


def load_and_validate_manifest(path: Path) -> dict[str, Any]:
    """Strictly load a stored run manifest and verify its self-identity."""
    try:
        value = strict_json_loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"stored manifest is invalid: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"stored manifest must contain one object: {path}")
    if value.get("manifest_schema_version") != MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            f"unsupported manifest schema version: {value.get('manifest_schema_version')}"
        )
    _validate_identity(value, label="stored")
    return value


def verify_current_evaluator(manifest: dict[str, Any], *, root: Path) -> None:
    """Fail if the current deterministic evaluator bundle differs from the run."""
    declared = manifest.get("evaluator_sha256")
    current = _evaluator_manifest(root.resolve())["aggregate_sha256"]
    if declared != current:
        raise ValueError(f"evaluator drift: manifest={declared} current={current}")


def _changed_top_level_keys(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    return sorted(
        key
        for key in set(old) | set(new)
        if key != "identity_sha256" and old.get(key) != new.get(key)
    )


def write_or_validate_manifest(
    path: Path,
    manifest: dict[str, Any],
    resume: bool,
) -> None:
    """Exclusively create a manifest, or validate an identical resume identity."""
    new_identity = _validate_identity(manifest, label="new")
    if resume:
        if not path.exists():
            raise FileNotFoundError(f"resume manifest does not exist: {path}")
        existing = load_and_validate_manifest(path)
        old_identity = str(existing["identity_sha256"])
        if old_identity != new_identity:
            changed = ",".join(_changed_top_level_keys(existing, manifest)) or "unknown"
            raise ValueError(
                "manifest drift: "
                f"changed={changed} old={old_identity} new={new_identity}"
            )
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = (
        strict_json_dumps(
            manifest,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(fd, 0o600)
        handle = os.fdopen(fd, "w", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise
    with handle:
        handle.write(serialized)
        handle.flush()
        os.fsync(handle.fileno())
