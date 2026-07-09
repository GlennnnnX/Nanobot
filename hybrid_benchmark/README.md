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
- score Nanobot outputs with an MVP deterministic evaluator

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
  --timeout-s 300 \
  --incremental \
  --resume
```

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

Use a fixed stratified task slice before comparing baseline and intervention profiles. By default, this excludes `private_telecom` and `ts_skill`, then takes the same number of rows from each remaining public source in file order.

```bash
python3 -m hybrid_benchmark.scripts.plan_stratified_baseline \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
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
  --ids "$IDS" \
  --timeout-s 300 \
  --incremental \
  --resume \
  --parallel-workers 3
```

`--incremental` appends each result as it finishes, `--resume` skips task ids already present in `--out`, and `--parallel-workers` runs tasks in per-task child workspaces under `parallel_workspaces/`.

## Evaluate Results

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --agent-tasks outputs/benchmark_pool/agent_tasks.jsonl \
  --gold-key outputs/benchmark_pool/gold_key.jsonl \
  --results outputs/nanobot_results.jsonl \
  --out outputs/evaluation_scores.jsonl
```

Evaluator 会先对 `agent_tasks`、`gold_key` 和 `results` 做 exact one-to-one `task_id` join；duplicate、missing 或 unknown IDs 会直接报错，不会静默跳过。

The evaluator is conservative and deterministic:

- `numeric` compares the first parsed number to `gold_answer` using `validation.numeric_tolerance`
- `raw_json` checks that the parsed final answer is one JSON value, validates `expected_output_schema` / `input_context.expected_output_schema` when present, then checks `gold_answer.numeric_answers`, `gold_answer.temporal.windows`, and evidence `required_tables` / `required_columns` deterministically; failed checks include `failure_type` tags such as `schema_mismatch`, `numeric_mismatch`, `temporal_window_mismatch`, `evidence_table_mismatch`, and `evidence_column_mismatch`
- `raw_json` stays path-strict by default; optional `validation.semantic_alias_review` plus configured alias paths only returns `needs_review`, never automatic pass
- `ranked_list` checks whether the top expected item appears in the final answer
- `interval` checks gold/evidence interval terms when they are available
- `sql` passes normalized exact SQL matches and leaves non-exact cases for review
- `free_form` handles exact multiple-choice options and scalar TableBench-style answers; other cases stay `needs_review`

Runner output includes `final_answer` and `final_answer_source`. It prefers the last assistant `Final answer:` from the Nanobot session trajectory, then falls back to wrapped stdout.

## Summarize Results

```bash
python3 -m hybrid_benchmark.scripts.summarize_results \
  --results outputs/benchmark_pool/nanobot_public_30_results.jsonl \
  --scores outputs/benchmark_pool/nanobot_public_30_scores.jsonl \
  --out outputs/benchmark_pool/nanobot_public_30_summary.md
```

The run summary reports source counts, `run_status`, `run_error`, evaluator status, per-source matrix, and runner failure examples. It is a harness-level report only; it does not reinterpret domain correctness or provide source-specific solving hints.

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
