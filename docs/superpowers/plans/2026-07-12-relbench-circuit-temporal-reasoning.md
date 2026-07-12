# RelBench Circuit Temporal Reasoning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the agent-safe `relbench_circuit_temporal_reasoning_v1` profile and run a controlled full-validation comparison against the fixed contract-guard comparator.

**Architecture:** Extend the existing immutable `InterventionProfile` registry with one task-scoped reasoning profile. Reuse the existing contract preflight, manifest lineage, Sidecar runner, evaluator, and report; only the authoring prompt gains trajectory-grounded candidate-generation guidance. Automated work is split into registry/task gating, prompt behavior, and user-facing documentation; the primary agent then personally runs and audits the real trajectories.

**Tech Stack:** Python 3.11, frozen dataclasses, argparse, pytest, Ruff, RelBench Sidecar, Nanobot CLI.

## Global Constraints

- `relbench_circuit_temporal_reasoning_v1` is an intervention and must not change `baseline` or any existing profile behavior.
- The exact `skill_cards` order is `("relbench_contract_guard_v1", "relbench_circuit_temporal_reasoning_v1")`.
- The new profile is valid only for `driver-circuit-compete` and must fail before agent authoring for every other task.
- The profile must reuse `relbench_contract_guard_v1` preflight behavior and must not enable stop-submit salvage.
- Guidance must be point-in-time safe and must not expose validation targets, evaluator-only target ranks, baseline predictions, attempt predictions, or gold-aware per-case conditions.
- Guidance must not contain special-case answers or branches for validation driver IDs `18`, `24`, `36`, or `40`.
- No executable candidate-generation helper, evaluator change, baseline change, public-pool integration, generic skill registry, or Sidecar architecture refactor.
- Real runs use full 27-row validation, `agent_timeout_s=900`, `prediction_timeout_s=300`, one smoke attempt followed by three formal attempts only after the smoke delivery and leakage gates pass.
- The primary agent, not a subagent, must personally read all new session trajectories and final submissions before reporting uplift.
- README remains Chinese-first while technical identifiers remain English.

---

### Task 1: Register a task-scoped immutable profile

**Files:**
- Modify: `relbench_sidecar/interventions.py`
- Modify: `tests/relbench_sidecar/test_interventions.py`

**Interfaces:**
- Consumes: existing `InterventionProfile`, `PROFILE_NAMES`, `_PROFILES`, and `get_profile(name)`.
- Produces: `InterventionProfile.reasoning_guidance: bool`, `InterventionProfile.allowed_tasks: tuple[str, ...] | None`, and `InterventionProfile.require_task(task_name: str) -> None`.
- Produces: exact profile name `relbench_circuit_temporal_reasoning_v1` with contract guard enabled, stop-submit disabled, reasoning guidance enabled, and allowlist `("driver-circuit-compete",)`.

- [ ] **Step 1: Write failing registry and task-gating tests**

Update the exact registry test so `PROFILE_NAMES` ends with `"relbench_circuit_temporal_reasoning_v1"`. Assert:

```python
reasoning = get_profile("relbench_circuit_temporal_reasoning_v1")
assert reasoning.skill_cards == (
    "relbench_contract_guard_v1",
    "relbench_circuit_temporal_reasoning_v1",
)
assert reasoning.contract_guard is True
assert reasoning.stop_submit is False
assert reasoning.reasoning_guidance is True
assert reasoning.allowed_tasks == ("driver-circuit-compete",)
reasoning.require_task("driver-circuit-compete")
with pytest.raises(
    ValueError,
    match=(
        "^RelBench profile relbench_circuit_temporal_reasoning_v1 "
        "does not support task driver-dnf$"
    ),
):
    reasoning.require_task("driver-dnf")
```

Also assert every existing profile has `reasoning_guidance is False`, `allowed_tasks is None`, and accepts all three registered tasks through `require_task(...)`.

- [ ] **Step 2: Run the focused test and verify RED**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest tests/relbench_sidecar/test_interventions.py::test_profile_registry_has_exact_stable_profiles -q
```

Expected: FAIL because the fifth profile and new immutable fields do not exist.

- [ ] **Step 3: Implement the minimal immutable profile contract**

```python
@dataclass(frozen=True)
class InterventionProfile:
    name: str
    skill_cards: tuple[str, ...]
    contract_guard: bool
    stop_submit: bool
    reasoning_guidance: bool = False
    allowed_tasks: tuple[str, ...] | None = None

    def require_task(self, task_name: str) -> None:
        if self.allowed_tasks is not None and task_name not in self.allowed_tasks:
            raise ValueError(
                f"RelBench profile {self.name} does not support task {task_name}"
            )
```

Append the new profile to `PROFILE_NAMES` and `_PROFILES` with the exact values from the interface block. Do not alter the behavior of the four existing profiles.

- [ ] **Step 4: Run focused tests and verify GREEN**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest tests/relbench_sidecar/test_interventions.py -q
```

Expected: all tests in `test_interventions.py` pass.

- [ ] **Step 5: Commit Task 1**

```bash
git add relbench_sidecar/interventions.py tests/relbench_sidecar/test_interventions.py
git commit -m "feat: register RelBench temporal reasoning profile"
```

---

### Task 2: Inject trajectory-grounded guidance and fail closed by task

**Files:**
- Modify: `relbench_sidecar/runner.py`
- Modify: `relbench_sidecar/cli.py`
- Modify: `tests/relbench_sidecar/test_relbench_runner.py`
- Modify: `tests/relbench_sidecar/test_cli.py`
- Modify: `tests/relbench_sidecar/test_integration.py`

**Interfaces:**
- Consumes: `InterventionProfile.require_task(task_name)` and `reasoning_guidance` from Task 1.
- Produces: prompt, runner, and pilot entrypoints that reject incompatible tasks before authoring.
- Produces: an English static prompt section headed `Intervention relational-temporal candidate guidance:`.

- [ ] **Step 1: Write failing prompt, leakage, workspace, and CLI tests**

Add:

```python
def test_temporal_reasoning_profile_adds_agent_safe_candidate_workflow() -> None:
    definition = get_task_definition("driver-circuit-compete")
    baseline = build_agent_prompt(definition)
    prompt = build_agent_prompt(
        definition,
        profile_name="relbench_circuit_temporal_reasoning_v1",
    )
    assert prompt.startswith(baseline + "\n")
    assert "Intervention relational-temporal candidate guidance:" in prompt
    assert "Audit point-in-time candidate sources before writing final scoring logic" in prompt
    assert "own_history, era_local, relational_neighbor, and global_fallback" in prompt
    assert "Separate high-recall candidate generation from candidate ranking" in prompt
    assert "Reserve explicit top-k capacity for non-history candidate sources" in prompt
    assert "Run label-free coverage checks" in prompt
    assert "python submission_preflight.py" in prompt
    forbidden = [
        "driverId=18", "driverId=24", "driverId=36", "driverId=40",
        "EVALUATOR_ONLY_case_diagnostics.jsonl", "target circuit",
        "baseline predictions",
    ]
    assert all(term not in prompt for term in forbidden)
```

Add a parameterized test that `build_agent_prompt(...)` raises exact `ValueError` for `driver-position` and `driver-dnf`. Extend the preflight workspace parameterization with `("relbench_circuit_temporal_reasoning_v1", True)`.

Add this integration test using the existing `pilot_args`, `FakeLoader`, `FakeAuthor`, `FakeExecutor`, and `dependencies` helpers:

```python
def test_temporal_reasoning_profile_rejects_other_task_before_setup(
    tmp_path: Path,
) -> None:
    loader = FakeLoader()
    author = FakeAuthor()
    executor = FakeExecutor()
    args = pilot_args(
        tmp_path,
        tasks="driver-dnf",
        profile="relbench_circuit_temporal_reasoning_v1",
    )

    assert run_pilot(args, dependencies(loader, author, executor)) == 1
    assert loader.calls == []
    assert author.calls == []
    assert executor.calls == []
    assert not (args.output_root / args.run_id).exists()
```

- [ ] **Step 2: Run focused tests and verify RED**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest \
  tests/relbench_sidecar/test_relbench_runner.py::test_temporal_reasoning_profile_adds_agent_safe_candidate_workflow \
  tests/relbench_sidecar/test_relbench_runner.py::test_temporal_reasoning_profile_rejects_other_tasks \
  tests/relbench_sidecar/test_integration.py::test_temporal_reasoning_profile_rejects_other_task_before_setup -q
```

Expected: FAIL because guidance and pre-run task validation do not exist.

- [ ] **Step 3: Add fail-closed validation at all authoring entrypoints**

Immediately after `get_profile(...)` in `build_agent_prompt(...)` and `run_nanobot_authoring(...)`:

```python
profile.require_task(definition.task_name)
```

In `run_pilot(...)`, after parsing `task_names` and before loading prepared tasks:

```python
for task_name in task_names:
    profile.require_task(task_name)
```

This must happen before `run_dir.mkdir(...)`, manifest write, baseline evaluation, or agent invocation.

- [ ] **Step 4: Add the static reasoning guidance**

When `profile.reasoning_guidance` is true, append:

```text
Intervention relational-temporal candidate guidance:
- Audit point-in-time candidate sources before writing final scoring logic: own history, cutoff-bounded era-local active destinations, relational-neighbor destinations from schema-valid joins, and a cold-start fallback.
- Use only bounded `SnapshotProvider` / `db_snapshot` tables; never use future rows or validation labels.
- Separate high-recall candidate generation from candidate ranking. Tag candidates as own_history, era_local, relational_neighbor, and global_fallback when those sources are available.
- Reserve explicit top-k capacity for non-history candidate sources before filling remaining positions by score; do not let own history or global popularity occupy every slot by construction.
- Rank the candidate union with interpretable signals such as frequency, query-relative recency, activity-gap or career-era compatibility, time-local destination activity, and relational-neighbor support. Treat global popularity only as one fallback signal.
- Run label-free coverage checks for history-rich and history-sparse entities, source monopolies, deterministic output, and the required shape/dtype/range/uniqueness; then run `python submission_preflight.py`.
```

Do not mention concrete validation entity IDs, targets, scores, hard-case counts, baseline predictions, or evaluator diagnostics.

- [ ] **Step 5: Run focused and Sidecar tests and verify GREEN**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest tests/relbench_sidecar/test_interventions.py \
  tests/relbench_sidecar/test_relbench_runner.py \
  tests/relbench_sidecar/test_cli.py tests/relbench_sidecar/test_integration.py -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit Task 2**

```bash
git add relbench_sidecar/runner.py relbench_sidecar/cli.py \
  tests/relbench_sidecar/test_relbench_runner.py tests/relbench_sidecar/test_cli.py \
  tests/relbench_sidecar/test_integration.py
git commit -m "feat: guide RelBench temporal candidate reasoning"
```

---

### Task 3: Document the profile and controlled experiment

**Files:**
- Modify: `README.md`
- Modify: `tests/relbench_sidecar/test_relbench_runner.py`

**Interfaces:**
- Consumes: exact profile name, task allowlist, cards, prompt behavior, and CLI syntax from Tasks 1-2.
- Produces: Chinese-first documentation and a source-level leakage regression test.

- [ ] **Step 1: Add a source-level leakage regression test before documentation edits**

```python
def test_temporal_reasoning_guidance_source_has_no_case_specific_leakage() -> None:
    source = Path(runner_module.__file__).read_text(encoding="utf-8")
    forbidden = [
        "driverId=18", "driverId=24", "driverId=36", "driverId=40",
        "EVALUATOR_ONLY_case_diagnostics.jsonl",
    ]
    assert all(term not in source for term in forbidden)
```

Import `relbench_sidecar.runner as runner_module` and reuse the existing `Path` import.

Run it immediately. It may already pass because the positive prompt behavior was driven RED-GREEN in Task 2; this supplemental static guard is not the RED test for production guidance.

- [ ] **Step 2: Verify the documentation assertion is initially RED**

```bash
rg -n "relbench_circuit_temporal_reasoning_v1" README.md
```

Expected: exit 1 with no matches.

- [ ] **Step 3: Update the Chinese-first README surgically**

Change “四个 immutable profile” to “五个 immutable profile” and add:

```markdown
| `relbench_circuit_temporal_reasoning_v1` | `relbench_contract_guard_v1`, `relbench_circuit_temporal_reasoning_v1` | 仅用于 `driver-circuit-compete`；在 contract preflight 之外增加 point-in-time candidate audit、generation/ranking 分离、relational/era-local candidate sources 和 label-free coverage checks |
```

Explain that the profile fails before authoring on other tasks, comes from manual review of three trajectories, contains no case answers/evaluator diagnostics/executable helper, and requires a new `run_id`.

Add one-attempt and three-attempt commands using distinct run IDs `relbench_circuit_temporal_reasoning_smoke_20260712` and `relbench_circuit_temporal_reasoning_3x_20260712`, plus:

```text
--tasks driver-circuit-compete
--profile relbench_circuit_temporal_reasoning_v1
--agent-timeout-s 900
--prediction-timeout-s 300
```

Document exact comparator and gates:

```text
comparator MAP = 0.6488683127572017 / 0.6712477954144620 / 0.6968665490887713
hard threshold = 0.6899661963550854
comparator median MAP = 0.6712477954144620
delivery = 3/3 authored, contract-valid, scored
task uplift = at least 2/3 MAP > hard threshold and median MAP > comparator median
case uplift = recurrent zero-hit cases <= 2
```

- [ ] **Step 4: Run leakage and documentation checks**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest \
  tests/relbench_sidecar/test_relbench_runner.py::test_temporal_reasoning_guidance_source_has_no_case_specific_leakage -q
rg -n "relbench_circuit_temporal_reasoning_v1|0\.6899661963550854|0\.6712477954144620" README.md
```

Expected: pytest passes and README contains the profile plus both fixed thresholds.

- [ ] **Step 5: Commit Task 3**

```bash
git add README.md tests/relbench_sidecar/test_relbench_runner.py
git commit -m "docs: document RelBench temporal reasoning experiment"
```

---

### Task 4: Verify implementation and run the real controlled experiment

**Owner:** Primary agent only. Do not delegate trajectory reading, skill-quality judgment, leakage audit, or result interpretation.

**Files:**
- Read: `docs/superpowers/specs/2026-07-12-relbench-circuit-temporal-reasoning-design.md`
- Read: all new session JSONL, `submission.py`, `agent_result.json`, `scores.json`, `run_manifest.json`, `hard_cases.jsonl`, and `summary.md`.
- Create: ignored run artifacts under `outputs/relbench_sidecar/` and `outputs/relbench_sidecar_workspaces/`.

**Interfaces:**
- Consumes: implemented profile and fixed comparator `relbench_circuit_contract_guard_3x_20260712`.
- Produces: smoke, formal comparison, manual trajectory-quality verdict, and leakage verdict.

- [ ] **Step 1: Run fresh automated verification**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest tests/relbench_sidecar -q
PYTHONPATH=.:/private/tmp/nanobot-openpyxl-testdeps \
  /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m pytest -q
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m ruff check relbench_sidecar tests/relbench_sidecar
/private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m ruff format --check relbench_sidecar tests/relbench_sidecar
git diff --check
```

Expected: all commands pass.

- [ ] **Step 2: Run the one-attempt smoke**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m relbench_sidecar.cli pilot \
  --dataset rel-f1 --tasks driver-circuit-compete --split val --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --cache-dir /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/cache \
  --run-id relbench_circuit_temporal_reasoning_smoke_20260712 \
  --profile relbench_circuit_temporal_reasoning_v1 \
  --agent-timeout-s 900 --prediction-timeout-s 300
```

Promotion requires `authored`, contract-valid, `scored`, full 27 rows, and a clean manual leakage audit.

- [ ] **Step 3: Personally audit the smoke trajectory**

Read the full smoke session JSONL and final submission. Verify the agent actually inspected relational/era-local sources, separated generation from ranking in executable logic, retained deterministic non-history capacity, ran preflight, and used no forbidden evidence. Stop if delivery or leakage fails; do not tune the same skill from gold feedback.

- [ ] **Step 4: Run the formal three-attempt experiment after promotion**

```bash
PYTHONPATH=. /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/.venv/bin/python \
  -m relbench_sidecar.cli pilot \
  --dataset rel-f1 --tasks driver-circuit-compete --split val --attempts 3 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --cache-dir /private/tmp/nanobot-relbench-sidecar/data/relbench_sidecar/cache \
  --run-id relbench_circuit_temporal_reasoning_3x_20260712 \
  --profile relbench_circuit_temporal_reasoning_v1 \
  --agent-timeout-s 900 --prediction-timeout-s 300
```

- [ ] **Step 5: Personally read all formal trajectories and audit leakage**

Record which candidate sources were inspected and implemented, whether source coverage survived into actual top-k construction, and whether forbidden evidence appeared. Search rendered prompts, workspaces, trajectories, and submissions for evaluator-only artifact names and case-specific branches; a match invalidates the experiment.

- [ ] **Step 6: Compare results in the required order**

Report all three MAP values; authored/contract-valid/scored counts; median versus `0.6712477954144620`; count above `0.6899661963550854`; recurrent zero-hit count versus 4 using evaluator-side diagnostics only after authoring; delivery failures; and manual trajectory-quality/leakage verdict. Apply the spec interpretation rules without rewriting the skill from the same run's gold results.
