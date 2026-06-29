# Hybrid Benchmark Pool

这个模块用于搭建 public + private 的混合 benchmark pool，目标是在同一套 canonical schema 下合并 TS-Skill、TimeSeriesExam、TableBench、BIRD-INTERACT、Exathlon/PetShop，以及后续由上游生成好的 private telecom benchmark。

## Scope

本模块负责：

- ingest public JSONL benchmark rows through source adapters
- normalize tasks into the canonical task schema
- validate and merge tasks into `outputs/benchmark_pool/benchmark_pool.jsonl`
- render `outputs/benchmark_pool/benchmark_pool_summary.md`
- run the pool through `nanobot agent`
- score Nanobot outputs with an MVP deterministic evaluator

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

## Build Pool

```bash
python3 -m hybrid_benchmark.scripts.build_pool --root /Users/glenxin/Desktop/Nanobot
```

Outputs:

- `outputs/benchmark_pool/canonical/<source>.jsonl`
- `outputs/benchmark_pool/benchmark_pool.jsonl`
- `outputs/benchmark_pool/benchmark_pool_summary.md`
- `outputs/benchmark_pool/validation_report.json`

By default, missing public source files are skipped so the framework can be smoke-tested before datasets are staged. Use strict mode when source availability should fail fast:

```bash
python3 -m hybrid_benchmark.scripts.build_pool \
  --root /Users/glenxin/Desktop/Nanobot \
  --strict-sources
```

## Run Nanobot

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --config nanobot/configs/volcengine.json \
  --workspace outputs/hybrid_benchmark_nanobot_workspace \
  --limit 1 \
  --out outputs/nanobot_results.jsonl
```

Useful filters:

- `--ids ts_skill:001,tablebench:001`
- `--source ts_skill`
- `--track controlled_ts_skill`
- `--limit 10`

## Evaluate Results

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --results outputs/nanobot_results.jsonl \
  --out outputs/evaluation_scores.jsonl
```

The evaluator is intentionally MVP:

- `numeric` compares the first parsed number to `gold_answer` using `validation.numeric_tolerance`
- `raw_json` checks that stdout is parseable raw JSON
- `ranked_list` checks whether the top expected item appears in stdout
- `interval`, `sql`, and `free_form` mostly return `needs_review`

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
