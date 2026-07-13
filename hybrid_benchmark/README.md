# Hybrid Benchmark Pool

这个模块用于搭建 public + private 的混合 benchmark pool，目标是在同一套 canonical schema 下合并 TS-Skill、TimeSeriesExam、TableBench、BIRD-INTERACT、Exathlon/PetShop，以及后续由上游生成好的 private telecom benchmark。

## Scope

本模块负责：

- ingest public JSONL benchmark rows through source adapters
- ingest generated `public_mtts` hard-task JSONL from local M5/Favorita sources
- normalize tasks into the canonical task schema
- validate and merge authoring tasks into `outputs/benchmark_pool/benchmark_pool.jsonl`
- project gold-free agent tasks into `outputs/benchmark_pool/agent_tasks.jsonl`
- project evaluator-only keys into `outputs/benchmark_pool/gold_key.jsonl`
- render `outputs/benchmark_pool/benchmark_pool_summary.md`
- run the pool through `nanobot agent`
- score Nanobot outputs with a component-complete deterministic evaluator
- bind official run/evaluation/summary artifacts through immutable manifests

## Methodology Boundary

这个 benchmark 的 baseline 目标是测出现有 agentic framework 的真实不足，而不是在 baseline 里提前教会 agent 解题。请保持两层分离：

- **Benchmark harness**: ingestion、canonical schema、runner status、output contract、parser robustness、deterministic scoring、run summary。这些改动只让 benchmark 更稳定、公平、可统计。
- **Agent / skill intervention**: source-specific 解题流程、domain knowledge、prompt profile、tool discipline、skill package、framework reliability fix。这些改动必须进入单独 run/profile，再和固定 baseline 对照。

Baseline prompt 只能要求通用输出协议，例如 `Final answer:`；不要在 baseline prompt 里加入 TimeSeries / SQL / RCA / TableBench 的解题方法。

Private telecom support is ingest-only. The adapter reads only:

```text
outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
```

如果该文件缺失、为空，或还不是 canonical task JSONL，build 会 graceful skip，并在 summary / validation report 里记录：

```text
private_telecom benchmark not available yet; waiting for telecom_profiler + program-first generator.
```

本模块不读取 raw telecom tables，不读取 `/Users/glenxin/Desktop/Nanobot/TimeSeriesSichuan`，不构建 telecom metadata graph，也不生成 private telecom questions。真实 private telecom 问题生成由上游链路负责：

```text
telecom_profiler -> metadata graph -> telecom_benchmark_generator -> private_telecom_benchmark.jsonl
```

`public_mtts` support is also ingest-only from the pool perspective. `hybrid_benchmark` reads only:

```text
outputs/public_mtts/public_mtts_tasks.jsonl
```

Recipe-only smoke or balanced hard-set batches may point the source registry at another generated JSONL, such as `outputs/public_mtts_recipe_diversity30_YYYYMMDD/public_mtts_tasks.jsonl`. The pool layer still treats it as the same `public_mtts` source: generation, bounded source-shaped CSV packaging, and gold recomputation stay in `public_mtts_generator/`.

新的 validity-first 20-task pilot 位于 `public_mtts_generator/v2/`，原生输出独立的 `agent_tasks.jsonl` / `gold_key.jsonl`，可以不经过 combined authoring pool 直接进入 official runner/evaluator。V2 final answer 只有 3–5 个字段；完整 arithmetic 与 ordered checkpoint contract 只保存在 evaluator-only gold。详情见 `public_mtts_generator/v2/README.md`。

M5 / Favorita raw CSV loading and hard episode mining live in:

```text
public_mtts_generator/
```

If the generated file is missing or empty, `public_mtts` is graceful-skipped so the existing public pool can still build.

Generated `public_mtts` tasks expose bounded per-task extracts under:

```text
outputs/public_mtts/task_data/<task_id>/
```

Do not point `input_files` at full M5/Favorita raw CSV files; `run_nanobot_pool` copies every input file into a task workspace. The generated bounded extracts should remain source-shaped multi-table CSVs, not a pre-joined `observations.csv`. The Nanobot prompt receives workspace-relative paths such as `benchmark_input/<task_id>/train.csv`, `items.csv`, `stores.csv`, and `transactions.csv`, while the result metadata keeps the same exposed path list for traceability.

`public_mtts` generated task ids are stable across `--max-tasks` expansion. When growing a baseline slice, pass explicit `--ids`; file order may include newly mined tasks between older id ranges, and `--limit N` should not be used as a proxy for a previously run slice.

Current deterministic recipe families cover M5 rolling-window, hierarchy reversal, and price-lag controls plus Favorita promotion uplift, transaction normalization, and oil/holiday event-window comparisons. Favorita promotion recipes use a vectorized global top-k for `largest_abs_promotion_uplift` within the mined frame. For long-lived benchmark updates, run a small family-balanced smoke batch first and require `gold_recomputed_from_bounded_input=True` before expanding to a 100-task baseline.

Legacy families 和 v2 pilot 是两条不同的 artifact lineage。V2 只有 4 个修复后 family：`m5_revenue_window_extrema`、`m5_same_store_price_adjusted`、`favorita_contiguous_promotion_lift`、`favorita_transaction_shapley_decomposition`；在 human audit 与 baseline calibration gate 完成前，其 `reporting.headline_eligible=false`，不能因为 automated validation 通过就提前计入 headline。

After a public_mtts baseline run is scored, use `python3 -m public_mtts_generator.hard_candidates` to build hard-task candidate JSONL / Markdown artifacts. That builder is source-specific: it recomputes each generated task's `gold_answer` from the bounded multi-table `task_data` bundle and records `harness_clean`, `failure_attribution`, `score_failure_type`, and `skill_optimization_candidate` fields for downstream baseline-vs-intervention experiments. Slow correct runs can still be hard candidates when they consume most of the timeout budget. Final-answer control failures such as `missing_final_answer`, `empty_final_response`, and `empty_content_length_exhausted` are classified separately from scorer failures such as `schema_mismatch`, `numeric_mismatch`, `temporal_window_mismatch`, `evidence_table_mismatch`, and `evidence_column_mismatch`.

## Build Pool

One command can download the public sources, clone PetShop into ignored local data, build the pool, and plan a public50 baseline slice:

```bash
./scripts/bootstrap_public_benchmarks.sh
```

Use `--sample-limit 20` for a quick download smoke, or `--skip-petshop` if the GitHub PetShop repository should not be cloned.

The lower-level build command is:

```bash
python3 -m hybrid_benchmark.scripts.build_pool --root /Users/glenxin/Desktop/Nanobot
```

Outputs:

- `outputs/benchmark_pool/canonical/<source>.jsonl`
- `outputs/benchmark_pool/benchmark_pool.jsonl`（保留给本地 authoring compatibility）
- `outputs/benchmark_pool/agent_tasks.jsonl`（runner 输入，不含 `gold_*`、`validation`、`failure_modes` 或 `skill_tags`）
- `outputs/benchmark_pool/gold_key.jsonl`（仅供 evaluator 使用）
- `outputs/benchmark_pool/benchmark_pool_summary.md`
- `outputs/benchmark_pool/validation_report.json`

如需覆盖默认 split artifact 路径，可传 `--agent-tasks` 和 `--gold-key`。`run_nanobot_pool` 会拒绝包含 allowlist 之外字段的 row，因此不要把 combined `benchmark_pool.jsonl` 传给 agent。

By default, missing public source files are skipped so the framework can be smoke-tested before datasets are staged. Use strict mode when source availability should fail fast:

```bash
python3 -m hybrid_benchmark.scripts.build_pool \
  --root /Users/glenxin/Desktop/Nanobot \
  --strict-sources
```

## Run Nanobot

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/agent_tasks.jsonl \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/hybrid_benchmark_nanobot_workspace \
  --limit 1 \
  --out outputs/nanobot_results.jsonl \
  --run-id hybrid-smoke-r1 \
  --manifest outputs/experiment_manifest.json \
  --timeout-s 300 \
  --incremental
```

Runner 会在模型调用前写出 immutable `experiment_manifest.json`，绑定 git state、selected task/input hashes、resolved model/provider config、prompt/card hashes、runtime settings 与 evaluator hash。非 `--resume` run 不覆盖已有 manifest/results；中断后用完全相同的命令追加 `--resume`，任一 lineage drift 都会拒绝继续。

每题无论顺序或并发执行都使用独立目录和 session：

```text
<workspace>/runs/<run_id>/tasks/<hashed-task-slug>/
```

这是 directory/session isolation，不是 OS sandbox。Task slug 同时包含 sanitized label 与 hash，避免不同 `task_id` 清洗后碰撞。

运行不在 repo root 下的 v2 pilot 时，必须让相对 `input_files` 解析到 pilot directory，并绑定 generator manifest：

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/public_mtts_v2_pilot/agent_tasks.jsonl \
  --input-root outputs/public_mtts_v2_pilot \
  --source-manifest outputs/public_mtts_v2_pilot/generation_manifest.json \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/public_mtts_v2_pilot/baseline_workspace \
  --out outputs/public_mtts_v2_pilot/baseline_results.jsonl \
  --run-id public-mtts-v2-pilot-r1 \
  --manifest outputs/public_mtts_v2_pilot/baseline_experiment_manifest.json \
  --timeout-s 600 \
  --parallel-workers 5 \
  --incremental
```

Independent baseline/repeat tasks default to `--parallel-workers 5`. Each task
still has an isolated workspace directory and session. Do not change concurrency
inside an existing run; a provider-driven reduction requires a new run lineage
and a recorded capacity/quota/transport reason.

Useful filters:

- `--ids ts_skill:001,tablebench:001`
- `--source ts_skill`
- `--track controlled_ts_skill`
- `--limit 10`
- `--skill-profile public_mtts_general_v1`
- `--skill-card final_raw_json_guard`

`--skill-profile` / `--skill-card` 是 opt-in intervention。默认 baseline 不注入 skill guidance；只有显式传入这些参数时，runner 才会把 `skills/render_skill_prompt.py` 渲染出的 cards 追加到 prompt，并在 `prompt_metadata.skill_profile` / `prompt_metadata.skill_cards` 中记录本次 profile，方便做 baseline-vs-skill 对照。

Public MTTS profiles 分层如下：

| Profile | 用途 |
| --- | --- |
| `public_mtts_general_v1` | source-agnostic relational / temporal / denominator / verification guidance，不包含 exact answer paths |
| `raw_json_schema_adapter_v1` | 只读取 task-visible `Expected output JSON Schema` 并建立 field ledger |
| `public_mtts_legacy_exact_paths` | 保留 benchmark-specific exact-path guidance，仅用于 legacy diagnostic comparison |

`public_mtts_v1` 是 `public_mtts_general_v1` 的 alias。运行 intervention 时显式选择一个 profile：

- general：`--skill-profile public_mtts_general_v1`
- generic schema adapter：`--skill-profile raw_json_schema_adapter_v1`
- legacy diagnostic：`--skill-profile public_mtts_legacy_exact_paths`

## Plan A Stratified Baseline

Use a fixed stratified task slice before comparing baseline and intervention profiles. Planner 默认读取 gold-free `agent_tasks.jsonl` 并遵守每题 `reporting.headline_eligible`；headline-ineligible sources/families 留在 auxiliary pool，但不会进入默认 plan。`--include-sources` 不会绕过 policy，只有显式 `--include-headline-ineligible` 才会生成 auxiliary plan。

```bash
python3 -m hybrid_benchmark.scripts.plan_stratified_baseline \
  --pool outputs/benchmark_pool/agent_tasks.jsonl \
  --out-dir outputs/benchmark_pool/public50_baseline_plan \
  --per-source 10
```

Outputs:

- `baseline_ids.txt`
- `baseline_manifest.json`
- `baseline_plan.md`

Run the planned slice with:

```bash
IDS=$(paste -sd, outputs/benchmark_pool/public50_baseline_plan/baseline_ids.txt)
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/agent_tasks.jsonl \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/benchmark_pool/public50_baseline_workspace \
  --out outputs/benchmark_pool/public50_baseline_results.jsonl \
  --run-id public50-baseline-r1 \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --ids "$IDS" \
  --timeout-s 300 \
  --incremental \
  --parallel-workers 3
```

`--incremental` appends each result as it finishes. 中断后追加 `--resume`；只有 result row lineage 与 manifest 中该 task 的 run/session/workspace/prompt identity 完全一致时才会跳过，不能拿另一轮同名 `task_id` 的结果续跑。

## Evaluate Results

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --agent-tasks outputs/benchmark_pool/agent_tasks.jsonl \
  --gold-key outputs/benchmark_pool/gold_key.jsonl \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --evaluation-manifest outputs/benchmark_pool/public50_baseline_evaluation_manifest.json \
  --out outputs/benchmark_pool/public50_baseline_scores.jsonl
```

Official evaluator 会先验证 run manifest identity、当前 evaluator hash 与 result lineage，再按 manifest 的 `selected_task_ids` 从完整 `agent_tasks` / `gold_key` artifacts 投影出本次 slice，并与 `results` 做 exact one-to-one `task_id` join；slice 内 duplicate、missing 或 unknown IDs 会直接报错，不会静默跳过。成功后写出 `evaluation_manifest.json`，绑定本次 agent/gold/results/scores slice hashes。

The evaluator is conservative and deterministic:

- `numeric` compares the first parsed number to `gold_answer` using `validation.numeric_tolerance`
- `raw_json` rejects non-finite JSON, validates the visible schema, then collects all applicable `selection` / `numeric` / `temporal` / `evidence` / `causal` failures instead of short-circuiting at the first failure; `failure_types`、`failures` 和 `components` 保留完整诊断
- `raw_json` stays path-strict by default; optional `validation.semantic_alias_review` plus configured alias paths only returns `needs_review`, never automatic pass
- `ranked_list` checks whether the top expected item appears in the final answer
- `interval` checks gold/evidence interval terms when they are available
- `sql` passes normalized exact SQL matches and leaves non-exact cases for review
- `free_form` handles exact multiple-choice options and scalar TableBench-style answers; other cases stay `needs_review`

Runner output includes `final_answer` and `final_answer_source`. It prefers the last assistant `Final answer:` from the Nanobot session trajectory, then falls back to wrapped stdout.

Legacy combined `--pool` 或没有 run manifest 的旧结果只能显式加 `--allow-unmanifested`。这种 score 标记为 `unmanifested_auxiliary`，不能进入 official headline。

## Summarize Results

```bash
python3 -m hybrid_benchmark.scripts.summarize_results \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --scores outputs/benchmark_pool/public50_baseline_scores.jsonl \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --evaluation-manifest outputs/benchmark_pool/public50_baseline_evaluation_manifest.json \
  --out outputs/benchmark_pool/public50_baseline_summary.md
```

Summary 只有在 run/evaluation manifests 与 results/scores 全部相互绑定时才生成 headline statistics，并同时报告 all-source、headline-only、policy exclusion reasons、`run_status`、`run_error`、evaluator status 和 failure examples。历史结果必须显式加 `--allow-unmanifested`，报告只保留 auxiliary view，不给 headline number。

## Stable-Hard Selection

首轮 baseline 只把“正常运行但 reasoning 答错”的题送入三次复测：

```bash
python3 -m hybrid_benchmark.scripts.select_stable_hard repeat-queue \
  --results /path/to/baseline/results.jsonl \
  --scores /path/to/baseline/scores.jsonl \
  --out /path/to/repeat_queue.jsonl
```

`pass`、timeout、provider error、missing result，以及仅有 `parse_mismatch`、
`schema_mismatch`、evidence failure 或 date-only 与 midnight timestamp 的
format-only selection mismatch 都不进 repeat queue。三次 fresh
baseline 完成后，使用同一 evaluator-only `gold_key.jsonl` 选择 portfolio：

```bash
python3 -m hybrid_benchmark.scripts.select_stable_hard select \
  --run-dir /path/to/repeat-r1 \
  --run-dir /path/to/repeat-r2 \
  --run-dir /path/to/repeat-r3 \
  --gold-key /path/to/gold_key.jsonl \
  --out /path/to/stable_hard.jsonl
```

每个 `--run-dir` 必须包含 `experiment_manifest.json`、
`evaluation_manifest.json`、`results.jsonl` 和 `scores.jsonl`。Selector 只接受
`0/3` 或 `1/3` strict pass、且至少两次属于 reasoning failure taxonomy
的题；任何 source manifest、evaluator、task/input、model/config、prompt 或
`skill_profile` drift 都会拒绝该 task group。默认 portfolio 为 12–20 题，
至少 3 个 datasets 和 4 个 families，每 family 最多 4 题，每个
`semantic_episode_key` 最多一题。

## P2/P3 Gate

V2 automated gate 通过后仍不能直接跑 skill headline experiment。必须先完成：

- `human_audit_checklist.csv` 真实 reviewer sign-off；
- baseline 至少 3 repeats，provider/runtime failure 不高于 5%；
- parse+schema pass 至少 90%；
- strict pass 建议在 5%–50%；
- 不允许单一 contract failure 占全部失败 70% 以上。

Gate 未满足时可以继续检查或实现 split tooling，但不得打开 locked test，也不得运行 P3 headline ablation。P2 以 `semantic_task_group_id` 为 split unit，base 与两个 metamorphic variants 永远同 split；P3 继续保持 baseline harness 与 skill intervention 分离。

## Registry Layout

Source registry lives at:

```text
hybrid_benchmark/configs/source_registry.yaml
```

The file uses JSON syntax inside a `.yaml` extension so it can be parsed with Python stdlib `json`.

Each enabled source maps to an adapter and a `raw_path`. Public adapters expect a `tasks.jsonl` under their source directory. The private adapter expects the canonical JSONL file listed above.

## Tests

```bash
python3 -m pytest tests/hybrid_benchmark -v
```
