# Telecom Profiler

Heuristic profiler for large telecom table collections. It scans CSV, XLSX, JSON/JSONL,
and Parquet files, then emits a metadata catalog, metric index, join graph, hierarchy
index, human-readable report, and warnings.

## Usage

```bash
python -m telecom_profiler.profile_tables \
  --data-root sample_data/telecom_tables another/table/root \
  --output-dir outputs/telecom_profile \
  --sample-rows 5 \
  --max-files 1000
```

Optional dependencies:

- XLSX requires `openpyxl`.
- Parquet requires `pyarrow`.
- CSV and JSON/JSONL work with the Python standard library.

## Outputs

- `metadata_catalog.jsonl`: one JSON object per table or sheet.
- `metric_index.json`: canonical metric names mapped to source tables, grains, units,
  time ranges, and related metrics.
- `join_graph.json`: table nodes and likely join edges with semantic join keys,
  confidence, and reason.
- `hierarchy_index.json`: inferred geo, business, and channel hierarchy candidates.
- `profile_report.md`: human-readable summary for data engineers and research engineers.
- `scan_summary.json`: discovery summary with input roots, supported/scanned file
  counts, skipped file counts, skip reasons, suffix counts, and `max_files`
  truncation status.
- `warnings.json`: table-level and global quality warnings.

## Data Safety

- The profiler never modifies input files.
- Reports do not include raw business rows.
- Reports only include aggregate scan counts; bounded skipped-file debug examples live
  in `scan_summary.json`.
- Column sample values are masked or truncated in `metadata_catalog.jsonl`.
- Metric samples are represented as placeholders, and metric ranges are approximate.

## Smoke Test

```bash
python -m unittest tests.test_telecom_profiler_smoke -v
```

The smoke test builds synthetic telecom tables in a temporary directory and validates
that all required artifacts are generated without leaking raw sample values.
