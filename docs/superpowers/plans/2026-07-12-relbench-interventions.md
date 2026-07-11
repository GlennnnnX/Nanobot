# RelBench Interventions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add separately attributable RelBench interventions for contract preflight and timeout submission salvage, then run controlled `rel-f1` pilots without changing baseline evaluation semantics.

**Architecture:** A new `relbench_sidecar.interventions` module owns stable profiles, prompt additions, and a label-safe workspace preflight. `runner.py` applies a profile and records authoring telemetry; `cli.py` binds it into immutable lineage; `reporting.py` derives delivery metrics from persisted artifacts. The existing `baseline` remains the default.

**Tech Stack:** Python 3.11, argparse, dataclasses, pandas, NumPy, pytest, Ruff, RelBench 2.1.2.

## Global Constraints

- `baseline` must preserve prompt, workspace files, timeout result, evaluator, baseline predictions, hardness margin, and taxonomy from commit `56e88781`.
- Profile names are exactly `baseline`, `relbench_contract_guard_v1`, `relbench_stop_submit_v1`, and `relbench_contract_stop_v1`.
- Preflight may read only label-safe workspace artifacts and must not receive targets, evaluator state, baseline predictions, scores, or the real cache path.
- Timeout salvage retains only an existing compile-valid agent-authored `submission.py`; it never edits, repairs, or synthesizes code.
- `skill_profile` and `skill_cards` are immutable; every intervention uses a new `run_id`.
- RelBench remains independent from `hybrid_benchmark`, uses full validation rows, and keeps `leaderboard_comparable=false`.
- Tests are offline. Root `README.md` remains Chinese-first with English identifiers.

---

### Task 1: Profiles and contract preflight

**Files:**
- Create: `relbench_sidecar/interventions.py`
- Modify: `relbench_sidecar/runner.py`
- Create: `tests/relbench_sidecar/test_interventions.py`
- Modify: `tests/relbench_sidecar/test_relbench_runner.py`

**Interfaces:**
- `PROFILE_NAMES: tuple[str, ...]`
- frozen `InterventionProfile(name, skill_cards, contract_guard, stop_submit)`
- `get_profile(name: str) -> InterventionProfile`
- `write_contract_preflight(workspace: Path, prepared: PreparedTask) -> None`
- `build_agent_prompt(definition, profile_name="baseline") -> str`
- `run_nanobot_authoring(..., profile_name: str = "baseline", ...) -> AgentResult`

- [ ] **Step 1: Write registry tests and verify RED**

Assert exact names/order, exact cards, flags, and `ValueError("unsupported RelBench profile: ...")`. Run:

```bash
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python -m pytest tests/relbench_sidecar/test_interventions.py -q
```

Expected: import failure because the module is absent.

- [ ] **Step 2: Implement the minimal registry and verify GREEN**

Use one frozen dataclass and a static mapping; no dynamic configuration or external card files. Re-run Step 1.

- [ ] **Step 3: Write preflight tests and verify RED**

Build a tiny link-task `PreparedTask` with real parquet workspace files and `num_destination_nodes=12`. Execute the generated script in subprocess. Cover: valid `(rows, 10)` NumPy output prints only `PREFLIGHT_OK`; `train_db["races"]`, three-column DataFrame, width 9, id 12, and duplicate ids fail non-zero. Assert generated files contain no target values, evaluator/baseline/cache identifiers, or outside paths.

- [ ] **Step 4: Implement the standalone preflight and verify GREEN**

Write `preflight_contract.json` with task contract and node count. Generate `submission_preflight.py` that reconstructs the public `SnapshotProvider` interface, filters tables using `schema.json`, imports callable `fit/predict`, runs `fit` at the training bound, runs `predict` on the first validation seed group, and checks the same shape/numeric/finite/range/uniqueness rules. Bound stderr and return 1 on failure.

- [ ] **Step 5: Write prompt/workspace gating tests and verify RED**

Literal-snapshot the current baseline prompt. Assert it does not mention intervention text. Contract profiles add the non-subscriptable provider warning, direct array output requirement, and `python submission_preflight.py`; stop profiles add minimal checkpoint/stop guidance. Preflight files exist only for contract profiles.

- [ ] **Step 6: Wire profile-specific prompt/workspace behavior and verify GREEN**

Append intervention guidance after unchanged baseline lines. Call the preflight writer only after the normal label-safe bundle exists. Run focused tests and the complete Sidecar suite.

- [ ] **Step 7: Commit**

```bash
git add relbench_sidecar/interventions.py relbench_sidecar/runner.py tests/relbench_sidecar/test_interventions.py tests/relbench_sidecar/test_relbench_runner.py
git commit -m "feat: add RelBench contract guard profiles"
```

---

### Task 2: Timeout salvage and telemetry

**Files:**
- Modify: `relbench_sidecar/runner.py`
- Modify: `relbench_sidecar/cli.py`
- Modify: `tests/relbench_sidecar/test_relbench_runner.py`
- Modify: `tests/relbench_sidecar/test_integration.py`

**Interfaces:**
- Extend `AgentResult` with defaulted `profile="baseline"`, `agent_timed_out=False`, `submission_salvaged=False`, and `submission_created_after_s: float | None = None`.
- A stop profile timeout with compile-valid code returns `status="authored"`, `returncode=124`, `agent_timed_out=True`, `submission_salvaged=True`.
- `_run_attempt(..., profile_name: str, ...)` passes the profile to authoring and persists telemetry.

- [ ] **Step 1: Write salvage tests and verify RED**

Use a fake runner that writes an optional submission and raises `TimeoutExpired`. Cover baseline+valid remains timeout; stop+missing remains timeout; stop+syntax-invalid remains timeout; stop+compile-valid becomes salvaged authored.

- [ ] **Step 2: Implement minimal salvage and creation-time telemetry**

Record monotonic and wall time. Derive creation delay only from an mtime not earlier than start. On timeout, use `compile(source, path, "exec")` without importing/executing code. Apply salvage only when `stop_submit=True`. Re-run runner tests.

- [ ] **Step 3: Write profile propagation integration tests and verify RED**

Update test doubles to accept `profile_name="baseline"`. Assert CLI-selected profile reaches authoring, JSON retains telemetry, and salvaged code enters isolated execution instead of finalizing as `agent_timeout`.

- [ ] **Step 4: Propagate the exact profile and verify GREEN**

Add explicit parameters; do not add signature introspection or `TypeError` fallback. Run runner, integration, and complete Sidecar tests.

- [ ] **Step 5: Commit**

```bash
git add relbench_sidecar/runner.py relbench_sidecar/cli.py tests/relbench_sidecar/test_relbench_runner.py tests/relbench_sidecar/test_integration.py
git commit -m "feat: salvage RelBench timeout submissions"
```

---

### Task 3: CLI lineage, report, and documentation

**Files:**
- Modify: `relbench_sidecar/cli.py`
- Modify: `relbench_sidecar/reporting.py`
- Modify: `tests/relbench_sidecar/test_cli.py`
- Modify: `tests/relbench_sidecar/test_reporting.py`
- Modify: `tests/relbench_sidecar/test_integration.py`
- Modify: `README.md`

**Interfaces:**
- `pilot --profile` uses `choices=PROFILE_NAMES`, default `baseline`.
- `create_run_manifest(..., skill_profile="baseline", skill_cards=())` persists selection.
- `skill_cards` joins `IMMUTABLE_MANIFEST_KEYS`.
- `write_report` reads ledger-backed `agent_result.json` and `prediction_contract.json` to calculate delivery metrics.

- [ ] **Step 1: Write CLI/manifest tests and verify RED**

Assert default, exact choices, selected combined profile, exact cards, and resume rejection when either profile or cards drifts.

- [ ] **Step 2: Wire CLI and immutable lineage and verify GREEN**

Resolve the profile once in `run_pilot`; persist it and pass it to every attempt. Do not change protocol/task/evaluator inputs. Run CLI and integration tests.

- [ ] **Step 3: Write delivery report tests and verify RED**

Create synthetic attempt directories for 3 requested / 2 authored / 1 scored / 1 timed out / 1 salvaged. Verify exact rates, median creation time, and `n/a` for zero authored or zero timeout denominators. A salvaged scored attempt counts in timeout and salvage metrics.

- [ ] **Step 4: Implement deterministic delivery aggregation and verify GREEN**

Render `authored_rate`, `contract_pass_rate`, `scored_attempt_rate`, `agent_timeout_rate`, `submission_salvage_rate`, and `median_submission_created_after_s` under `## Delivery Metrics`. Use six decimals and literal `n/a`. Preserve byte-identical report regeneration.

- [ ] **Step 5: Update README**

Document all four profiles, one profile per new run id, baseline boundary, preflight inputs, salvage semantics, delivery metrics, and one circuit contract-guard plus one DNF stop-submit command. State intervention results never replace/resume baseline.

- [ ] **Step 6: Run full verification**

```bash
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python -m pytest tests/relbench_sidecar -q
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python -m pytest tests -q
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python -m ruff check relbench_sidecar tests/relbench_sidecar
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python -m ruff format --check relbench_sidecar tests/relbench_sidecar
git diff --check
```

- [ ] **Step 7: Commit**

```bash
git add relbench_sidecar/cli.py relbench_sidecar/reporting.py tests/relbench_sidecar/test_cli.py tests/relbench_sidecar/test_reporting.py tests/relbench_sidecar/test_integration.py README.md
git commit -m "feat: report RelBench intervention delivery"
```

---

### Task 4: Controlled real pilots

**Files:**
- Runtime only: `outputs/relbench_sidecar/<run_id>/`
- Runtime only: `outputs/relbench_sidecar_workspaces/<run_id>/`

- [ ] **Step 1: Verify runtime lineage**

Confirm clean branch, Python 3.11.15, RelBench 2.1.2, cache hashes, config existence, and credential presence without printing secrets.

- [ ] **Step 2: Run circuit contract smoke**

Use `driver-circuit-compete`, 1 attempt, `relbench_contract_guard_v1`, a fresh run id, and all 27 validation rows. Verify manifest, trajectory preflight, contract, score, and delivery metrics. If not scored, stop escalation and report the exact failure.

- [ ] **Step 3: Run circuit promotion pilot**

Only if smoke scores, use a second fresh run id and 3 attempts. Require 3/3 contract-valid. Claim `stable_reasoning_hard` only if at least 2/3 `link_prediction_map <= 0.6899661963550854`.

- [ ] **Step 4: Run DNF stop-submit smoke**

Use `driver-dnf`, 1 attempt, `relbench_stop_submit_v1`, and a third fresh run id. Report timeout, salvage, contract, score, and duration as smoke evidence only.

- [ ] **Step 5: Conditional combined run**

Run `relbench_contract_stop_v1` only when a single intervention fails specifically because it lacks the other behavior. Use a new run id.

- [ ] **Step 6: Final verification and evidence inspection**

Freshly run Sidecar/full tests, Ruff, format check, `git diff --check`, and inspect each referenced artifact before reporting.

