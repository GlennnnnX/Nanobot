# MTTS Benchmark Validity Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the hybrid benchmark safe to run and scientifically interpretable by rejecting non-finite values, exposing the complete output contract, returning all evaluator components, separating agent/gold artifacts, recording immutable manifests, isolating every task workspace, and excluding invalid public sources from headline reporting.

**Architecture:** Keep the current combined canonical task as a local authoring compatibility object, then project it into an allowlisted `agent_tasks.jsonl` and evaluator-only `gold_key.jsonl`. Add strict JSON and component scoring underneath the existing evaluator API, and add manifest/isolation/reporting around the existing runner without rewriting adapters or hard-candidate logic.

**Tech Stack:** Python 3.11+, stdlib JSON/hashlib/subprocess/pathlib, existing PyYAML and pandas dependencies, pytest.

## Global Constraints

- Baseline harness may expose a complete output schema, but may not teach source-specific solving steps or hidden answer values.
- `public_mtts_exact_answer_paths` must not be part of the general skill profile.
- Existing combined authoring tasks remain local compatibility artifacts; runner defaults must use agent-safe tasks.
- No secret value may be serialized into `experiment_manifest.json`.
- Any user-visible CLI, artifact layout, profile, report, or workflow change must update `README.md` and the nearest component README in Chinese with technical identifiers preserved in English.
- Every behavior change follows TDD: write one failing test, run it and confirm the expected failure, implement the minimum code, rerun focused tests, then run the relevant regression suite.
- Do not modify legacy source-specific solving prompts or add a model baseline in this plan.

---

## File Structure

- Create `evaluation/scoring/json_utils.py`: strict JSON load/dump and recursive finite validation.
- Modify `evaluation/scoring/schema_validator.py`: strict parsing and finite schema checks.
- Modify `hybrid_benchmark/io_utils.py`: strict JSONL read/write.
- Modify `hybrid_benchmark/evaluator.py`: finite numeric parsing and component aggregation.
- Modify `public_mtts_generator/generate_tasks.py`: complete nested answer schema.
- Modify `hybrid_benchmark/runner.py`: explicit schema prompt, planned input paths, run/session metadata.
- Create `hybrid_benchmark/task_views.py`: allowlisted agent projection, gold projection, exact join.
- Modify `hybrid_benchmark/scripts/build_pool.py`: emit authoring, agent, and gold artifacts.
- Modify `hybrid_benchmark/scripts/evaluate_results.py`: score by joining agent tasks, gold key, and results.
- Create `hybrid_benchmark/experiment_manifest.py`: hashes, config redaction, identity, write/resume validation.
- Modify `hybrid_benchmark/scripts/run_nanobot_pool.py`: safe tasks, manifest, isolated workspace, prompt/card metadata.
- Modify `hybrid_benchmark/configs/source_registry.yaml`: headline reporting policy.
- Modify `hybrid_benchmark/stratified_baseline.py`: default headline eligibility filter.
- Modify `hybrid_benchmark/result_summary.py`: all-source and headline-only matrices.
- Create `skills/skill_cards/raw_json_schema_ledger.yaml`: generic visible-schema adapter.
- Modify `skills/skill_registry.py`: split general and legacy exact-path profiles.
- Modify tests under `tests/hybrid_benchmark/`, `tests/test_public_mtts_generator.py`, and `tests/test_skill_prompt_renderer.py`.

### Task 1: Strict JSON And Finite Numeric Foundation

**Files:**
- Create: `evaluation/scoring/json_utils.py`
- Modify: `evaluation/scoring/schema_validator.py`
- Modify: `hybrid_benchmark/io_utils.py`
- Modify: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Modify: `hybrid_benchmark/evaluator.py`
- Create: `tests/hybrid_benchmark/test_strict_json.py`
- Modify: `tests/hybrid_benchmark/test_evaluator.py`

**Interfaces:**
- Produces: `strict_json_loads(text: str) -> Any`, `strict_json_dumps(value: Any, **kwargs: Any) -> str`, `assert_finite_json(value: Any, path: str = "$") -> None`.
- Consumers: schema validator, JSONL IO, evaluator, incremental result writer, later manifest serialization.

- [ ] **Step 1: Write strict JSON failing tests**

Create `tests/hybrid_benchmark/test_strict_json.py` with tests equivalent to:

```python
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
```

Append evaluator tests for raw `NaN`/`Infinity`/`1e999`, quoted `"NaN"`, non-finite expected values, and numeric-contract `NaN`. Expected model-output failure type is `parse_mismatch` or `numeric_mismatch`; non-finite expected gold must return `invalid_gold`.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_strict_json.py \
  tests/hybrid_benchmark/test_evaluator.py -k 'finite or NaN or Infinity' -q
```

Expected: collection fails because `evaluation.scoring.json_utils` does not exist, or the exploit tests report `pass` instead of `fail`.

- [ ] **Step 3: Implement strict JSON helpers**

Create `evaluation/scoring/json_utils.py` with this public behavior:

```python
from __future__ import annotations

import json
import math
from typing import Any


def assert_finite_json(value: Any, path: str = "$") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"non-finite number at {path}")
    if isinstance(value, dict):
        for key, child in value.items():
            assert_finite_json(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            assert_finite_json(child, f"{path}[{index}]")


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON constant: {token}")


def strict_json_loads(text: str) -> Any:
    value = json.loads(text, parse_constant=_reject_constant)
    assert_finite_json(value)
    return value


def strict_json_dumps(value: Any, **kwargs: Any) -> str:
    assert_finite_json(value)
    return json.dumps(value, allow_nan=False, **kwargs)
```

Wire it into `schema_validator._try_json`, JSONL read/write, `_append_jsonl`, and the raw-json branch in `evaluate_one`. Update `_parse_number` / `_as_float` and the numeric contract branch to reject non-finite observed values. Distinguish invalid expected gold from an agent mismatch.

- [ ] **Step 4: Run focused tests and verify GREEN**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_strict_json.py \
  tests/hybrid_benchmark/test_evaluator.py \
  evaluation/tests/test_scorers.py -q
```

Expected: all selected tests pass and the old percent/comma numeric tests remain green.

- [ ] **Step 5: Commit Task 1**

```bash
git add evaluation/scoring/json_utils.py evaluation/scoring/schema_validator.py \
  hybrid_benchmark/io_utils.py hybrid_benchmark/evaluator.py \
  hybrid_benchmark/scripts/run_nanobot_pool.py \
  tests/hybrid_benchmark/test_strict_json.py tests/hybrid_benchmark/test_evaluator.py
git commit -m "fix: reject non-finite benchmark values"
```

### Task 2: Aggregate Raw-JSON Component Failures

**Files:**
- Modify: `hybrid_benchmark/evaluator.py`
- Modify: `tests/hybrid_benchmark/test_evaluator.py`
- Modify: `public_mtts_generator/hard_candidates.py` only if compatibility tests prove it is required.

**Interfaces:**
- Produces: `_evaluate_raw_json_components(task: dict[str, Any], answer_text: str) -> dict[str, Any]`.
- Preserves: top-level `status`, `reason`, `failure_type`, and `failure_types`.
- Adds: `failures` list and `components` mapping for `parse`, `schema`, `numeric`, `temporal`, `evidence`.

- [ ] **Step 1: Write one multi-failure RED test**

Add a test whose parseable response simultaneously has a missing nested required field, two wrong numeric paths, a shifted window, a missing table, and a missing column. Assert:

```python
assert scored["status"] == "fail"
assert scored["failure_types"] == [
    "schema_mismatch",
    "numeric_mismatch",
    "temporal_window_mismatch",
    "evidence_table_mismatch",
    "evidence_column_mismatch",
]
assert {failure["component"] for failure in scored["failures"]} == {
    "schema", "numeric", "temporal", "evidence"
}
assert scored["components"]["parse"]["status"] == "pass"
assert scored["components"]["schema"]["status"] == "fail"
assert scored["components"]["numeric"]["status"] == "fail"
```

Add a parse-failure test asserting other components are `not_evaluated`, plus an alias-review test asserting another real failure keeps overall `status="fail"`.

- [ ] **Step 2: Run the new tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_evaluator.py -k 'component or multi_failure' -q
```

Expected: old first-failure output lacks `components` and several expected `failure_types`.

- [ ] **Step 3: Implement component aggregation**

Refactor the raw-json helpers to return zero or more normalized failure objects instead of returning on the first error. Use this normalized shape:

```python
{
    "component": "numeric",
    "failure_type": "numeric_mismatch",
    "path": "answer.delta",
    "reason": "numeric mismatch at answer.delta: expected -100.0, observed -80.0",
    "status": "fail",
}
```

Build `components` in the fixed order `parse/schema/numeric/temporal/evidence`. Deduplicate `failure_types` while preserving first occurrence. Overall status uses `fail > needs_review > pass`; parse failure marks later components `not_evaluated`; absent specs mark a component `not_applicable`.

- [ ] **Step 4: Run evaluator and hard-candidate regression tests**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_evaluator.py \
  tests/test_public_mtts_hard_candidates.py -q
```

Expected: all pass; legacy consumers still receive `failure_type` and `failure_types`.

- [ ] **Step 5: Commit Task 2**

```bash
git add hybrid_benchmark/evaluator.py tests/hybrid_benchmark/test_evaluator.py \
  public_mtts_generator/hard_candidates.py
git commit -m "feat: report all benchmark score components"
```

### Task 3: Expose Complete Nested Output Schemas And Separate Skill Profiles

**Files:**
- Modify: `public_mtts_generator/generate_tasks.py`
- Modify: `hybrid_benchmark/runner.py`
- Create: `skills/skill_cards/raw_json_schema_ledger.yaml`
- Modify: `skills/skill_registry.py`
- Modify: `tests/test_public_mtts_generator.py`
- Modify: `tests/hybrid_benchmark/test_runner.py`
- Modify: `tests/test_skill_prompt_renderer.py`

**Interfaces:**
- Produces: `_schema_for_answer(answer: dict[str, Any]) -> dict[str, Any]`.
- Produces profiles: `public_mtts_general_v1`, `raw_json_schema_adapter_v1`, and `public_mtts_legacy_exact_paths`.

- [ ] **Step 1: Write schema and profile RED tests**

Add tests that generate fixture tasks and verify every `numeric_answers[*].path` and `temporal.windows[*].path` resolves through `expected_output_schema.properties`. Assert nested answer keys are required, schema JSON contains no serialized gold numeric values, and `build_prompt` contains an explicit `Expected output JSON Schema:` section.

Add renderer assertions:

```python
general = render_skill_prompt("public_mtts_general_v1")
adapter = render_skill_prompt("raw_json_schema_adapter_v1")
legacy = render_skill_prompt("public_mtts_legacy_exact_paths")
assert "answer.delta" not in general
assert "answer.delta" not in adapter
assert "visible JSON Schema" in adapter
assert "answer.delta" in legacy
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/test_public_mtts_generator.py \
  tests/hybrid_benchmark/test_runner.py \
  tests/test_skill_prompt_renderer.py -k 'schema or profile or prompt' -q
```

Expected: current generic answer schema and mixed `public_mtts_v1` profile fail the assertions.

- [ ] **Step 3: Implement recursive schema generation and prompt rendering**

Implement `_schema_node(value)` with bool-before-int type handling, recursive object `required`, array item inference, and `additionalProperties=False`. `_schema_for_answer(answer)` must create the top-level `answer/evidence/causal_language` schema; evidence items require `tables` and `columns` arrays. Both task-level and input-context schemas use the same object.

Update `build_prompt` to serialize the task-level schema after `Input context` and before `Question` for `raw_json` tasks.

Create a general `raw_json_schema_ledger` card that tells the agent to read the visible schema, build a field ledger, and validate the final JSON without naming any dataset, family, entity, date, or answer path. Split the registry so the general profile omits `public_mtts_exact_answer_paths`; retain that card only in the explicitly named legacy diagnostic profile.

- [ ] **Step 4: Run focused regressions**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/test_public_mtts_generator.py \
  tests/hybrid_benchmark/test_runner.py \
  tests/test_skill_prompt_renderer.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit Task 3**

```bash
git add public_mtts_generator/generate_tasks.py hybrid_benchmark/runner.py \
  skills/skill_cards/raw_json_schema_ledger.yaml skills/skill_registry.py \
  tests/test_public_mtts_generator.py tests/hybrid_benchmark/test_runner.py \
  tests/test_skill_prompt_renderer.py
git commit -m "feat: expose nested MTTS output contracts"
```

### Task 4: Split Agent Tasks From Evaluator Gold

**Files:**
- Create: `hybrid_benchmark/task_views.py`
- Modify: `hybrid_benchmark/scripts/build_pool.py`
- Modify: `hybrid_benchmark/scripts/evaluate_results.py`
- Modify: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Create: `hybrid_benchmark/schemas/agent_task_schema.json`
- Create: `hybrid_benchmark/schemas/gold_key_schema.json`
- Create: `tests/hybrid_benchmark/test_task_views.py`
- Modify: `tests/hybrid_benchmark/test_build_pool.py`
- Modify: `tests/hybrid_benchmark/test_runner.py`

**Interfaces:**
- `to_agent_task(authoring_task: dict[str, Any]) -> dict[str, Any]`
- `to_gold_key(authoring_task: dict[str, Any]) -> dict[str, Any]`
- `join_agent_gold(agent_tasks: list[dict], gold_rows: list[dict]) -> list[dict]`
- `assert_agent_safe_task(task: dict[str, Any]) -> None`

- [ ] **Step 1: Write projection/join RED tests**

Create tests asserting the agent view contains only the explicit allowlist:

```python
AGENT_FIELDS = {
    "task_id", "source", "source_item_id", "split", "track", "question",
    "input_files", "input_context", "metrics", "answer_contract",
    "expected_output_schema", "output_mode", "reporting",
}
assert set(agent_task) <= AGENT_FIELDS
assert not any(key.startswith("gold_") for key in agent_task)
assert "validation" not in agent_task
assert "failure_modes" not in agent_task
```

Test that duplicate/missing/unknown IDs raise `ValueError`, build_pool writes all three artifacts, evaluator exact-joins agent/gold/results, and runner rejects a combined task containing `gold_answer`.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_task_views.py \
  tests/hybrid_benchmark/test_build_pool.py \
  tests/hybrid_benchmark/test_runner.py -q
```

Expected: module missing and pool only writes `benchmark_pool.jsonl`.

- [ ] **Step 3: Implement allowlisted views and CLI wiring**

Implement the exact agent allowlist above. Store evaluator data in gold rows under `task_id`, `gold_answer`, `gold_evidence`, `gold_program`, `validation`, `provenance`, and `scoring`. Preserve the combined pool only for local authoring compatibility.

Add build outputs `agent_tasks_path` and `gold_key_path`; make `run_nanobot_pool --pool` default to agent tasks and fail before execution on unsafe rows. Update `evaluate_results` to accept `--agent-tasks`, `--gold-key`, `--results`, and exact-join all IDs before calling `evaluate_one` on merged in-memory tasks.

- [ ] **Step 4: Run pool/evaluator regression tests**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/hybrid_benchmark -q
```

Expected: all hybrid benchmark tests pass.

- [ ] **Step 5: Commit Task 4**

```bash
git add hybrid_benchmark/task_views.py hybrid_benchmark/scripts/build_pool.py \
  hybrid_benchmark/scripts/evaluate_results.py hybrid_benchmark/scripts/run_nanobot_pool.py \
  hybrid_benchmark/schemas/agent_task_schema.json hybrid_benchmark/schemas/gold_key_schema.json \
  tests/hybrid_benchmark/test_task_views.py tests/hybrid_benchmark/test_build_pool.py \
  tests/hybrid_benchmark/test_runner.py
git commit -m "feat: separate agent tasks from benchmark gold"
```

### Task 5: Add Immutable Experiment Manifests

**Files:**
- Create: `hybrid_benchmark/experiment_manifest.py`
- Modify: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Modify: `hybrid_benchmark/runner.py`
- Create: `tests/hybrid_benchmark/test_experiment_manifest.py`
- Modify: `tests/hybrid_benchmark/test_runner.py`

**Interfaces:**
- `sha256_file(path: Path) -> str`
- `canonical_sha256(value: Any) -> str`
- `sanitize_secrets(value: Any) -> Any`
- `build_experiment_manifest(*, root: Path, run_id: str, tasks: list[dict[str, Any]], config_path: Path, skill_profile: str, skill_cards: list[str], skill_prompt: str, prompts: dict[str, str], timeout_s: int, parallel_workers: int) -> dict[str, Any]`
- `write_or_validate_manifest(path: Path, manifest: dict, resume: bool) -> None`

- [ ] **Step 1: Write manifest RED tests**

Tests must prove stable hashing, selected-slice identity, input/config/card/evaluator drift, recursive secret redaction, exclusive write, and resume rejection. Use a fixture config containing `apiKey: super-secret` and assert neither the key value nor any env secret appears in serialized manifest.

Assert manifest has:

```python
required = {
    "manifest_schema_version", "run_id", "git", "selected_task_ids",
    "agent_task_slice_sha256", "inputs", "config", "skills",
    "prompts", "runner", "evaluator_sha256", "identity_sha256",
}
assert required <= set(manifest)
```

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_experiment_manifest.py -q
```

Expected: module missing.

- [ ] **Step 3: Implement manifest identity and runner integration**

Canonical hashes use `strict_json_dumps(manifest_payload, sort_keys=True, separators=(",", ":"))`. Git state includes commit SHA, binary tracked diff hash, and sorted non-ignored untracked path/content hashes. Config stores raw-file hash plus sanitized parsed content. Card hashes are resolved from effective profile names. Prompt hashes use `build_prompt` and the same planned relative input paths as execution. Evaluator hash covers `hybrid_benchmark/evaluator.py`, `evaluation/scoring/schema_validator.py`, and `evaluation/scoring/json_utils.py`.

`write_or_validate_manifest` uses exclusive create for a new run. Resume requires exact `identity_sha256`; otherwise raise a drift error listing the old/new identity.

Wire CLI options `--run-id` and `--manifest`; default manifest is `args.out.parent / "experiment_manifest.json"`. Record `runner_retries=0` and `seed_status="not_supported"` rather than pretending provider seed control exists.

- [ ] **Step 4: Run manifest/runner tests**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_experiment_manifest.py \
  tests/hybrid_benchmark/test_runner.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit Task 5**

```bash
git add hybrid_benchmark/experiment_manifest.py hybrid_benchmark/runner.py \
  hybrid_benchmark/scripts/run_nanobot_pool.py \
  tests/hybrid_benchmark/test_experiment_manifest.py tests/hybrid_benchmark/test_runner.py
git commit -m "feat: record immutable benchmark manifests"
```

### Task 6: Isolate Every Task Workspace And Session

**Files:**
- Modify: `hybrid_benchmark/runner.py`
- Modify: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Modify: `tests/hybrid_benchmark/test_runner.py`

**Interfaces:**
- `_workspace_for_task(base_workspace: Path, run_id: str, task: dict[str, Any]) -> Path`
- `_prepare_task_workspace(base_workspace: Path, task_workspace: Path) -> None`
- `run_task_with_nanobot(*, task: dict[str, Any], config_path: Path, workspace: Path, timeout_s: int, skill_prompt: str = "", skill_profile: str = "baseline", skill_cards: list[str] | None = None, run_id: str, session_id: str) -> dict[str, Any]`

- [ ] **Step 1: Write isolation RED tests**

Add tests asserting sequential and parallel code paths both return distinct paths under `runs/<run_id>/tasks/`. Create a stale session/input marker, prepare a non-resumed task, and assert the marker is removed. Assert completed resumed tasks are skipped without deleting their directory. Mock subprocess/session output and prove the current task cannot read another task's final answer.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_runner.py -k 'workspace or session or resume' -q
```

Expected: current single-worker path equals the shared base workspace.

- [ ] **Step 3: Implement scoped cleanup and session identity**

Always derive task workspace as:

```python
base_workspace / "runs" / run_id / "tasks" / _sanitize_task_id(str(task["task_id"]))
```

Before `shutil.rmtree`, resolve both base and task paths and assert the task path is a strict descendant of `base/runs/<run_id>/tasks`. Recreate only tasks that will execute. Use session ID `hybrid:<run_id>:<task_id>` and derive the expected session filename from the sanitized complete session ID. Record `run_id`, `session_id`, task workspace relative path, and `workspace_isolated=True` in each result.

- [ ] **Step 4: Run runner regression tests**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_runner.py tests/test_integration_smoke.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit Task 6**

```bash
git add hybrid_benchmark/runner.py hybrid_benchmark/scripts/run_nanobot_pool.py \
  tests/hybrid_benchmark/test_runner.py tests/test_integration_smoke.py
git commit -m "fix: isolate every benchmark task workspace"
```

### Task 7: Gate Invalid Public Sources From Headline Reporting

**Files:**
- Modify: `hybrid_benchmark/configs/source_registry.yaml`
- Modify: `hybrid_benchmark/scripts/build_pool.py`
- Modify: `hybrid_benchmark/stratified_baseline.py`
- Modify: `hybrid_benchmark/result_summary.py`
- Modify: `tests/hybrid_benchmark/test_build_pool.py`
- Modify: `tests/hybrid_benchmark/test_baseline_plan.py`
- Modify: `tests/hybrid_benchmark/test_result_summary.py`

**Interfaces:**
- Each agent task/result may contain `reporting.headline_eligible: bool` and `reporting.exclusion_reason: str`.
- `build_stratified_plan(tasks: list[dict[str, Any]], *, per_source: int, include_sources: list[str] | None = None, exclude_sources: list[str] | None = None, include_headline_ineligible: bool = False) -> dict[str, Any]` defaults to headline-safe selection.

- [ ] **Step 1: Write headline-policy RED tests**

Add registry fixtures for eligible and ineligible sources. Assert `bird_interact`, `exathlon`, and `petshop` remain in the all-source pool, are skipped by the default baseline planner, can be explicitly included for auxiliary analysis, and appear in an `Excluded From Headline` report section with reasons. Assert headline-only matrix counts exclude them.

- [ ] **Step 2: Run tests and verify RED**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_build_pool.py \
  tests/hybrid_benchmark/test_baseline_plan.py \
  tests/hybrid_benchmark/test_result_summary.py -q
```

Expected: reporting policy is absent and planner selects the invalid sources.

- [ ] **Step 3: Implement policy projection, planning, and reporting**

Add explicit `reporting` objects to every registry source; set the three invalid sources to `headline_eligible=false` with concrete reasons. Project only this public reporting object into authoring/agent tasks. Default planner excludes tasks where the flag is false unless `include_sources` explicitly selects them or the new auxiliary flag is set. Render both all-source and headline-only matrices and list excluded sources/reasons.

- [ ] **Step 4: Run reporting regressions**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_build_pool.py \
  tests/hybrid_benchmark/test_baseline_plan.py \
  tests/hybrid_benchmark/test_result_summary.py \
  tests/hybrid_benchmark/test_summary.py -q
```

Expected: all pass.

- [ ] **Step 5: Commit Task 7**

```bash
git add hybrid_benchmark/configs/source_registry.yaml \
  hybrid_benchmark/scripts/build_pool.py hybrid_benchmark/stratified_baseline.py \
  hybrid_benchmark/result_summary.py tests/hybrid_benchmark/test_build_pool.py \
  tests/hybrid_benchmark/test_baseline_plan.py tests/hybrid_benchmark/test_result_summary.py
git commit -m "feat: separate headline and auxiliary sources"
```

### Task 8: Documentation, Mutation Gate, And End-To-End Verification

**Files:**
- Modify: `README.md`
- Modify: `hybrid_benchmark/README.md`
- Create: `tests/hybrid_benchmark/test_validity_gate.py`
- Modify other tests only when an observed compatibility failure requires it.

**Interfaces:**
- Produces a documented P0 command sequence and one executable mutation gate.

- [ ] **Step 1: Write the validity-gate RED test**

Create a table-driven test with a valid task/gold and mutations for raw `NaN`, wrong numeric value, wrong nested path, shifted window, missing evidence table, and missing evidence column. The valid response must pass; every mutation must fail and expose the expected component. Also assert the agent task contains no gold and its visible schema resolves every scored path.

- [ ] **Step 2: Run the gate and verify RED if any requirement is still missing**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark/test_validity_gate.py -q
```

Expected before final wiring: at least one missing integration field causes failure. If it passes immediately, verify that every spec assertion is genuinely represented and not mocked away.

- [ ] **Step 3: Update documentation and minimal integration wiring**

Document:

- authoring vs `agent_tasks.jsonl` vs `gold_key.jsonl`;
- strict JSON and component score fields;
- visible nested output schema as baseline contract;
- manifest fields, redaction, resume drift behavior;
- per-task workspace layout;
- headline/auxiliary policy;
- general/schema/legacy profile boundary;
- exact build/run/evaluate/summarize commands using safe artifacts.

Make only integration changes required by the failing validity gate.

- [ ] **Step 4: Run fresh verification**

Run:

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/hybrid_benchmark \
  tests/test_public_mtts_generator.py \
  tests/test_public_mtts_hard_candidates.py \
  tests/test_skill_prompt_renderer.py \
  tests/test_integration_smoke.py -q -p no:cacheprovider

env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest -q -p no:cacheprovider

git diff --check
```

Expected: focused suite has zero failures; full suite has zero code failures. If the only full-suite failure remains the pre-existing missing `openpyxl` dependency, record it separately and do not call the full suite green.

- [ ] **Step 5: Commit Task 8**

```bash
git add README.md hybrid_benchmark/README.md \
  tests/hybrid_benchmark/test_validity_gate.py
git commit -m "docs: document the benchmark validity workflow"
```

## Plan Self-Review Checklist

- Every P0 design requirement maps to Tasks 1–8.
- P1 generator semantics, DuckDB oracle, metamorphic variants, and real 20-task generation are intentionally excluded from this plan and receive a separate implementation plan only after P0 verification.
- Existing authoring/hard-candidate compatibility is preserved.
- No task asks the runner to expose gold or a skill to teach hidden paths.
- No task requires a provider call.
