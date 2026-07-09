from __future__ import annotations

import math
from pathlib import Path

import pytest

from evaluation.scoring.json_utils import strict_json_dumps, strict_json_loads
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_strict_json_loads_rejects_non_finite_numbers(token: str) -> None:
    with pytest.raises(ValueError, match="non-finite"):
        strict_json_loads('{"value": ' + token + "}")


def test_strict_json_dumps_rejects_non_finite_numbers() -> None:
    with pytest.raises(ValueError):
        strict_json_dumps({"value": math.nan})


def test_jsonl_io_rejects_non_finite_numbers(tmp_path: Path) -> None:
    path = tmp_path / "rows.jsonl"
    path.write_text('{"value": NaN}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSONL"):
        read_jsonl(path)
    with pytest.raises(ValueError):
        write_jsonl(path, [{"value": math.inf}])
