# Generator v2.1 Static Hard-Task Mining Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three relational-temporal datasets and six distinct temporal operators, generate 30 independently verified candidates, and admit only runner-valid reasoning failures into a 12–20 task stable-hard portfolio.

**Architecture:** Freeze the existing M5/Favorita/Olist v2.1 evidence path. Add a registry-driven `public_mtts_generator.v2.static` stack with typed dataset/operator contracts, source-specific adapters, independent Pandas and DuckDB full-candidate oracles, generic artifact construction, and a benchmark-layer stable-hard selector. Raw datasets remain outside Git and are bound by versioned SHA256 manifests.

**Tech Stack:** Python 3.13+, Pandas 3.0.3, DuckDB 1.5.4, PyArrow 24.0.0, pytest, existing manifest-bound Nanobot runner/evaluator.

## Global Constraints

- Keep `public_mtts_generator/v2/generate_pilot.py`, current family modules, and the v2.1 calibration artifacts behaviorally frozen.
- Use exactly six initial families and five base tasks per family: 30 base candidates total.
- Initial datasets are `recruit`, `bdg2`, and `rel_stack`; Home Credit remains a reserve source.
- Every family requires at least three physical tables and at least two substantive joins.
- Materialized context horizons are fixed before candidate search and cannot be cropped to the gold winner.
- Agent-visible answers contain three to five top-level fields and use closed raw-JSON schemas.
- Full intermediate arithmetic and checkpoints stay evaluator-only.
- Pandas and DuckDB independently search the complete candidate relation; agreement covers candidate count, winner, runner-up, margin, answer, and normalized candidate-relation SHA256.
- Every base task passes two metamorphic checks before baseline execution.
- Baseline and stable-hard admission use `skill_profile=baseline`; no source-specific solving guidance enters the harness.
- A first-pass repeat candidate must have `run_status == "ok"`, evaluator `status == "fail"`, and a reasoning failure in `selection_mismatch`, `numeric_mismatch`, `temporal_mismatch`, or `causal_mismatch`.
- Parse, schema, evidence, timeout, provider, and runner failures do not count as hardness.
- Stable-hard requires at least two reasoning failures across three runner-valid repeats and strict pass count at most one.
- Final portfolio targets 12–20 tasks, at least three datasets, at least four families, and at least three primary reasoning-failure types.
- Raw Recruit data is `competition_rules_restricted`; no raw file or generated row subset is committed.
- Raw BDG2 is pinned to Kaggle dataset version 3, CC BY-SA 4.0.
- Raw rel-stack is pinned to the official preprocessed snapshot SHA256 `5a97bf65a926529143e96f6413b2b0550ca55c01247f85156bfb999ee903e94e`, CC BY-SA 4.0.
- Static artifacts set `protocol="static_v1"`; the interactive overlay stays in separate modules and is never headline-eligible.

---

### Task 1: Typed Static Contracts, Registry, Validation, And Artifacts

**Files:**
- Create: `public_mtts_generator/v2/static/__init__.py`
- Create: `public_mtts_generator/v2/static/contracts.py`
- Create: `public_mtts_generator/v2/static/registry.py`
- Create: `public_mtts_generator/v2/static/validation.py`
- Create: `public_mtts_generator/v2/static/artifacts.py`
- Create: `tests/public_mtts_generator/v2/static/test_contracts.py`
- Create: `tests/public_mtts_generator/v2/static/test_registry.py`
- Create: `tests/public_mtts_generator/v2/static/test_validation.py`
- Create: `tests/public_mtts_generator/v2/static/test_artifacts.py`

**Interfaces:**

```python
@dataclass(frozen=True)
class JoinEdge:
    left_role: str
    right_role: str
    keys: tuple[str, ...]
    substantive: bool = True

@dataclass(frozen=True)
class TemporalAxis:
    role: str
    column: str
    grain: str
    timezone: str

@dataclass(frozen=True)
class DifficultyPolicy:
    minimum_candidate_count: int
    minimum_winner_margin: float
    minimum_entities: int
    minimum_windows: int

@dataclass(frozen=True)
class OperatorMetadata:
    family: str
    dataset: str
    version: str
    required_table_roles: tuple[str, ...]
    join_edges: tuple[JoinEdge, ...]
    temporal_axes: tuple[TemporalAxis, ...]
    operator_dag: tuple[str, ...]
    checkpoint_names: tuple[str, ...]
    output_schema: dict[str, Any]
    difficulty_policy: DifficultyPolicy
    date_shift_days: int

@dataclass(frozen=True)
class MaterializedBundle:
    context: dict[str, Any]
    table_roles: dict[str, str]
    diagnostics: dict[str, Any]
    bundle_dir: Path

@dataclass(frozen=True)
class OracleRun:
    full_answer: dict[str, Any]
    candidate_count: int
    winner_key: tuple[Any, ...]
    runner_up_key: tuple[Any, ...] | None
    winner_margin: float | None
    candidate_relation_sha256: str

def assert_oracle_runs_match(primary: OracleRun, oracle: OracleRun) -> None: ...
def build_static_task_artifacts(...) -> tuple[dict[str, Any], dict[str, Any]]: ...
```

- [x] **Step 1: Write contract and registry RED tests**

Create metadata fixtures asserting registry rejection for duplicate families, unknown datasets, fewer than three roles, fewer than two substantive joins, missing temporal axes/checkpoints, operator DAG depth below six, and output schemas with more than five fields.

- [x] **Step 2: Run RED**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static/test_contracts.py \
  tests/public_mtts_generator/v2/static/test_registry.py -q
```

Expected: import failure because `public_mtts_generator.v2.static` does not exist.

- [x] **Step 3: Implement frozen contracts and fail-fast registry**

Use simple dictionaries plus explicit `register_dataset()` and `register_operator()` functions. Do not add dataset names to old `FAMILY_SPECS`.

- [x] **Step 4: Write oracle-agreement and artifact RED tests**

Assert that a changed runner-up, margin, candidate count, candidate relation hash, or visible answer fails agreement. Assert a correct task is accepted by `assert_agent_safe_task`, exposes no family/gold/checkpoint literal, and has a three-to-five-field closed schema.

- [x] **Step 5: Implement generic validation and artifact construction**

Build scoring specs from the visible answer and schema, preserving bool-before-int typing. Put `candidate_count`, winner/runner-up/margin, relation hashes, operator DAG, and checkpoints only in `gold_key.jsonl`. Reuse `to_agent_task()`, `to_gold_key()`, `canonical_sha256()`, `sha256_file()`, and strict JSONL I/O.

- [x] **Step 6: Run GREEN and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static -q
git add public_mtts_generator/v2/static tests/public_mtts_generator/v2/static
git commit -m "feat: add typed static MTTS operator stack"
```

---

### Task 2: Recruit Adapter And Two Relational-Temporal Operators

**Files:**
- Create: `public_mtts_generator/v2/static/datasets/recruit.py`
- Create: `public_mtts_generator/v2/static/operators/recruit.py`
- Create: `public_mtts_generator/v2/static/oracles/recruit.py`
- Create: `tests/public_mtts_generator/v2/static/test_recruit.py`

**Interfaces:**

```python
class RecruitAdapter:
    dataset = "recruit"
    def source_hashes(self) -> dict[str, str]: ...
    def contexts(self, operator_family: str) -> list[dict[str, Any]]: ...
    def materialize(self, operator_family: str, context: dict[str, Any], output_dir: Path) -> MaterializedBundle: ...

RECRUIT_CROSS_PLATFORM = "recruit_cross_platform_disagreement"
RECRUIT_HOLIDAY_LEADTIME = "recruit_holiday_genre_leadtime_cascade"
```

Cross-platform metadata uses five roles: `visits`, `air_reserve`, `hpg_reserve`, `air_store`, and `store_relation`. Holiday metadata adds `calendar`; do not declare it for cross-platform because that formula does not use calendar attributes. `hpg_store_info` is explicitly excluded because it covers only 63 of the 150 valid relation mappings and would discard 14,655 mapped HPG rows. `sample_submission` is also excluded.

- [x] **Step 1: Write source-shaped fixture and adapter RED test**

The fixture must contain mapped and unmapped HPG stores, exact duplicate booking rows that affect support/median, fractional and zero lead times, a negative lead-time reject case, holiday and non-holiday dates, and a distractor genre. Assert relation IDs are one-to-one on both sides; duplicate/many-to-one mappings reject while unmapped HPG rows remain legal distractors. Assert materialization preserves the full national source slice, entire fixed horizon, exact row multiset, and physical `hpg_reserve -> store_relation -> visits` path without flattening it. Assert the adapter does not require or read `hpg_store_info`.

- [x] **Step 2: Run adapter RED and implement minimum adapter**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static/test_recruit.py -k adapter -q
```

Reject invalid timestamps, negative lead time, non-positive reserve visitors, non-one-to-one mappings, missing mappings needed by a context, and incomplete calendar coverage. Zero/fractional lead time is valid. Preserve exact duplicate bookings as separate source events. Slice reservation rows inclusively by `visit_datetime::date` and retain `reserve_datetime` values before the horizon; never clip by booking time. Generate deterministic contexts only from predeclared genre and consecutive-two-month recipes; never use a cached pre-join as oracle input.

- [x] **Step 3: Write cross-platform disagreement oracle RED test**

Use one question context per `air_genre_name`, event window `2016-11-01..2017-04-22`, and national materialized horizon `2016-10-04..2017-04-22`. For each `air_store_id × visit_date`, aggregate reservation visitors after mapping HPG IDs while retaining platform. For each platform compute `current / mean(t-7,t-14,t-21,t-28) - 1` with a fixed four-date denominator. A missing baseline platform-day contributes zero, but each platform must appear on at least three lag dates and contribute a four-day sum of at least ten reserved visitors; current requires at least two raw booking rows per platform. Require current and all four actual-visit rows. Select strict opposite-sign platform changes by maximum absolute gap; tie-break by store then date. Compute actual-visit change against the same four dates; zero actual change maps to `neither`. Return:

```json
{
  "air_store_id": "air_1",
  "event_date": "2017-02-11",
  "platform_gap": 1.25,
  "aligned_source": "hpg"
}
```

`aligned_source` is `air`, `hpg`, or `neither`, determined by which platform-change sign matches actual-visit change. Admission requires at least three candidates, three stores, three dates, and a `platform_gap` winner margin of at least `0.5`.

- [x] **Step 4: Implement independent Pandas and DuckDB searches**

Both produce the full identity-sorted candidate relation and its canonical hash. DuckDB cannot receive the Pandas winner or candidate frame. Cross rows use identity `(air_store_id,event_date)`; holiday Stage-1 rows use `(air_genre_name,holiday_date)` and Stage-2 rows add `air_store_id`. Round derived numerics to 12 decimals before gates/ranking/hash. Use ISO dates, finite values, fixed fields, and `canonical_sha256`; row-order shuffle must preserve the hash while changing any losing candidate must change it.

- [x] **Step 5: Write holiday genre lead-time cascade RED test**

Enumerate consecutive two-calendar-month event windows and materialize the full national slice for `[window_start-28d, window_end]`. Stage 1 candidates are `air_genre_name × holiday_date`, where `holiday_flg=1`. Pool raw booking-level `lead_days=(visit_datetime-reserve_datetime).total_seconds()/86400` across mapped stores and both platforms; do not visitor-weight, deduplicate, or take per-store medians. Current support is at least 20 rows and three rows per platform; the four same-weekday baseline dates together require at least 20 rows and each platform on at least three distinct lag dates. For every preliminary Stage-1 candidate, Stage 2 includes mapped stores in that genre with at least one current booking from either platform plus all five visit rows. Rank stores by `current_visitors / mean(previous four same-weekday visitors) - 1`, tie-breaking by store; only best uplift must be positive. Filter candidates with fewer than three Stage-2 stores before Stage-1 ranking, then rank positive lead-time increase by value, genre, and date. Return:

```json
{
  "air_genre_name": "Dining bar",
  "holiday_date": "2017-02-11",
  "air_store_id": "air_1",
  "lead_time_increase_days": 3.416667,
  "visit_uplift": 0.875
}
```

Admission requires at least three Stage-1 candidates, Stage-1 margin `>=0.5` days, at least three Stage-2 stores, and Stage-2 margin `>=0.05`.

For this cascade, top-level `OracleRun` candidate/winner/runner/margin fields refer to Stage 1. Hidden `full_answer` contains both stage summaries. Hash a fixed payload `{"stage1": [...], "stage2_by_stage1": [...]}` containing Stage-2 rows for every eligible Stage-1 candidate. Derive artifact checkpoints only from the dual-verified full answer. The two contexts whose gold episode is `Italian/French × 2017-01-02` share one evaluator-only semantic episode group and cannot both enter the final stable-hard portfolio.

- [x] **Step 6: Implement, run GREEN, and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static/test_recruit.py -q
git add public_mtts_generator/v2/static/datasets/recruit.py \
  public_mtts_generator/v2/static/operators/recruit.py \
  public_mtts_generator/v2/static/oracles/recruit.py \
  tests/public_mtts_generator/v2/static/test_recruit.py
git commit -m "feat: add Recruit temporal operators"
```

---

### Task 3: BDG2 Adapter, Lag Propagation, And Load-Shape Divergence

**Files:**
- Create: `public_mtts_generator/v2/static/datasets/bdg2.py`
- Create: `public_mtts_generator/v2/static/operators/bdg2.py`
- Create: `public_mtts_generator/v2/static/oracles/bdg2.py`
- Create: `tests/public_mtts_generator/v2/static/test_bdg2.py`

**Interfaces:**

```python
BDG2_POST_SHOCK_DEVIATION = "bdg2_post_shock_load_deviation"
BDG2_LOAD_SHAPE_DIVERGENCE = "bdg2_temperature_matched_load_shape_divergence"
```

Use `electricity.csv`, `metadata.csv`, and `weather.csv`. Initial implementation uses raw electricity, one `site_id` per context, and no interpolation. The adapter validates the frozen archive/file hashes once per source instance and caches that result; it must not silently trust a caller-supplied manifest.

- [x] **Step 1: Write wide-meter adapter RED test**

Assert the adapter materializes exactly one half-open `[start,start+84d)` Monday-00:00 nominal-local site context with exactly 2,016 timestamps. It must preserve every raw site electricity column in source-header order, all site metadata rows, and raw horizon weather rows, including missing values; it cannot materialize only the eventual quality cohort. Raw header meters and `metadata.electricity=="Yes"` building IDs must be an exact bijection with one metadata row per meter; every raw meter requires finite positive sqm, while extra non-electric metadata rows are legal distractors. The fixture freezes oracle-side cohort rules: at least `1996/2016` finite values, `exact_zero_count/finite_count<=.01`, no identical finite raw-float run of length 168 (non-finite breaks a run), and non-empty `primaryspaceusage`. Meter denominator is every raw site meter and sqm denominator is all their sqm, including meters excluded from the cohort; unrounded retention must be at least 90% by both metrics and cohort size at least 30. Reject mixed site/timezone contexts and interpolation.

- [x] **Step 2: Implement adapter and run adapter GREEN**

Use `timestamp` as timezone-naive nominal-local site time, record that interpretation in the manifest, and never compare simultaneous wall-clock hours across sites. BDG2 publishes 24 rows per date across DST; do not timezone-localize. A future 167/169-hour week is invalid rather than repaired. Freeze lag contexts to `Panther@2016-11-14`, `Panther@2017-06-26`, `Wolf@2017-03-06`, `Fox@2017-09-11`, and `Robin@2017-05-08`; keep `Fox@2017-04-24` as a recorded reserve rather than a sixth base candidate.

- [x] **Step 3: Write lagged-response oracle RED test**

Within an 84-day context, search shock dates only in `[start+27d,end-4d]` inclusive. Each date requires `8×24` finite temperatures across the shock day and previous seven days. Select the maximum absolute difference between shock-day mean temperature and the mean of those seven daily means; ties after round-to-12 choose the earliest date. For every cohort building and `lag_hours in {0,24,48}`, set `post_shock_start = shock_date + 1 day + lag_hours`, yielding the three disjoint next calendar days, and compare it with the dates shifted by 7, 14, 21, and 28 days. Require post-shock `24/24` non-null and `>=23/24` positive; baseline `96/96` non-null and `>=92/96` positive. Define the 84-day reference median using only `24/24` non-null, positive-mean days; require every baseline-day mean at least 50% of it. `baseline_mean` is the arithmetic mean of the four daily means and baseline CV is `stddev_pop(four day means)/mean<=.25`. Preserve the sign of `load_deviation_ratio=post_shock_mean/baseline_mean-1`, but rank by its absolute value; identity is `(building_id,lag_hours)` and winner margin is the absolute-score top-two difference. Return building, shock date, lag hours, and signed ratio; do not use causal-response wording. Each lag must retain at least `max(10, ceil(.5*cohort_size))` rows, total relation at least `ceil(.6*3*cohort_size)`, and winner margin at least `.01`.

- [x] **Step 4: Implement independent Pandas and DuckDB searches**

Pandas may melt the selected wide columns. DuckDB must independently unpivot the selected context and derive the quality cohort, shock, baselines, all three disjoint response days, winner, and complete candidate relation. DuckDB `UNPIVOT INCLUDE NULLS` is required so all-null meters remain visible to quality diagnostics and non-finite rows break identical-value runs. Quote wide meter identifiers. The implementations may share pure serializers only, never cleaned frames, cohort membership, candidates, or ranking. Lag gate/rank stays round-to-12 but its visible numeric and full relation hash use the frozen `1e-10` cross-engine guard grid from the design spec. Shape uses `ndjson_fixed12_v1`; its exact nine-field row schema, numeric-as-fixed-12-string representation, rounding order, ordering, and bytes are frozen in the design spec. Add a hardcoded golden regression `Fox@2017-06-26 -> 3dc056c607faf02e944dc5aa9237f52357bb4eb5687f09c2cb3c42952921f0b2`; do not generate expected values at test runtime.

- [x] **Step 5: Write temperature-matched load-shape divergence RED test**

Freeze contexts to `Fox@2017-06-26`, `Peacock@2017-10-02`, `Robin@2017-02-13`, `Robin@2017-07-10`, and `Panther@2017-08-07`. Split the 84 days into twelve fixed non-overlapping seven-day blocks and align each complete week by nominal-local `hour_of_week=0..167`. A valid week requires every cohort meter to have `168/168` non-null loads and a positive weekly total plus `168/168` finite weather temperatures; otherwise drop the whole week rather than varying the sqm denominator or interpolating. Compute group support once on the fixed cohort: at least three meters and 5% of cohort sqm. Consider every unordered week pair with mean-temperature difference at most 1°C and canonicalize `week_a_start<week_b_start`. Require at least five such distinct pairs before shape gates. Build normalized 168-hour load-shape profiles, then apply `site_tv<=.15`, `group_tv>=.03`, and `excess_tv=group_tv-site_tv>=.015`; require at least ten final relation rows. Identity is `(week_a_start,week_b_start,primaryspaceusage)`. Rank by `excess_tv DESC, group_tv DESC, week_a_start ASC, week_b_start ASC, primaryspaceusage ASC`; margin compares only top-two `excess_tv` and must be at least `.001`. Return site, both week starts, primary use, and excess TV. Add a golden real-context regression for the frozen relation hash.

- [x] **Step 6: Implement, run GREEN, and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static/test_bdg2.py -q
git add public_mtts_generator/v2/static/datasets/bdg2.py \
  public_mtts_generator/v2/static/operators/bdg2.py \
  public_mtts_generator/v2/static/oracles/bdg2.py \
  tests/public_mtts_generator/v2/static/test_bdg2.py
git commit -m "feat: add BDG2 temporal operators"
```

---

### Task 4: rel-stack Adapter, Ordered Lifecycle, And Competing Outcome

**Files:**
- Create: `public_mtts_generator/v2/static/datasets/rel_stack.py`
- Create: `public_mtts_generator/v2/static/operators/rel_stack.py`
- Create: `public_mtts_generator/v2/static/oracles/rel_stack.py`
- Create: `tests/public_mtts_generator/v2/static/test_rel_stack.py`

**Interfaces:**

```python
REL_STACK_ORDERED_LIFECYCLE = "rel_stack_ordered_lifecycle"
REL_STACK_COMPETING_OUTCOME = "rel_stack_competing_outcome"
```

Validate all seven official Parquet hashes against frozen code constants, not only a mutable manifest, but materialize only the source-shaped roles required by each operator. Cache validation once per source instance. Trusted digests are: `badges=80c640b6f1a4620ef8da32800d22d6b50b3b39b7ccb0d16e20dc339fff28e2a1`, `comments=3c739844b877483090895133ffbc5b3f1a1810b04e96fbea287b299f758cbaf3`, `postHistory=0f80d82dbe3ed01ac6734b99cc98e3d7722029a67cd959ba37b2499d152ee098`, `postLinks=dd83fcdd277838ea789262994dea18899c01027539687ecbadcd22fc7bbd60af`, `posts=0bd8fbb7ae6c81b87e78de7c7458e27d51ed83d149c211703fd985b5d950e46c`, `users=4291061ceb88d8dfd82c48fc0c805abdec553ebf7a8c3c168e6e47b4c6e9f3a1`, and `votes=3805aa3eaa0330ec2a164a9ecfe139d51b999023f7dad3111fead6df8d9f3b18`. The adjacent `source_manifest.json` is diagnostic metadata, never the trust root. Ordered lifecycle uses `posts`, `postHistory`, and `comments`; competing outcome additionally uses `votes`. Do not use RelBench prediction labels or final snapshot fields as historical features.

- [x] **Step 1: Write adapter RED test**

Use fixture Parquet for all seven source tables. Assert manifest/hash/schema validation, fixed cutoffs, FK preservation, and minimum schemas: posts `(Id,PostTypeId,ParentId,CreationDate)`, history `(Id,PostId,PostHistoryTypeId,CreationDate)`, comments `(Id,PostId,CreationDate)`, and votes `(Id,PostId,VoteTypeId,CreationDate)`. Remove post/user fields whose values summarize future events. Bundle scope starts from every question whose creation falls in the predeclared context, then retains all answers with `ParentId` in those question IDs regardless of answer time, plus all history/comments/votes whose `PostId` belongs to either scoped questions or answers. This entity-first scoping preserves pre/equal-creation and late anomalies; never crop events by the eventual gold or by a valid temporal chain. For competing-outcome bundles, also retain null-`PostId` vote distractors whose vote date lies in the context plus 30-day observation range. Materialize non-target history/vote types and answer comments/votes so both oracles must filter independently.

- [x] **Step 2: Implement adapter and run adapter GREEN**

Use the official `2023-09-12` snapshot, record package/source timestamps, and build deterministic lifecycle half-open contexts: `[2014-01-01,2016-01-01)`, `[2016-01-01,2018-01-01)`, `[2018-01-01,2020-01-01)`, `[2020-01-01,2022-01-01)`, and `[2022-01-01,2023-08-04)`. Competing-outcome contexts are the complete calendar years 2014, 2016, 2017, 2018, and 2021. Adapter may reject unparseable/null required keys or timestamps but cannot apply strict-after-creation, event-type, ordering, or 30-day outcome filters; those belong independently to each oracle. Use `(CreationDate,Id)` for same-time order. Vote timestamps have date precision: oracles retain types 2/3 whose vote date equals question creation date or the next date, without requiring timestamp strictly after creation.

- [x] **Step 3: Write ordered lifecycle RED test**

Use the five exact half-open contexts above. After discarding non-after-creation anomalies, choose global first edit(type 4/5/6), global first valid answer, global first close(type 10), and global first reopen(type 11) relative to question creation; only then test the chain. Choose the first question comment strictly after the already selected first edit. Require `creation < edit < comment < answer < close < reopen < creation+30d`. Never skip an earlier out-of-order event in favor of a later event. Comments on answers do not count. Select maximum `reopen-question_creation` elapsed time, tie-breaking by question ID. Return question ID, first-answer timestamp, reopen timestamp, and elapsed hours. Each context must have at least ten candidates and a margin of at least ten hours.

- [x] **Step 4: Implement independent Pandas and DuckDB searches**

Both oracles derive event types and ordering from raw event rows. They cannot use final `AnswerCount`, `Score`, `ClosedDate`, user reputation, accepted-answer snapshot fields, text, title, or tags. The normalized relation must include each checkpoint's source `Id`, event type, and canonical ISO-millisecond timestamp, not just the final winner.

- [x] **Step 5: Write competing-outcome RED test**

Group questions by creation month and include only cohorts with a complete 30-day observation horizon. Derive global first valid answer and global first close strictly inside `(creation,creation+30d)`; later events are absent, ties and neither are excluded, and `hours_to_outcome<720`. Stage 1 relation contains every support-valid adjacent calendar-month pair inside the fixed year when both months contain at least 200 resolved questions. The `.01` absolute share-change gate applies to the winner/context admission, not to deleting losing relation rows; winner margin `.0025` is measured against the full support-valid relation runner-up. Rank by absolute change then later month; `selected_month` is the later month. For every Stage-1 pair, including those whose Stage-2 relation is empty, hash a corresponding Stage-2 group. Stage 2 uses the later month and requires both `>=1` exact left-closed `[creation,creation+48h)` question comment and `>=1` up/down vote (`VoteTypeId in {2,3}`) whose date is creation date or next date. This is a two-calendar-day vote proxy, not exact 48 hours. Require at least 250 Stage-2 candidates for the selected winner, select by `hours_to_outcome DESC,question_id ASC`, and require margin at least eight hours. Return selected month, question ID, outcome, and hours to outcome. Initial years are 2014, 2016, 2017, 2018, and 2021. Top-level `OracleRun` selection fields refer to Stage 1. Hash the fixed nested payload `{"stage1":[...],"stage2_by_stage1":[{"stage1_key":"YYYY-MM","rows":[...]}]}` with every Stage-1 pair represented.

- [x] **Step 6: Implement, run GREEN, and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static/test_rel_stack.py -q
git add public_mtts_generator/v2/static/datasets/rel_stack.py \
  public_mtts_generator/v2/static/operators/rel_stack.py \
  public_mtts_generator/v2/static/oracles/rel_stack.py \
  tests/public_mtts_generator/v2/static/test_rel_stack.py
git commit -m "feat: add rel-stack temporal operators"
```

---

### Task 5: Generic 30-Candidate Pipeline And Real-Data Validity Gate

**Files:**
- Create: `public_mtts_generator/v2/static/pipeline.py`
- Create: `public_mtts_generator/v2/static/generate_candidates.py`
- Create: `tests/public_mtts_generator/v2/static/test_pipeline.py`
- Modify: `public_mtts_generator/v2/README.md`
- Modify: `README.md`

**Interfaces:**

```bash
.venv/bin/python -m public_mtts_generator.v2.static.generate_candidates \
  --dataset-root recruit=/private/tmp/nanobot-benchmark-data/recruit/raw \
  --dataset-root bdg2=/private/tmp/nanobot-benchmark-data/bdg2/raw \
  --dataset-root rel_stack=/private/tmp/nanobot-benchmark-data/rel_stack/db \
  --per-operator 5 \
  --output-root /private/tmp/public_mtts_static30_<timestamp>
```

The pipeline prefers `adapter.scan_contexts(family)` when present and otherwise
falls back to `adapter.contexts(family)`. Record the following honest
`context_pool_policy` values in `generation_manifest.json`: Recruit uses
`enumerated_recipe_pool`; BDG2 and rel-stack use
`frozen_calibrated_anchor_pool`. These calibrated pools are not an exhaustive
search claim. M5/Favorita remain separate manifest-bound pools rather than
being concatenated into this static30 run.

- [ ] **Step 1: Write pipeline RED test**

Register two fixture adapters/operators and assert deterministic context scanning, per-context validation timeout, structured rejection persistence, accepted-reserve persistence, quota selection only after scanning all contexts, no gold-cropped materialization, exactly two metamorphic variants, and compatible artifact names. Every scanned context produces one `candidate_inventory.jsonl` row with `canonical_context_key`, `status in {selected,reserve,rejected,timeout}`, duration, reject code, and both-oracle diagnostics. Timeout/rejection must not abort later contexts. Rank the complete admitted pool per family by `winner_margin DESC,candidate_count DESC,canonical_context_key ASC`; select top five and mark the rest reserve. Fewer than five admissions in any family fails the generation run instead of silently producing fewer than 30 tasks. Calibrated anchor pools must be labeled honestly rather than presented as exhaustive mining; inside each context, materialization remains source-shaped and may never crop around the gold winner.

- [ ] **Step 2: Enforce dual-verified checkpoints and implement base generation**

First change `build_static_task_artifacts` so evaluator-only checkpoints are derived by `metadata.checkpoint_names` from the already dual-verified `OracleRun.full_answer`, or exact-validate a supplied dict against those fields; missing or unequal values reject. Add regression tests proving arbitrary checkpoint injection cannot bypass oracle agreement. Then write `agent_tasks.jsonl`, `gold_key.jsonl`, `candidate_inventory.jsonl`, `validation_report.json`, `generation_manifest.json`, `human_audit_checklist.csv`, and `task_data/`. Include source, task, input, operator, oracle, dependency, and artifact hashes.

- [ ] **Step 3: Implement generic necessity and metamorphic validation**

For every role, missing-file execution must fail. Apply row-order shuffle to every task. Apply global time shift where the operator declares it; otherwise apply deterministic entity relabeling. Require both oracles and the declared expected relation for each variant. Derive `semantic_episode_key` only after dual-oracle agreement from the verified `OracleRun.winner_key`; enforce at most one representative per semantic episode in the final stable-hard selector, not by hardcoding adapter context IDs.

For `rel_stack_competing_outcome`, the `1461`-day time-shift provider must also shift `bundle.diagnostics.source_snapshot_date` by exactly `1461` days before either oracle runs. Add a dedicated variant regression that requires Pandas/DuckDB agreement. The raw variant must shift every temporal field by `+1461d`, recompute its relation hash, and preserve non-temporal identities, counts, outcomes, durations, and margins; after inverse-shift normalization the relation must exactly match the base relation. Shifting table timestamps without the snapshot diagnostic is invalid because it changes complete-horizon eligibility.

- [ ] **Step 4: Run fixture GREEN**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static \
  tests/public_mtts_generator/v2 -q
```

- [ ] **Step 5: Generate the real 30 candidates**

Expected automated acceptance:

- 30 base tasks, five per family;
- 60 metamorphic variants;
- all base and variant dual-oracle checks pass;
- all required-table removal checks reject;
- zero agent artifact leakage;
- all source/archive hashes recorded;
- human audit remains `pending`.

- [ ] **Step 6: Update README and commit**

Document source preparation, CLI, six operator semantics, generated artifacts, and the difference between gold reliability and hardness.

---

### Task 6: Benchmark-Layer First-Pass And Stable-Hard Selection

**Files:**
- Create: `hybrid_benchmark/stable_hard.py`
- Create: `hybrid_benchmark/scripts/select_stable_hard.py`
- Create: `tests/hybrid_benchmark/test_stable_hard.py`
- Modify: `hybrid_benchmark/README.md`
- Modify: `README.md`

**Interfaces:**

```python
REASONING_FAILURES = {
    "selection_mismatch",
    "numeric_mismatch",
    "temporal_mismatch",
    "temporal_window_mismatch",
    "causal_mismatch",
}

def build_repeat_queue(results: list[dict], scores: list[dict]) -> list[dict]: ...
def select_stable_hard(runs: list[RunEvidence], *, minimum_reasoning_failures: int = 2, maximum_passes: int = 1) -> list[dict]: ...
```

- [ ] **Step 1: Write first-pass RED tests**

Assert pass, timeout, provider error, parse-only, schema-only, evidence-only, and missing result rows are excluded. Assert runner-valid numeric/selection/temporal failures enter the repeat queue.

- [ ] **Step 2: Write three-repeat RED tests**

Assert manifest, evaluator, task/input, model/config, prompt, and skill-profile drift reject the group. Assert `0/3` and `1/3` pass with at least two reasoning failures qualify, while `2/3` pass does not.

- [ ] **Step 3: Implement selector and portfolio constraints**

Select deterministically while enforcing at least three datasets and four families, at most four tasks per family, at most one task per evaluator-only `semantic_episode_key`, and no primary failure component above 50% when the available pool permits it.

- [ ] **Step 4: Run GREEN and commit**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/hybrid_benchmark/test_stable_hard.py \
  tests/hybrid_benchmark/test_runner.py \
  tests/hybrid_benchmark/test_evaluator.py -q
git add hybrid_benchmark/stable_hard.py \
  hybrid_benchmark/scripts/select_stable_hard.py \
  tests/hybrid_benchmark/test_stable_hard.py \
  hybrid_benchmark/README.md README.md
git commit -m "feat: select runner-valid stable-hard tasks"
```

---

### Task 7: Run Baseline Mining And Three-Repeat Admission

**Files:**
- Output only: `/private/tmp/public_mtts_static30_baseline_r1/`
- Output only: `/private/tmp/public_mtts_static_repeat_r{1,2,3}/`
- Output only: `/private/tmp/public_mtts_static_stable_hard/`
- Modify after evidence: `docs/superpowers/specs/2026-07-10-verifier-guided-mtts-pilot-calibration.md`

- [ ] **Step 1: Run one no-skill baseline for all 30 candidates**

Use the resolved existing model/provider config, isolated workspaces/sessions, manifest-bound evaluation, 600-second timeout, and no skill profile.

- [ ] **Step 2: Build the repeat queue**

Only runner-valid reasoning failures proceed. Record exclusions by `pass`, `contract_failure`, `runner_failure`, and `provider_failure`.

- [ ] **Step 3: Run three fresh repeats for the queue**

If a provider failure occurs, replace that attempt with a fresh run ID; never count it as a reasoning failure.

- [ ] **Step 4: Select and audit the 12–20 task portfolio**

Require dataset/operator/failure diversity and inspect each hidden checkpoint against the model trace. Keep human audit status `pending` until a collaborator signs it.

- [ ] **Step 5: Record the evidence honestly**

If fewer than 12 qualify, report the exact shortfall and add Home Credit only after identifying which missing operator/failure type it is expected to supply. Do not weaken the stable-hard rule.

---

### Task 8: Secondary Interactive Overlay After Shared Contracts Stabilize

**Files:**
- Create: `public_mtts_generator/v2/interactive/`
- Create: `hybrid_benchmark/interactive/`
- Create: corresponding focused tests

- [ ] **Step 1: Reuse immutable static operators for four paired tasks**

Use two existing Favorita static-hard diagnostics and two Olist static-easy controls. Stage 2 data must be physically absent until the Stage 1 selector is submitted.

- [ ] **Step 2: Implement same-session progressive materialization**

The transition catalog is runner-only and contains no gold values. Every reachable branch has independently verified Stage 2 gold.

- [ ] **Step 3: Score protocol and reasoning separately**

Emit `protocol_complete`, `strict_end_to_end_pass`, `stage_scores`, and `conditional_downstream_pass`. Set `headline_eligible=false` and keep all artifacts/run IDs separate from static mining.

---

### Task 9: Full Verification, Review, And PR Update

**Files:**
- All changed code, tests, plans, and user-visible README sections.

- [ ] **Step 1: Run focused and full suites**

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest \
  tests/public_mtts_generator/v2/static \
  tests/hybrid_benchmark/test_stable_hard.py -q
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q
```

- [ ] **Step 2: Run integrity checks**

```bash
git diff --check
git status --short
```

- [ ] **Step 3: Complete whole-branch review**

Review all changes against the global constraints, fix every Critical/Important finding, rerun covering tests, and re-review.

- [ ] **Step 4: Push and update the draft PR**

Do not claim the 12–20 stable-hard target until the actual three-repeat evidence satisfies it.
