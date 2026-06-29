from __future__ import annotations

from pathlib import Path

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.registry import load_registry


def test_jsonl_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    write_jsonl(path, [{"a": 1}, {"b": 2}])
    assert read_jsonl(path) == [{"a": 1}, {"b": 2}]


def test_load_registry_json_syntax_yaml(tmp_path: Path) -> None:
    registry = tmp_path / "source_registry.yaml"
    registry.write_text(
        """
{
  "sources": {
    "ts_skill": {
      "enabled": true,
      "raw_path": "data/raw/ts_skill",
      "split": "test",
      "sample_limit": 2,
      "license_note": "fixture"
    }
  }
}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    loaded = load_registry(registry)
    assert loaded["sources"]["ts_skill"]["sample_limit"] == 2
