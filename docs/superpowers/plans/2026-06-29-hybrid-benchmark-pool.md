# Hybrid Benchmark Pool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build `/Users/glenxin/Desktop/Nanobot/hybrid_benchmark` as a public-parity benchmark pool framework with canonical schema, source adapters, validation, merge, summary, private telecom ingest-only behavior, Nanobot-first runner, and basic evaluator.

**Architecture:** Use a small Python stdlib package under `hybrid_benchmark/`. Source-specific adapters normalize raw public/private rows into one canonical task schema; source-agnostic modules validate, merge, summarize, run Nanobot, and evaluate result JSONL. Private telecom support is ingest-only and never reads raw telecom Excel tables.

**Tech Stack:** Python 3.11+ stdlib, JSON/JSONL, JSON-as-YAML source registry, pytest, existing local `nanobot` CLI.

---

## File Structure

- Create `hybrid_benchmark/__init__.py`: package marker and version.
- Create `hybrid_benchmark/models.py`: constants, dataclasses, enums, skip-note string.
- Create `hybrid_benchmark/io_utils.py`: JSONL read/write and path helpers.
- Create `hybrid_benchmark/validation.py`: canonical task validation and merge checks.
- Create `hybrid_benchmark/registry.py`: load JSON-as-YAML source registry.
- Create `hybrid_benchmark/summary.py`: Markdown summary rendering.
- Create `hybrid_benchmark/evaluator.py`: source-agnostic MVP scoring helpers.
- Create `hybrid_benchmark/runner.py`: Nanobot prompt building and subprocess runner.
- Create `hybrid_benchmark/adapters/`: adapter package.
- Create `hybrid_benchmark/adapters/base.py`: adapter result dataclass and protocol.
- Create `hybrid_benchmark/adapters/private_telecom_adapter.py`: ingest-only private adapter.
- Create `hybrid_benchmark/adapters/public_jsonl_adapter.py`: reusable public JSONL normalizer.
- Create `hybrid_benchmark/adapters/ts_skill_adapter.py`: TS-Skill adapter wrapper.
- Create `hybrid_benchmark/adapters/timeseries_exam_adapter.py`: TimeSeriesExam adapter wrapper.
- Create `hybrid_benchmark/adapters/tablebench_adapter.py`: TableBench adapter wrapper.
- Create `hybrid_benchmark/adapters/bird_interact_adapter.py`: BIRD-INTERACT adapter wrapper.
- Create `hybrid_benchmark/adapters/exathlon_adapter.py`: Exathlon adapter wrapper.
- Create `hybrid_benchmark/adapters/petshop_adapter.py`: PetShop adapter wrapper.
- Create `hybrid_benchmark/scripts/__init__.py`: script package marker.
- Create `hybrid_benchmark/scripts/build_pool.py`: adapter orchestration, validation, merge, summary.
- Create `hybrid_benchmark/scripts/run_nanobot_pool.py`: CLI wrapper for Nanobot runner.
- Create `hybrid_benchmark/scripts/evaluate_results.py`: CLI wrapper for evaluator.
- Create `hybrid_benchmark/configs/source_registry.yaml`: JSON syntax inside `.yaml` extension for stdlib parsing.
- Create `hybrid_benchmark/schemas/canonical_task_schema.json`: machine-readable canonical schema.
- Create `hybrid_benchmark/schemas/canonical_result_schema.json`: machine-readable result schema.
- Create `hybrid_benchmark/README.md`: usage and non-goals.
- Create `tests/hybrid_benchmark/`: pytest suite and tiny fixtures.

## Task 1: Canonical Models And Validation

**Files:**
- Create: `hybrid_benchmark/__init__.py`
- Create: `hybrid_benchmark/models.py`
- Create: `hybrid_benchmark/validation.py`
- Create: `tests/hybrid_benchmark/test_validation.py`

- [ ] **Step 1: Write failing validation tests**

Add `tests/hybrid_benchmark/test_validation.py`:

```python
from __future__ import annotations

from pathlib import Path

import pytest

from hybrid_benchmark.validation import merge_tasks, validate_task


def canonical_task(tmp_path: Path) -> dict:
    data_file = tmp_path / "input.csv"
    data_file.write_text("ts,value\n2026-01-01,1\n", encoding="utf-8")
    return {
        "task_id": "ts_skill:demo:001",
        "source": "ts_skill",
        "source_item_id": "001",
        "split": "test",
        "track": "controlled_ts_skill",
        "question": "What is the value?",
        "input_files": [str(data_file)],
        "input_context": {"table": "input.csv"},
        "gold_answer": {"value": 1},
        "gold_evidence": [{"file": str(data_file), "row": 2}],
        "gold_program": None,
        "skill_tags": ["SK1"],
        "failure_modes": ["F2_temporal_collapse"],
        "metrics": ["exact_match"],
        "answer_contract": "numeric",
        "validation": {"numeric_tolerance": 0.001},
        "provenance": {"source_path": "fixture", "license_note": "fixture"},
    }


def test_validate_accepts_canonical_task(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    errors = validate_task(task, base_dir=tmp_path)
    assert errors == []


def test_validate_rejects_unknown_track(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["track"] = "unknown_track"
    errors = validate_task(task, base_dir=tmp_path)
    assert "track must be one of" in errors[0]


def test_validate_rejects_missing_input_file(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    task["input_files"] = [str(tmp_path / "missing.csv")]
    errors = validate_task(task, base_dir=tmp_path)
    assert "input file does not exist" in errors[0]


def test_merge_rejects_duplicate_task_id(tmp_path: Path) -> None:
    task = canonical_task(tmp_path)
    with pytest.raises(ValueError, match="duplicate task_id"):
        merge_tasks([[task], [dict(task)]])
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_validation.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'hybrid_benchmark'`.

- [ ] **Step 3: Implement canonical models**

Add `hybrid_benchmark/__init__.py`:

```python
"""Hybrid public/private benchmark pool tools."""

__version__ = "0.1.0"
```

Add `hybrid_benchmark/models.py`:

```python
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


PRIVATE_TELECOM_WAITING_NOTE = (
    "private_telecom benchmark not available yet; "
    "waiting for telecom_profiler + program-first generator."
)

TRACKS = {
    "controlled_ts_skill",
    "ts_exam",
    "table_protocol",
    "interactive_db",
    "industrial_diagnosis",
    "private_telecom",
}

ANSWER_CONTRACTS = {
    "free_form",
    "numeric",
    "sql",
    "interval",
    "ranked_list",
    "raw_json",
}

REQUIRED_TASK_FIELDS = {
    "task_id",
    "source",
    "source_item_id",
    "split",
    "track",
    "question",
    "input_files",
    "input_context",
    "gold_answer",
    "gold_evidence",
    "gold_program",
    "skill_tags",
    "failure_modes",
    "metrics",
    "answer_contract",
    "validation",
    "provenance",
}


@dataclass(frozen=True)
class AdapterResult:
    source: str
    tasks: list[dict[str, Any]] = field(default_factory=list)
    skipped: bool = False
    skip_reason: str | None = None
    canonical_path: Path | None = None
```

- [ ] **Step 4: Implement validation and merge**

Add `hybrid_benchmark/validation.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import ANSWER_CONTRACTS, REQUIRED_TASK_FIELDS, TRACKS


def validate_task(task: dict[str, Any], base_dir: Path | None = None) -> list[str]:
    errors: list[str] = []
    missing = sorted(REQUIRED_TASK_FIELDS - set(task))
    if missing:
        errors.append(f"missing required fields: {', '.join(missing)}")
        return errors

    if task["track"] not in TRACKS:
        errors.append(f"track must be one of {sorted(TRACKS)}, got {task['track']!r}")
    if task["answer_contract"] not in ANSWER_CONTRACTS:
        errors.append(
            f"answer_contract must be one of {sorted(ANSWER_CONTRACTS)}, "
            f"got {task['answer_contract']!r}"
        )
    if not isinstance(task["input_files"], list):
        errors.append("input_files must be a list")
    else:
        for raw_path in task["input_files"]:
            candidate = Path(raw_path)
            if not candidate.is_absolute() and base_dir is not None:
                candidate = base_dir / candidate
            if not candidate.exists():
                errors.append(f"input file does not exist: {raw_path}")
    if not isinstance(task["skill_tags"], list):
        errors.append("skill_tags must be a list")
    if not isinstance(task["failure_modes"], list):
        errors.append("failure_modes must be a list")
    if not isinstance(task["metrics"], list):
        errors.append("metrics must be a list")
    if not isinstance(task["validation"], dict):
        errors.append("validation must be an object")
    if not isinstance(task["provenance"], dict):
        errors.append("provenance must be an object")
    return errors


def validate_tasks(tasks: list[dict[str, Any]], base_dir: Path | None = None) -> dict[str, list[str]]:
    failures: dict[str, list[str]] = {}
    for index, task in enumerate(tasks, start=1):
        task_id = str(task.get("task_id", f"row-{index}"))
        errors = validate_task(task, base_dir=base_dir)
        if errors:
            failures[task_id] = errors
    return failures


def merge_tasks(task_groups: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in task_groups:
        for task in group:
            task_id = task["task_id"]
            if task_id in seen:
                raise ValueError(f"duplicate task_id: {task_id}")
            seen.add(task_id)
            merged.append(task)
    return merged
```

- [ ] **Step 5: Run validation tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_validation.py -v
```

Expected: PASS all 4 tests.

- [ ] **Step 6: Commit Task 1**

```bash
git add hybrid_benchmark/__init__.py hybrid_benchmark/models.py hybrid_benchmark/validation.py tests/hybrid_benchmark/test_validation.py
git commit -m "feat: add benchmark task validation"
```

## Task 2: JSONL IO And Source Registry

**Files:**
- Create: `hybrid_benchmark/io_utils.py`
- Create: `hybrid_benchmark/registry.py`
- Create: `hybrid_benchmark/configs/source_registry.yaml`
- Create: `tests/hybrid_benchmark/test_registry.py`

- [ ] **Step 1: Write failing IO and registry tests**

Add `tests/hybrid_benchmark/test_registry.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_registry.py -v
```

Expected: FAIL with missing `hybrid_benchmark.io_utils` or `hybrid_benchmark.registry`.

- [ ] **Step 3: Implement JSONL helpers**

Add `hybrid_benchmark/io_utils.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rows.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number}: invalid JSONL: {exc}") from exc
    return rows


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def resolve_under(root: Path, raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    return root / candidate
```

- [ ] **Step 4: Implement registry loader**

Add `hybrid_benchmark/registry.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_registry(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path} must use JSON syntax even though the file extension is .yaml"
        ) from exc
    if not isinstance(loaded, dict) or not isinstance(loaded.get("sources"), dict):
        raise ValueError(f"{path} must contain an object with a sources object")
    return loaded
```

- [ ] **Step 5: Add default source registry**

Add `hybrid_benchmark/configs/source_registry.yaml`:

```json
{
  "sources": {
    "ts_skill": {
      "enabled": true,
      "raw_path": "data/raw/ts_skill",
      "split": "test",
      "sample_limit": null,
      "license_note": "Use the dataset license and version from the local source bundle."
    },
    "timeseries_exam": {
      "enabled": true,
      "raw_path": "data/raw/timeseries_exam",
      "split": "test",
      "sample_limit": null,
      "license_note": "Use the dataset license and version from the local source bundle."
    },
    "tablebench": {
      "enabled": true,
      "raw_path": "data/raw/tablebench",
      "split": "test",
      "sample_limit": null,
      "license_note": "Use the dataset license and version from the local source bundle."
    },
    "bird_interact": {
      "enabled": true,
      "raw_path": "data/raw/bird_interact_mini",
      "split": "mini",
      "sample_limit": null,
      "license_note": "Use the BIRD-INTERACT Mini/Lite license and version from the local source bundle."
    },
    "exathlon": {
      "enabled": true,
      "raw_path": "data/raw/exathlon",
      "split": "test",
      "sample_limit": null,
      "license_note": "Use the dataset license and version from the local source bundle."
    },
    "petshop": {
      "enabled": true,
      "raw_path": "data/raw/petshop",
      "split": "test",
      "sample_limit": null,
      "license_note": "Use the dataset license and version from the local source bundle."
    },
    "private_telecom": {
      "enabled": true,
      "raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl",
      "split": "custom",
      "sample_limit": null,
      "license_note": "Private telecom benchmark generated by upstream telecom generator."
    }
  }
}
```

- [ ] **Step 6: Run registry tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_registry.py -v
```

Expected: PASS both tests.

- [ ] **Step 7: Commit Task 2**

```bash
git add hybrid_benchmark/io_utils.py hybrid_benchmark/registry.py hybrid_benchmark/configs/source_registry.yaml tests/hybrid_benchmark/test_registry.py
git commit -m "feat: add benchmark registry and jsonl io"
```

## Task 3: Summary Rendering

**Files:**
- Create: `hybrid_benchmark/summary.py`
- Create: `tests/hybrid_benchmark/test_summary.py`

- [ ] **Step 1: Write failing summary tests**

Add `tests/hybrid_benchmark/test_summary.py`:

```python
from __future__ import annotations

from hybrid_benchmark.models import PRIVATE_TELECOM_WAITING_NOTE
from hybrid_benchmark.summary import build_summary_markdown


def test_summary_includes_counts_and_private_waiting_note() -> None:
    markdown = build_summary_markdown(
        source_counts={"ts_skill": 1},
        skipped_sources={"private_telecom": PRIVATE_TELECOM_WAITING_NOTE},
        tasks=[
            {
                "task_id": "ts_skill:001",
                "source": "ts_skill",
                "track": "controlled_ts_skill",
                "skill_tags": ["SK1"],
                "failure_modes": ["F2_temporal_collapse"],
                "answer_contract": "numeric",
                "validation": {},
            }
        ],
        canonical_paths={"ts_skill": "data/canonical/ts_skill.jsonl"},
        pool_path="data/pool/benchmark_pool.jsonl",
    )
    assert "| ts_skill | 1 |" in markdown
    assert PRIVATE_TELECOM_WAITING_NOTE in markdown
    assert "| controlled_ts_skill | 1 |" in markdown
    assert "| SK1 | 1 |" in markdown
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_summary.py -v
```

Expected: FAIL with missing `hybrid_benchmark.summary`.

- [ ] **Step 3: Implement summary renderer**

Add `hybrid_benchmark/summary.py`:

```python
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any


def _table(title: str, rows: list[tuple[str, int]]) -> list[str]:
    lines = [f"## {title}", "", "| name | count |", "|---|---:|"]
    if rows:
        for name, count in rows:
            lines.append(f"| {name} | {count} |")
    else:
        lines.append("| none | 0 |")
    lines.append("")
    return lines


def build_summary_markdown(
    *,
    source_counts: dict[str, int],
    skipped_sources: dict[str, str],
    tasks: list[dict[str, Any]],
    canonical_paths: dict[str, str],
    pool_path: str,
) -> str:
    track_counts = Counter(task["track"] for task in tasks)
    skill_counts = Counter(tag for task in tasks for tag in task.get("skill_tags", []))
    failure_counts = Counter(mode for task in tasks for mode in task.get("failure_modes", []))
    contract_counts = Counter(task["answer_contract"] for task in tasks)
    external_pending = sum(
        1 for task in tasks if task.get("validation", {}).get("external_evaluator_pending") is True
    )

    lines = [
        "# Benchmark Pool Summary",
        "",
        f"- build_timestamp_utc: `{datetime.now(timezone.utc).isoformat()}`",
        f"- total_tasks: `{len(tasks)}`",
        f"- merged_pool: `{pool_path}`",
        f"- external_evaluator_pending: `{external_pending}`",
        "",
    ]
    lines.extend(_table("Source Counts", sorted(source_counts.items())))
    if skipped_sources:
        lines.extend(["## Skipped Sources", ""])
        for source, reason in sorted(skipped_sources.items()):
            lines.append(f"- `{source}`: {reason}")
        lines.append("")
    lines.extend(_table("Track Counts", sorted(track_counts.items())))
    lines.extend(_table("Skill Tag Coverage", sorted(skill_counts.items())))
    lines.extend(_table("Failure Mode Coverage", sorted(failure_counts.items())))
    lines.extend(_table("Answer Contract Counts", sorted(contract_counts.items())))
    lines.extend(["## Canonical Files", ""])
    for source, path in sorted(canonical_paths.items()):
        lines.append(f"- `{source}`: `{path}`")
    lines.append("")
    return "\n".join(lines)
```

- [ ] **Step 4: Run summary test**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_summary.py -v
```

Expected: PASS.

- [ ] **Step 5: Commit Task 3**

```bash
git add hybrid_benchmark/summary.py tests/hybrid_benchmark/test_summary.py
git commit -m "feat: add benchmark pool summary renderer"
```

## Task 4: Private Telecom Ingest-Only Adapter

**Files:**
- Create: `hybrid_benchmark/adapters/__init__.py`
- Create: `hybrid_benchmark/adapters/base.py`
- Create: `hybrid_benchmark/adapters/private_telecom_adapter.py`
- Create: `tests/hybrid_benchmark/test_private_telecom_adapter.py`

- [ ] **Step 1: Write failing private adapter tests**

Add `tests/hybrid_benchmark/test_private_telecom_adapter.py`:

```python
from __future__ import annotations

from pathlib import Path

from hybrid_benchmark.adapters.private_telecom_adapter import PrivateTelecomAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.models import PRIVATE_TELECOM_WAITING_NOTE


def private_task() -> dict:
    return {
        "task_id": "private_telecom:001",
        "source": "private_telecom",
        "source_item_id": "001",
        "split": "custom",
        "track": "private_telecom",
        "question": "Which city has the largest month-over-month change?",
        "input_files": [],
        "input_context": {"source": "upstream_generator"},
        "gold_answer": {"city": "成都"},
        "gold_evidence": [],
        "gold_program": {"ops": ["upstream_generated"]},
        "skill_tags": ["schema_grounding"],
        "failure_modes": ["F18_denominator_error"],
        "metrics": ["exact_match"],
        "answer_contract": "free_form",
        "validation": {},
        "provenance": {"source_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    }


def test_missing_private_file_skips_gracefully(tmp_path: Path) -> None:
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_private_file_is_loaded(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    write_jsonl(raw_path, [private_task()])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is False
    assert result.tasks[0]["task_id"] == "private_telecom:001"
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_private_telecom_adapter.py -v
```

Expected: FAIL with missing adapter module.

- [ ] **Step 3: Implement adapter package base**

Add `hybrid_benchmark/adapters/__init__.py`:

```python
"""Dataset adapters for the hybrid benchmark pool."""
```

Add `hybrid_benchmark/adapters/base.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from hybrid_benchmark.models import AdapterResult


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


class BenchmarkAdapter(Protocol):
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        ...
```

- [ ] **Step 4: Implement private telecom adapter**

Add `hybrid_benchmark/adapters/private_telecom_adapter.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import AdapterResult, PRIVATE_TELECOM_WAITING_NOTE


class PrivateTelecomAdapter:
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config["raw_path"]))
        if not raw_path.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=PRIVATE_TELECOM_WAITING_NOTE,
            )
        rows = read_jsonl(raw_path)
        return AdapterResult(source=source_name, tasks=rows, skipped=False)
```

- [ ] **Step 5: Run private adapter tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_private_telecom_adapter.py -v
```

Expected: PASS both tests.

- [ ] **Step 6: Commit Task 4**

```bash
git add hybrid_benchmark/adapters tests/hybrid_benchmark/test_private_telecom_adapter.py
git commit -m "feat: add private telecom benchmark ingest adapter"
```

## Task 5: Public JSONL Adapters

**Files:**
- Create: `hybrid_benchmark/adapters/public_jsonl_adapter.py`
- Create: `hybrid_benchmark/adapters/ts_skill_adapter.py`
- Create: `hybrid_benchmark/adapters/timeseries_exam_adapter.py`
- Create: `hybrid_benchmark/adapters/tablebench_adapter.py`
- Create: `hybrid_benchmark/adapters/bird_interact_adapter.py`
- Create: `hybrid_benchmark/adapters/exathlon_adapter.py`
- Create: `hybrid_benchmark/adapters/petshop_adapter.py`
- Create: `tests/hybrid_benchmark/test_public_adapters.py`

- [ ] **Step 1: Write failing public adapter tests**

Add `tests/hybrid_benchmark/test_public_adapters.py`:

```python
from __future__ import annotations

from pathlib import Path

from hybrid_benchmark.adapters.bird_interact_adapter import BirdInteractAdapter
from hybrid_benchmark.adapters.exathlon_adapter import ExathlonAdapter
from hybrid_benchmark.adapters.petshop_adapter import PetShopAdapter
from hybrid_benchmark.adapters.tablebench_adapter import TableBenchAdapter
from hybrid_benchmark.adapters.timeseries_exam_adapter import TimeSeriesExamAdapter
from hybrid_benchmark.adapters.ts_skill_adapter import TsSkillAdapter
from hybrid_benchmark.io_utils import write_jsonl


def write_source(root: Path, source: str, row: dict) -> dict:
    raw_dir = root / f"data/raw/{source}"
    write_jsonl(raw_dir / "tasks.jsonl", [row])
    return {"raw_path": f"data/raw/{source}", "split": "test", "license_note": "fixture"}


def test_ts_skill_adapter_preserves_skill_label(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "ts_skill",
        {
            "id": "001",
            "question": "Find the cross-window change.",
            "answer": "increase",
            "skill": "SK3",
            "evidence": [{"window": "2026-01"}],
        },
    )
    result = TsSkillAdapter().load(root=tmp_path, source_name="ts_skill", config=config)
    assert result.tasks[0]["track"] == "controlled_ts_skill"
    assert result.tasks[0]["skill_tags"] == ["SK3"]


def test_timeseries_exam_adapter_maps_category(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "timeseries_exam",
        {"id": "001", "question": "Is this causal?", "answer": "no", "category": "causality"},
    )
    result = TimeSeriesExamAdapter().load(root=tmp_path, source_name="timeseries_exam", config=config)
    assert result.tasks[0]["track"] == "ts_exam"
    assert "causality" in result.tasks[0]["skill_tags"]


def test_tablebench_adapter_marks_table_protocol(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "tablebench",
        {"id": "001", "question": "Compute total.", "answer": "3", "category": "numerical_reasoning"},
    )
    result = TableBenchAdapter().load(root=tmp_path, source_name="tablebench", config=config)
    assert result.tasks[0]["track"] == "table_protocol"


def test_bird_interact_adapter_marks_external_evaluator(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "bird_interact",
        {"id": "001", "question": "Find customers.", "gold_sql": "select 1", "db_path": "demo.sqlite"},
    )
    result = BirdInteractAdapter().load(root=tmp_path, source_name="bird_interact", config=config)
    assert result.tasks[0]["track"] == "interactive_db"
    assert result.tasks[0]["validation"]["external_evaluator_pending"] is True


def test_exathlon_adapter_uses_interval_contract(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "exathlon",
        {"id": "001", "question": "Find incident window.", "answer": "09:00-09:05", "root_cause_window": ["09:00", "09:05"]},
    )
    result = ExathlonAdapter().load(root=tmp_path, source_name="exathlon", config=config)
    assert result.tasks[0]["answer_contract"] == "interval"


def test_petshop_adapter_uses_ranked_list_contract(tmp_path: Path) -> None:
    config = write_source(
        tmp_path,
        "petshop",
        {"id": "001", "question": "Rank drivers.", "answer": ["checkout", "db"], "driver_ranking": ["checkout", "db"]},
    )
    result = PetShopAdapter().load(root=tmp_path, source_name="petshop", config=config)
    assert result.tasks[0]["answer_contract"] == "ranked_list"
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_public_adapters.py -v
```

Expected: FAIL with missing public adapter modules.

- [ ] **Step 3: Implement reusable public JSONL adapter**

Add `hybrid_benchmark/adapters/public_jsonl_adapter.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from hybrid_benchmark.io_utils import read_jsonl, resolve_under
from hybrid_benchmark.models import AdapterResult


class PublicJsonlAdapter:
    def __init__(
        self,
        *,
        track: str,
        default_answer_contract: str,
        default_metrics: list[str],
        default_failure_modes: list[str],
        external_evaluator_pending: bool = False,
    ) -> None:
        self.track = track
        self.default_answer_contract = default_answer_contract
        self.default_metrics = default_metrics
        self.default_failure_modes = default_failure_modes
        self.external_evaluator_pending = external_evaluator_pending

    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        raw_path = resolve_under(root, str(config["raw_path"]))
        if not raw_path.exists():
            return AdapterResult(
                source=source_name,
                tasks=[],
                skipped=True,
                skip_reason=f"source path not found: {raw_path}",
            )
        source_file = raw_path if raw_path.is_file() else raw_path / "tasks.jsonl"
        rows = read_jsonl(source_file)
        sample_limit = config.get("sample_limit")
        if isinstance(sample_limit, int):
            rows = rows[:sample_limit]
        tasks = [
            self._normalize_row(row, source_name=source_name, config=config, index=index)
            for index, row in enumerate(rows, start=1)
        ]
        return AdapterResult(source=source_name, tasks=tasks, skipped=False)

    def _normalize_row(
        self,
        row: dict[str, Any],
        *,
        source_name: str,
        config: dict[str, Any],
        index: int,
    ) -> dict[str, Any]:
        source_item_id = str(row.get("id") or row.get("source_item_id") or index)
        skill_tags = _as_list(row.get("skill_tags") or row.get("skills"))
        single_skill = row.get("skill") or row.get("category") or row.get("template")
        if single_skill and single_skill not in skill_tags:
            skill_tags = [*skill_tags, str(single_skill)]
        validation = dict(row.get("validation") or {})
        if self.external_evaluator_pending:
            validation["external_evaluator_pending"] = True
        return {
            "task_id": f"{source_name}:{source_item_id}",
            "source": source_name,
            "source_item_id": source_item_id,
            "split": str(config.get("split", row.get("split", "test"))),
            "track": self.track,
            "question": str(row.get("question") or row.get("prompt") or row.get("goal") or ""),
            "input_files": [str(path) for path in _as_list(row.get("input_files"))],
            "input_context": dict(row.get("input_context") or {"raw": row.get("context", {})}),
            "gold_answer": row.get("gold_answer", row.get("answer", row.get("gold_sql"))),
            "gold_evidence": _as_list(row.get("gold_evidence", row.get("evidence"))),
            "gold_program": row.get("gold_program", row.get("program", row.get("gold_sql"))),
            "skill_tags": [str(tag) for tag in skill_tags],
            "failure_modes": list(row.get("failure_modes") or self.default_failure_modes),
            "metrics": list(row.get("metrics") or self.default_metrics),
            "answer_contract": str(row.get("answer_contract") or self.default_answer_contract),
            "validation": validation,
            "provenance": {
                "source_path": str(config["raw_path"]),
                "license_note": str(config.get("license_note", "")),
                "original_row": row,
            },
        }
```

- [ ] **Step 4: Implement source wrapper adapters**

Add `hybrid_benchmark/adapters/ts_skill_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TsSkillAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="controlled_ts_skill",
            default_answer_contract="free_form",
            default_metrics=["skill_accuracy"],
            default_failure_modes=["F2_temporal_collapse"],
        )
```

Add `hybrid_benchmark/adapters/timeseries_exam_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TimeSeriesExamAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="ts_exam",
            default_answer_contract="free_form",
            default_metrics=["category_accuracy"],
            default_failure_modes=["F10_causal_overclaim"],
        )
```

Add `hybrid_benchmark/adapters/tablebench_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class TableBenchAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="table_protocol",
            default_answer_contract="free_form",
            default_metrics=["exact_match"],
            default_failure_modes=["F1_table_misunderstanding"],
        )
```

Add `hybrid_benchmark/adapters/bird_interact_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class BirdInteractAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="interactive_db",
            default_answer_contract="sql",
            default_metrics=["execution_accuracy"],
            default_failure_modes=["F16_multi_file_join_failure"],
            external_evaluator_pending=True,
        )
```

Add `hybrid_benchmark/adapters/exathlon_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class ExathlonAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="industrial_diagnosis",
            default_answer_contract="interval",
            default_metrics=["boundary_iou"],
            default_failure_modes=["F24_long_horizon_truncation"],
        )
```

Add `hybrid_benchmark/adapters/petshop_adapter.py`:

```python
from __future__ import annotations

from .public_jsonl_adapter import PublicJsonlAdapter


class PetShopAdapter(PublicJsonlAdapter):
    def __init__(self) -> None:
        super().__init__(
            track="industrial_diagnosis",
            default_answer_contract="ranked_list",
            default_metrics=["topk_driver_accuracy"],
            default_failure_modes=["F10_causal_overclaim"],
        )
```

- [ ] **Step 5: Run public adapter tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_public_adapters.py -v
```

Expected: PASS all 6 tests.

- [ ] **Step 6: Commit Task 5**

```bash
git add hybrid_benchmark/adapters tests/hybrid_benchmark/test_public_adapters.py
git commit -m "feat: add public benchmark jsonl adapters"
```

## Task 6: Build Pool Script, Schemas, And End-To-End Summary

**Files:**
- Create: `hybrid_benchmark/scripts/__init__.py`
- Create: `hybrid_benchmark/scripts/build_pool.py`
- Create: `hybrid_benchmark/schemas/canonical_task_schema.json`
- Create: `hybrid_benchmark/schemas/canonical_result_schema.json`
- Create: `tests/hybrid_benchmark/test_build_pool.py`

- [ ] **Step 1: Write failing build pool test**

Add `tests/hybrid_benchmark/test_build_pool.py`:

```python
from __future__ import annotations

import json
from pathlib import Path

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
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_build_pool.py -v
```

Expected: FAIL with missing `hybrid_benchmark.scripts.build_pool`.

- [ ] **Step 3: Implement build script**

Add `hybrid_benchmark/scripts/__init__.py`:

```python
"""Command modules for hybrid_benchmark."""
```

Add `hybrid_benchmark/scripts/build_pool.py`:

```python
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from hybrid_benchmark.adapters.bird_interact_adapter import BirdInteractAdapter
from hybrid_benchmark.adapters.exathlon_adapter import ExathlonAdapter
from hybrid_benchmark.adapters.petshop_adapter import PetShopAdapter
from hybrid_benchmark.adapters.private_telecom_adapter import PrivateTelecomAdapter
from hybrid_benchmark.adapters.tablebench_adapter import TableBenchAdapter
from hybrid_benchmark.adapters.timeseries_exam_adapter import TimeSeriesExamAdapter
from hybrid_benchmark.adapters.ts_skill_adapter import TsSkillAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.models import AdapterResult
from hybrid_benchmark.registry import load_registry
from hybrid_benchmark.summary import build_summary_markdown
from hybrid_benchmark.validation import merge_tasks, validate_tasks


ADAPTERS = {
    "ts_skill": TsSkillAdapter,
    "timeseries_exam": TimeSeriesExamAdapter,
    "tablebench": TableBenchAdapter,
    "bird_interact": BirdInteractAdapter,
    "exathlon": ExathlonAdapter,
    "petshop": PetShopAdapter,
    "private_telecom": PrivateTelecomAdapter,
}


def build_pool(*, root: Path, registry_path: Path, strict_sources: bool = False) -> dict[str, Any]:
    registry = load_registry(registry_path)
    adapter_results: list[AdapterResult] = []
    skipped_sources: dict[str, str] = {}
    canonical_paths: dict[str, str] = {}
    groups: list[list[dict[str, Any]]] = []

    for source_name, config in registry["sources"].items():
        if not config.get("enabled", False):
            continue
        adapter_cls = ADAPTERS.get(source_name)
        if adapter_cls is None:
            skipped_sources[source_name] = "no adapter registered"
            continue
        result = adapter_cls().load(root=root, source_name=source_name, config=config)
        adapter_results.append(result)
        if result.skipped:
            skipped_sources[source_name] = result.skip_reason or "skipped"
            if strict_sources and source_name != "private_telecom":
                raise FileNotFoundError(f"{source_name}: {skipped_sources[source_name]}")
            continue
        failures = validate_tasks(result.tasks, base_dir=root)
        if failures:
            raise ValueError(json.dumps(failures, ensure_ascii=False, indent=2))
        canonical_path = root / f"data/canonical/{source_name}.jsonl"
        write_jsonl(canonical_path, result.tasks)
        canonical_paths[source_name] = str(canonical_path.relative_to(root))
        groups.append(result.tasks)

    merged = merge_tasks(groups)
    pool_path = root / "data/pool/benchmark_pool.jsonl"
    write_jsonl(pool_path, merged)
    summary = build_summary_markdown(
        source_counts={result.source: len(result.tasks) for result in adapter_results if not result.skipped},
        skipped_sources=skipped_sources,
        tasks=merged,
        canonical_paths=canonical_paths,
        pool_path=str(pool_path.relative_to(root)),
    )
    summary_path = root / "outputs/benchmark_pool_summary.md"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(summary, encoding="utf-8")
    validation_report_path = root / "outputs/validation_report.json"
    validation_report_path.write_text(
        json.dumps({"total_tasks": len(merged), "skipped_sources": skipped_sources}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return {
        "total_tasks": len(merged),
        "pool_path": str(pool_path),
        "summary_path": str(summary_path),
        "skipped_sources": skipped_sources,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--registry",
        type=Path,
        default=Path("hybrid_benchmark/configs/source_registry.yaml"),
    )
    parser.add_argument("--strict-sources", action="store_true")
    args = parser.parse_args()
    result = build_pool(root=args.root.resolve(), registry_path=(args.root / args.registry).resolve(), strict_sources=args.strict_sources)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Add machine-readable schema files**

Add `hybrid_benchmark/schemas/canonical_task_schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Hybrid Benchmark Canonical Task",
  "type": "object",
  "required": [
    "task_id",
    "source",
    "source_item_id",
    "split",
    "track",
    "question",
    "input_files",
    "input_context",
    "gold_answer",
    "gold_evidence",
    "gold_program",
    "skill_tags",
    "failure_modes",
    "metrics",
    "answer_contract",
    "validation",
    "provenance"
  ],
  "properties": {
    "task_id": {"type": "string"},
    "source": {"type": "string"},
    "source_item_id": {"type": "string"},
    "split": {"type": "string"},
    "track": {
      "type": "string",
      "enum": ["controlled_ts_skill", "ts_exam", "table_protocol", "interactive_db", "industrial_diagnosis", "private_telecom"]
    },
    "question": {"type": "string"},
    "input_files": {"type": "array", "items": {"type": "string"}},
    "input_context": {"type": "object"},
    "gold_answer": {},
    "gold_evidence": {"type": "array"},
    "gold_program": {},
    "skill_tags": {"type": "array", "items": {"type": "string"}},
    "failure_modes": {"type": "array", "items": {"type": "string"}},
    "metrics": {"type": "array", "items": {"type": "string"}},
    "answer_contract": {
      "type": "string",
      "enum": ["free_form", "numeric", "sql", "interval", "ranked_list", "raw_json"]
    },
    "validation": {"type": "object"},
    "provenance": {"type": "object"}
  },
  "additionalProperties": true
}
```

Add `hybrid_benchmark/schemas/canonical_result_schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Hybrid Benchmark Runner Result",
  "type": "object",
  "required": ["task_id", "source", "track", "returncode", "duration_s", "stdout", "stderr", "runner_backend"],
  "properties": {
    "task_id": {"type": "string"},
    "source": {"type": "string"},
    "track": {"type": "string"},
    "returncode": {"type": "integer"},
    "duration_s": {"type": "number"},
    "stdout": {"type": "string"},
    "stderr": {"type": "string"},
    "runner_backend": {"type": "string"},
    "prompt_metadata": {"type": "object"}
  },
  "additionalProperties": true
}
```

- [ ] **Step 5: Run build pool test**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_build_pool.py -v
```

Expected: PASS.

- [ ] **Step 6: Run all current hybrid tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark -v
```

Expected: PASS.

- [ ] **Step 7: Commit Task 6**

```bash
git add hybrid_benchmark/scripts hybrid_benchmark/schemas tests/hybrid_benchmark/test_build_pool.py
git commit -m "feat: build and summarize hybrid benchmark pool"
```

## Task 7: Nanobot-First Runner

**Files:**
- Create: `hybrid_benchmark/runner.py`
- Create: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Create: `tests/hybrid_benchmark/test_runner.py`

- [ ] **Step 1: Write failing runner tests**

Add `tests/hybrid_benchmark/test_runner.py`:

```python
from __future__ import annotations

import subprocess
from pathlib import Path

from hybrid_benchmark.runner import build_prompt, run_task_with_nanobot


def task(tmp_path: Path) -> dict:
    input_file = tmp_path / "input.csv"
    input_file.write_text("x,y\n1,2\n", encoding="utf-8")
    return {
        "task_id": "ts_skill:001",
        "source": "ts_skill",
        "track": "controlled_ts_skill",
        "question": "What is y?",
        "input_files": [str(input_file)],
        "input_context": {"note": "fixture"},
        "answer_contract": "numeric",
    }


def test_build_prompt_mentions_contract_and_paths(tmp_path: Path) -> None:
    prompt = build_prompt(task(tmp_path), exposed_input_paths=[Path("workspace/input.csv")])
    assert "Answer contract: numeric" in prompt
    assert "workspace/input.csv" in prompt


def test_run_task_with_nanobot_uses_subprocess(monkeypatch, tmp_path: Path) -> None:
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args=args[0], returncode=0, stdout="OK", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    result = run_task_with_nanobot(
        task=task(tmp_path),
        config_path=tmp_path / "config.json",
        workspace=tmp_path / "workspace",
        timeout_s=10,
    )
    assert result["returncode"] == 0
    assert result["stdout"] == "OK"
    assert result["runner_backend"] == "nanobot"
    assert calls[0][0][0][0:3] == ["nanobot", "agent", "--config"]
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_runner.py -v
```

Expected: FAIL with missing `hybrid_benchmark.runner`.

- [ ] **Step 3: Implement runner core**

Add `hybrid_benchmark/runner.py`:

```python
from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


def expose_inputs(task: dict[str, Any], workspace: Path) -> list[Path]:
    input_dir = workspace / "benchmark_input" / task["task_id"].replace(":", "_")
    input_dir.mkdir(parents=True, exist_ok=True)
    exposed: list[Path] = []
    for raw in task.get("input_files", []):
        source = Path(raw)
        target = input_dir / source.name
        shutil.copyfile(source, target)
        exposed.append(target)
    return exposed


def build_prompt(task: dict[str, Any], exposed_input_paths: list[Path]) -> str:
    lines = [
        "You are running a hybrid benchmark task.",
        f"Task id: {task['task_id']}",
        f"Source: {task['source']}",
        f"Track: {task['track']}",
        f"Answer contract: {task['answer_contract']}",
        "Use the exposed input files as evidence. Do not invent missing data.",
        "Input files:",
    ]
    if exposed_input_paths:
        lines.extend(f"- {path}" for path in exposed_input_paths)
    else:
        lines.append("- none")
    lines.extend(
        [
            "Input context:",
            str(task.get("input_context", {})),
            "Question:",
            str(task["question"]),
        ]
    )
    return "\n".join(lines)


def run_task_with_nanobot(
    *,
    task: dict[str, Any],
    config_path: Path,
    workspace: Path,
    timeout_s: int,
) -> dict[str, Any]:
    exposed = expose_inputs(task, workspace)
    prompt = build_prompt(task, exposed)
    cmd = [
        "nanobot",
        "agent",
        "--config",
        str(config_path),
        "--workspace",
        str(workspace),
        "--session",
        f"hybrid:{task['task_id']}",
        "--no-markdown",
        "-m",
        prompt,
    ]
    start = time.time()
    proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout_s)
    return {
        "task_id": task["task_id"],
        "source": task["source"],
        "track": task["track"],
        "returncode": proc.returncode,
        "duration_s": round(time.time() - start, 2),
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
        "runner_backend": "nanobot",
        "prompt_metadata": {
            "answer_contract": task["answer_contract"],
            "input_file_count": len(exposed),
        },
    }
```

- [ ] **Step 4: Implement runner CLI**

Add `hybrid_benchmark/scripts/run_nanobot_pool.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from hybrid_benchmark.io_utils import read_jsonl, write_jsonl
from hybrid_benchmark.runner import run_task_with_nanobot


def filter_tasks(
    tasks: list[dict],
    *,
    ids: str | None,
    source: str | None,
    track: str | None,
    limit: int | None,
) -> list[dict]:
    selected = tasks
    if ids:
        wanted = {item.strip() for item in ids.split(",") if item.strip()}
        selected = [task for task in selected if task["task_id"] in wanted]
    if source:
        selected = [task for task in selected if task["source"] == source]
    if track:
        selected = [task for task in selected if task["track"] == track]
    if limit is not None:
        selected = selected[:limit]
    return selected


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", type=Path, default=Path("data/pool/benchmark_pool.jsonl"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/nanobot_results.jsonl"))
    parser.add_argument("--ids")
    parser.add_argument("--source")
    parser.add_argument("--track")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--timeout-s", type=int, default=300)
    args = parser.parse_args()

    tasks = filter_tasks(
        read_jsonl(args.pool),
        ids=args.ids,
        source=args.source,
        track=args.track,
        limit=args.limit,
    )
    results = [
        run_task_with_nanobot(
            task=task,
            config_path=args.config,
            workspace=args.workspace,
            timeout_s=args.timeout_s,
        )
        for task in tasks
    ]
    write_jsonl(args.out, results)
    print(f"wrote {len(results)} results to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run runner tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_runner.py -v
```

Expected: PASS.

- [ ] **Step 6: Commit Task 7**

```bash
git add hybrid_benchmark/runner.py hybrid_benchmark/scripts/run_nanobot_pool.py tests/hybrid_benchmark/test_runner.py
git commit -m "feat: add nanobot benchmark pool runner"
```

## Task 8: MVP Evaluator

**Files:**
- Create: `hybrid_benchmark/evaluator.py`
- Create: `hybrid_benchmark/scripts/evaluate_results.py`
- Create: `tests/hybrid_benchmark/test_evaluator.py`

- [ ] **Step 1: Write failing evaluator tests**

Add `tests/hybrid_benchmark/test_evaluator.py`:

```python
from __future__ import annotations

from hybrid_benchmark.evaluator import evaluate_one


def test_numeric_evaluator_with_tolerance() -> None:
    task = {"task_id": "n1", "answer_contract": "numeric", "gold_answer": 10, "validation": {"numeric_tolerance": 0.1}}
    result = {"stdout": "10.05"}
    assert evaluate_one(task, result)["status"] == "pass"


def test_raw_json_evaluator_rejects_prose() -> None:
    task = {"task_id": "j1", "answer_contract": "raw_json", "gold_answer": {}, "validation": {}}
    result = {"stdout": "Here is JSON: {\"a\": 1}"}
    scored = evaluate_one(task, result)
    assert scored["status"] == "fail"
    assert "not raw JSON" in scored["reason"]


def test_ranked_list_evaluator_top1() -> None:
    task = {"task_id": "r1", "answer_contract": "ranked_list", "gold_answer": ["checkout", "db"], "validation": {}}
    result = {"stdout": "checkout, db"}
    assert evaluate_one(task, result)["status"] == "pass"
```

- [ ] **Step 2: Run test to verify failure**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_evaluator.py -v
```

Expected: FAIL with missing `hybrid_benchmark.evaluator`.

- [ ] **Step 3: Implement evaluator**

Add `hybrid_benchmark/evaluator.py`:

```python
from __future__ import annotations

import json
import re
from typing import Any


def _first_number(text: str) -> float | None:
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group(0)) if match else None


def evaluate_one(task: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    contract = task["answer_contract"]
    stdout = str(result.get("stdout", "")).strip()
    if contract == "numeric":
        observed = _first_number(stdout)
        expected = float(task["gold_answer"])
        tolerance = float(task.get("validation", {}).get("numeric_tolerance", 0.0))
        if observed is not None and abs(observed - expected) <= tolerance:
            return {"task_id": task["task_id"], "status": "pass", "reason": "numeric within tolerance"}
        return {"task_id": task["task_id"], "status": "fail", "reason": "numeric outside tolerance"}
    if contract == "raw_json":
        try:
            json.loads(stdout)
        except json.JSONDecodeError:
            return {"task_id": task["task_id"], "status": "fail", "reason": "stdout is not raw JSON"}
        return {"task_id": task["task_id"], "status": "pass", "reason": "raw JSON parsed"}
    if contract == "ranked_list":
        expected = task.get("gold_answer") or []
        if expected and str(expected[0]).lower() in stdout.lower():
            return {"task_id": task["task_id"], "status": "pass", "reason": "top expected item found"}
        return {"task_id": task["task_id"], "status": "fail", "reason": "top expected item missing"}
    if contract == "interval":
        evidence = task.get("gold_evidence") or []
        if all(str(item).lower() in stdout.lower() for item in evidence[:2]):
            return {"task_id": task["task_id"], "status": "pass", "reason": "interval evidence matched"}
        return {"task_id": task["task_id"], "status": "needs_review", "reason": "interval scorer needs source-specific windows"}
    if contract == "sql":
        return {"task_id": task["task_id"], "status": "needs_review", "reason": "sql execution evaluator not wired"}
    return {"task_id": task["task_id"], "status": "needs_review", "reason": "free-form heuristic review"}
```

- [ ] **Step 4: Implement evaluator CLI**

Add `hybrid_benchmark/scripts/evaluate_results.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from hybrid_benchmark.evaluator import evaluate_one
from hybrid_benchmark.io_utils import read_jsonl, write_jsonl


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", type=Path, default=Path("data/pool/benchmark_pool.jsonl"))
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs/evaluation_scores.jsonl"))
    args = parser.parse_args()

    tasks = {task["task_id"]: task for task in read_jsonl(args.pool)}
    results = read_jsonl(args.results)
    scores = [evaluate_one(tasks[result["task_id"]], result) for result in results if result["task_id"] in tasks]
    write_jsonl(args.out, scores)
    print(f"wrote {len(scores)} scores to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 5: Run evaluator tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark/test_evaluator.py -v
```

Expected: PASS.

- [ ] **Step 6: Commit Task 8**

```bash
git add hybrid_benchmark/evaluator.py hybrid_benchmark/scripts/evaluate_results.py tests/hybrid_benchmark/test_evaluator.py
git commit -m "feat: add benchmark result evaluator"
```

## Task 9: README And Full Smoke Verification

**Files:**
- Create: `hybrid_benchmark/README.md`
- Modify only if needed: `.gitignore`

- [ ] **Step 1: Add README**

Add `hybrid_benchmark/README.md`:

```markdown
# Hybrid Benchmark Pool

This workspace builds a public + private benchmark pool for industrial multi-table time-series agent evaluation.

## Scope

The module normalizes public benchmark sources into one canonical task schema, validates and merges them, writes a pool summary, and can run the merged pool through Nanobot.

Private telecom support is ingest-only. The adapter reads only:

```text
outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
```

If that file is missing, the build skips private telecom and writes:

```text
private_telecom benchmark not available yet; waiting for telecom_profiler + program-first generator.
```

This module does not read raw telecom Excel files, create a telecom metadata graph, or generate private telecom questions.

## Build A Pool

```bash
python3 -m hybrid_benchmark.scripts.build_pool --root /Users/glenxin/Desktop/Nanobot
```

Outputs:

- `data/canonical/<source>.jsonl`
- `data/pool/benchmark_pool.jsonl`
- `outputs/benchmark_pool_summary.md`
- `outputs/validation_report.json`

## Run Nanobot

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool data/pool/benchmark_pool.jsonl \
  --config nanobot/configs/volcengine.json \
  --workspace outputs/hybrid_benchmark_nanobot_workspace \
  --limit 1 \
  --out outputs/nanobot_results.jsonl
```

## Evaluate Results

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --pool data/pool/benchmark_pool.jsonl \
  --results outputs/nanobot_results.jsonl \
  --out outputs/evaluation_scores.jsonl
```
```

- [ ] **Step 2: Run all hybrid benchmark tests**

Run:

```bash
python3 -m pytest tests/hybrid_benchmark -v
```

Expected: PASS all tests.

- [ ] **Step 3: Run build smoke command on current repo**

Run:

```bash
python3 -m hybrid_benchmark.scripts.build_pool --root /Users/glenxin/Desktop/Nanobot
```

Expected: command exits 0, writes `data/pool/benchmark_pool.jsonl`, and writes `outputs/benchmark_pool_summary.md`. With no raw public datasets present, summary lists skipped public sources and includes the exact private telecom waiting note.

- [ ] **Step 4: Inspect summary for private telecom boundary**

Run:

```bash
rg -n "private_telecom benchmark not available yet; waiting for telecom_profiler \\+ program-first generator\\.|raw telecom|TimeSeriesSichuan" /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool_summary.md
```

Expected: finds the private telecom waiting note and does not find any raw telecom or `TimeSeriesSichuan` ingestion claim.

- [ ] **Step 5: Check git scope before final commit**

Run:

```bash
git status --short
```

Expected: new or modified files are limited to `hybrid_benchmark/`, `tests/hybrid_benchmark/`, and generated benchmark outputs if the smoke command was run. Do not stage unrelated pre-existing worktree changes.

- [ ] **Step 6: Commit Task 9**

```bash
git add hybrid_benchmark tests/hybrid_benchmark data/canonical data/pool outputs/benchmark_pool_summary.md outputs/validation_report.json
git commit -m "docs: document hybrid benchmark pool workflow"
```

If generated `data/` or `outputs/` should not be committed after inspection, commit only source, tests, schemas, config, and README:

```bash
git add hybrid_benchmark tests/hybrid_benchmark
git commit -m "docs: document hybrid benchmark pool workflow"
```

## Self-Review Notes

- Spec coverage: Tasks 1-3 cover canonical schema, validation, merge prerequisites, and summary. Tasks 4-5 cover private ingest-only behavior and six public source adapter files. Task 6 covers build/validate/merge/summary artifacts. Task 7 covers Nanobot-first runner. Task 8 covers MVP evaluator. Task 9 covers README and smoke verification.
- Private telecom boundary: The only private telecom path in code is `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl`; tests assert graceful skip and the exact waiting note.
- Raw telecom safety: No task reads `/Users/glenxin/Desktop/Nanobot/TimeSeriesSichuan`; the smoke check searches summary text to keep this boundary visible.
- Type consistency: `task_id`, `source`, `track`, `answer_contract`, `validation.external_evaluator_pending`, and `runner_backend` are used consistently across validation, summary, runner, and evaluator.
