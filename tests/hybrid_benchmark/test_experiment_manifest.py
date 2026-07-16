from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from hybrid_benchmark.experiment_manifest import (
    EVALUATOR_RELATIVE_PATHS,
    RUNTIME_ARTIFACT_EXCLUSIONS,
    build_experiment_manifest,
    canonical_sha256,
    load_and_validate_manifest,
    sanitize_secrets,
    sha256_file,
    verify_current_evaluator,
    write_or_validate_manifest,
)


EXPECTED_EVALUATOR_PATHS = (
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


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


@pytest.fixture
def manifest_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    root = tmp_path / "repo"
    root.mkdir()
    for relative_path in EXPECTED_EVALUATOR_PATHS:
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {relative_path}\n", encoding="utf-8")

    card_names = [
        "multitable_join_plan",
        "time_window_metric_computation",
        "controlled_metric_denominator",
        "final_raw_json_guard",
    ]
    for card_name in card_names:
        card_path = root / "skills/skill_cards" / f"{card_name}.yaml"
        card_path.parent.mkdir(parents=True, exist_ok=True)
        card_path.write_text(f"skill_name: {card_name}\nversion: 1\n", encoding="utf-8")

    config_path = root / "configs/nanobot.json"
    config = {
        "agents": {
            "defaults": {
                "workspace": "${NANOBOT_WORKSPACE}",
                "provider": "${BENCH_PROVIDER}",
                "model": "${BENCH_MODEL}",
                "maxTokens": 100000,
            }
        },
        "providers": {
            "volcengine": {
                "apiKey": "${BENCH_API_KEY}",
                "apiBase": "${BENCH_API_BASE}",
            }
        },
        "tools": {"restrictToWorkspace": True},
    }
    _write_json(config_path, config)
    (root / "tracked.txt").write_text("tracked-v1\n", encoding="utf-8")

    _git(root, "init", "-q")
    _git(root, "config", "user.email", "manifest-test@example.com")
    _git(root, "config", "user.name", "Manifest Test")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "fixture")

    input_root = tmp_path / "p1_bundle"
    input_path = input_root / "tables/sales.csv"
    input_path.parent.mkdir(parents=True)
    input_path.write_text("date,sales\n2026-01-01,3\n", encoding="utf-8")

    monkeypatch.setenv("NANOBOT_WORKSPACE", str(tmp_path / "runtime-workspace"))
    monkeypatch.setenv("BENCH_PROVIDER", "volcengine")
    monkeypatch.setenv("BENCH_MODEL", "doubao-seed-1-6-250615")
    monkeypatch.setenv("BENCH_API_KEY", "super-secret-api-key")
    monkeypatch.setenv("BENCH_API_BASE", "https://secret-gateway.example/v1")

    tasks = [
        {
            "task_id": "public_mtts:m5:001",
            "source": "public_mtts",
            "split": "dev",
            "track": "business_multi_table_ts",
            "question": "Compute the metric.",
            "input_files": ["tables/sales.csv"],
            "input_context": {"horizon": ["2026-01-01", "2026-01-31"]},
            "metrics": ["raw_json"],
            "answer_contract": "raw_json",
            "reporting": {
                "headline_eligible": False,
                "exclusion_reason": "pilot_pending_human_audit",
            },
        }
    ]
    agent_tasks_path = tmp_path / "artifacts/agent_tasks.jsonl"
    agent_tasks_path.parent.mkdir(parents=True)
    agent_tasks_path.write_text(
        json.dumps(tasks[0], ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    source_manifest_path = tmp_path / "artifacts/generation_manifest.json"
    _write_json(
        source_manifest_path,
        {
            "generator_version": "public_mtts_v2",
            "source_version": "m5-frozen",
            "oracle_version": "duckdb-1.5.4",
            "ignored": "not copied into experiment manifest",
        },
    )
    prompt = "visible prompt v1"
    runtime_plan = {
        "public_mtts:m5:001": {
            "task_slug": "public_mtts-m5-001--abc123def456",
            "task_workspace_relpath": (
                "runs/p0-manifest-test/tasks/public_mtts-m5-001--abc123def456"
            ),
            "session_id": ("hybrid:p0-manifest-test:public_mtts-m5-001--abc123def456"),
            "session_file": (
                "sessions/hybrid_p0-manifest-test_public_mtts-m5-001--abc123def456.jsonl"
            ),
            "exposed_input_paths": [
                "benchmark_input/public_mtts-m5-001--abc123def456/sales.csv"
            ],
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "source": "public_mtts",
            "track": "business_multi_table_ts",
            "reporting": tasks[0]["reporting"],
        }
    }
    return {
        "root": root,
        "config_path": config_path,
        "input_root": input_root,
        "input_path": input_path,
        "tasks": tasks,
        "prompts": {"public_mtts:m5:001": prompt},
        "card_names": card_names,
        "agent_tasks_path": agent_tasks_path,
        "source_manifest_path": source_manifest_path,
        "runtime_plan": runtime_plan,
    }


def _build(fixture: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    prompts = overrides.get("prompts", fixture["prompts"])
    runtime_plan = deepcopy(fixture["runtime_plan"])
    if "runtime_plan" not in overrides:
        for task_id, prompt in prompts.items():
            if task_id in runtime_plan:
                runtime_plan[task_id]["prompt_sha256"] = hashlib.sha256(
                    prompt.encode("utf-8")
                ).hexdigest()
    kwargs = {
        "root": fixture["root"],
        "run_id": "p0-manifest-test",
        "tasks": fixture["tasks"],
        "config_path": fixture["config_path"],
        "input_root": fixture["input_root"],
        "skill_profile": "baseline",
        "skill_cards": [],
        "skill_prompt": "",
        "prompts": prompts,
        "timeout_s": 300,
        "parallel_workers": 2,
        "runtime_plan": runtime_plan,
        "agent_tasks_path": fixture["agent_tasks_path"],
        "source_manifest_paths": [fixture["source_manifest_path"]],
    }
    kwargs.update(overrides)
    return build_experiment_manifest(**kwargs)


def test_canonical_sha256_is_key_order_stable_and_rejects_non_finite() -> None:
    assert canonical_sha256({"b": 2, "a": [1]}) == canonical_sha256({"a": [1], "b": 2})
    with pytest.raises(ValueError, match="non-finite"):
        canonical_sha256({"bad": float("nan")})


def test_sha256_file_hashes_exact_bytes(tmp_path: Path) -> None:
    path = tmp_path / "payload.bin"
    path.write_bytes(b"abc\x00\xff")

    assert sha256_file(path) == hashlib.sha256(b"abc\x00\xff").hexdigest()


def test_sanitize_secrets_redacts_nested_aliases_without_mutating_input() -> None:
    source = {
        "apiKey": "key-value",
        "nested": [
            {"access_token": "token-value"},
            {"client-secret": "secret-value"},
            {"password": "password-value"},
            {"credential": "credential-value"},
        ],
        "model": "safe-model",
    }

    sanitized = sanitize_secrets(source)

    assert sanitized == {
        "apiKey": "<redacted>",
        "nested": [
            {"access_token": "<redacted>"},
            {"client-secret": "<redacted>"},
            {"password": "<redacted>"},
            {"credential": "<redacted>"},
        ],
        "model": "safe-model",
    }
    assert source["apiKey"] == "key-value"


def test_build_manifest_has_complete_stable_identity_and_required_sections(
    manifest_fixture: dict[str, Any],
) -> None:
    first = _build(manifest_fixture)
    second = _build(manifest_fixture)
    required = {
        "manifest_schema_version",
        "run_id",
        "git",
        "selected_task_ids",
        "agent_task_slice_sha256",
        "inputs",
        "config",
        "skills",
        "prompts",
        "runner",
        "evaluator_sha256",
        "evaluator",
        "task_index",
        "runtime_plan",
        "artifacts",
        "identity_sha256",
    }

    assert required <= set(first)
    assert first == second
    assert first["identity_sha256"] == canonical_sha256(
        {key: value for key, value in first.items() if key != "identity_sha256"}
    )
    assert first["selected_task_ids"] == ["public_mtts:m5:001"]
    assert first["agent_task_slice_sha256"] == canonical_sha256(
        manifest_fixture["tasks"]
    )
    assert first["runtime_plan"]["by_task"] == manifest_fixture["runtime_plan"]
    assert first["task_index"]["by_task"]["public_mtts:m5:001"] == {
        "source": "public_mtts",
        "track": "business_multi_table_ts",
        "reporting": {
            "headline_eligible": False,
            "exclusion_reason": "pilot_pending_human_audit",
        },
    }


def test_manifest_hashes_agent_task_and_allowlisted_source_manifest_versions(
    manifest_fixture: dict[str, Any],
) -> None:
    manifest = _build(manifest_fixture)
    artifacts = manifest["artifacts"]

    assert artifacts["agent_tasks"]["sha256"] == sha256_file(
        manifest_fixture["agent_tasks_path"]
    )
    assert artifacts["source_manifests"][0]["sha256"] == sha256_file(
        manifest_fixture["source_manifest_path"]
    )
    assert artifacts["source_manifests"][0]["versions"] == {
        "generator_version": "public_mtts_v2",
        "oracle_version": "duckdb-1.5.4",
        "source_version": "m5-frozen",
    }
    assert "ignored" not in artifacts["source_manifests"][0]["versions"]


def test_runtime_plan_must_exactly_cover_tasks_and_prompt_hashes(
    manifest_fixture: dict[str, Any],
) -> None:
    missing = {}
    with pytest.raises(ValueError, match="runtime plan/task task_id mismatch"):
        _build(manifest_fixture, runtime_plan=missing)

    wrong_hash = deepcopy(manifest_fixture["runtime_plan"])
    wrong_hash["public_mtts:m5:001"]["prompt_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="runtime prompt hash mismatch"):
        _build(manifest_fixture, runtime_plan=wrong_hash)


def test_input_root_resolves_relative_p1_bundle_files_without_absolute_identity_paths(
    manifest_fixture: dict[str, Any],
) -> None:
    manifest = _build(manifest_fixture)
    entry = manifest["inputs"]["by_task"]["public_mtts:m5:001"][0]

    assert manifest["inputs"]["input_root"] == "external:p1_bundle"
    assert entry["declared_path"] == "tables/sales.csv"
    assert entry["path"] == "tables/sales.csv"
    assert entry["size"] == manifest_fixture["input_path"].stat().st_size
    assert entry["sha256"] == sha256_file(manifest_fixture["input_path"])
    assert str(manifest_fixture["input_root"]) not in json.dumps(
        manifest, sort_keys=True
    )


def test_absolute_input_paths_are_serialized_as_portable_bundle_paths(
    manifest_fixture: dict[str, Any],
) -> None:
    tasks = deepcopy(manifest_fixture["tasks"])
    tasks[0]["input_files"] = [str(manifest_fixture["input_path"])]

    manifest = _build(manifest_fixture, tasks=tasks)
    entry = manifest["inputs"]["by_task"]["public_mtts:m5:001"][0]
    serialized = json.dumps(manifest, sort_keys=True)

    assert entry["declared_path"] == "tables/sales.csv"
    assert entry["path"] == "tables/sales.csv"
    assert str(manifest_fixture["input_path"]) not in serialized


def test_input_content_drift_changes_manifest_identity(
    manifest_fixture: dict[str, Any],
) -> None:
    before = _build(manifest_fixture)
    manifest_fixture["input_path"].write_text(
        "date,sales\n2026-01-01,99\n", encoding="utf-8"
    )

    after = _build(manifest_fixture)

    assert before["inputs"] != after["inputs"]
    assert before["identity_sha256"] != after["identity_sha256"]


def test_prompt_or_agent_task_drift_changes_manifest_identity(
    manifest_fixture: dict[str, Any],
) -> None:
    before = _build(manifest_fixture)
    changed_tasks = deepcopy(manifest_fixture["tasks"])
    changed_tasks[0]["question"] = "Changed visible question."

    prompt_changed = _build(
        manifest_fixture,
        prompts={"public_mtts:m5:001": "visible prompt v2"},
    )
    task_changed = _build(manifest_fixture, tasks=changed_tasks)

    assert before["identity_sha256"] != prompt_changed["identity_sha256"]
    assert before["identity_sha256"] != task_changed["identity_sha256"]


def test_prompt_keys_must_exactly_match_selected_tasks(
    manifest_fixture: dict[str, Any],
) -> None:
    with pytest.raises(ValueError, match="prompt/task task_id mismatch"):
        _build(manifest_fixture, prompts={"unknown": "prompt"})


def test_nanobot_json_config_is_resolved_and_secret_values_never_serialize(
    manifest_fixture: dict[str, Any],
) -> None:
    manifest = _build(manifest_fixture)
    serialized = json.dumps(manifest, ensure_ascii=False, sort_keys=True)
    effective = manifest["config"]["effective_runtime"]

    assert manifest["config"]["file_sha256"] == sha256_file(
        manifest_fixture["config_path"]
    )
    assert effective["preset"] == "default"
    assert effective["provider"] == "volcengine"
    assert effective["model"] == "doubao-seed-1-6-250615"
    assert (
        effective["api_base_sha256"]
        == hashlib.sha256(b"https://secret-gateway.example/v1").hexdigest()
    )
    assert effective["api_base_present"] is True
    assert effective["api_base_source"] == "providers.volcengine.apiBase"
    assert effective["api_base_value_source"] == "env:BENCH_API_BASE"
    assert manifest["config"]["effective_runtime_sha256"] == canonical_sha256(effective)
    assert "super-secret-api-key" not in serialized
    assert "https://secret-gateway.example/v1" not in serialized
    assert "${BENCH_API_KEY}" not in serialized
    assert (
        manifest["config"]["resolved_sanitized"]["providers"]["volcengine"]["apiKey"]
        == "<redacted>"
    )


def test_only_effective_runtime_fields_resolve_environment_references(
    manifest_fixture: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = json.loads(manifest_fixture["config_path"].read_text(encoding="utf-8"))
    config["agents"]["defaults"]["workspace"] = "${MISSING_WORKSPACE}"
    config["providers"]["volcengine"]["apiKey"] = "${MISSING_SECRET}"
    config["channels"] = {"banner": "${MISSING_UNRELATED}"}
    _write_json(manifest_fixture["config_path"], config)
    for name in ("MISSING_WORKSPACE", "MISSING_SECRET", "MISSING_UNRELATED"):
        monkeypatch.delenv(name, raising=False)

    manifest = _build(manifest_fixture)
    sanitized = manifest["config"]["resolved_sanitized"]

    assert sanitized["agents"]["defaults"]["workspace"] == "<runtime-artifact>"
    assert sanitized["providers"]["volcengine"]["apiKey"] == "<redacted>"
    assert sanitized["channels"]["banner"] == "${MISSING_UNRELATED}"
    assert sanitized["agents"]["defaults"]["provider"] == "volcengine"
    assert sanitized["agents"]["defaults"]["model"] == "doubao-seed-1-6-250615"


@pytest.mark.parametrize(
    ("provider", "model", "message"),
    [
        ("auto", "openai/gpt-5", "effective Nanobot provider must not be 'auto'"),
        ("", "gpt-5", "effective Nanobot provider must be non-empty"),
        ("volcengine", "", "effective Nanobot model must be non-empty"),
    ],
)
def test_effective_provider_and_model_must_be_explicit(
    manifest_fixture: dict[str, Any],
    provider: str,
    model: str,
    message: str,
) -> None:
    config = json.loads(manifest_fixture["config_path"].read_text(encoding="utf-8"))
    config["agents"]["defaults"].update({"provider": provider, "model": model})
    _write_json(manifest_fixture["config_path"], config)

    with pytest.raises(ValueError, match=message):
        _build(manifest_fixture)


def test_named_model_preset_overrides_default_provider_and_model(
    manifest_fixture: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = json.loads(manifest_fixture["config_path"].read_text(encoding="utf-8"))
    config["agents"]["defaults"].update(
        {"modelPreset": "fast", "provider": "wrong", "model": "wrong"}
    )
    config["modelPresets"] = {
        "fast": {"provider": "volcengine", "model": "${PRESET_MODEL}"}
    }
    _write_json(manifest_fixture["config_path"], config)
    monkeypatch.setenv("PRESET_MODEL", "preset-model-v2")

    manifest = _build(manifest_fixture)

    assert manifest["config"]["effective_runtime"]["preset"] == "fast"
    assert manifest["config"]["effective_runtime"]["provider"] == "volcengine"
    assert manifest["config"]["effective_runtime"]["model"] == "preset-model-v2"


def test_invalid_nanobot_json_or_missing_environment_reference_fails_fast(
    manifest_fixture: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest_fixture["config_path"].write_text(
        "agents:\n  defaults: {}\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Nanobot JSON"):
        _build(manifest_fixture)

    _write_json(
        manifest_fixture["config_path"],
        {"agents": {"defaults": {"provider": "x", "model": "${MISSING_MODEL}"}}},
    )
    monkeypatch.delenv("MISSING_MODEL", raising=False)
    with pytest.raises(ValueError, match="MISSING_MODEL"):
        _build(manifest_fixture)


def test_effective_profile_cards_and_rendered_prompt_are_hashed(
    manifest_fixture: dict[str, Any],
) -> None:
    manifest = _build(
        manifest_fixture,
        skill_profile="public_mtts_v1",
        skill_cards=[],
        skill_prompt="rendered general skill prompt",
    )

    assert manifest["skills"]["profile"] == "v6_public_mtts"
    assert manifest["skills"]["effective_card_names"] == manifest_fixture["card_names"]
    assert [entry["name"] for entry in manifest["skills"]["cards"]] == manifest_fixture[
        "card_names"
    ]
    assert (
        manifest["skills"]["rendered_prompt_sha256"]
        == hashlib.sha256(b"rendered general skill prompt").hexdigest()
    )


def test_skill_card_drift_changes_manifest_identity(
    manifest_fixture: dict[str, Any],
) -> None:
    before = _build(
        manifest_fixture,
        skill_profile="public_mtts_v1",
        skill_cards=[],
        skill_prompt="rendered general skill prompt",
    )
    card_path = (
        manifest_fixture["root"] / "skills/skill_cards/multitable_join_plan.yaml"
    )
    card_path.write_text(
        "skill_name: multitable_join_plan\nversion: 2\n", encoding="utf-8"
    )

    after = _build(
        manifest_fixture,
        skill_profile="public_mtts_v1",
        skill_cards=[],
        skill_prompt="rendered general skill prompt",
    )

    assert before["skills"] != after["skills"]
    assert before["identity_sha256"] != after["identity_sha256"]


def test_evaluator_bundle_uses_expanded_paths_and_missing_file_sentinels(
    manifest_fixture: dict[str, Any],
) -> None:
    reporting_policy = manifest_fixture["root"] / "hybrid_benchmark/reporting_policy.py"
    reporting_policy.unlink()

    missing = _build(manifest_fixture)
    missing_entry = next(
        entry
        for entry in missing["evaluator"]["files"]
        if entry["path"] == "hybrid_benchmark/reporting_policy.py"
    )
    reporting_policy.write_text("POLICY_VERSION = 1\n", encoding="utf-8")
    present = _build(manifest_fixture)

    assert EVALUATOR_RELATIVE_PATHS == EXPECTED_EVALUATOR_PATHS
    assert missing_entry == {
        "path": "hybrid_benchmark/reporting_policy.py",
        "exists": False,
        "sha256": None,
        "size": None,
    }
    assert missing["evaluator_sha256"] != present["evaluator_sha256"]
    assert missing["identity_sha256"] != present["identity_sha256"]


def test_evaluator_content_drift_changes_evaluator_and_manifest_identity(
    manifest_fixture: dict[str, Any],
) -> None:
    before = _build(manifest_fixture)
    evaluator = manifest_fixture["root"] / "hybrid_benchmark/evaluator.py"
    evaluator.write_text("# evaluator changed\n", encoding="utf-8")

    after = _build(manifest_fixture)

    assert before["evaluator_sha256"] != after["evaluator_sha256"]
    assert before["identity_sha256"] != after["identity_sha256"]


def test_git_state_tracks_binary_diff_untracked_content_and_symlinks(
    manifest_fixture: dict[str, Any],
) -> None:
    clean = _build(manifest_fixture)
    (manifest_fixture["root"] / "tracked.txt").write_text(
        "tracked-v2\n", encoding="utf-8"
    )
    (manifest_fixture["root"] / "z-untracked.txt").write_text(
        "untracked\n", encoding="utf-8"
    )
    os.symlink("z-untracked.txt", manifest_fixture["root"] / "a-link")

    dirty = _build(manifest_fixture)
    entries = dirty["git"]["untracked"]

    assert clean["git"]["dirty"] is False
    assert dirty["git"]["dirty"] is True
    assert dirty["git"]["tracked_diff_sha256"] != clean["git"]["tracked_diff_sha256"]
    assert [entry["path"] for entry in entries] == ["a-link", "z-untracked.txt"]
    assert entries[0]["kind"] == "symlink"
    assert entries[0]["sha256"] == hashlib.sha256(b"z-untracked.txt").hexdigest()
    assert entries[1]["kind"] == "file"
    assert clean["identity_sha256"] != dirty["identity_sha256"]


def test_runtime_artifacts_are_explicitly_excluded_from_git_identity(
    manifest_fixture: dict[str, Any],
) -> None:
    before = _build(manifest_fixture)
    runtime_output = manifest_fixture["root"] / "outputs/run/results.jsonl"
    runtime_output.parent.mkdir(parents=True)
    runtime_output.write_text('{"task_id":"x"}\n', encoding="utf-8")
    (manifest_fixture["root"] / "experiment_manifest.json").write_text(
        "runtime artifact\n", encoding="utf-8"
    )

    after = _build(manifest_fixture)

    assert "outputs/" in RUNTIME_ARTIFACT_EXCLUSIONS
    assert "experiment_manifest.json" in RUNTIME_ARTIFACT_EXCLUSIONS
    assert after["git"]["runtime_artifact_exclusions"] == list(
        RUNTIME_ARTIFACT_EXCLUSIONS
    )
    assert before["git"] == after["git"]
    assert before["identity_sha256"] == after["identity_sha256"]


def test_tracked_files_cannot_hide_under_runtime_artifact_exclusions(
    manifest_fixture: dict[str, Any],
) -> None:
    tracked_runtime = manifest_fixture["root"] / "outputs/tracked-result.jsonl"
    tracked_runtime.parent.mkdir(parents=True)
    tracked_runtime.write_text("{}\n", encoding="utf-8")
    _git(manifest_fixture["root"], "add", "-f", "outputs/tracked-result.jsonl")
    _git(manifest_fixture["root"], "commit", "-qm", "track forbidden runtime file")

    with pytest.raises(
        ValueError,
        match=r"tracked runtime artifact path is forbidden: outputs/tracked-result\.jsonl",
    ):
        _build(manifest_fixture)


def test_runner_records_application_guard_without_claiming_process_sandbox(
    manifest_fixture: dict[str, Any],
) -> None:
    manifest = _build(manifest_fixture)

    assert manifest["runner"]["workspace_access"] == {
        "enabled": True,
        "enforcement": "nanobot_application_guard",
        "os_enforced": False,
    }
    assert manifest["runner"]["process_sandbox"] == {
        "enabled": False,
        "enforcement": "none",
    }
    assert manifest["runner"]["retries"] == 0
    assert manifest["runner"]["seed"] == {
        "capability": "not_supported",
        "status": "not_supported",
        "value": None,
    }


def test_write_is_exclusive_and_resume_requires_an_existing_manifest(
    manifest_fixture: dict[str, Any], tmp_path: Path
) -> None:
    manifest = _build(manifest_fixture)
    path = tmp_path / "run/experiment_manifest.json"

    write_or_validate_manifest(path, manifest, resume=False)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_or_validate_manifest(path, manifest, resume=False)
    with pytest.raises(FileNotFoundError):
        write_or_validate_manifest(tmp_path / "missing.json", manifest, resume=True)


def test_exact_resume_is_read_only_and_accepts_identical_identity(
    manifest_fixture: dict[str, Any], tmp_path: Path
) -> None:
    manifest = _build(manifest_fixture)
    path = tmp_path / "experiment_manifest.json"
    write_or_validate_manifest(path, manifest, resume=False)
    before = path.read_bytes()

    write_or_validate_manifest(path, manifest, resume=True)

    assert path.read_bytes() == before


def test_load_manifest_and_verify_current_evaluator_reject_tampering_or_drift(
    manifest_fixture: dict[str, Any],
    tmp_path: Path,
) -> None:
    manifest = _build(manifest_fixture)
    path = tmp_path / "experiment_manifest.json"
    write_or_validate_manifest(path, manifest, resume=False)

    loaded = load_and_validate_manifest(path)
    assert loaded == manifest
    verify_current_evaluator(loaded, root=manifest_fixture["root"])

    tampered = deepcopy(manifest)
    tampered["run_id"] = "tampered"
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="identity integrity failure"):
        load_and_validate_manifest(path)

    (manifest_fixture["root"] / "hybrid_benchmark/evaluator.py").write_text(
        "# drift\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="evaluator drift"):
        verify_current_evaluator(manifest, root=manifest_fixture["root"])


def test_resume_rejects_drift_without_mutating_the_stored_manifest(
    manifest_fixture: dict[str, Any], tmp_path: Path
) -> None:
    manifest = _build(manifest_fixture)
    path = tmp_path / "experiment_manifest.json"
    write_or_validate_manifest(path, manifest, resume=False)
    before = path.read_bytes()
    changed = _build(
        manifest_fixture,
        prompts={"public_mtts:m5:001": "changed prompt"},
    )

    with pytest.raises(ValueError, match=r"manifest drift.*old=.*new="):
        write_or_validate_manifest(path, changed, resume=True)

    assert path.read_bytes() == before


def test_manifest_integrity_is_checked_before_write_or_resume(
    manifest_fixture: dict[str, Any], tmp_path: Path
) -> None:
    manifest = _build(manifest_fixture)
    invalid = deepcopy(manifest)
    invalid["identity_sha256"] = "0" * 64
    new_path = tmp_path / "invalid-new.json"

    with pytest.raises(ValueError, match="manifest identity integrity"):
        write_or_validate_manifest(new_path, invalid, resume=False)
    assert not new_path.exists()

    stored_path = tmp_path / "stored.json"
    write_or_validate_manifest(stored_path, manifest, resume=False)
    tampered = json.loads(stored_path.read_text(encoding="utf-8"))
    tampered["run_id"] = "tampered"
    _write_json(stored_path, tampered)
    before = stored_path.read_bytes()

    with pytest.raises(ValueError, match="stored manifest identity integrity"):
        write_or_validate_manifest(stored_path, manifest, resume=True)
    assert stored_path.read_bytes() == before
