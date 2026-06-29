# Hybrid Public + Private Benchmark Pool Design

## Background

当前 Nanobot probe 已经暴露出工业多变量时序任务里的核心 failure surface：`incident boundary` 不稳、`schema contract` 不可机器消费、`abstention` 与 `causal overclaim` 不稳定。下一步不是继续堆普通时序题，而是搭一个 public + private 的混合 benchmark pool，让结果同时具备学术可比较性和真实业务牵引。

本设计对应第一阶段 MVP，但采用 public-parity first 路线：优先把 TS-Skill、TimeSeriesExam、TableBench、BIRD-INTERACT、Exathlon/PetShop 接进统一 schema、adapter、merge、validation 和 summary framework。Nanobot 是第一版 runner target，但 benchmark pool schema 不和 Nanobot 深绑定。

## Goals

- 建立 `/Users/glenxin/Desktop/Nanobot/hybrid_benchmark` 作为独立 benchmark workspace。
- 定义 canonical task schema，统一 public benchmark 与 private telecom task 的字段。
- 为 TS-Skill、TimeSeriesExam、TableBench、BIRD-INTERACT、Exathlon/PetShop 提供 source adapters。
- 提供 `private_telecom_adapter`，只 ingest 已生成的 private telecom benchmark JSONL。
- 支持 validate、merge、summary，并输出 `benchmark_pool_summary.md`。
- 提供 Nanobot-first runner skeleton，输出统一 result JSONL。
- 保留 public benchmark 的原始 source provenance、license note、split 和 evaluator hint。

## Non-Goals

- 不从 `/Users/glenxin/Desktop/Nanobot/TimeSeriesSichuan` 或其他 raw telecom tables 生成 private telecom questions。
- 不实现 `telecom_profiler`、metadata graph 或 `telecom_benchmark_generator`。
- 不在本模块里做 program-first telecom question generation。
- 不默认下载大规模 public datasets。
- 不把 `nanobot_probe` 历史结果迁移为正式 benchmark 数据；最多作为 runner/evaluator 风格参考。
- 不承诺第一版完全复刻每个 public benchmark 的 official leaderboard evaluator；未实现的官方 evaluator 必须标记为 `external_evaluator_pending`。

## Private Telecom Boundary

Private telecom 由外部 pipeline 生成：

```text
telecom_profiler -> metadata graph -> telecom_benchmark_generator -> private_telecom_benchmark.jsonl
```

本模块只负责 ingest、validate、merge。`private_telecom_adapter` 只读取：

```text
outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
```

如果该文件存在，adapter 读取并验证其 canonical-compatible fields，然后参与 merge。

如果该文件不存在，adapter 必须 graceful skip，并在 `benchmark_pool_summary.md` 中记录：

```text
private_telecom benchmark not available yet; waiting for telecom_profiler + program-first generator.
```

这个 skip 是 expected state，不应导致 build fail。

## Architecture

Pipeline:

```text
source dataset -> adapter -> canonical task JSONL -> validator -> merged pool -> Nanobot runner -> evaluator/report
```

Recommended directory layout:

```text
hybrid_benchmark/
  README.md
  adapters/
    ts_skill_adapter.py
    timeseries_exam_adapter.py
    tablebench_adapter.py
    bird_interact_adapter.py
    exathlon_adapter.py
    petshop_adapter.py
    private_telecom_adapter.py
  configs/
    source_registry.yaml
  schemas/
    canonical_task_schema.json
    canonical_result_schema.json
  scripts/
    build_pool.py
    validate_pool.py
    run_nanobot_pool.py
    summarize_pool.py
  data/
    raw/
    canonical/
    pool/
      benchmark_pool.jsonl
  outputs/
    benchmark_pool_summary.md
    validation_report.json
```

Adapters are source-specific. Validation, merge, summary, runner, and evaluator logic are source-agnostic and operate on the canonical task schema.

## Canonical Task Schema

Each task is a JSON object with these required fields:

- `task_id`: globally unique stable id, prefixed by source, for example `ts_skill:SK3:0001`.
- `source`: source name, for example `ts_skill`, `bird_interact`, `private_telecom`.
- `source_item_id`: original dataset id or row key.
- `split`: source split, for example `train`, `dev`, `test`, `mini`, `custom`.
- `track`: one of `controlled_ts_skill`, `ts_exam`, `table_protocol`, `interactive_db`, `industrial_diagnosis`, `private_telecom`.
- `question`: user-facing prompt.
- `input_files`: list of local files the runner should expose to the agent.
- `input_context`: small structured context needed to run the task, such as DB name, table names, or interaction metadata.
- `gold_answer`: canonical gold answer when available.
- `gold_evidence`: supporting tables, cells, rows, windows, SQL outputs, or root-cause intervals.
- `gold_program`: executable program, SQL, DSL steps, or null if the source only provides answer/evidence.
- `skill_tags`: normalized skills such as `SK1`, `SK2`, `SK3`, `schema_grounding`, `boundary_detection`, `abstention`, `json_contract`.
- `failure_modes`: expected failure labels to track, such as `F10_causal_overclaim`, `F18_denominator_error`, `F22_structured_output_failure`.
- `metrics`: intended scoring metrics.
- `answer_contract`: expected answer shape, such as `free_form`, `numeric`, `sql`, `interval`, `ranked_list`, `raw_json`.
- `validation`: evaluator hints and tolerances.
- `provenance`: original path, URL, version, license note, and transformation metadata.

## Adapter Requirements

### TS-Skill

Map source tasks into `controlled_ts_skill`. Preserve original skill labels such as `SK1`, `SK2`, and `SK3` when available. The adapter should preserve the original question, answer, evidence/code-assisted answer construction metadata if provided, and normalized skill-level scoring hints.

### TimeSeriesExam

Map source tasks into `ts_exam`. Preserve template/category labels such as pattern, noise, similarity, anomaly, and causality. This source is used for sanity checks and concept-level adversarial coverage.

### TableBench

Map table reasoning tasks into `table_protocol`. Preserve task category, table files, question, answer, and any original evaluation metadata. Normalize table reasoning categories into `skill_tags`, including factual lookup, numerical reasoning, data analysis, and visualization when available.

### BIRD-INTERACT

Map interactive database tasks into `interactive_db`. First implementation should prioritize local lightweight forms such as Mini or Lite when present in `source_registry.yaml`. Preserve DB path, interaction goal, SQL/execution evaluator hints, and turn metadata. If official interaction evaluation is not yet wired, mark `validation.external_evaluator_pending=true`.

### Exathlon

Map anomaly/root-cause tasks into `industrial_diagnosis`. Preserve root-cause windows, effect windows, anomaly labels, and interval scoring hints. Normalize boundary scoring into `boundary_iou` or equivalent evaluator fields.

### PetShop

Map microservice RCA tasks into `industrial_diagnosis`. Preserve incident id, affected services, latency/request/availability signals, injected fault metadata, and driver-ranking target. Normalize scoring into ranked-list or root-cause classification evaluator hints.

### Private Telecom

Read only `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl`. Validate that each row is already canonical-compatible or can be minimally normalized without inspecting raw telecom tables. Missing file must skip gracefully and write the fixed summary note.

## Source Registry

`configs/source_registry.yaml` declares source locations and enablement:

```yaml
sources:
  ts_skill:
    enabled: true
    raw_path: data/raw/ts_skill
    split: test
    sample_limit: null
    license_note: "Use the dataset license and version from the local source bundle."
  bird_interact:
    enabled: true
    raw_path: data/raw/bird_interact_mini
    split: mini
    sample_limit: null
    license_note: "Use the BIRD-INTERACT Mini/Lite license and version from the local source bundle."
  private_telecom:
    enabled: true
    raw_path: outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
```

Missing enabled public source paths should warn and skip by default. A `--strict-sources` flag should convert missing enabled public source paths into hard failures.

## Build And Validation Flow

1. `scripts/build_pool.py` loads `source_registry.yaml`.
2. For each enabled source, it calls the matching adapter.
3. Each adapter writes `data/canonical/<source>.jsonl`.
4. Validation checks required fields, enum values, `task_id` uniqueness, input file existence, and answer contract consistency.
5. Merge writes `data/pool/benchmark_pool.jsonl`.
6. Summary writes `outputs/benchmark_pool_summary.md`.
7. Nanobot runner can run against `data/pool/benchmark_pool.jsonl` or a filtered subset.

## Summary Report

`benchmark_pool_summary.md` should include:

- Build timestamp.
- Source counts and skipped sources.
- Track counts.
- Skill tag coverage.
- Failure mode coverage.
- Answer contract counts.
- Number of tasks with `external_evaluator_pending=true`.
- Private telecom availability status.
- Paths to canonical files and merged pool.

When private telecom is unavailable, include exactly:

```text
private_telecom benchmark not available yet; waiting for telecom_profiler + program-first generator.
```

## Nanobot Runner

`scripts/run_nanobot_pool.py` should be Nanobot-first:

- Accept `--pool`, `--config`, `--workspace`, `--ids`, `--source`, `--track`, `--limit`, `--timeout-s`.
- Copy `input_files` into a per-task workspace input directory.
- Build a prompt from `question`, `input_context`, `answer_contract`, and exposed input paths.
- Call `nanobot agent --config ... --workspace ... --session ... -m ...`.
- Write result JSONL with `task_id`, `source`, `track`, `returncode`, `duration_s`, `stdout`, `stderr`, `runner_backend`, and prompt metadata.

The runner should preserve the current Nanobot probe lesson: structured output should be validated after the run rather than trusted from prompt instructions alone.

## Evaluation

MVP evaluator supports source-agnostic checks:

- `free_form`: heuristic gold fact matching, marked as approximate.
- `numeric`: numeric tolerance.
- `raw_json`: JSON parse + JSON Schema validation.
- `interval`: overlap or IoU against gold intervals.
- `ranked_list`: top-k accuracy or rank correlation where gold supports it.
- `sql`: execution accuracy when DB path and expected result are available.

Official public benchmark evaluators can be plugged in later. Until implemented, tasks that require them must be marked with `validation.external_evaluator_pending=true` and counted in the summary.

## Error Handling

- Invalid canonical schema: fail with source and line number.
- Duplicate `task_id`: fail merge.
- Missing enabled public source path: warn and skip by default; fail only under `--strict-sources`.
- Missing private telecom JSONL: graceful skip with required summary note.
- Missing input file for a canonical task: fail validation.
- Adapter parse error: fail that source and report the original row id if available.
- Unknown `answer_contract` or `track`: fail validation.

## Testing

MVP test coverage should include:

- Unit tests for canonical schema validation.
- Unit tests for merge uniqueness and source count summary.
- Unit test for `private_telecom_adapter` missing-file graceful skip and exact summary note.
- Golden tiny fixtures for at least two public adapters plus private telecom adapter.
- Smoke test that builds a tiny pool and writes `benchmark_pool_summary.md`.
- Runner test with mocked `nanobot agent`; real provider/API runs are excluded from default tests.

## Acceptance Criteria

- `hybrid_benchmark` contains the scaffold, schemas, source registry, adapters, build/validate/summary scripts, and Nanobot runner skeleton.
- Tiny fixtures can build a valid merged `data/pool/benchmark_pool.jsonl`.
- `outputs/benchmark_pool_summary.md` reports source counts, track counts, skill coverage, failure coverage, and skipped sources.
- Missing private telecom benchmark does not fail the build and writes the exact required waiting note.
- No code in this module reads or profiles raw telecom Excel tables.
- No code in this module generates private telecom questions.
- Validation fails on duplicate `task_id`, invalid schema rows, missing task input files, and unknown enums.

## Open Implementation Notes

- Public source acquisition should be documented but not automatically network-fetched in default tests.
- Public adapters should preserve enough original metadata to support later official evaluator integration.
- `nanobot_probe` can be used as a pattern for runner IO and result summaries, but the new benchmark pool should stay independent.
- The repository already contains unrelated worktree changes; any commit for this design should include only this spec file unless the user explicitly expands the scope.
