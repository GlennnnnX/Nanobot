# Nanobot Evaluation Harness

This harness batches Nanobot agent runs over an industrial multi-table time-series benchmark and writes deterministic scoring artifacts.

## Outputs

Each run writes to `outputs/eval_runs/<run_id>/`:

- `model_outputs.jsonl`
- `validation_results.jsonl`
- `error_analysis.csv`
- `summary_report.md`
- `failed_cases.jsonl`
- `run_config.yaml`

The trace field stores only visible output summaries, visible tool calls, and session paths. It does not copy hidden chain-of-thought fields such as `reasoning_content`.

## Baseline

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_baseline.yaml \
  --run-id baseline_001 \
  --limit 20
```

`nanobot_baseline.yaml` reuses `nanobot/configs/volcengine.json` as a base but writes a per-run `nanobot_runtime_config.json`; it does not edit the tracked Nanobot config.

## Force JSON

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id force_json_001 \
  --limit 20
```

This enables `force_final_json: true`, uses `output_mode: raw_json`, and marks markdown fences or prose wrappers as schema violations.

## Skill-Augmented Ablation

Create a copy of either config and change only `skill_profile`, then run with a distinct `run_id`:

```bash
cp evaluation/configs/nanobot_force_json.yaml /tmp/nanobot_schema_temporal.yaml
```

Edit:

```yaml
skill_profile: schema_temporal
```

Run:

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config /tmp/nanobot_schema_temporal.yaml \
  --run-id schema_temporal_001 \
  --limit 20
```

Supported profiles are `baseline`, `output_contract`, `schema_temporal`, `diagnosis`, and `full`.

## Smoke Test Without Provider Credentials

Use `--mock` to exercise the full file-writing, validation, aggregation, and reporting path without calling a model:

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id smoke_20 \
  --limit 20 \
  --mock
```

Unit tests:

```bash
python3 -m unittest discover -s evaluation/tests -v
```

## Benchmark Item Fields

Required:

- `id`
- `question`

Common optional metadata:

- `track`
- `source`
- `task_family`
- `difficulty`
- `required_skills`
- `expected_failure_modes`

Scoring fields:

- `expected_output_schema`
- `output_mode`
- `gold_answer.numeric_answers`
- `gold_answer.temporal`
- `gold_answer.should_abstain`
- `gold_answer.missing_evidence`
- `gold_answer.evidence`

`mock_answer` or `mock_answer_text` can be included for deterministic smoke runs.
