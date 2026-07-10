# Feedback Abstraction Go/No-Go Experiment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** Deferred reserve plan. Do not execute before Generator v2.1 passes the entry gate below.

**Goal:** Determine whether executable minimal constraint-difference feedback produces more transferable, lower-regression skills than binary, free-form, component-level, or step-localized feedback under a controlled experiment.

**Architecture:** Add a separate `skill_induction/` research package that consumes immutable benchmark trajectories and evaluator-only semantics without changing the baseline runner. A task compiler creates executable near-miss candidates, a deterministic localizer emits one of five feedback representations, one frozen inducer generates length-bounded skills, and the existing manifest-bound runner evaluates those skills on locked transfer splits.

**Tech Stack:** Python 3.13+, dataclasses/JSON Schema, Pandas and DuckDB Generator v2.1 oracles, existing `hybrid_benchmark` runner/evaluator/manifests, pytest, YAML experiment config, paired cluster bootstrap analysis.

## Global Constraints

- Generator v2.1 stable-hard task discovery remains higher priority than every task in this plan.
- Baseline harness and intervention remain separate; no feedback-arm logic enters `hybrid_benchmark/runner.py` or baseline prompts.
- Discovery trajectories may enter induction; dev may select one frozen skill version; locked test/OOD trajectories and feedback never enter induction.
- All arms use the same task IDs, trajectories, inducer model/config, prompt skeleton, maximum skill length and execution model/scaffold.
- Feedback must exclude exact gold values, task IDs, dataset names, entity/date literals, raw column paths and complete solution programs.
- Base and metamorphic variants share `semantic_task_group_id` and always remain in the same split.
- Parse/schema/provider/timeout failures are reported separately and cannot count as temporal reasoning hardness.
- No paper-level claim may use the mechanism pilot; confirmatory results must be preregistered before locked test execution.
- All generated artifacts are manifest-bound and written under `outputs/feedback_abstraction_gonogo/<run_id>/`.

## Entry Gates

### Gate A: mechanism pilot may start

Generator v2.1 must first provide:

- at least 20 human-audited base tasks across at least 2 data-dependent cascade families;
- dual-oracle and metamorphic checks passing for every admitted task;
- at least 12/20 stable-hard tasks whose no-skill strict pass count is at most `1/3` across three runner-valid repeats;
- parse+schema pass at least 90%；
- reasoning failures at least 80% of non-pass outcomes；
- no family whose low pass rate is primarily timeout、OOM、provider failure or ambiguous wording。

If Gate A fails, stop this plan and continue Generator v2.1 calibration.

### Gate B: confirmatory study may start

After the mechanism pilot passes its go threshold, expand to at least 240 audited `semantic_task_group_id` units:

- `discovery`: 60 groups from M5/Favorita;
- `dev`: 30 groups from M5/Favorita;
- `test.entity_time`: 50 groups with held-out entities and time ranges;
- `test.compositional`: 50 groups with held-out stage graphs/recipes;
- `ood_dataset`: 50 groups from a completely held-out third dataset.

Every split must be isolated simultaneously by entity, time and recipe. The third dataset cannot contribute trajectories, examples, schema literals or verifier feedback to induction.

---

## Planned File Structure

- Create `skill_induction/models.py`: frozen types for invariants, near misses, feedback records and arm configs.
- Create `skill_induction/candidate_lattice.py`: compile and execute one-invariant mutations.
- Create `skill_induction/localize.py`: deterministic observed-answer-to-candidate matching.
- Create `skill_induction/feedback_arms.py`: render the five controlled feedback representations.
- Create `skill_induction/induce.py`: invoke one fixed skill inducer and enforce leakage/length checks.
- Create `skill_induction/splits.py`: group-aware locked split validation.
- Create `skill_induction/run_ablation.py`: manifest-bound orchestration CLI.
- Create `skill_induction/analyze.py`: paired repair/regression/net-gain and cluster bootstrap analysis.
- Create `skill_induction/schemas/feedback_record.schema.json`: serialized feedback contract.
- Create `configs/feedback_abstraction_v1.yaml`: frozen arms, budgets, thresholds and model/scaffold settings.
- Create tests under `tests/skill_induction/` matching each module.
- Modify `README.md` only when the deferred experiment is actually executable.

### Task 1: Freeze The Claim, Arms, And Preregistration Contract

**Files:**
- Create: `configs/feedback_abstraction_v1.yaml`
- Create: `skill_induction/models.py`
- Create: `skill_induction/schemas/feedback_record.schema.json`
- Create: `tests/skill_induction/test_models.py`

**Interfaces:**
- Produces `FeedbackArm`: `binary`, `free_form`, `component`, `first_divergence`, `constraint_difference`.
- Produces `InvariantViolation`, `NearMissCandidate`, `FeedbackRecord`, and `ExperimentThresholds` frozen dataclasses.
- Serializes every record with `task_id`, `semantic_task_group_id`, `trajectory_hash`, `arm`, `status`, `payload`, `payload_hash`, and `prohibited_literal_scan`.

- [ ] **Step 1: Write RED schema/config tests**

Assert exactly five feedback arms, immutable thresholds, maximum induced-skill length of 800 tokens, maximum two skill modules, fixed inducer config, and rejection of unknown fields. Assert serialized feedback contains neither `gold_answer` nor `gold_program`.

- [ ] **Step 2: Run the tests and verify RED**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/skill_induction/test_models.py -q
```

Expected: FAIL because `skill_induction.models` and the config do not exist.

- [ ] **Step 3: Implement the minimum frozen types and config**

```yaml
arms: [binary, free_form, component, first_divergence, constraint_difference]
skill_max_tokens: 800
skill_max_modules: 2
free_form_feedback_max_tokens: 128
constraint_feedback_max_tokens: 128
induction_seeds: [17, 29, 43]
```

Store experiment thresholds in the same versioned config so they cannot be changed after viewing locked results.

- [ ] **Step 4: Run GREEN tests and commit Task 1 files**

### Task 2: Compile Executable Near-Miss Candidates

**Files:**
- Create: `skill_induction/candidate_lattice.py`
- Create: `tests/skill_induction/test_candidate_lattice.py`
- Modify: Generator v2.1 stage-spec models only if they do not expose registered invariant mutations.

**Interfaces:**
- `compile_candidate_lattice(task_spec, physical_bundle) -> list[NearMissCandidate]`
- Each candidate contains exactly one registered mutation, its executable answer, `violated_invariants`, executor provenance and semantic hash.

- [ ] **Step 1: Write mutation-level RED tests**

Cover at least:

```text
calendar_contiguity -> last N observed rows
causal_cutoff -> include first post-event day
lag_alignment -> row offset instead of calendar offset
time_varying_join -> join without effective date
temporal_grain_preservation -> aggregate before required join
control_eligibility -> cross-store or unstable-price controls
ordered_stage_dependency -> global stage-2 search instead of stage-1 winner scope
```

Assert every mutation changes at least one scored answer component, remains executable, and changes no unregistered invariant.

- [ ] **Step 2: Run RED tests**

```bash
env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=. python3 -m pytest tests/skill_induction/test_candidate_lattice.py -q
```

- [ ] **Step 3: Implement only registered one-invariant mutations**

Do not generate arbitrary LLM-authored near misses. Reject candidates that equal gold, violate multiple undeclared invariants or cannot be independently executed.

- [ ] **Step 4: Run GREEN plus Generator v2.1 oracle regressions and commit**

### Task 3: Localize Failures Without An LLM Judge

**Files:**
- Create: `skill_induction/localize.py`
- Create: `tests/skill_induction/test_localize.py`

**Interfaces:**
- `localize_failure(observed, gold_contract, candidates, tolerances) -> FeedbackRecord`
- Status is exactly one of `localized`, `ambiguous_localization`, `unlocalized_failure`, `contract_failure`.

- [ ] **Step 1: Write localization RED tests**

Inject every registered mutation as a synthetic observed answer. Add ambiguous equal-distance, unrelated arithmetic, missing-field and non-finite cases.

- [ ] **Step 2: Implement typed matching**

Match categorical/entity fields exactly, temporal fields by normalized identity, and numeric fields by predeclared tolerance. Accept only a unique nearest candidate below the frozen threshold; never ask an LLM to break a tie.

- [ ] **Step 3: Validate on held-out seeded mutations**

Require `localization_precision >= 0.90`, `localization_coverage >= 0.70`, no guessed ambiguities and zero leakage findings. Precision below 90% is immediate no-go; low coverage permits one bounded lattice revision.

- [ ] **Step 4: Run tests and commit**

### Task 4: Render Controlled Feedback Arms

**Files:**
- Create: `skill_induction/feedback_arms.py`
- Create: `tests/skill_induction/test_feedback_arms.py`

**Interfaces:**
- `render_feedback(record, arm, trajectory, budget) -> str`
- All arms consume the same immutable trajectory pool; only feedback representation changes.

- [ ] **Step 1: Freeze the arm semantics**

| Arm | Inducer-visible failure information |
|---|---|
| `binary` | only `pass` or `fail` |
| `free_form` | fixed diagnostic model produces at most 128 tokens from the same trajectory, without gold/checkpoints |
| `component` | deterministic component vector such as temporal/numeric/schema, without first divergence |
| `first_divergence` | ordered checkpoint name plus typed component failure, without near-miss counterexample |
| `constraint_difference` | minimal violated invariant set plus sanitized relational counterexample |

- [ ] **Step 2: Add fairness/leakage RED tests**

Assert identical trajectory hashes/task order across arms, no blocked literals, and 128-token caps for the two verbose arms.

- [ ] **Step 3: Implement rendering and immutable hashes**

Freeze and cache `free_form` diagnostic outputs before induction. Do not regenerate summaries per inducer seed.

- [ ] **Step 4: Run tests and commit**

### Task 5: Induce Comparable Frozen Skills

**Files:**
- Create: `skill_induction/induce.py`
- Create: `tests/skill_induction/test_induce.py`

**Interfaces:**
- `induce_skill(trajectories, feedback_rows, config, seed) -> InducedSkill`
- `validate_skill(skill, blocked_literals, limits) -> SkillValidation`

- [ ] **Step 1: Write fixed-input and output-hygiene tests**

Assert every arm uses the same discovery trajectory IDs, success/failure examples, prompt skeleton and inducer config. Reject skills longer than 800 tokens, with over two modules, or containing dataset/schema/task/gold literals.

- [ ] **Step 2: Implement one common inducer path**

Generate three candidates per arm using seeds `17/29/43`. Select one candidate per arm using only dev strict score, with regression rate as tie-breaker. Freeze its hash before locked test.

- [ ] **Step 3: Add required controls**

Evaluation matrix:

- `no_skill`;
- `length_matched_placebo`;
- `human_generic_temporal_skill`;
- the five induced feedback arms.

- [ ] **Step 4: Run tests and commit**

### Task 6: Run The Low-Cost Mechanism Pilot

**Files:**
- Create: `skill_induction/run_ablation.py`
- Create: `skill_induction/splits.py`
- Create: `tests/skill_induction/test_splits.py`
- Output: `outputs/feedback_abstraction_gonogo/mechanism_pilot/`

- [ ] **Step 1: Freeze the pilot split**

Allocate the Gate A pool as 8 discovery, 4 dev and 8 transfer-test groups using `semantic_task_group_id`. Keep family balance. This pilot is diagnostic and cannot support a paper claim.

- [ ] **Step 2: Reuse the same baseline trajectory pool**

Use three runner-valid no-skill repeats. Do not resample different trajectories per arm. Hash all traces before arm rendering.

- [ ] **Step 3: Induce, freeze and evaluate all controls**

Evaluate each selected skill on the same eight transfer groups with three runner-valid repeats, randomized by task/arm block.

- [ ] **Step 4: Apply the pilot decision**

`GO` requires all:

- localization precision at least 90% and trajectory coverage at least 70%；
- `constraint_difference` exceeds the strongest learned-feedback baseline by at least 10 absolute percentage points, or repairs at least two additional task-majority failures out of eight；
- regression on at most one previously baseline-successful task；
- no parse/schema explanation or prohibited-literal leakage；
- positive effect direction in both cascade families。

Otherwise classify:

- `REVISE_ONCE`: positive direction but localization coverage/sample stability insufficient；
- `NO_GO_METHOD`: simpler feedback matches/wins、OOD direction negative、or regressions erase repairs；
- `NO_GO_BENCHMARK`: tasks are not stable-hard or failures are not temporal reasoning failures。

Only `GO` opens Gate B. `REVISE_ONCE` permits one preregistered correction and one rerun; a second miss becomes `NO_GO_METHOD`.

### Task 7: Freeze Confirmatory Analysis Before Locked Test

**Files:**
- Create: `skill_induction/analyze.py`
- Create: `tests/skill_induction/test_analyze.py`
- Output: `outputs/feedback_abstraction_gonogo/confirmatory/preregistration.json`

**Interfaces:**
- `paired_outcomes(...)` computes repair/regression/net gain.
- `cluster_bootstrap(..., cluster="semantic_task_group_id")` computes confidence intervals.

- [ ] **Step 1: Validate the 60/30/50/50/50 split**

Fail on entity、time、recipe、dataset or semantic-group overlap. Base/variant pairs cannot cross splits.

- [ ] **Step 2: Test exact metrics**

```text
repair_rate = baseline failures changed to pass / baseline failures
regression_rate = baseline passes changed to fail / baseline passes
net_gain = repairs - regressions, reported as count and rate
strict_delta = intervention strict pass rate - paired baseline rate
```

Cluster at semantic group, not variant or repeat.

- [ ] **Step 3: Freeze primary comparison and thresholds**

Primary comparison is `constraint_difference` versus the strongest non-proposed learned arm selected on dev. Primary endpoint pools `test.entity_time + test.compositional + ood_dataset`.

Confirmatory `GO_METHOD` requires:

- pooled strict delta at least `+8 pp` over the strongest comparator；
- 95% paired cluster-bootstrap CI lower bound above `0`；
- OOD point estimate at least `+5 pp` and non-negative point estimates on all three transfer splits；
- regression rate at most 5% and no more than 2 pp worse than comparator；
- zero leakage；
- positive second model/scaffold replication before making that corresponding claim。

- [ ] **Step 4: Hash preregistration before the first locked call**

Include task/split/skill/evaluator hashes、configs、run order seed、endpoint、exclusions、stopping rules and bootstrap seed. Never edit it after locked execution begins.

### Task 8: Execute Confirmatory Study With Sequential Cost Control

**Files:**
- Modify: `skill_induction/run_ablation.py`
- Output: `outputs/feedback_abstraction_gonogo/confirmatory/`

- [ ] **Step 1: Stage 1 evaluates all eight controls once on 150 locked transfer groups**

Randomize task/arm blocks. Do not inspect locked failures to edit skills.

- [ ] **Step 2: Stage 2 adds two repeats only for four arms**

Repeat `no_skill`、`human_generic_temporal_skill`、`constraint_difference` and the preregistered strongest learned comparator. An arm may be rerun only for manifest/provider/runtime invalidity, not poor performance.

- [ ] **Step 3: Produce the locked decision report**

Report `GO_METHOD`、`NO_GO_METHOD` or `BENCHMARK_ONLY` from preregistered thresholds. Include all arms、confidence intervals、repairs、regressions、per-split effects、localization quality and negative results.

### Task 9: Apply The Publication Decision

- [ ] **If `GO_METHOD`**

Use the controlled feedback-abstraction plus executable minimal constraint-difference claim from [Research Positioning](../specs/2026-07-10-feedback-abstraction-research-positioning.md). Claim only transfer dimensions actually replicated.

- [ ] **If `NO_GO_METHOD`**

Do not rename and retry the same mechanism on locked test. Pivot to benchmark/diagnostic contributions: hard relational-temporal tasks、reliable executable gold、temporal failure taxonomy and negative-transfer findings.

- [ ] **If `BENCHMARK_ONLY`**

Return to Generator calibration. Do not interpret skill results until benchmark failures are stable and reasoning-driven.

## Final Stop Rule

Abandon the proposed method-first contribution if either：

1. the mechanism pilot misses after its one allowed revision；or
2. the confirmatory study fails pooled superiority or shows negative OOD/regression behavior。

A failed method hypothesis is still a valid result, but it must not delay the immediate goal of producing a trustworthy stable-hard Generator v2.1 benchmark pool.
