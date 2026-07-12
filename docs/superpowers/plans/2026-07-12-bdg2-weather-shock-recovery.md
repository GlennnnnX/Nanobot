# BDG2 Weather-Shock Recovery Cascade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add five gold-reliable `bdg2_weather_shock_recovery_cascade` candidates with independent Pandas/DuckDB full-relation oracles and the existing static Generator v2.1 validity gates.

**Architecture:** Extend the existing BDG2 adapter and operator registry, but keep the new trajectory logic in a focused `bdg2_recovery.py` oracle module. The family freezes an 84-day context, selects one weather shock, selects one impacted `primaryspaceusage` group, and then ranks the sustained-recovery burden of buildings inside that group. Existing static artifact, worker, scorer, and metamorphic machinery is reused through explicit closed-set registration.

**Tech Stack:** Python 3.14, Pandas 3, DuckDB 1.5, PyArrow, pytest, JSONL manifests, SHA256 canonical relations.

## Global Constraints

- Follow RED → verify RED → minimal GREEN → full regression → commit for every task.
- Do not change existing M5, Favorita, Recruit, BDG2, or rel-stack answers or evaluator semantics.
- Contexts and all numeric/support gates are frozen before any new baseline run.
- Pandas and DuckDB may share pure serializers only; they may not share cleaned frames, cohort membership, candidate relations, winners, or ranks.
- Every numeric used by a gate or rank is finite and rounded to 12 decimals in the order specified by the design.
- The visible answer has exactly five fields and no additional properties.
- The formal generation run starts from a clean commit and remains `publishable=false` pending human audit.
- Design authority: `docs/superpowers/specs/2026-07-12-static-hard-expansion-design.md`.

---

### Task 1: Register The Recovery Family And Frozen Contexts

**Files:**
- Modify: `public_mtts_generator/v2/static/datasets/bdg2.py`
- Modify: `public_mtts_generator/v2/static/operators/bdg2.py`
- Test: `tests/public_mtts_generator/v2/static/test_bdg2.py`

**Interfaces:**
- Consumes: existing `_context(site_id, start)`, `BDG2Adapter`, `OperatorMetadata`, and `bdg2_question` dispatch.
- Produces: `BDG2_WEATHER_SHOCK_RECOVERY`, `BDG2_RECOVERY_METADATA`, `BDG2_RECOVERY_CONTEXTS`, and `BDG2_RECOVERY_RESERVE_CONTEXT`.

- [ ] **Step 1: Write context and metadata RED tests**

Add assertions that the production contexts are exactly:

```python
[
    ("Panther", "2016-11-14"),
    ("Panther", "2017-06-26"),
    ("Fox", "2017-09-11"),
    ("Peacock", "2017-10-02"),
    ("Fox", "2017-04-24"),
]
```

and the reserve is `Panther@2017-08-07`. Assert that `contexts()` returns the five production anchors, `scan_contexts()` appends the reserve, every horizon is 84 days, and every start is Monday.

Add a metadata/question test with these exact schema fields:

```python
{
    "type": "object",
    "required": [
        "shock_date",
        "primaryspaceusage",
        "building_id",
        "recovery_lag_days",
        "recovery_burden",
    ],
    "properties": {
        "shock_date": {"type": "string"},
        "primaryspaceusage": {"type": "string"},
        "building_id": {"type": "string"},
        "recovery_lag_days": {"type": "integer"},
        "recovery_burden": {"type": "number"},
    },
    "additionalProperties": False,
}
```

The question assertions must cover `[start+35 days, end-9 days]`, the previous-seven-day weather median, response days 1–8, baselines `-14/-21/-28/-35`, the complete trajectory rule, Stage-1 group ordering, building-specific half-acute threshold, earliest two-consecutive-day recovery, and final ranking.

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py \
  -k 'recovery_context or recovery_metadata'
```

Expected: FAIL because recovery constants and dispatch branches do not exist.

- [ ] **Step 3: Add the dataset contexts**

Add:

```python
BDG2_RECOVERY_CONTEXTS = (
    _context("Panther", "2016-11-14"),
    _context("Panther", "2017-06-26"),
    _context("Fox", "2017-09-11"),
    _context("Peacock", "2017-10-02"),
    _context("Fox", "2017-04-24"),
)
BDG2_RECOVERY_RESERVE_CONTEXT = _context("Panther", "2017-08-07")
```

Route the new family through `contexts`, `scan_contexts`, and `materialize` using the unchanged three source roles and 84-day validation.

- [ ] **Step 4: Add operator metadata and the exact question contract**

Define `BDG2_WEATHER_SHOCK_RECOVERY = "bdg2_weather_shock_recovery_cascade"` and metadata with:

```python
DifficultyPolicy(20, 0.02, 30, 8)
```

Use the three existing roles and joins, `date_shift_days=364`, the five-field schema above, and this exact DAG:

```python
(
    "read_source_shaped_tables",
    "derive_fixed_quality_cohort",
    "construct_complete_daily_weather",
    "select_robust_weather_shock",
    "construct_eight_day_building_trajectories",
    "join_four_pre_shock_same_weekday_baselines",
    "apply_daily_quality_reference_and_cv_gates",
    "derive_acute_impact_groups",
    "rank_stage1_impact_group",
    "detect_sustained_half_recovery_in_selected_group",
    "rank_stage2_recovery_burden",
    "emit_compact_answer",
)
```

Freeze these checkpoint names in metadata and derive every value from the
dual-verified `full_answer`:

```python
(
    "raw_meter_count",
    "cohort_size",
    "meter_retention",
    "sqm_retention",
    "cohort_exclusion_counts",
    "weather_candidate_count",
    "shock_score",
    "shock_tie_count",
    "valid_trajectory_count",
    "trajectory_exclusion_counts",
    "supported_group_count",
    "impact_group_count",
    "stage1_winner_key",
    "stage1_runner_up_key",
    "stage1_margin",
    "selected_group_recovery_count",
    "recovery_exclusion_counts",
    "candidate_count",
    "winner_margin",
    "candidate_relation_sha256",
)
```

Register the metadata alongside the existing two BDG2 families.

- [ ] **Step 5: Run GREEN and commit**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py \
  tests/public_mtts_generator/v2/static/test_registry.py
```

Expected: all selected tests PASS.

Commit:

```bash
git add public_mtts_generator/v2/static/datasets/bdg2.py \
  public_mtts_generator/v2/static/operators/bdg2.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
git commit -m "feat: register BDG2 recovery cascade"
```

---

### Task 2: Implement The Pandas Full-Relation Oracle

**Files:**
- Create: `public_mtts_generator/v2/static/oracles/bdg2_recovery.py`
- Modify: `public_mtts_generator/v2/static/oracles/bdg2.py`
- Test: `tests/public_mtts_generator/v2/static/test_bdg2.py`

**Interfaces:**
- Consumes: `MaterializedBundle` and `OracleRun` from `static.contracts`.
- Produces: `execute_bdg2_recovery_pandas(bundle: MaterializedBundle) -> OracleRun`.
- Later task consumes: the canonical relation serializer and full-answer field names established here.

- [ ] **Step 1: Extend the fixture with a deterministic recovery episode**

Use the existing Fox 84-day fixture and the already-frozen weather shock on
`2017-10-21`. Add a helper that scales complete response days while leaving the
four baselines untouched. At least four Office meters and four Education meters
must pass `acute_ratio >= 0.05`; Office must win Stage 1 by at least `0.005`.
Create at least three recovered Office buildings with different first sustained
lags so the expected winner is deterministic.

The RED test must assert the exact visible answer, Stage-1 winner and runner,
selected-group recovery count, eight residuals for the winner, candidate count,
winner key, runner-up key, winner margin, and a hardcoded relation digest.

- [ ] **Step 2: Run the Pandas test and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py \
  -k 'recovery_pandas'
```

Expected: FAIL because `execute_bdg2_recovery_pandas` is missing.

- [ ] **Step 3: Implement independent Pandas cohort and shock selection**

In `bdg2_recovery.py`, independently read source-shaped CSVs and validate:

```text
raw wide-meter ↔ electric metadata exact bijection
finite_count >= 1996
zero_share <= 0.01
longest identical finite run < 168
non-empty primaryspaceusage
finite positive sqm
cohort size >= 30
meter and sqm retention >= 0.9
```

Construct complete daily weather and select the maximum round-12 shock score over
the inclusive `[start+35d, end-9d]` range. Do not call the existing post-shock
Pandas executor or reuse its cohort dataframe.

- [ ] **Step 4: Implement trajectories, Stage 1, and Stage 2**

For every cohort building, compute all eight response days and their four
`-14/-21/-28/-35` baselines. Reject the entire building trajectory when any day
fails completeness, positivity, reference-floor, or CV gates.

Create the complete relation with these stable fields:

```python
{
    "shock_date": str,
    "primaryspaceusage": str,
    "building_id": str,
    "group_meter_count": int,
    "group_sqm_share": float,
    "impacted_count": int,
    "group_impact_score": float,
    "residual_1": float,
    "residual_2": float,
    "residual_3": float,
    "residual_4": float,
    "residual_5": float,
    "residual_6": float,
    "residual_7": float,
    "residual_8": float,
    "acute_ratio": float,
    "recovery_threshold": float,
    "recovery_lag_days": int | None,
    "recovery_burden": float | None,
}
```

Hash identity-sorted canonical rows, including impacted rows outside the winning
group and unrecovered rows. Return `OracleRun` with winner key
`(primaryspaceusage, building_id)`. Populate every checkpoint listed in the design
spec directly inside `full_answer`.

- [ ] **Step 5: Run GREEN and the existing BDG2 oracle regressions**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py
```

Expected: all BDG2 tests PASS, including existing post-shock and load-shape tests.

- [ ] **Step 6: Commit**

```bash
git add public_mtts_generator/v2/static/oracles/bdg2_recovery.py \
  public_mtts_generator/v2/static/oracles/bdg2.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
git commit -m "feat: add BDG2 recovery Pandas oracle"
```

---

### Task 3: Implement The Independent DuckDB Oracle

**Files:**
- Modify: `public_mtts_generator/v2/static/oracles/bdg2_recovery.py`
- Modify: `public_mtts_generator/v2/static/oracles/bdg2.py`
- Test: `tests/public_mtts_generator/v2/static/test_bdg2.py`

**Interfaces:**
- Consumes: the source-shaped bundle and frozen relation field contract from Task 2.
- Produces: `execute_bdg2_recovery_duckdb(bundle: MaterializedBundle) -> OracleRun`.

- [ ] **Step 1: Write the dual-oracle RED test**

Materialize the recovery fixture once, call both executors, and assert equality of:

```python
assert pandas_run.full_answer == duckdb_run.full_answer
assert pandas_run.candidate_count == duckdb_run.candidate_count
assert pandas_run.winner_key == duckdb_run.winner_key
assert pandas_run.runner_up_key == duckdb_run.runner_up_key
assert pandas_run.winner_margin == duckdb_run.winner_margin
assert pandas_run.candidate_relation_sha256 == duckdb_run.candidate_relation_sha256
```

Add adversarial rows covering a null that breaks an identical-value run, an
incomplete response day, a high-CV baseline, a single-day threshold crossing that
must not count as recovery, and a later valid two-day crossing.

- [ ] **Step 2: Run the test and verify RED**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py \
  -k 'recovery_dual_oracle'
```

Expected: FAIL because the DuckDB executor is missing.

- [ ] **Step 3: Implement DuckDB from raw files**

Use DuckDB `UNPIVOT INCLUDE NULLS` for electricity and independently implement the
cohort, weather daily table, shock rank, eight response days, baseline joins,
group aggregation, and first two-consecutive-day recovery. SQL may be split into
temporary views for readability, but it must not consume Pandas-derived IDs,
frames, thresholds, candidates, or winners.

Only the pure canonical serializer may be shared with the Pandas path.

- [ ] **Step 4: Verify GREEN and relation sensitivity**

Run the dual test, then mutate one losing residual by more than the fixed decimal
grid and assert that the digest changes while the winner remains unchanged. Also
shuffle every source table and assert both executors retain the same normalized
relation and answer.

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_bdg2.py
```

Expected: all tests PASS.

- [ ] **Step 5: Commit**

```bash
git add public_mtts_generator/v2/static/oracles/bdg2_recovery.py \
  public_mtts_generator/v2/static/oracles/bdg2.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
git commit -m "feat: add BDG2 recovery DuckDB oracle"
```

---

### Task 4: Wire The Closed Production Pipeline And Metamorphic Contract

**Files:**
- Modify: `public_mtts_generator/v2/static/pipeline.py`
- Modify: `public_mtts_generator/v2/static/metamorphic.py`
- Modify: `public_mtts_generator/v2/static/operators/__init__.py`
- Modify: `public_mtts_generator/v2/static/oracles/__init__.py`
- Test: `tests/public_mtts_generator/v2/static/test_pipeline.py`
- Test: `tests/public_mtts_generator/v2/static/test_static_metamorphic.py`
- Test: `tests/public_mtts_generator/v2/static/test_registry.py`

**Interfaces:**
- Consumes: family constant, metadata, question builder, adapter dispatch, and both oracle executors.
- Produces: a `FamilyRuntime` in `build_default_runtimes`, worker dispatch, row shuffle, and `+364d` shift/inverse-normalization.

- [ ] **Step 1: Write closed-set dispatch RED tests**

Assert that production executors and metadata contain the recovery family, the
default runtime list includes it exactly once, worker jobs accept it, and unknown
families still fail closed.

- [ ] **Step 2: Write metamorphic RED tests**

Assert:

- row shuffle preserves full answer and normalized relation hash;
- `+364d` shifts context, electricity timestamp, weather timestamp, visible
  `shock_date`, and every relation-row `shock_date`;
- entity IDs, residuals, recovery lag, and burden do not change;
- raw shifted relation digest changes;
- inverse-normalized shifted `OracleRun` equals base.

- [ ] **Step 3: Run tests and verify RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_registry.py
```

Expected: failures for missing closed-map entries and normalization branch.

- [ ] **Step 4: Add every explicit map entry**

Add the family to `PRODUCTION_EXECUTORS`, `PRODUCTION_METADATA`, default runtime
definitions, `SHIFT_DAYS_BY_FAMILY`, temporal-column maps, context/diagnostic date
fields, answer date fields, nested relation date fields, and inverse-normalization
dispatch. Do not add generic reflection or fallback behavior.

- [ ] **Step 5: Run GREEN and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_registry.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
```

Commit:

```bash
git add public_mtts_generator/v2/static/pipeline.py \
  public_mtts_generator/v2/static/metamorphic.py \
  public_mtts_generator/v2/static/operators/__init__.py \
  public_mtts_generator/v2/static/oracles/__init__.py \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_registry.py
git commit -m "feat: wire BDG2 recovery production runtime"
```

---

### Task 5: Calibrate Real Anchors Without Agent Feedback

**Files:**
- Modify only if evidence requires changing predeclared production/reserve ordering: `public_mtts_generator/v2/static/datasets/bdg2.py`
- Add golden assertions: `tests/public_mtts_generator/v2/static/test_bdg2.py`

**Interfaces:**
- Consumes: official BDG2 root `/private/tmp/nanobot-benchmark-data/bdg2/raw`.
- Produces: five dual-oracle-admitted production anchors plus at least one reserve or an explicit fail-closed report.

- [ ] **Step 1: Run the family scan from a clean worktree**

Call `scan_family_candidates` for only `BDG2_WEATHER_SHOCK_RECOVERY` with a
600-second per-context timeout and the declared production plus reserve contexts.
Record every accepted, reserve, semantic reject, timeout, and fatal result. Do not
run Nanobot or inspect Agent outputs during calibration.

- [ ] **Step 2: Verify admission**

Require at least five dual-oracle-agreed contexts. For each selected context verify
at least two impact groups, at least two recovered finalists in the winning group,
the fixed Stage-1 margin, the fixed Stage-2 margin rule, complete relation hash, and
unique semantic episode key.

If fewer than five contexts pass, stop this family and report no-go. Do not lower
`0.05`, `0.25`, `0.005`, `0.02`, completeness, retention, or cohort gates.

- [ ] **Step 3: Freeze real-data regressions**

Add at least one hardcoded official-context expected visible answer and relation
digest. The expected digest must be copied from the independently agreed scan
artifact and never generated inside the test.

- [ ] **Step 4: Run all v2 tests and commit any evidence-backed context ordering**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2
git diff --check
```

Expected: all tests PASS and diff check clean.

Commit only when real calibration changed code/tests:

```bash
git add public_mtts_generator/v2/static/datasets/bdg2.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
git commit -m "test: freeze BDG2 recovery real anchors"
```

---

### Task 6: Generate And Audit The Formal Five-Task Expansion

**Files:**
- Modify: `public_mtts_generator/v2/README.md`
- Modify: `README.md`
- Runtime artifacts only: shell-derived `/private/tmp/public_mtts_static35_${COMMIT}_${RUN_DATE}`

**Interfaces:**
- Consumes: clean committed generator, official Recruit/BDG2/rel-stack roots.
- Produces: a new manifest-bound output containing the existing 30 plus five recovery tasks; downstream baseline selects only the recovery task IDs.

- [ ] **Step 1: Update documentation**

Document the seventh family, five recovery anchors, compact output, first-hitting
time semantics, and the command below. Keep the README in Chinese with technical
identifiers in English.

- [ ] **Step 2: Run the complete formal generator from a clean commit**

```bash
COMMIT=$(git rev-parse --short=8 HEAD)
RUN_DATE=$(date +%Y%m%d)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
  -m public_mtts_generator.v2.static.generate_candidates \
  --dataset-root recruit=/private/tmp/nanobot-benchmark-data/recruit/raw \
  --dataset-root bdg2=/private/tmp/nanobot-benchmark-data/bdg2/raw \
  --dataset-root rel_stack=/private/tmp/nanobot-benchmark-data/rel_stack/db \
  --per-operator 5 \
  --context-timeout-seconds 600 \
  --output-root "/private/tmp/public_mtts_static35_${COMMIT}_${RUN_DATE}"
```

- [ ] **Step 3: Verify formal counts and contracts**

Require:

```text
35 base tasks
70 metamorphic tasks
35/35 base dual-oracle passes
70/70 variant dual-oracle passes
105/105 correct-answer scorer passes
420/420 invalid scorer mutations rejected
140/140 required-role deletions rejected
automated_validity_pass=true
publishable=false
git.dirty=false
```

Verify every recovery task has one base, one shuffle, one shift, an existing input
path set, a unique task ID, and one human-audit row.

- [ ] **Step 4: Independently spot-check gold**

For at least two of five recovery tasks, manually trace shock date, selected group,
winner threshold, first two-day crossing, burden arithmetic, runner-up, and
tie-break from source-shaped files. Record the review in the external audit
artifact without changing evaluator-only gold.

- [ ] **Step 5: Commit docs and push**

```bash
git add README.md public_mtts_generator/v2/README.md
git commit -m "docs: add BDG2 recovery generation workflow"
git push origin codex/verifier-guided-mtts-foundation
```

Do not start the Agent baseline until the artifact audit and clean-commit checks
pass.
