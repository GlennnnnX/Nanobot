from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.scripts.build_pool import build_pool


def test_build_pool_writes_pool_and_summary_with_private_skip(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data/raw/ts_skill"
    write_jsonl(
        raw_dir / "tasks.jsonl",
        [{"id": "001", "question": "Find trend.", "answer": "up", "skill": "SK1"}],
    )
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "ts_skill": {
                        "enabled": True,
                        "raw_path": "data/raw/ts_skill",
                        "split": "test",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                    "private_telecom": {
                        "enabled": True,
                        "raw_path": (
                            "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
                        ),
                        "split": "custom",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    result = build_pool(root=tmp_path, registry_path=registry_path, strict_sources=False)
    canonical_path = tmp_path / "outputs/benchmark_pool/canonical/ts_skill.jsonl"
    pool_path = tmp_path / "outputs/benchmark_pool/benchmark_pool.jsonl"
    summary_path = tmp_path / "outputs/benchmark_pool/benchmark_pool_summary.md"
    validation_report_path = tmp_path / "outputs/benchmark_pool/validation_report.json"
    assert canonical_path.exists()
    assert pool_path.exists()
    assert summary_path.exists()
    assert validation_report_path.exists()
    validation_report = json.loads(validation_report_path.read_text(encoding="utf-8"))
    assert read_jsonl(canonical_path)[0]["task_id"] == "ts_skill:001"
    assert result["total_tasks"] == 1
    assert result["validation_status"] == "ok"
    assert result["pool_path"] == str(pool_path)
    assert result["summary_path"] == str(summary_path)
    assert result["canonical_paths"] == {
        "ts_skill": "outputs/benchmark_pool/canonical/ts_skill.jsonl"
    }
    assert result["validation_report_path"] == str(validation_report_path)
    assert validation_report["total_tasks"] == 1
    assert validation_report["validation_status"] == "ok"
    assert validation_report["pool_path"] == "outputs/benchmark_pool/benchmark_pool.jsonl"
    assert validation_report["summary_path"] == "outputs/benchmark_pool/benchmark_pool_summary.md"
    assert validation_report["validation_report_path"] == "outputs/benchmark_pool/validation_report.json"
    assert validation_report["canonical_paths"] == {
        "ts_skill": "outputs/benchmark_pool/canonical/ts_skill.jsonl"
    }
    assert "private_telecom" in validation_report["skipped_sources"]
    assert "private_telecom benchmark not available yet" in summary_path.read_text(
        encoding="utf-8"
    )


def test_build_pool_strict_sources_fails_for_unknown_public_adapter(tmp_path: Path) -> None:
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "unknown_public": {
                        "enabled": True,
                        "raw_path": "data/raw/unknown_public",
                        "split": "test",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match="unknown_public: no adapter registered"):
        build_pool(root=tmp_path, registry_path=registry_path, strict_sources=True)


def test_build_pool_strict_sources_fails_for_missing_known_public_source(tmp_path: Path) -> None:
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "ts_skill": {
                        "enabled": True,
                        "raw_path": "data/raw/missing_ts_skill",
                        "split": "test",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(FileNotFoundError, match=r"ts_skill: source path not found"):
        build_pool(root=tmp_path, registry_path=registry_path, strict_sources=True)


def test_build_pool_non_strict_sources_skips_missing_known_public_source(tmp_path: Path) -> None:
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "ts_skill": {
                        "enabled": True,
                        "raw_path": "data/raw/missing_ts_skill",
                        "split": "test",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    result = build_pool(root=tmp_path, registry_path=registry_path, strict_sources=False)

    assert result["total_tasks"] == 0
    assert "source path not found" in result["skipped_sources"]["ts_skill"]
    assert (tmp_path / "outputs/benchmark_pool/benchmark_pool_summary.md").exists()
    assert (tmp_path / "outputs/benchmark_pool/validation_report.json").exists()


def test_build_pool_skips_present_noncanonical_private_file(tmp_path: Path) -> None:
    raw_dir = tmp_path / "data/raw/ts_skill"
    write_jsonl(
        raw_dir / "tasks.jsonl",
        [{"id": "001", "question": "Find trend.", "answer": "up", "skill": "SK1"}],
    )
    private_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    write_jsonl(private_path, [{"question": "not canonical yet"}])
    registry_path = tmp_path / "hybrid_benchmark/configs/source_registry.yaml"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps(
            {
                "sources": {
                    "ts_skill": {
                        "enabled": True,
                        "raw_path": "data/raw/ts_skill",
                        "split": "test",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                    "private_telecom": {
                        "enabled": True,
                        "raw_path": (
                            "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
                        ),
                        "split": "custom",
                        "sample_limit": None,
                        "license_note": "fixture",
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    result = build_pool(root=tmp_path, registry_path=registry_path, strict_sources=False)
    summary_path = tmp_path / "outputs/benchmark_pool/benchmark_pool_summary.md"

    assert result["total_tasks"] == 1
    assert (
        "private_telecom benchmark not available yet"
        in result["skipped_sources"]["private_telecom"]
    )
    assert "private_telecom benchmark not available yet" in summary_path.read_text(
        encoding="utf-8"
    )


def test_build_pool_script_direct_help_works() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "hybrid_benchmark/scripts/build_pool.py"

    result = subprocess.run(
        [sys.executable, str(script_path), "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert "usage:" in result.stdout
