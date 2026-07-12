from pathlib import Path

import pytest

import relbench_sidecar.cli as cli_module
from relbench_sidecar.cli import build_parser
from relbench_sidecar.interventions import PROFILE_NAMES


def test_pilot_defaults_are_preregistered() -> None:
    parser = build_parser()

    args = parser.parse_args(
        [
            "pilot",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ]
    )

    assert args.command == "pilot"
    assert args.dataset == "rel-f1"
    assert args.tasks == "driver-position,driver-dnf,driver-circuit-compete"
    assert args.split == "val"
    assert args.attempts == 1
    assert args.profile == "baseline"
    assert args.agent_timeout_s == 900
    assert args.prediction_timeout_s == 300
    assert args.nanobot_config == Path("config.json")
    assert args.run_id == "pilot"
    assert args.workspace_root == Path("outputs/relbench_sidecar_workspaces")
    assert args.resume is False


def test_pilot_profile_choices_are_exact() -> None:
    parser = build_parser()
    pilot_parser = next(
        action.choices["pilot"]
        for action in parser._actions
        if action.dest == "command"
    )
    profile_action = next(
        action for action in pilot_parser._actions if action.dest == "profile"
    )

    assert tuple(profile_action.choices) == PROFILE_NAMES


def test_pilot_accepts_temporal_reasoning_profile_for_circuit_task() -> None:
    args = build_parser().parse_args(
        [
            "pilot",
            "--tasks",
            "driver-circuit-compete",
            "--profile",
            "relbench_circuit_temporal_reasoning_v1",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ]
    )

    assert args.tasks == "driver-circuit-compete"
    assert args.profile == "relbench_circuit_temporal_reasoning_v1"


def test_prepare_and_report_subcommands_parse_paths() -> None:
    parser = build_parser()

    prepared = parser.parse_args(
        ["prepare", "--dataset", "rel-f1", "--cache-dir", "cache"]
    )
    report = parser.parse_args(["report", "--run-dir", "run", "--cache-dir", "cache"])

    assert prepared.command == "prepare"
    assert prepared.dataset == "rel-f1"
    assert prepared.cache_dir == Path("cache")
    assert report.command == "report"
    assert report.run_dir == Path("run")
    assert report.cache_dir == Path("cache")


def test_sidecar_source_hashes_cover_runtime_inputs_deterministically() -> None:
    package_root = Path(cli_module.__file__).resolve().parent
    expected = {f"relbench_sidecar/{path.name}" for path in package_root.glob("*.py")}
    expected.add("relbench_sidecar/requirements.txt")

    hashes = cli_module._sidecar_source_hashes()

    assert set(hashes) == expected
    assert list(hashes) == sorted(hashes)
    assert all(len(digest) == 64 for digest in hashes.values())


@pytest.mark.parametrize(
    "argv",
    [
        ["prepare", "--dataset", "other"],
        [
            "pilot",
            "--dataset",
            "other",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ],
        [
            "pilot",
            "--split",
            "test",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ],
        [
            "pilot",
            "--attempts",
            "0",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ],
        [
            "pilot",
            "--tasks",
            "driver-position,driver-position",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ],
        [
            "pilot",
            "--tasks",
            "driver-position,unsupported",
            "--nanobot-config",
            "config.json",
            "--run-id",
            "pilot",
        ],
    ],
)
def test_parser_rejects_invalid_preregistered_scope(argv: list[str]) -> None:
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(argv)


@pytest.mark.parametrize(
    "run_id",
    ["/tmp/absolute", "..", "../outside", "nested/run", "nested\\run"],
)
def test_parser_rejects_unsafe_run_ids(run_id: str) -> None:
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "pilot",
                "--nanobot-config",
                "config.json",
                "--run-id",
                run_id,
            ]
        )


def test_main_dispatches_report_subcommand(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: list[object] = []

    def fake_run_report(args) -> int:
        observed.append(args)
        return 7

    monkeypatch.setattr(cli_module, "run_report", fake_run_report, raising=False)

    assert (
        cli_module.main(
            [
                "report",
                "--run-dir",
                str(tmp_path / "run"),
                "--cache-dir",
                str(tmp_path / "cache"),
            ]
        )
        == 7
    )
    assert len(observed) == 1
