# Generator v2.1 Stable-Hard Cascades Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and validate an 8-task Generator v2.1 probe whose difficulty comes from data-dependent multi-stage temporal reasoning while preserving independently executable gold answers.

**Architecture:** Preserve the four Generator v2.0 families and add two new cascade families. Each family uses a fixed physical context, executes Stage 1 to select the only valid Stage 2 search domain, returns a compact 4–5-field answer, and has independent Pandas and DuckDB implementations. The existing artifact, dual-oracle, metamorphic, scorer-mutation and lineage machinery remains the shared validation layer.

**Tech Stack:** Python 3.13+, Pandas 3.0.3, DuckDB 1.5.4, existing `public_mtts_generator.v2` artifacts/validation, pytest, existing Nanobot manifest-bound runner and deterministic evaluator.

> **Execution update (2026-07-11):** 本文保留最初的 8-task preregistration，便于
> 对照实际结果。该 gate 没有通过：formal evidence 只有 4 条 Favorita tasks 达到
> stable-hard，M5、multi-store M5、Olist late-share 与 Olist continuous-delay 均为
> valid-but-easy 或 ambiguity/tie-driven。当前 CLI 是用于复现最新 negative probe 的
> 3 Olist delay + 4 Favorita shape，不应反向改写原始 admission threshold。

## Global Constraints

- Do not modify the baseline prompt to teach either cascade.
- Do not use output-format complexity, timeout or hidden task wording as difficulty.
- Stage 2 candidate scope must be determined by Stage 1 data, not by a question literal or gold-cropped bundle.
- Agent-visible final answer must contain at most five top-level fields.
- Full intermediate arithmetic remains evaluator-only in `checkpoint_contract`.
- Both oracles must independently search all Stage 1 and Stage 2 candidates from the physical bundle.
- Every base task must pass row-order and date-shift metamorphic checks.
- The probe contains exactly two families × four base tasks and sixteen variants.
- Existing Generator v2.0 CLI behavior remains available.
- No skill profile is used in the stable-hard admission run.

---

### Task 1: Register V2.1 Families And Compact Contracts

**Files:**
- Modify: `public_mtts_generator/v2/models.py`
- Modify: `public_mtts_generator/v2/artifacts.py`
- Modify: `tests/public_mtts_generator/v2/test_artifacts.py`

**Interfaces:**
- Adds family `m5_dept_price_cascade` with roles `sales/calendar/prices`.
- Adds family `favorita_promotion_transaction_cascade` with roles `train/items/stores/transactions`.
- Produces compact schemas and ordered checkpoint contracts for both.

- [ ] **Step 1: Write RED artifact tests**

Assert the M5 schema requires exactly `selected_dept_id`, `treated_item_id`, `event_date`, `adjusted_change_pp`. Assert the Favorita schema requires exactly `store_nbr`, `promotion_window`, `current_window`, `sales_delta`, `dominant_driver`. Assert both schemas are closed and their checkpoint order exposes Stage 1 selection before Stage 2 arithmetic.

- [ ] **Step 2: Run RED**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/public_mtts_generator/v2/test_artifacts.py -q
```

Expected: unknown-family failures.

- [ ] **Step 3: Implement minimum models/questions/operator DAG/checkpoints**

M5 question semantics:

1. On `d_1800..d_1855`, form four 14-day department-revenue blocks after wide-to-long, calendar and price joins.
2. For each department, compute the three adjacent percentage changes with previous revenue at least 200; select the department with the smallest median change, tie-breaking by department.
3. Only inside that selected department and `d_1856..d_1911`, search adjacent price weeks, use same-store/same-department stable-price controls, and select maximum absolute adjusted change.

Favorita question semantics:

1. On `2017-04-24..2017-06-18`, find 3–7 day maximal promotion campaigns with explicit-false boundaries and complete lag-7/14/21/28 baselines.
2. Score each campaign by the minimum uplift across the four lag-specific baseline means; select the maximum robust uplift, tie-breaking by store/item/start.
3. Only for the selected store and selected item family, search later complete adjacent 14-day windows through `2017-08-13`, decompose sales change with transactions and sales-per-transaction, and select maximum absolute sales delta.

- [ ] **Step 4: Run GREEN and commit Task 1**

### Task 2: Implement Independent Cascade Oracles

**Files:**
- Create: `public_mtts_generator/v2/cascade_families.py`
- Create: `tests/public_mtts_generator/v2/test_cascade_families.py`
- Modify: `public_mtts_generator/v2/validation.py`

**Interfaces:**
- `execute_cascade_pandas(spec, bundle_dir) -> dict[str, Any]`
- `execute_cascade_duckdb(spec, bundle_dir) -> dict[str, Any]`
- `cascade_candidate_search_metrics(spec, bundle_dir) -> dict[str, int]`
- `assert_cascade_answers_match(primary, oracle) -> None`

- [ ] **Step 1: Write M5 RED fixture**

Create a small source-shaped bundle where the globally strongest price event is outside the Stage 1 department. Assert both oracles select the persistent-decline department and then the best event inside that department. This proves Stage 2 is data-dependent rather than a global search.

- [ ] **Step 2: Run M5 RED**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/public_mtts_generator/v2/test_cascade_families.py -k m5 -q
```

- [ ] **Step 3: Implement minimum M5 Pandas and DuckDB searches**

DuckDB must express both stages in SQL and cannot receive the Pandas-selected department as a parameter.

- [ ] **Step 4: Write Favorita RED fixture**

Create a bundle where pooled-baseline uplift and minimum-lag uplift choose different campaigns, and where the global transaction winner belongs to a different family. Assert both oracles select by minimum-lag uplift and restrict Stage 2 to the selected campaign's store-family.

- [ ] **Step 5: Implement minimum Favorita Pandas and DuckDB searches**

DuckDB must derive selected campaign and selected family in CTEs used by the decomposition query; it cannot receive the Pandas winner.

- [ ] **Step 6: Run full cascade GREEN and existing oracle regressions**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/public_mtts_generator/v2/test_cascade_families.py \
  tests/public_mtts_generator/v2/test_m5_families.py \
  tests/public_mtts_generator/v2/test_favorita_families.py -q
```

- [ ] **Step 7: Commit Task 2**

### Task 3: Add V2.1 Source Materialization And 8-Task CLI

**Files:**
- Modify: `public_mtts_generator/v2/sources.py`
- Modify: `public_mtts_generator/v2/generate_pilot.py`
- Create: `public_mtts_generator/v2/generate_v21_pilot.py`
- Modify: `tests/public_mtts_generator/v2/test_sources.py`
- Create: `tests/public_mtts_generator/v2/test_generate_v21_pilot.py`

**Interfaces:**
- `M5Source.cascade_contexts()` returns store-only contexts.
- `FavoritaSource.cascade_contexts()` returns state/store-type contexts with sufficient promotion and transaction coverage.
- `generate_v21_pilot(...)` writes 8 base and 16 variant artifacts.
- Existing `generate_pilot(...)` continues writing the original 20/40 v2.0 shape.

- [ ] **Step 1: Write source and orchestration RED tests**

Assert M5 materialization keeps all departments for one store over `d_1800..d_1911`. Assert Favorita cascade materialization includes four roles and `2017-04-24..2017-08-13`. Stub context/oracle boundaries and assert v2.1 target count is four per family without changing the old default count five.

- [ ] **Step 2: Run RED**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest \
  tests/public_mtts_generator/v2/test_sources.py \
  tests/public_mtts_generator/v2/test_generate_v21_pilot.py -q
```

- [ ] **Step 3: Implement context discovery, materialization and dynamic pilot counts**

Keep context selection SHA-ranked and fixed-horizon. Do not preselect the winning department, campaign, item, family, event or window during materialization.

- [ ] **Step 4: Wire validation dispatch and semantic table necessity**

Both cascade families must pass missing-table rejection, role-value counterfactual dependence, scorer mutation rejection and agent-artifact leakage checks.

- [ ] **Step 5: Run focused GREEN and commit Task 3**

### Task 4: Generate And Audit The Real 8-Task Candidate Pilot

**Files:**
- Output only: `/private/tmp/public_mtts_v21_candidate_<timestamp>/`
- Modify after evidence: `docs/superpowers/specs/2026-07-10-verifier-guided-mtts-pilot-calibration.md`
- Modify: `README.md`
- Modify: `public_mtts_generator/v2/README.md`

- [ ] **Step 1: Run the real generator**

```bash
python3 -m public_mtts_generator.v2.generate_v21_pilot \
  --output-root /private/tmp/public_mtts_v21_candidate_<timestamp> \
  --m5-root /Users/glenxin/Desktop/Nanobot/data/raw/m5 \
  --favorita-root /Users/glenxin/Desktop/Nanobot/data/raw/favorita \
  --favorita-train-cache /private/tmp/favorita_2017-04-24_2017-08-13.parquet
```

Expected automated gate: 8 base, 16 variants, 8/8 dual-oracle base, 16/16 variant oracle/metamorphic, zero leakage, all table-necessity/scorer mutations rejected.

- [ ] **Step 2: Inspect task questions, schemas, gold and runner-up margins**

Record selected Stage 1/Stage 2 checkpoints, candidate counts, margins and table sizes. Reject ambiguous wording, degenerate zero denominators, near-ties below frozen margin floors or tasks whose Stage 2 domain has fewer than three eligible candidates.

- [ ] **Step 3: Complete an AI audit without marking human review complete**

Write a separate machine audit report. Keep `human_audit_checklist.csv` statuses `pending` unless a human reviewer signs them.

- [ ] **Step 4: Update user-visible Generator v2.1 documentation**

Document the new CLI, two cascade semantics, 8-task gate and the fact that long tool traces are behavior metrics rather than difficulty proof.

### Task 5: Run The No-Skill Stable-Hard Admission Gate

**Files:**
- Output only: `/private/tmp/public_mtts_v21_baseline_r{1,2,3}/`
- Modify after evidence: calibration note and candidate pilot validation report/reporting eligibility only if justified.

- [ ] **Step 1: Run three manifest-bound no-skill repeats**

Use the same model/provider/config, `--parallel-workers 3`, isolated workspaces and 600-second timeout. No skill cards or task-specific prompt changes.

- [ ] **Step 2: Evaluate all runs against their bound gold and manifests**

Do not treat runner return code alone as success. Require `run_status=ok`, parse/schema validity and deterministic strict score.

- [ ] **Step 3: Compute admission metrics**

Pass only if:

- each task has at least `2/3` runner-valid repeats;
- at least `6/8` tasks have strict `pass_count <= 1/3`;
- parse+schema pass at least 90%；
- reasoning failures are at least 80% of non-pass outcomes；
- neither family relies on timeout/provider/contract failure for hardness。

- [ ] **Step 4: Decide from evidence**

If the gate passes, preserve the 8-task set for human audit and expansion to 20. If it fails, diagnose whether the cascade collapsed into one flat script, adjust only semantic difficulty, and rerun a newly hashed candidate set; do not weaken gold/scorer contracts.

### Task 6: Full Verification And PR Update

**Files:**
- All modified Generator v2.1 code, tests and docs.

- [ ] **Step 1: Run focused Generator tests**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/public_mtts_generator/v2 -q
```

- [ ] **Step 2: Run full repository tests**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests evaluation/tests -q
```

- [ ] **Step 3: Run diff/leakage verification**

```bash
git diff --check
git status --short
```

- [ ] **Step 4: Commit and push to `codex/verifier-guided-mtts-foundation`**

Do not claim stable-hard success unless the fresh three-repeat gate proves it. If implementation is valid but the hardness gate fails, report that negative result explicitly and leave the next semantic revision unclaimed.
