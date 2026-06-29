# Integration Smoke Report

- generated_at_utc: `2026-06-29T12:38:58.570076+00:00`
- repo_root: `/Users/glenxin/Desktop/Nanobot`
- output_root: `/Users/glenxin/Desktop/Nanobot/outputs`
- benchmark_pool_count: `26`
- schema_pass_rate: `100.00%`
- skill_ablation_success: `True`

## Module Inventory

| module | expected path | status |
| --- | --- | --- |
| benchmark pool builder | `hybrid_benchmark` | present |
| expected benchmarks/ module | `benchmarks` | missing module |
| evaluation harness | `evaluation` | present |
| telecom profiler | `telecom_profiler` | present |
| private telecom generator | `telecom_benchmark_generator` | present |
| skill cards | `nanobot/skills` | present |
| expected top-level skills/ module | `skills` | present |
| outputs root | `outputs` | present |
| root README | `README.md` | present |
| root pyproject | `pyproject.toml` | missing module |
| nanobot pyproject | `nanobot/pyproject.toml` | present |
| root requirements | `requirements.txt` | missing module |

## CLI Results

| step | status | exit_code | attempted command | error message |
| --- | --- | ---: | --- | --- |
| telecom profiler help | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m telecom_profiler.profile_tables --help` | none |
| private telecom generator help | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m telecom_benchmark_generator.generate_questions --help` | none |
| benchmark pool builder help | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m hybrid_benchmark.scripts.build_pool --help` | none |
| evaluation harness help | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m evaluation.run_eval --help` | none |
| skill card renderer help | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m skills.render_skill_prompt --help` | none |
| A telecom profiler smoke run | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m telecom_profiler.profile_tables --data-root /Users/glenxin/Desktop/Nanobot/outputs/integration/synthetic_telecom_data --output-dir /Users/glenxin/Desktop/Nanobot/outputs/telecom_profile --sample-rows 5 --max-files 1000 --scan-rows 10000` | none |
| B private telecom generator smoke run | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m telecom_benchmark_generator.generate_questions --profile-dir /Users/glenxin/Desktop/Nanobot/outputs/telecom_profile --data-root /Users/glenxin/Desktop/Nanobot/outputs/integration/synthetic_telecom_data --output-dir /Users/glenxin/Desktop/Nanobot/outputs/private_telecom_benchmark --num-questions 24 --seed 42 --mode explicit_tables` | none |
| C benchmark pool builder | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m hybrid_benchmark.scripts.build_pool --root /Users/glenxin/Desktop/Nanobot --registry /Users/glenxin/Desktop/Nanobot/outputs/integration/source_registry_smoke.json --canonical-dir /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/canonical --pool /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/benchmark_pool.jsonl --summary /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/benchmark_pool_summary.md --validation-report /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/validation_report.json` | none |
| D evaluation harness smoke run | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m evaluation.run_eval --benchmark /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/benchmark_pool.jsonl --config /Users/glenxin/Desktop/Nanobot/evaluation/configs/nanobot_force_json.yaml --run-id integration_smoke --limit 10 --output-root /Users/glenxin/Desktop/Nanobot/outputs/eval_runs --overwrite --mock` | none |
| E skill ablation v0_baseline | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m evaluation.run_eval --benchmark /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/benchmark_pool.jsonl --config /Users/glenxin/Desktop/Nanobot/evaluation/configs/nanobot_baseline.yaml --run-id skill_ablation_v0_baseline --limit 10 --output-root /Users/glenxin/Desktop/Nanobot/outputs/eval_runs --overwrite --mock` | none |
| E skill ablation v1_output_contract | success | 0 | `/Library/Frameworks/Python.framework/Versions/3.13/bin/python3 -m evaluation.run_eval --benchmark /Users/glenxin/Desktop/Nanobot/outputs/benchmark_pool/benchmark_pool.jsonl --config /Users/glenxin/Desktop/Nanobot/evaluation/configs/nanobot_force_json.yaml --run-id skill_ablation_v1_output_contract --limit 10 --output-root /Users/glenxin/Desktop/Nanobot/outputs/eval_runs --overwrite --mock` | none |

## Failure / Fix Notes

- missing module: `expected benchmarks/ module`; expected path: `benchmarks`; attempted command: inventory check; error message: path not found; proposed fix: Current implementation lives in `hybrid_benchmark/`; add `benchmarks/` only if downstream callers require that name.
- missing module: `root pyproject`; expected path: `pyproject.toml`; attempted command: inventory check; error message: path not found; proposed fix: Keep using module execution from repo root, or add root packaging metadata if this integration layer becomes distributable.
- missing module: `root requirements`; expected path: `requirements.txt`; attempted command: inventory check; error message: path not found; proposed fix: Document Python dependency setup or add a root requirements file for the integration harness.

## Key Files

| file | exists | lines | columns / top-level keys |
| --- | --- | ---: | --- |
| `outputs/telecom_profile/metadata_catalog.jsonl` | True | 7 | business_grain, columns, description, dimension_columns, file_path, file_type, flag_columns, geo_grain, grain_candidates, join_key_candidates, metric_columns, n_cols |
| `outputs/telecom_profile/metric_index.json` | True | 386 | arpu, mom_growth, revenue, threshold, users, value |
| `outputs/telecom_profile/join_graph.json` | True | 255 | edges, nodes |
| `outputs/telecom_profile/hierarchy_index.json` | True | 191 | business, channel, geo |
| `outputs/telecom_profile/profile_report.md` | True | 79 | n/a |
| `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl` | True | 24 | data_files, difficulty, expected_failure_modes, expected_output_schema, gold_answer, gold_evidence, gold_program, id, metadata, question, required_skills, scoring |
| `outputs/private_telecom_benchmark/generation_report.md` | True | 88 | n/a |
| `outputs/benchmark_pool/benchmark_pool.jsonl` | True | 26 | answer_contract, failure_modes, gold_answer, gold_evidence, gold_program, input_context, input_files, metrics, provenance, question, skill_tags, source |
| `outputs/benchmark_pool/benchmark_pool_summary.md` | True | 82 | n/a |
| `outputs/benchmark_pool/validation_report.json` | True | 12 | validation_status, total_tasks, skipped_sources, canonical_paths, pool_path, summary_path, validation_report_path |
| `outputs/eval_runs/integration_smoke/model_outputs.jsonl` | True | 10 | agent_final_answer, agent_parsed_answer, config_snapshot, error, finish_reason, id, latency_seconds, num_retries, num_tool_calls, question, raw_messages_or_trace, run_id |
| `outputs/eval_runs/integration_smoke/validation_results.jsonl` | True | 10 | abstention, difficulty, error_tags, evidence, expected_failure_modes, id, numeric, overall_status, required_skills, run_id, schema, score |
| `outputs/eval_runs/integration_smoke/error_analysis.csv` | True | 11 | id, overall_status, score, track, source, task_family, difficulty, required_skills, expected_failure_modes, error_tags, short_reason, schema_pass |
| `outputs/eval_runs/integration_smoke/summary_report.md` | True | 110 | n/a |
| `outputs/skill_ablation/ablation_summary.md` | True | 6 | n/a |
| `outputs/skill_ablation/ablation_results.csv` | True | 3 | profile, run_id, cases, pass, partial, fail, schema_pass_rate, validation_path |
| `outputs/integration/synthetic_smoke_benchmark/tasks.jsonl` | True | 2 | answer, id, question, skill |
| `outputs/integration/source_registry_smoke.json` | True | 18 | sources |

## Evaluation Smoke

| cases | pass | partial | fail | schema pass rate |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 10 | 0 | 0 | 100.00% |

## Skill Ablation

| profile | cases | pass | partial | fail | schema pass rate |
| --- | ---: | ---: | ---: | ---: | ---: |
| v0_baseline | 10 | 10 | 0 | 0 | 100.00% |
| v1_output_contract | 10 | 10 | 0 | 0 | 100.00% |

## Real Nanobot Eval Next Step

Set provider environment for `nanobot/configs/volcengine.json`, then run:

```bash
python -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id real_nanobot_001 \
  --limit 20 \
  --overwrite
```

Remove `--mock`; keep `--limit` small first, then scale after checking `summary_report.md` and `failed_cases.jsonl`.

## Failure Case Pack Next Step

No dedicated failure-case-pack CLI exists yet. Use the generated `failed_cases.jsonl` as the source of truth:

```bash
mkdir -p outputs/failure_case_pack
cp outputs/eval_runs/integration_smoke/failed_cases.jsonl outputs/failure_case_pack/integration_smoke_failed_cases.jsonl
```

Proposed fix: add `evaluation/build_failure_case_pack.py` to join failed cases with bounded metadata, redacted prompts, and validation tags.

Data safety note: this report lists file names, line counts, column/key summaries, and aggregate stats only.
