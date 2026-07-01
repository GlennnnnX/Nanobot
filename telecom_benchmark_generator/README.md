# Telecom Benchmark Generator

`telecom_benchmark_generator` creates program-first benchmark questions from
`telecom_profiler` metadata and real telecom-style multi-table data.

The generator is deterministic: it samples a DSL-like executable program, runs
that program with pandas, renders a natural-language question from the program,
and writes the gold answer, bounded evidence, expected output schema, required
skills, and expected failure modes to JSONL.

## CLI

```bash
python -m telecom_benchmark_generator.generate_questions \
  --profile-dir outputs/telecom_profile \
  --data-root /path/to/telecom_tables \
  --output-dir outputs/private_telecom_benchmark \
  --num-questions 60 \
  --seed 42
```

Use `--mode explicit_tables` to include likely table names in the question, or
`--mode discovery` to hide table names and test schema grounding. If profiler
outputs are missing, the CLI can create a synthetic telecom-like fixture unless
`--no-synthetic-fallback` is passed.

When the input profile is a Sichuan-style wide telecom finance profile rather
than canonical generator tables, the CLI automatically writes adapter staging
tables under `<output-dir>/_adapted_sichuan_real/` and profiles those tables
before sampling programs. Use `--no-profile-adapter` to disable that behavior.

The Sichuan adapter first unfolds source tables into
`tables/finance_metric_observations.csv`, then writes
`tables/source_family_coverage.csv`, `tables/adapter_manifest.json`, and
`adapter_report.md` so coverage is auditable. Real Sichuan generation reads
these observation/audit tables directly through finance-specific program
families; it does not emit or rely on the legacy province/channel/network
canonical staging views. The legacy canonical tables are only used by synthetic
smoke fixtures and older canonical inputs.

Finance-specific sampling filters amount-like fields out of ratio breach tasks,
deduplicates bounded evidence rows, and interleaves candidate questions across
available entity grains/source families before applying the requested sample
count.

## Inputs

- `metadata_catalog.jsonl`
- `metric_index.json`
- `join_graph.json`
- raw data root referenced by the metadata catalog

The generator never modifies raw business data. Synthetic fixtures are written
only to the requested output path or test temp directories.

## Outputs

- `private_telecom_benchmark.jsonl`
- `generation_report.md`
- `rejected_candidates.jsonl`
- `gold_execution_logs.jsonl`

Each accepted row follows this shape:

```json
{
  "id": "private_telecom_0001",
  "source": "private_telecom",
  "track": "private_telecom",
  "task_family": "A_yoy_contribution_decomposition",
  "question": "...",
  "data_files": ["..."],
  "required_skills": ["temporal_alignment"],
  "expected_failure_modes": ["wrong_yoy_period"],
  "difficulty": "hard",
  "gold_answer": {},
  "gold_program": "{\"operations\": [...]}",
  "gold_evidence": {
    "tables": [],
    "columns": [],
    "rows": [],
    "time_windows": [],
    "intermediate_values": {},
    "assumptions": [],
    "abstention_reason": null
  },
  "expected_output_schema": {"type": "object", "required": []},
  "scoring": {},
  "metadata": {
    "program_family": "...",
    "num_tables": 1,
    "num_operations": 5,
    "has_red_herring": false,
    "requires_abstention": false
  }
}
```

## Implemented Families

- Family A: YoY contribution decomposition
- Family B: Hierarchical reversal / hidden negative subgroup
- Family C: Cumulative-to-monthly definition switch
- Family D: Multi-table reconciliation
- Family E: Coverage rule scope
- Family F: Abstention under insufficient evidence
- Family G: Primary driver ranking with hedge
- Family H: Boundary / sustained incident

## DSL Operations

The `dsl.py` module implements reusable primitives:

- `load_table(table_id)`
- `select_metric(metric)`
- `filter_dim(column, value)`
- `align_period(current_period, reference_period, mode="yoy"|"mom")`
- `join_table(left, right, keys)`
- `rollup(group_by, agg="sum"|"mean")`
- `drilldown(parent_dim, child_dim)`
- `cumulative_to_monthly(value_col, time_col, group_cols)`
- `yoy(current, previous)`
- `mom(current, previous)`
- `share_of_total(part, total)`
- `contribution_to_growth(current_by_group, previous_by_group)`
- `topk(metric, k)`
- `window_stat(metric, window, stat)`
- `consecutive_condition(condition, min_len)`
- `coverage_guard(coverage_col, threshold)`
- `reconcile_total(summary_table, detail_table)`
- `abstain_if_missing(required_evidence)`
- `emit_json(schema)`

Gold programs are persisted as JSON strings containing the sampled family,
parameters, and operation sequence. The current executor dispatches by family,
with every answer produced by pandas execution rather than LLM inference.

## Synthetic Smoke Data

Use `write_synthetic_telecom_fixture()` or the CLI fallback to generate fabricated
telecom-like tables with:

- province and city revenue hierarchy;
- business lines and channels;
- cumulative and monthly revenue fields;
- coverage values and comparable-scope flags;
- reconciliation mismatches;
- missing prior-year evidence for abstention;
- sustained SLO incident windows.

Smoke test:

```bash
python -m unittest tests.test_telecom_benchmark_generator -v
```
