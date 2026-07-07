# Public MTTS Skill Intervention Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a reusable, non-cheating `public_mtts_v1` skill intervention profile and run a stratified baseline-vs-skill comparison on the public MTTS hard set.

**Architecture:** Keep baseline harness behavior unchanged unless `--skill-profile` or `--skill-card` is supplied. Skill cards live in `skills/skill_cards/` and render through the existing `skills.render_skill_prompt` path. `run_nanobot_pool` passes the rendered intervention prompt into `hybrid_benchmark.runner.build_prompt`, and outputs record the active profile in `prompt_metadata`.

**Tech Stack:** Python 3.13, pytest, PyYAML skill cards, existing Nanobot CLI runner, existing deterministic evaluator.

## Global Constraints

- Baseline harness must remain thin: no source-specific answers, task ids, gold values, or task-specific heuristics in the prompt.
- Skill intervention must be opt-in through `--skill-profile` / `--skill-card`; default runner behavior remains unchanged.
- Skill cards target recurring failure modes: multi-table join planning, time-window metric computation, controlled denominators, final raw JSON delivery.
- Evaluation artifacts must compare baseline vs skill per task, not only aggregate counts.
- Keep changes surgical and update README for user-visible CLI/profile behavior.

## 2026-07-07 Trajectory Follow-Up

DashScope baseline-vs-skill traces showed that most strict scorer failures were not caused by missing calculations. The agent often computed the right quantities but emitted synonym keys such as `drop_absolute`, `sales_drop`, `parent_change`, or nested `*_7day_window` objects instead of the scorer-critical paths like `answer.delta`, `answer.parent_delta`, `answer.treated_sales_change`, and `answer.event_vs_baseline_delta`. The profile was therefore slimmed down to remove broad generic cards and add `public_mtts_exact_answer_paths`, which teaches stable output paths without exposing task ids or gold values.

---

### Task 1: Add Public MTTS Skill Cards And Profile

**Files:**
- Modify: `skills/skill_registry.py`
- Create: `skills/skill_cards/multitable_join_plan.yaml`
- Create: `skills/skill_cards/time_window_metric_computation.yaml`
- Create: `skills/skill_cards/controlled_metric_denominator.yaml`
- Create: `skills/skill_cards/final_raw_json_guard.yaml`
- Modify: `tests/test_skill_prompt_renderer.py`

**Interfaces:**
- Consumes: existing `skills.skill_registry.PROFILE_SKILLS`, `PROFILE_ALIASES`, `load_skill_cards`.
- Produces: profile alias `public_mtts_v1` that renders all public MTTS intervention cards.

- [x] **Step 1: Write failing tests**

Add tests that call `render_skill_prompt("public_mtts_v1")`, assert the four new card names appear, and assert the prompt does not include concrete task ids such as `full100_001_0001`.

- [x] **Step 2: Run red test**

Run: `PYTHONPATH=. python3.13 -m pytest tests/test_skill_prompt_renderer.py -q`

Expected: FAIL with unknown profile or missing card files.

- [x] **Step 3: Add cards and profile mapping**

Add the four YAML cards with all required fields and add `v6_public_mtts` plus alias `public_mtts_v1` to `skills/skill_registry.py`.

- [x] **Step 4: Run green test**

Run: `PYTHONPATH=. python3.13 -m pytest tests/test_skill_prompt_renderer.py -q`

Expected: PASS.

---

### Task 2: Add Opt-In Skill Prompt Injection To Hybrid Runner

**Files:**
- Modify: `hybrid_benchmark/runner.py`
- Modify: `hybrid_benchmark/scripts/run_nanobot_pool.py`
- Modify: `tests/hybrid_benchmark/test_runner.py`

**Interfaces:**
- Consumes: `skills.render_skill_prompt.render_skill_prompt(profile, skill_names)`.
- Produces: `build_prompt(..., skill_prompt: str = "", skill_profile: str = "baseline")`, `run_task_with_nanobot(..., skill_prompt: str = "", skill_profile: str = "baseline")`, CLI flags `--skill-profile` and `--skill-card`.

- [x] **Step 1: Write failing tests**

Add a test that `build_prompt(task, paths, skill_prompt="...", skill_profile="public_mtts_v1")` includes an "Intervention skill guidance" section and records no section by default. Add a CLI test that `--skill-profile public_mtts_v1 --skill-card output_contract` forwards `skill_profile` and `skill_cards` into the fake `run_task_with_nanobot` call.

- [x] **Step 2: Run red tests**

Run: `PYTHONPATH=. python3.13 -m pytest tests/hybrid_benchmark/test_runner.py::test_build_prompt_includes_skill_guidance_when_requested tests/hybrid_benchmark/test_runner.py::test_cli_forwards_skill_profile_and_cards -q`

Expected: FAIL because parameters and CLI flags do not exist yet.

- [x] **Step 3: Implement runner plumbing**

Import `render_skill_prompt` in `run_nanobot_pool.py`, render once after CLI parsing when the profile is not baseline or explicit cards are provided, pass `skill_prompt`, `skill_profile`, and `skill_cards` through `_run_one` into `run_task_with_nanobot`. In `build_prompt`, append the skill section only when `skill_prompt` is non-empty. In result metadata, write `skill_profile` and `skill_cards`.

- [x] **Step 4: Run green tests**

Run: `PYTHONPATH=. python3.13 -m pytest tests/hybrid_benchmark/test_runner.py tests/test_skill_prompt_renderer.py -q`

Expected: PASS.

---

### Task 3: Documentation And Full Test Gate

**Files:**
- Modify: `README.md`
- Modify: `hybrid_benchmark/README.md`

**Interfaces:**
- Consumes: new CLI flags and profile names.
- Produces: documented public MTTS intervention workflow.

- [x] **Step 1: Update docs**

Document `public_mtts_v1`, the four new cards, `run_nanobot_pool --skill-profile public_mtts_v1`, and the non-cheating boundary.

- [x] **Step 2: Run full tests**

Run: `PYTHONPATH=. python3.13 -m pytest tests`

Expected: PASS.

---

### Task 4: Run Stratified Skill Comparison

**Files:**
- Create under `outputs/public_mtts_skill_public_mtts_v1_20260707/`

**Interfaces:**
- Consumes: `outputs/public_mtts_recipe_full100_20260707/benchmark_pool.jsonl`, baseline results/scores/candidates.
- Produces: selected task list, skill results/scores/candidates, baseline-vs-skill CSV/Markdown, and review report.

- [x] **Step 1: Select task ids**

Create a 24-task stratified slice covering the dominant family/failure clusters from the 100-task baseline.

- [x] **Step 2: Run skill intervention**

Run `run_nanobot_pool` with `--skill-profile public_mtts_v1`, `--timeout-s 600`, `--parallel-workers 5`, and `--ids` for the selected slice.

- [ ] **Step 3: Score and build artifacts**

Blocked on 2026-07-07: the 24-task intervention attempt hit provider `AccountQuotaExceeded` for all rows before model answers were produced. Raw evidence is in `outputs/public_mtts_skill_public_mtts_v1_20260707/skill_results.jsonl`; the invalid-run summary is in `outputs/public_mtts_skill_public_mtts_v1_20260707/invalid_run_summary.json`.

Run `evaluate_results`, `public_mtts_generator.hard_candidates`, `summarize_results`, and `build_review_report`.

- [ ] **Step 4: Compare baseline vs skill**

Generate `baseline_vs_skill_comparison.csv` and `.md` showing task_id, family, baseline status/error/duration/score/failure_type, skill status/error/duration/score/failure_type, and coarse outcome change.

- [ ] **Step 5: Report results**

Summarize whether the skill profile improved runner completion, timeout rate, missing final answer rate, strict score pass rate, and duration.
