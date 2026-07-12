# Walmart Markdown Delayed-Rebound Cascade Implementation Plan v2

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Track steps with the checkbox syntax below.

**Goal:** Add five episode-diverse `walmart_markdown_delayed_rebound_cascade` tasks with independent exact-cent Pandas/DuckDB gold, full two-stage relation hashing, and two metamorphic variants per task, then generate an `authenticated_kaggle / internal_only` artifact suitable for no-skill hardness mining.

**Architecture:** Add one Walmart adapter, operator module, and oracle module to the existing registry-driven static stack. The adapter verifies the authenticated Kaggle Download All components and extracted core raw files through the adjacent `source_manifest.json` plus hardcoded component/raw SHA256 values. The byte-identical Europe PMC copy is corroborating evidence only and is not the production trust root. Pandas and DuckDB independently construct and rank exact integer relations; only pure decimal formatting and canonical relation serialization are shared.

**Tech Stack:** Python 3.14, Pandas 3, DuckDB 1.5, `Decimal`, integer cents/mills, pytest, strict JSONL, SHA256.

## Global Constraints

- Binding design: `docs/superpowers/specs/2026-07-12-static-hard-expansion-design.md`, updated in Task 1 with the exact contexts, gates, and arithmetic frozen below. `/private/tmp/walmart_calibration_evidence.md` is discovery evidence only and is not required to execute this plan.
- Binding Stage-2 formula:

  ```text
  delayed_rebound =
      (sales[t+14] + sales[t+21] - sales[t] - sales[t+7]) / 2
  ```

  Store 22 / Dept 5 is the 2x-error guard: `(29568.25 + 21220.24 - 18452.40 - 18404.38) / 2 = 6965.855`.
- Parse `MarkDown1..5` and `Weekly_Sales` from text as exact cents; parse `Size` as a positive integer. Never rank or hash binary floats.
- Stage 1 ranks a signed integer scaled to 12 decimals. Stage 2 ranks signed integer mills. Convert to a JSON number only after exact selection and relation hashing.
- In the visible question, Stage 1 uses the displayed derived `1000 * currency_delta / Size` intensity scale and its `10.0` margin. Stage 2, its `500.0` margin, and returned `delayed_rebound` use source currency units; integer cents/mills are internal exact representations only and the output is `integer_mills / 1000`.
- Both oracles independently read source-shaped files, validate values, construct joins/candidates, apply gates, and select winners. Shared code is limited to pure integer-to-decimal formatting and canonical serialization.
- Each task has three physical tables and the two substantive joins `features.Store = stores.Store` and `train.(Store,Date) = features.(Store,Date)`.
- The visible answer has exactly four fields: `event_date`, `store`, `dept`, `delayed_rebound`.
- The full Stage-1 relation and one Stage-2 department relation for every Stage-1 key, including empty groups, are evaluator-only.
- The five production contexts are fixed from source-only calibration. The reserve is audited but is not automatically scanned or selected.
- Raw source, source manifest, materialized bundles, generated tasks, and audits remain under `/private/tmp`; no Walmart data is added to git.
- Authenticated Kaggle bytes are approved for internal generation, human gold audit, and no-skill hardness mining. Because `rules_capture` is still null and redistribution review is incomplete, they are not yet approved for formal/headline/public release.
- Do not modify `static.contracts`, existing dataset adapters, `static.artifacts`, hybrid benchmark scoring, or any skill/profile/prompt intervention.

## Exact Numeric Contract

```text
money source text        Decimal with 0, 1, or 2 fractional digits
money internal value     signed integer cents
Stage-1 numerator        10 * (current_markdown_cents - prior_markdown_cents)
Stage-1 rank             half-even(numerator / Size, 12), stored as scaled int
Stage-1 hash text        exactly 12 fractional digits
Stage-2 cents numerator  late14 + late21 - current - next7
Stage-2 rank             cents numerator * 5, stored as integer mills
Stage-2 hash text        exactly 3 fractional digits
```

Exact Stage-1 regression:

```text
Store 22 current total = 160510.61
Store 22 prior total   =  50296.64
Size                   =    119557
scaled-12 result       = 921852923710030
canonical text         = 921.852923710030
```

## Verified Current Interfaces

- `MaterializedBundle(context, table_roles, diagnostics, bundle_dir)` and `OracleRun(full_answer, candidate_count, winner_key, runner_up_key, winner_margin, candidate_relation_sha256)` are the existing wire contracts; do not extend them.
- `ExecutorPair` expects `Callable[[str, MaterializedBundle], OracleRun]`, so both Walmart executors retain the `(family, bundle)` dispatcher signature.
- `build_default_runtimes(dataset_roots)` currently validates an exact dataset-name set; add `walmart` there rather than creating a parallel runner.
- `generate_candidates._source_hashes()` already calls `adapter.source_hashes()` and adds the adjacent `source_manifest.json` hash. Reuse it without changing artifact schemas.
- `generate_candidates._registered_runtimes()` currently registers adapters positionally; use a dataset-keyed adapter map because the incoming third BDG2 runtime shifts later positions.
- `metamorphic.py` uses explicit closed maps and `normalize_shifted_oracle_run`; add Walmart entries rather than generic family reflection.

---

### Task 1: Add The Walmart Source Adapter And Operator Contract

**Files:**
- Modify: `docs/superpowers/specs/2026-07-12-static-hard-expansion-design.md`
- Create: `public_mtts_generator/v2/static/datasets/walmart.py`
- Create: `public_mtts_generator/v2/static/operators/walmart.py`
- Create: `tests/public_mtts_generator/v2/static/test_walmart.py`

**Interfaces:**
- `WalmartAdapter(source_root: Path, *, source_manifest_path: Path | None = None)`.
- `WalmartAdapter.source_hashes() -> dict[str, str]`.
- `WalmartAdapter.contexts(family)`, `scan_contexts(family)`, and `materialize(family, context, output_dir)`.
- `WALMART_MARKDOWN_DELAYED_REBOUND = "walmart_markdown_delayed_rebound_cascade"`.
- `WALMART_MARKDOWN_DELAYED_REBOUND_METADATA`, `walmart_question`, and `register_walmart`.

- [ ] **Step 0: Update the tracked design authority**

Before code, replace the preliminary Walmart windows with the five episode-diverse
production contexts and one reserve from the calibration evidence. Freeze the
Stage-1 margin `>=10.0`, Stage-2 margin `>=500.0`, exact-cent/scaled-integer
numeric contract, and the Store-22 mean-difference guard `6965.855`. State that
the production source is the authenticated Kaggle Download All bundle with
frozen component and raw hashes. Record that the Europe PMC supplement is only
a byte-identical corroborating mirror. Source authenticity is sufficient for
internal mining; formal/headline/public-release promotion remains pending
competition rules/license capture and redistribution review. Do not change the
already approved BDG2 section.

- [ ] **Step 1: Write adapter RED tests**

Freeze these constants and contexts:

```python
WALMART_OFFICIAL_COMPONENT_SHA256 = {
    "features.csv.zip": "8b54e6b20da0d1217fe731f37ad8b45656865877fb7b8671d5c792ce3e3f9403",
    "sampleSubmission.csv.zip": "ed74026bec7fc83e4ca3d0dc534f6a4896e3b9b69b0e5763025429d0837ed7a4",
    "stores.csv": "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3",
    "test.csv.zip": "656b9285044fa1ac89d85d0a1f065377829518c25c5e589a1bd47ed4d43136fb",
    "train.csv.zip": "21c9589eb7b33277b43a3d08877af599b12f772456dddb62f85acd5c2bfa5d34",
}
WALMART_RAW_SHA256 = {
    "train.csv": "65834f65a2ddccc85d8f4bf6544f73625be553f8ca5f8fdee976b9d0c900e95d",
    "features.csv": "56f4892cbfcd018afcb8703f8885bd520ef4bfdc4ee5d2f856cac6a1a3330de6",
    "stores.csv": "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3",
}
WALMART_CONTEXTS = (
    _context("2011-11-04", "2012-02-24"),
    _context("2012-02-10", "2012-06-01"),
    _context("2012-02-24", "2012-06-15"),
    _context("2012-03-02", "2012-06-22"),
    _context("2012-06-15", "2012-10-05"),
)
WALMART_RESERVE_CONTEXT = _context("2012-03-23", "2012-07-13")
```

Freeze physical-file identity in `source_hashes()` instead of merging the two
basename maps. Its exact return value is:

```python
{
    **{
        f"archive/{name}": digest
        for name, digest in WALMART_OFFICIAL_COMPONENT_SHA256.items()
    },
    **{f"raw/{name}": digest for name, digest in WALMART_RAW_SHA256.items()},
}
```

This binds eight physical files and prevents sibling `archive/stores.csv` and
`raw/stores.csv` from collapsing onto one `stores.csv` key. Existing
`generate_candidates._source_hashes()` separately adds the ninth key,
`source_manifest.json`.

`_context` must add `horizon_start = window_start-28d` and `horizon_end = window_end+21d`. Assert `scan_contexts()` returns exactly the five production contexts; `materialize()` also accepts the reserve for offline audit.

Create source-shaped fixture CSVs under `fixture_root/raw`, five component files under `fixture_root/archive`, and `fixture_root/source_manifest.json`. Assert hardcoded raw/component hashes are the trust root, manifest status is `authenticated_kaggle`, and cached `source_hashes()` cannot be changed by later manifest edits. Test mismatched component/raw hashes, missing manifest, duplicate keys, non-Friday dates, unknown stores, missing train-feature keys, mismatched `IsHoliday`, invalid `Size`, malformed money, and undeclared contexts.

Synthetic fixtures cannot match production hashes. Follow the existing BDG2
test pattern with a `_trust_fixture()` helper: monkeypatch
`WALMART_OFFICIAL_COMPONENT_SHA256` and `WALMART_RAW_SHA256` to the fixture
bytes, then rewrite the manifest's exact `component_archives` and `raw_files`
maps to the same hashes. After every semantic fixture mutation,
`_trust_fixture()` performs both the constant refresh and manifest rewrite.
Hash-tamper tests must deliberately skip both refresh operations. Add a separate
literal regression that freezes all five official component hashes and all three
production raw hashes. Only `train/features/stores` enter the generator;
`test/sampleSubmission` exist solely to freeze complete Download All provenance.

- [ ] **Step 2: Run adapter RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'adapter or source or context or materialize'
```

Expected: collection fails because `datasets.walmart` does not exist.

- [ ] **Step 3: Implement adapter and fixed-horizon materialization**

Follow the existing manifest-discovery/hash-cache pattern, but require the Walmart manifest. Discover it only at `source_root/source_manifest.json` or `source_root.parent/source_manifest.json`. Validate exact `manifest_schema_version`, `dataset="walmart"`, `provenance_status="authenticated_kaggle"`, `source_kind="kaggle_competition_download_all"`, `source_ref="walmart-recruiting-store-sales-forecasting"`, `authenticated_kaggle_download=true`, the exact five-key `component_archives` map, and the exact three-key `raw_files` map against code trust constants. Resolve component bytes only under `source_root.parent / "archive"` using hardcoded basenames; do not accept manifest-controlled paths. Compare all component and raw bytes before caching. Return path-qualified `archive/<basename>` and `raw/<basename>` keys so the two physical `stores.csv` files remain separately manifest-bound. Treat `download_attestation`, `mirror_equivalence`, and `rules_capture` as provenance metadata rather than a substitute for byte validation. Read all CSV columns with `dtype=str, keep_default_na=False`, validate globally, and preserve money text when writing bundles.

Materialize exactly:

```text
train:    horizon_start <= Date < horizon_end, every Store/Dept row
features: horizon_start <= Date < horizon_end, every Store row
stores:   every source Store row
```

Diagnostics include horizons, global/materialized row counts, and the exact joined train-row count. Do not winner-crop or department-crop.

- [ ] **Step 4: Write operator RED tests**

Assert weekly date-only axes for `train.Date` and `features.Date`, `date_shift_days=364`, and these two substantive joins:

```python
(
    JoinEdge("features", "stores", ("Store",)),
    JoinEdge("train", "features", ("Store", "Date")),
)
```

Freeze this operator DAG:

```python
(
    "read_source_shaped_tables_as_exact_text",
    "join_features_to_store_size",
    "self_join_features_at_t_minus_28_days",
    "construct_complete_stage1_candidate_relation",
    "apply_stage1_support_and_margin_gates",
    "freeze_stage1_store_date_winner",
    "join_train_sales_on_store_and_date",
    "construct_four_week_department_relation_for_every_stage1_key",
    "apply_selected_stage1_department_support_gate",
    "rank_delayed_mean_rebound",
    "emit_compact_answer",
)
```

Use:

```python
DifficultyPolicy(30, 10.0, 10, 8)
```

Freeze the schema:

```python
{
    "type": "object",
    "required": ["event_date", "store", "dept", "delayed_rebound"],
    "properties": {
        "event_date": {"type": "string"},
        "store": {"type": "integer"},
        "dept": {"type": "integer"},
        "delayed_rebound": {"type": "number"},
    },
    "additionalProperties": False,
}
```

Freeze checkpoint names:

```python
(
    "stage1_candidate_count", "stage1_store_count", "stage1_date_count",
    "stage1_winner_key", "stage1_runner_up_key", "stage1_winner_inputs",
    "stage1_winner_markdown_intensity_delta", "stage1_winner_margin",
    "stage2_complete_department_count", "stage2_winner_key",
    "stage2_runner_up_key", "stage2_winner_inputs", "stage2_winner_margin",
    "stage_relations_sha256", "candidate_relation_sha256",
)
```

Question assertions cover the half-open event window, exact `t-28d` self-join, all ten nonnegative markdown cells, `30/10/8` support, Stage-1 ordering/margin, exact four sales weeks, 20 departments, the binding division by two, Stage-2 ordering/margin, and the four-field answer. Assert the raw sum-difference equation does not appear.

- [ ] **Step 5: Run operator RED, implement metadata/question/registration, then GREEN**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'metadata or question or registration'
```

Expected RED: `operators.walmart` is missing. Implement only the declared contract, then run:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  tests/public_mtts_generator/v2/static/test_registry.py
```

- [ ] **Step 6: Commit**

```bash
git add public_mtts_generator/v2/static/datasets/walmart.py \
  public_mtts_generator/v2/static/operators/walmart.py \
  docs/superpowers/specs/2026-07-12-static-hard-expansion-design.md \
  tests/public_mtts_generator/v2/static/test_walmart.py
git commit -m "feat: add Walmart rebound source contract"
```

---

### Task 2: Implement The Exact Pandas Full-Relation Oracle

**Files:**
- Create: `public_mtts_generator/v2/static/oracles/walmart.py`
- Modify: `tests/public_mtts_generator/v2/static/test_walmart.py`

**Interfaces:**
- `execute_walmart_pandas(family: str, bundle: MaterializedBundle) -> OracleRun`.
- Pure shared helpers `_round_ratio_half_even`, `_format_scaled`, `_json_number_from_scaled`, `_walmart_relation_payload`, and `_walmart_relation_hashes`.

- [ ] **Step 1: Write exact arithmetic and relation RED tests**

```python
assert _round_ratio_half_even(110_213_970, 119_557, 12) == 921_852_923_710_030
assert _format_scaled(921_852_923_710_030, 12) == "921.852923710030"
rebound_mills = (2_956_825 + 2_122_024 - 1_845_240 - 1_840_438) * 5
assert rebound_mills == 6_965_855
assert _format_scaled(rebound_mills, 3) == "6965.855"
```

Cover positive/negative half-even ties, malformed/more-than-cent money, negative sales, and non-finite text.

Canonical Stage-1 rows contain Store/date/type/Size, current/prior/delta money strings, and fixed-12 intensity. Canonical Stage-2 rows contain Store/date/Dept, all four dates/sales strings, and fixed-3 rebound. Sort Stage 1 by `(store,event_date)`, Stage 2 by `(store,event_date,dept)`, and nest `stage2_by_stage1` for every Stage-1 key, including `rows=[]`. Freeze one unit-fixture combined digest; changing a losing row must change it.

Freeze the checkpoint input shapes exactly:

```python
stage1_winner_inputs = {
    "store": int,
    "event_date": str,
    "comparison_date": str,
    "size": int,
    "current_markdown": str,
    "prior_markdown": str,
}
stage2_winner_inputs = {
    "store": int,
    "dept": int,
    "date_t0": str,
    "date_t7": str,
    "date_t14": str,
    "date_t21": str,
    "sales_t0": str,
    "sales_t7": str,
    "sales_t14": str,
    "sales_t21": str,
}
```

All money values in these checkpoints are canonical strings; their date fields
are part of the metamorphic inverse-normalization contract.

- [ ] **Step 2: Run RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'exact or relation or pandas'
```

Expected: FAIL because `oracles.walmart` is missing.

- [ ] **Step 3: Implement independent Pandas selection**

Read bundle CSVs as text and parse money with `Decimal` to integer cents. Build the full feature/store/28-day relation before ranking. Compute Stage-1 scaled integers, enforce `30 candidates / 10 stores / 8 dates`, rank `scaled DESC, Date ASC, Store ASC`, and enforce positive winner plus `10 * 10**12` scaled margin.

For every Stage-1 key, construct all departments having exact `t,t+7,t+14,t+21`. For the frozen Stage-1 winner require 20 departments, rank `rebound_mills DESC, Dept ASC`, and enforce positive winner plus `500_000` mills margin.

`OracleRun.candidate_count` is Stage-1 count; winner/runner keys are `(store,event_date)`; bookkeeping `winner_margin` is the Stage-1 margin converted only at the JSON boundary. Include context/horizon dates and every declared checkpoint in `full_answer`. Hash canonical strings, never floats.

- [ ] **Step 4: Run GREEN and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'exact or relation or pandas'
git diff --check
git add public_mtts_generator/v2/static/oracles/walmart.py \
  tests/public_mtts_generator/v2/static/test_walmart.py
git commit -m "feat: add exact Walmart Pandas oracle"
```

---

### Task 3: Implement The Independent Exact DuckDB Oracle

**Files:**
- Modify: `public_mtts_generator/v2/static/oracles/walmart.py`
- Modify: `tests/public_mtts_generator/v2/static/test_walmart.py`

**Interfaces:**
- `execute_walmart_duckdb(family: str, bundle: MaterializedBundle) -> OracleRun`.
- Consumes only the pure canonical serializer from Task 2; it cannot consume Pandas frames, IDs, candidates, ranks, or winners.

- [ ] **Step 1: Write dual-oracle RED tests**

Assert exact equality of `full_answer`, count, keys, margin, stage hashes, and combined hash. Add adversarial fixture rows for `NA`/negative markdown, one-decimal cents, negative sales, missing `t+21`, a three-decimal token, and exact Stage-1/Stage-2 ties.

- [ ] **Step 2: Run RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'duckdb or dual_oracle'
```

Expected: FAIL because the DuckDB executor is missing.

- [ ] **Step 3: Implement independent DuckDB SQL**

Use `read_csv_auto(..., all_varchar=true)`, strict money regexes, `DECIMAL(18,2)` only for parsing, and `HUGEINT` cents for arithmetic. Decimal division returns `DOUBLE`, so implement exact half-even division with integer `//` and `%`:

```sql
sign(n) * (
  (abs(n)::HUGEINT * 1000000000000 // d)
  + CASE
      WHEN 2 * (abs(n)::HUGEINT * 1000000000000 % d) > d THEN 1
      WHEN 2 * (abs(n)::HUGEINT * 1000000000000 % d) = d
           AND ((abs(n)::HUGEINT * 1000000000000 // d) % 2) = 1 THEN 1
      ELSE 0
    END
)
```

Independently construct both full relations, gates, rankings, and `full_answer`. Fetch exact integers/date strings and call only the shared serializer at the end.

- [ ] **Step 4: Run GREEN, sensitivity checks, and commit**

Shuffle fixture rows and mutate one losing sale by one cent; both engines must preserve the winner while the relevant relation hash changes. Delete each required role and require both engines to reject.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py
git diff --check
git add public_mtts_generator/v2/static/oracles/walmart.py \
  tests/public_mtts_generator/v2/static/test_walmart.py
git commit -m "feat: add exact Walmart DuckDB oracle"
```

---

### Task 4: Wire Production Dispatch And Metamorphic Validation

**Files:**
- Modify: `public_mtts_generator/v2/static/pipeline.py`
- Modify: `public_mtts_generator/v2/static/metamorphic.py`
- Modify: `public_mtts_generator/v2/static/generate_candidates.py`
- Modify: `tests/public_mtts_generator/v2/static/test_pipeline.py`
- Modify: `tests/public_mtts_generator/v2/static/test_static_metamorphic.py`
- Modify: `tests/public_mtts_generator/v2/static/test_generate_candidates.py`
- Modify: `tests/public_mtts_generator/v2/static/test_registry.py`

**Interfaces:**
- Adds Walmart to `PRODUCTION_EXECUTORS`, `PRODUCTION_METADATA`, and `build_default_runtimes`.
- Default roots become exactly `recruit`, `bdg2`, `rel_stack`, `walmart`.
- Adds Walmart registration in `_registered_runtimes` and its source hash to existing manifest plumbing.
- Adds `+364d` shift and inverse normalization through the existing closed family maps.

- [ ] **Step 1: Write dispatch RED tests**

Primary case: with BDG2 recovery merged first, assert eight families and 8 runtimes (Recruit 2, BDG2 3, rel-stack 2, Walmart 1). Fallback case: if recovery is not yet merged, assert the existing six plus Walmart without adding or deleting BDG2 work. Preserve all entries present at Task 4 start. Assert the Walmart runtime policy is `frozen_calibrated_anchor_pool` and all Walmart worker jobs require exactly three roles.

Replace positional adapter selection in `_registered_runtimes` with a dataset-keyed map, then explicitly call `register_recruit`, `register_bdg2`, `register_rel_stack`, and `register_walmart`. This is required because three BDG2 runtimes shift later tuple indices.

- [ ] **Step 2: Write metamorphic RED tests**

For Walmart:

```python
_TEMPORAL_COLUMNS[family] = {"train": ("Date",), "features": ("Date",)}
_CONTEXT_DATE_FIELDS[family] = (
    "window_start", "window_end", "horizon_start", "horizon_end"
)
_DIAGNOSTIC_DATE_FIELDS[family] = ("horizon_start", "horizon_end")
```

Assert `+364d` shifts both fact-table dates and all context/diagnostic dates, preserves Friday alignment, and leaves `stores.csv` unchanged. Change generic CSV shuffle/shift reads to `dtype=str, keep_default_na=False`; test that `18452.40`, `0.00`, and `NA` remain text-equivalent.

Inverse-normalize visible `event_date`, context/horizon fields, `stage1_winner_key[1]`, `stage1_runner_up_key[1]`, and OracleRun winner/runner date components. Also inverse-shift `stage1_winner_inputs.event_date`, `stage1_winner_inputs.comparison_date`, and all four `stage2_winner_inputs.date_t*` fields. Require tests to compare the complete recursively non-hash payload, not a hand-picked subset:

```text
row shuffle: complete OracleRun unchanged
date shift: raw relation hashes change
inverse-normalized shifted payload excluding hash fields: base match
-364d roundtrip: complete OracleRun restored
```

- [ ] **Step 3: Run RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_generate_candidates.py \
  tests/public_mtts_generator/v2/static/test_registry.py
```

Expected: failures identify every missing Walmart closed-map/root/registration branch.

- [ ] **Step 4: Implement explicit branches and run GREEN**

Do not add reflection/fallback dispatch. Do not change scorer/artifact semantics.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_generate_candidates.py \
  tests/public_mtts_generator/v2/static/test_registry.py \
  tests/public_mtts_generator/v2/static/test_walmart.py
```

- [ ] **Step 5: Commit**

```bash
git add public_mtts_generator/v2/static/pipeline.py \
  public_mtts_generator/v2/static/metamorphic.py \
  public_mtts_generator/v2/static/generate_candidates.py \
  tests/public_mtts_generator/v2/static/test_pipeline.py \
  tests/public_mtts_generator/v2/static/test_static_metamorphic.py \
  tests/public_mtts_generator/v2/static/test_generate_candidates.py \
  tests/public_mtts_generator/v2/static/test_registry.py
git commit -m "feat: wire Walmart static generation"
```

---

### Task 5: Calibrate And Freeze Real Walmart Gold

**Files:**
- Modify: `tests/public_mtts_generator/v2/static/test_walmart.py`
- Modify only if a production context fails source-only gates: `public_mtts_generator/v2/static/datasets/walmart.py`
- Runtime only: `/private/tmp/nanobot-benchmark-data/walmart/official/source_manifest.json`
- Runtime only: `/private/tmp/walmart_dual_oracle_audit.json`

**Interfaces:**
- Receives `/private/tmp/nanobot-benchmark-data/walmart/official/raw` as
  `source_root` and consumes the complete frozen package consisting of sibling
  `archive/`, `raw/`, and `source_manifest.json`.
- Produces six source-only dual-oracle summaries (five production plus reserve) and hardcoded real-data gold regressions.

- [ ] **Step 1: Verify RED before adding the real regression**

```bash
WALMART_REAL_DATA_ROOT=/private/tmp/nanobot-benchmark-data/walmart/official/raw \
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py::test_walmart_real_calibrated_contexts
```

Expected: the node is not found.

- [ ] **Step 2: Verify the frozen authenticated Kaggle source manifest**

Verify `/private/tmp/nanobot-benchmark-data/walmart/official/source_manifest.json`
against the hardcoded five-component and three-raw-file hashes. Also verify that
the `features.csv.zip` and `train.csv.zip` members extract byte-identically to the
frozen raw files and that direct `stores.csv` matches both maps. Require this
boundary:

```json
{
  "manifest_schema_version": "walmart_source_manifest_v1",
  "dataset": "walmart",
  "provenance_status": "authenticated_kaggle",
  "source_kind": "kaggle_competition_download_all",
  "source_ref": "walmart-recruiting-store-sales-forecasting",
  "authenticated_kaggle_download": true,
  "component_archives": {
    "features.csv.zip": "8b54e6b20da0d1217fe731f37ad8b45656865877fb7b8671d5c792ce3e3f9403",
    "sampleSubmission.csv.zip": "ed74026bec7fc83e4ca3d0dc534f6a4896e3b9b69b0e5763025429d0837ed7a4",
    "stores.csv": "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3",
    "test.csv.zip": "656b9285044fa1ac89d85d0a1f065377829518c25c5e589a1bd47ed4d43136fb",
    "train.csv.zip": "21c9589eb7b33277b43a3d08877af599b12f772456dddb62f85acd5c2bfa5d34"
  },
  "raw_files": {
    "train.csv": "65834f65a2ddccc85d8f4bf6544f73625be553f8ca5f8fdee976b9d0c900e95d",
    "features.csv": "56f4892cbfcd018afcb8703f8885bd520ef4bfdc4ee5d2f856cac6a1a3330de6",
    "stores.csv": "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"
  },
  "rules_capture": null,
  "redistribution_status": "internal_only_do_not_commit_raw_or_materialized_rows"
}
```

The authenticated user attestation plus frozen byte hashes closes the source gap
for internal mining; it is not a Kaggle cryptographic signature. Keep
`rules_capture=null` and internal-only status until the rules/license and
redistribution review are archived.

- [ ] **Step 3: Run both oracles on five contexts plus reserve**

Use a temporary materialization directory and write only context, visible answer, support, margins, stage hashes, and combined hash to `/private/tmp/walmart_dual_oracle_audit.json`. Do not run or inspect any Agent.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - > /private/tmp/walmart_dual_oracle_audit.json <<'PY'
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from public_mtts_generator.v2.static.datasets.walmart import (
    WALMART_RESERVE_CONTEXT,
    WalmartAdapter,
)
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
)
from public_mtts_generator.v2.static.oracles.walmart import (
    execute_walmart_duckdb,
    execute_walmart_pandas,
)
from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

root = Path("/private/tmp/nanobot-benchmark-data/walmart/official/raw")
adapter = WalmartAdapter(root)
adapter.source_hashes()
contexts = [
    *adapter.contexts(WALMART_MARKDOWN_DELAYED_REBOUND),
    WALMART_RESERVE_CONTEXT,
]
rows = []
with TemporaryDirectory(prefix="walmart-gold-") as temporary:
    for index, context in enumerate(contexts):
        bundle = adapter.materialize(
            WALMART_MARKDOWN_DELAYED_REBOUND,
            context,
            Path(temporary) / str(index),
        )
        pandas_run = execute_walmart_pandas(
            WALMART_MARKDOWN_DELAYED_REBOUND, bundle
        )
        duckdb_run = execute_walmart_duckdb(
            WALMART_MARKDOWN_DELAYED_REBOUND, bundle
        )
        assert_oracle_runs_match(pandas_run, duckdb_run)
        rows.append({
            "context": context,
            "full_answer": pandas_run.full_answer,
            "candidate_count": pandas_run.candidate_count,
            "winner_key": list(pandas_run.winner_key),
            "runner_up_key": list(pandas_run.runner_up_key or ()),
            "winner_margin": pandas_run.winner_margin,
            "candidate_relation_sha256": pandas_run.candidate_relation_sha256,
        })
print(json.dumps(rows, indent=2, sort_keys=True))
PY
```

Require these binding rows:

| window | winner | Dept | delayed_rebound | departments |
|---|---:|---:|---:|---:|
| `[2011-11-04,2012-02-24)` | `22@2012-02-03` | 5 | 6965.855 | 67 |
| `[2012-02-10,2012-06-01)` | `35@2012-02-17` | 38 | 3398.000 | 65 |
| `[2012-02-24,2012-06-15)` | `40@2012-02-24` | 38 | 4508.550 | 69 |
| `[2012-03-02,2012-06-22)` | `14@2012-04-20` | 92 | 28419.605 | 70 |
| `[2012-06-15,2012-10-05)` | `7@2012-07-13` | 72 | 5493.695 | 66 |
| reserve `[2012-03-23,2012-07-13)` | `39@2012-07-06` | 3 | 18014.225 | 67 |

Every row requires dual-oracle full-answer/hash agreement, Stage-1 `>=30/10/8`, Stage-1 margin `>=10`, Stage-2 `>=20`, and Stage-2 margin `>=500`.

- [ ] **Step 4: Freeze real-data tests and run GREEN**

Add the six visible rows. For every one of the five production contexts,
literal-freeze the `stage1`, `stage2_by_stage1`, and combined relation digests
from the audit file; the reserve digests are optional. The test must compare
literals, not compute its expected hashes. If a production context fails, stop;
only the already-audited reserve may replace it through an explicit context
edit. Do not lower gates. Guard the external-data regression with the existing
`@pytest.mark.skipif(not os.environ.get("WALMART_REAL_DATA_ROOT"), ...)`
pattern so the ordinary full suite remains hermetic.

```bash
WALMART_REAL_DATA_ROOT=/private/tmp/nanobot-benchmark-data/walmart/official/raw \
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2/static/test_walmart.py \
  -k 'real_calibrated or dual_oracle'
```

- [ ] **Step 5: Commit**

```bash
git add public_mtts_generator/v2/static/datasets/walmart.py \
  tests/public_mtts_generator/v2/static/test_walmart.py
git commit -m "test: freeze Walmart rebound gold"
```

Do not stage the external manifest or audit JSON.

---

### Task 6: Document, Generate, And Audit The Eight-Family Internal Set

**Files:**
- Modify: `public_mtts_generator/v2/README.md`
- Modify: `README.md`
- Runtime only: `/private/tmp/public_mtts_static40_internal_${COMMIT}_${RUN_DATE}`

**Interfaces:**
- Produces a clean-commit, manifest-bound internal artifact with five Walmart base tasks and ten Walmart variants.
- Leaves no-skill stable-hard mining as the next mainline step; it does not run that baseline inside this implementation plan.

- [ ] **Step 1: Update docs surgically**

Use Chinese workflow prose and English identifiers. Verify the tracked design already contains the five calibrated contexts, reserve, exact-cent contract, and mean-difference guard from Task 1. Update both READMEs with Walmart, `authenticated_kaggle / internal_only`, the command below, and these boundaries:

```text
allowed now: internal generation, human gold audit, no-skill hardness mining
not allowed now: formal/headline claim, public release of data/tasks, publication provenance promotion
```

Document completed evidence:

1. Authenticated Kaggle Download All captured with user attestation.
2. All five download components have frozen SHA256 values.
3. Official `train/features/stores` bytes match `WALMART_RAW_SHA256`.
4. Core raw files are byte-identical to the independent Europe PMC mirror.

Document this remaining promotion checklist without adding code gates:

1. Capture the competition rules/license page or export, URL, timestamp, and SHA256.
2. Populate `rules_capture` and perform redistribution review.
3. Regenerate from a clean commit and repeat dual-oracle/metamorphic/human audit.
4. Only then review formal/headline/public-release status.

- [ ] **Step 2: Run full GREEN verification and commit docs**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q \
  tests/public_mtts_generator/v2
.venv/bin/python -m ruff format --check \
  public_mtts_generator/v2/static tests/public_mtts_generator/v2/static
.venv/bin/python -m ruff check \
  public_mtts_generator/v2/static tests/public_mtts_generator/v2/static
git diff --check
git add README.md public_mtts_generator/v2/README.md
git commit -m "docs: add internal Walmart hard-task workflow"
git status --short
```

Expected: tests/lint pass and the tree is clean before generation.

- [ ] **Step 3: Generate atomically with the existing CLI**

```bash
COMMIT=$(git rev-parse --short=8 HEAD)
RUN_DATE=$(date +%Y%m%d)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
  -m public_mtts_generator.v2.static.generate_candidates \
  --dataset-root recruit=/private/tmp/nanobot-benchmark-data/recruit/raw \
  --dataset-root bdg2=/private/tmp/nanobot-benchmark-data/bdg2/raw \
  --dataset-root rel_stack=/private/tmp/nanobot-benchmark-data/rel_stack/db \
  --dataset-root walmart=/private/tmp/nanobot-benchmark-data/walmart/official/raw \
  --per-operator 5 \
  --context-timeout-seconds 600 \
  --output-root "/private/tmp/public_mtts_static40_internal_${COMMIT}_${RUN_DATE}"
```

With BDG2 recovery merged first, require:

```text
8 families
40 base tasks
80 metamorphic tasks
5 Walmart base + 10 Walmart variants
40/40 base dual-oracle passes
80/80 variant dual-oracle passes
120/120 correct-answer scorer passes
480/480 invalid mutations rejected
150/150 required-role deletions rejected
automated_validity_pass=true
publishable=false
git.dirty=false
```

Fallback only if BDG2 recovery has not merged: 7 families, 35/70 tasks, 105 correct passes, 420 rejected mutations, and 135 role-deletion checks. Do not remove or bypass the recovery family to obtain fallback counts.

- [ ] **Step 4: Audit the generated Walmart slice**

Verify five semantic groups each contain `base + row_order_shuffle + date_shift`, task IDs are unique, inputs exist, and gold carries the exact stage hashes/checkpoints. Manually trace at least two tasks through both joins, scaled-12 Stage 1, mean-difference Stage 2, runners/margins, and the nested full relation. Keep audit notes under `/private/tmp`.

```bash
git status --short
git ls-files | rg '(^|/)(train|features|stores)\.csv$' || true
```

Expected: clean tree and no Walmart data. Hand the five base task IDs and manifest to the mainline for a fresh no-skill baseline/repeat hardness study. Authenticated source provenance permits internal mining; unresolved rules/license capture still blocks formal/headline/public-release promotion.

## Final Review Checklist

- Six tasks only; every code task has exact RED/GREEN commands and a commit message.
- No cross-cutting provenance type, source-policy CLI, artifact mutation, scorer change, or intervention prompt.
- Store-22 tests reject both binary-float drift and the 2x sum-difference implementation.
- Pandas/DuckDB independently agree on full relations, answers, keys, margins, and hashes.
- Row shuffle and `+364d` shift pass through the existing metamorphic contract.
- Five episode-diverse contexts remain fixed; reserve is source-audit-only unless explicitly promoted.
- Authenticated Kaggle bytes permit internal no-skill hardness mining; formal/headline/public release remains blocked on rules/license capture and redistribution review.
