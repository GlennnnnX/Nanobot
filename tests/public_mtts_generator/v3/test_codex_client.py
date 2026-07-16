from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

import public_mtts_generator.v3.llm.codex_client as codex_client_module
from public_mtts_generator.v3.llm.codex_client import (
    CODEX_SUBSCRIPTION_POLICY_VERSION,
    CodexSubscriptionStructuredClient,
    _codex_output_schema,
)


def _client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> CodexSubscriptionStructuredClient:
    cli = tmp_path / "codex"
    cli.write_bytes(b"synthetic codex cli")
    cli.chmod(0o700)
    auth = tmp_path / "auth.json"
    auth.write_text('{"synthetic":"auth"}\n', encoding="utf-8")
    monkeypatch.setattr(codex_client_module, "_cli_version", lambda path: "0.144.2")
    return CodexSubscriptionStructuredClient(
        cli_path=cli,
        auth_file=auth,
        timeout_seconds=30,
    )


def test_codex_subscription_client_uses_isolated_structured_exec(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-reach-child")
    observed: dict[str, object] = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed["environment"] = kwargs["env"]
        observed["prompt"] = kwargs["input"]
        schema_path = Path(command[command.index("--output-schema") + 1])
        observed["schema"] = json.loads(schema_path.read_text(encoding="utf-8"))
        codex_home = Path(kwargs["env"]["CODEX_HOME"])
        observed["auth_target"] = (codex_home / "auth.json").resolve()
        stdout = "\n".join(
            [
                json.dumps({"type": "turn.started"}),
                json.dumps(
                    {
                        "type": "item.completed",
                        "item": {
                            "type": "agent_message",
                            "text": '{"status":"ok"}',
                        },
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.completed",
                        "usage": {"input_tokens": 123, "output_tokens": 5},
                    }
                ),
            ]
        )
        return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(codex_client_module.subprocess, "run", fake_run)
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["status"],
        "properties": {"status": {"type": "string"}},
    }
    result = client.call(
        messages=[{"role": "system", "content": "Synthetic system contract."}],
        function_name="submit_probe",
        function_description="Submit a probe.",
        parameters_schema=schema,
        temperature=0.0,
        max_attempts=1,
    )

    command = observed["command"]
    assert isinstance(command, list)
    assert "--ephemeral" in command
    assert "--ignore-user-config" in command
    assert ["--sandbox", "read-only"] == command[
        command.index("--sandbox") : command.index("--sandbox") + 2
    ]
    assert ["--model", "gpt-5.6-sol"] == command[
        command.index("--model") : command.index("--model") + 2
    ]
    assert "shell_tool" in command
    assert "unified_exec" in command
    assert observed["schema"] == _codex_output_schema(schema)
    assert observed["auth_target"] == client.auth_file.resolve()
    assert "OPENAI_API_KEY" not in observed["environment"]
    assert "direct argument object" in observed["prompt"]
    assert result.arguments == {"status": "ok"}
    assert result.model == "gpt-5.6-sol"
    assert result.usage == {"input_tokens": 123, "output_tokens": 5}


def test_codex_schema_requires_and_cleans_canonical_optional_fields(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(tmp_path, monkeypatch)
    observed: dict[str, object] = {}

    def fake_run(command, **kwargs):
        schema_path = Path(command[command.index("--output-schema") + 1])
        observed["schema"] = json.loads(schema_path.read_text(encoding="utf-8"))
        result_path = Path(command[command.index("--output-last-message") + 1])
        result_path.write_text(
            json.dumps({"name": "source", "optional_note": None}),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps({"type": "turn.completed", "usage": {}}),
            stderr="",
        )

    monkeypatch.setattr(codex_client_module.subprocess, "run", fake_run)
    canonical = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name"],
        "properties": {
            "name": {"type": "string"},
            "optional_note": {"type": "string"},
        },
    }

    result = client.call(
        messages=[],
        function_name="submit_probe",
        function_description="Submit a probe.",
        parameters_schema=canonical,
        temperature=0.0,
        max_attempts=1,
    )

    strict = observed["schema"]
    assert strict["required"] == ["name", "optional_note"]
    assert strict["properties"]["optional_note"]["type"] == ["string", "null"]
    assert result.arguments == {"name": "source"}


def test_codex_schema_encodes_and_restores_unconstrained_json_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(tmp_path, monkeypatch)
    observed: dict[str, object] = {}

    def fake_run(command, **kwargs):
        schema_path = Path(command[command.index("--output-schema") + 1])
        observed["schema"] = json.loads(schema_path.read_text(encoding="utf-8"))
        result_path = Path(command[command.index("--output-last-message") + 1])
        result_path.write_text(
            json.dumps({"value": '["store_id","event_date"]'}),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=json.dumps({"type": "turn.completed", "usage": {}}),
            stderr="",
        )

    monkeypatch.setattr(codex_client_module.subprocess, "run", fake_run)
    result = client.call(
        messages=[],
        function_name="submit_probe",
        function_description="Submit a probe.",
        parameters_schema={
            "type": "object",
            "additionalProperties": False,
            "required": ["value"],
            "properties": {"value": {}},
        },
        temperature=0.0,
        max_attempts=1,
    )

    strict = observed["schema"]
    assert strict["properties"]["value"]["type"] == "string"
    assert result.arguments == {"value": ["store_id", "event_date"]}


def test_codex_subscription_manifest_binds_cli_model_and_reasoning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(tmp_path, monkeypatch)

    metadata = client.manifest_metadata()

    assert metadata["provider"] == "codex_subscription"
    assert metadata["model"] == "gpt-5.6-sol"
    assert metadata["codex_reasoning_effort"] == "medium"
    assert metadata["codex_cli_version"] == "0.144.2"
    assert metadata["structured_client_policy_version"] == (
        CODEX_SUBSCRIPTION_POLICY_VERSION
    )
    assert metadata["llm_max_attempts"] == 2
    assert len(metadata["codex_cli_sha256"]) == 64
