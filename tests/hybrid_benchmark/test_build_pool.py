from __future__ import annotations

import json
from pathlib import Path

import pytest

from hybrid_benchmark.io_utils import write_jsonl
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
                        "raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl",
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
    pool_path = tmp_path / "data/pool/benchmark_pool.jsonl"
    summary_path = tmp_path / "outputs/benchmark_pool_summary.md"
    assert pool_path.exists()
    assert summary_path.exists()
    assert result["total_tasks"] == 1
    assert "private_telecom benchmark not available yet" in summary_path.read_text(encoding="utf-8")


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
