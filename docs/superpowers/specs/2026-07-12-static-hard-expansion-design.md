# Generator v2.1 Stable-Hard Expansion Design

**Status:** Approved continuation of the user-authorized static hard-task mining scope  
**Scope:** add 10 gold-reliable candidates through one new BDG2 family and one new Walmart dataset family  
**Primary goal:** increase reasoning-stable hard-task yield without relaxing gold, runner-validity, or episode-diversity gates

## 1. Current calibration evidence

The formal static run at generator commit `30a9f8f5fabad66e3ff9314ed61503853fca78d6`
produced:

- 30 base tasks, 60 metamorphic variants, and 48 scanned contexts;
- 30/30 base and 60/60 variant Pandas/DuckDB oracle agreement;
- 90/90 correct-answer scorer passes;
- 360/360 invalid answer mutations rejected;
- 120/120 required-table deletion checks rejected;
- `automated_validity_pass=true`, while `publishable=false` remains closed pending human audit.

Formal artifacts are under:

```text
/private/tmp/public_mtts_static30_30a9f8f5_20260712
```

The clean no-skill first pass used `volcengine/deepseek-v4-flash`, baseline profile
`v0`, one isolated workspace/session per task, serial execution, and a 600-second
timeout. Its manifest-bound result was:

```text
30 total
29 runner-valid
18 strict pass
12 strict fail
```

The 12 failures decomposed into:

- 8 true selection/numeric reasoning failures;
- 1 timeout;
- 1 fenced-JSON parse-only failure;
- 2 date-only versus midnight-timestamp format-only failures.

After three fresh repeats of the eight reasoning candidates, only two tasks met the
strict per-task admission rule: every attempt must be runner-valid and each attempt
must be either strict pass or a reasoning failure; at least two attempts must be
reasoning failures and at most one may pass.

The admitted tasks are:

| task | dataset | family | pass/reasoning-fail |
|---|---|---|---:|
| `55ca2c910fadbf34648d2d1a` | Recruit | holiday lead-time cascade | `0/3`, `3/3` |
| `ce3ff699f4c9643c7f0e6f39` | rel-stack | competing outcome | `0/3`, `3/3` |

The strict 12–20 portfolio gate correctly returns no-go: the current pool has too
few tasks, datasets, and families. Timeout, parse instability, and format-only
failures must not be relabeled as reasoning hardness.

## 2. Decision and alternatives

### Option A: expand existing high-yield contexts only

Rejected as the primary path. BDG2 post-shock produced four first-pass reasoning
failures, but a final portfolio permits at most four tasks per family. More anchors
would repeat the same temporal-operator-order failure and cannot satisfy family
coverage. Recruit cross-platform, BDG2 load-shape, and rel-stack lifecycle were
mostly solved, so expanding them has low expected yield.

### Option B: BDG2 recovery plus Walmart delayed rebound

Selected. It adds two distinct temporal cascades and one new dataset while reusing
the static pipeline, compact answer contract, independent oracle interface, and
metamorphic validator. Walmart is small enough for rapid independent recomputation
and its weekly dates avoid ambiguous relative-time semantics.

### Option C: Home Credit first

Deferred. Home Credit is stronger domain-OOD and relationally deeper, but the
competition archive is roughly 688 MB compressed and over 2 GB extracted. Its
tables use several application-relative clocks, so reliable semantics require a
separate source and time-contract design. It becomes the next 5-task pilot only if
the selected 10-task expansion still cannot support the target portfolio or when
the paper moves to the explicit OOD-transfer experiment.

## 3. Shared design constraints

Both new families must preserve the existing benchmark boundary:

- fixed contexts are declared before any baseline result exists;
- no context, margin, support gate, or answer field may be selected from Agent
  failures;
- each task uses at least three physical source-shaped tables and two substantive
  joins;
- the visible answer contains four or five fields only;
- full Stage-1 and Stage-2 candidate relations remain evaluator-only;
- Pandas and DuckDB independently derive cohort, candidates, ranking, winner,
  runner-up, margin, checkpoints, and canonical relation hash;
- row-order shuffle preserves answer and normalized relation;
- a family-specific global date shift changes raw temporal hashes while preserving
  the normalized answer relation;
- missing each required table role must fail;
- no NaN or Infinity may enter answer, checkpoint, relation, or manifest JSON;
- production selection requires five admitted contexts per family. A deficient
  family fails closed; gates are not weakened to fill a quota.

## 4. Family A: `bdg2_weather_shock_recovery_cascade`

### 4.1 Purpose and distinctness

This family measures an ordered recovery trajectory after a weather shock:

```text
weather shock date
→ Stage-1 winning primary-use impact group
→ Stage-2 sustained-recovery building within that group
```

It is distinct from the existing `bdg2_post_shock_load_deviation`, which ranks
three single-day response snapshots, and from load-shape divergence, which compares
unordered week pairs. The new temporal operator is a first hitting time over an
ordered eight-day trajectory with a building-specific threshold and two consecutive
recovery days.

### 4.2 Input and context

Required roles remain:

- `electricity.csv`;
- `metadata.csv`;
- `weather.csv`.

The adapter retains the existing Monday-anchored half-open 84-day nominal-local
context and fixed quality-cohort contract. The two necessary joins are wide meter
identifier to metadata building identifier and hourly electricity timestamp to
site weather timestamp.

Likely production anchors, subject to independent DuckDB admission, are:

| site | context start |
|---|---|
| Panther | `2016-11-14` |
| Panther | `2017-06-26` |
| Fox | `2017-09-11` |
| Peacock | `2017-10-02` |
| Fox | `2017-04-24` |

Reserve: `Panther@2017-08-07`. These are calibrated discovery/dev anchors, not an
unbiased exhaustive-test claim.

### 4.3 Weather shock

Search only:

```text
shock_date in [context_start + 35 days, context_end - 9 days]
```

Each candidate day and its previous seven dates require 24 unique finite hourly
temperatures. Define, with each derived value rounded to 12 decimals:

```text
T(d)               = mean(hourly temperature on d)
prior_median(d)    = median(T(d-1), ..., T(d-7))
shock_score(d)     = abs(T(d) - prior_median(d))
```

Rank `shock_score DESC, shock_date ASC` and freeze this winner before constructing
load-response candidates.

### 4.4 Eight-day building trajectory

For each fixed-cohort building and response day `j in 1..8`:

```text
response_date(j)  = shock_date + j days
baseline_dates(j) = response_date(j) - {14, 21, 28, 35} days
```

The omission of `-7` is deliberate: late response baselines must not overlap the
post-shock response period.

Each response day requires 24/24 finite loads and at least 23/24 positive values.
The four baselines require 96/96 finite values and at least 92/96 positive values.
Each baseline-day mean must be at least half the building's complete-positive
84-day daily median, and the four baseline means require
`stddev_pop / mean <= 0.25`.

Define:

```text
residual(j) = response_mean(j) / mean(four baseline-day means) - 1
acute_ratio = max(abs(residual(1)), abs(residual(2)))
```

A building must pass all eight days. No interpolation or partial trajectory is
allowed.

### 4.5 Stage 1: impact group

Supported `primaryspaceusage` groups require at least three cohort meters and 5%
of cohort sqm. Impacted buildings have `acute_ratio >= 0.05`. A group requires:

```text
impacted_count >= max(3, ceil(0.25 * group_meter_count))
group_impact_score = median(acute_ratio of impacted buildings)
```

At least two groups must survive. Rank:

```text
group_impact_score DESC,
impacted_count DESC,
primaryspaceusage ASC
```

The top-two score margin must be at least `0.005`.

### 4.6 Stage 2: sustained recovery

Stage 2 operates only inside the frozen Stage-1 winning group. For each impacted
building:

```text
recovery_threshold = 0.5 * acute_ratio
```

`recovery_lag_days` is the earliest `k in {3,4,5,6,7}` for which both day `k` and
day `k+1` have absolute residual no greater than the threshold. A single threshold
crossing is not recovery. Buildings without a sustained point are retained in the
full relation but are not final ranking candidates.

For recovered buildings:

```text
recovery_burden = sum(abs(residual(j)) for j=1..recovery_lag_days)
```

Require at least two recovered buildings and rank:

```text
recovery_lag_days DESC,
recovery_burden DESC,
acute_ratio DESC,
building_id ASC
```

When top-two lags tie, require a burden margin of at least `0.02`; a different
integer lag provides discrete separation.

Visible output:

```json
{
  "shock_date": "YYYY-MM-DD",
  "primaryspaceusage": "Office",
  "building_id": "Panther_office_Example",
  "recovery_lag_days": 5,
  "recovery_burden": 0.8841060528
}
```

The full relation includes shock, group/building identity, all eight residuals,
acute ratio, group support/score, recovery threshold, nullable lag, and nullable
burden.

## 5. Dataset and family B: Walmart delayed rebound

### 5.1 Source boundary

The frozen internal source is an authenticated Kaggle Download All bundle for:

```text
walmart-recruiting-store-sales-forecasting
```

The external source manifest records the exact five downloaded component hashes
and the exact extracted hashes for `train.csv`, `features.csv`, and `stores.csv`.
Only those three core tables are read or materialized by the generator. All source
bytes remain outside git.

The three core raw files are byte-identical to the independently obtained Europe
PMC supplement; that mirror is corroborating evidence only, not the production
trust root. Source authenticity is sufficient for internal generation, gold audit,
and hardness mining. Competition rules/license capture and redistribution review
remain incomplete, so raw data, materialized task rows, and
formal/headline/public-release artifacts are not approved for publication.

Natural joins are:

```text
features.Store = stores.Store
train.(Store, Date) = features.(Store, Date)
```

The adapter validates one row per `Store,Date` in features, one row per Store in
stores, one row per `Store,Dept,Date` in train, consistent weekly dates, positive
store size, finite sales, and matching `IsHoliday` values at the joined grain.

### 5.2 Fixed contexts and materialization

The five fixed production search windows are:

- `[2011-11-04, 2012-02-24)`;
- `[2012-02-10, 2012-06-01)`;
- `[2012-02-24, 2012-06-15)`;
- `[2012-03-02, 2012-06-22)`;
- `[2012-06-15, 2012-10-05)`.

The one source-audit reserve is `[2012-03-23, 2012-07-13)`. It is accepted
only when explicitly materialized for offline audit; it is not returned by the
production or scan context inventory.

Each bundle materializes a fixed horizon:

```text
[window_start - 28 days, window_end + 21 days)
```

It includes every store and department row in that horizon, not only later
eligible or winning entities. The adapter may not derive new windows from baseline
failures or winner identities.

### 5.3 Stage 1: markdown acceleration

For each `Store,Date` in the declared event window, exact self-join the feature row
at `Date - 28 days`. All five `MarkDown1..5` values at both dates must be finite,
non-null, and non-negative; missing values are never zero-filled. Join store size
and define:

```text
markdown_total(t) = sum(MarkDown1..5 at t)
markdown_intensity_delta =
    1000 * (markdown_total(t) - markdown_total(t-28d)) / Size
```

Construct the full support-valid relation before ranking. Require at least 30
store-week candidates, 10 stores, and eight dates. Rank:

```text
markdown_intensity_delta DESC,
Date ASC,
Store ASC
```

The winning delta must be positive and the top-two margin must be at least
`10.0`.

### 5.4 Stage 2: delayed department rebound

Only after Stage 1 freezes the winning `Store,Date`, join department sales. Each
department requires exact observations at `t`, `t+7d`, `t+14d`, and `t+21d`.
Define:

```text
delayed_rebound =
    mean(sales(t+14d), sales(t+21d))
    - mean(sales(t), sales(t+7d))
```

Require at least 20 complete departments. Rank:

```text
delayed_rebound DESC,
Dept ASC
```

The winning rebound must be positive and the top-two margin must be at least
`500.0`.

All ranking and relation hashing use exact scaled-integer arithmetic rather than
binary floats:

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

The visible task contract keeps those internal scales separate from displayed
units. Stage 1 uses the derived `1000 * currency_delta / Size` intensity scale
and a `10.0` margin on that scale. Stage 2, its `500.0` margin, and the visible
`delayed_rebound` use original source currency units; the output is
`integer_mills / 1000`. Integer cents/mills are exact implementation
representations only. This boundary must be stated explicitly so a unit
conversion is not mistaken for temporal reasoning difficulty.

The binding Store 22 / Dept 5 mean-difference regression is:

```text
(29568.25 + 21220.24 - 18452.40 - 18404.38) / 2 = 6965.855
```

Visible output:

```json
{
  "event_date": "YYYY-MM-DD",
  "store": 10,
  "dept": 42,
  "delayed_rebound": 12345.67
}
```

The evaluator-only hash payload contains the complete Stage-1 relation plus one
Stage-2 department relation for every Stage-1 candidate, including empty groups.
This prevents an implementation from hashing only the final winner path.

## 6. Metamorphic and scorer contract

Both families add:

- `row_order_shuffle`, with unchanged visible answer and normalized full relation;
- `date_shift`, using `+364 days` so weekday alignment is preserved;
- explicit inverse normalization for every visible date and nested relation date;
- raw shifted relation hashes that must change and normalized hashes that must
  match base;
- compact exact JSON schemas with no additional properties;
- scorer tests where the correct answer passes and selection, numeric, missing
  field, extra field, and non-finite mutations fail.

Walmart's date shift moves feature and train dates together. BDG2 shifts context,
electricity timestamps, weather timestamps, and shock date together. Entity IDs,
numeric answers, and recovery/rebound values remain invariant.

## 7. Implementation boundary

The change is a local extension of the current registry-driven static framework:

- extend BDG2 adapter/operator/oracle dispatch for the recovery family;
- add Walmart adapter, operator metadata/question, Pandas oracle, and DuckDB oracle;
- register both families and their source adapter;
- extend closed family maps in artifact, validation, and metamorphic plumbing;
- add source-shaped fixture tests and real-context golden regressions;
- update root and v2 README commands and family inventory.

No baseline prompt receives solution guidance. No existing M5/Favorita/Recruit/
BDG2/rel-stack gold or score is changed.

## 8. Acceptance gates

The 10-task expansion is ready for baseline only when:

1. exactly five base tasks per new family are produced;
2. exactly two metamorphic variants per base task are produced;
3. every base and variant passes independent dual-oracle full-relation agreement;
4. all required-role deletion and scorer-mutation checks pass;
5. all task IDs are unique and every semantic group is exactly
   `base + shuffle + date_shift`;
6. the generation manifest binds clean git commit, code tree, source files,
   task-data tree, runtime, dependency, and artifact hashes;
7. automated validity is true and publishable remains false pending human audit;
8. at least one human spot-check per family verifies question/oracle equivalence,
   join grain, boundary, tie-break, checkpoint arithmetic, and no gold leakage;
9. no baseline is run until the generator artifacts are atomically finalized.

First-pass Agent results are used only after these gates. Stable-hard admission
remains unchanged. If the combined evidence still cannot satisfy 12–20 tasks,
three datasets, and four families, the next pilot is Home Credit; the benchmark
does not lower validity or stability thresholds to manufacture a positive result.
