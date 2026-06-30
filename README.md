# Nanobot Integration Workspace

This workspace contains the Nanobot evaluation integration modules for telecom-style table profiling, private benchmark generation, benchmark-pool construction, mock/real Nanobot evaluation, and skill-profile ablation.

## End-to-end smoke pipeline

Run the synthetic end-to-end pipeline from the project root:

```bash
./scripts/run_integration_smoke.sh --clean
```

The script runs:

1. telecom profiler over synthetic telecom-like tables
2. private telecom program-first benchmark generation
3. benchmark pool build into `outputs/benchmark_pool/`
4. mock Nanobot evaluation with `limit=10`
5. two-profile skill ablation: `v0_baseline` and `v1_output_contract`

Main outputs:

- `outputs/integration/integration_report.md`
- `outputs/telecom_profile/`
- `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl`
- `outputs/benchmark_pool/benchmark_pool.jsonl`
- `outputs/eval_runs/integration_smoke/`
- `outputs/skill_ablation/`

The smoke run uses a deterministic mock client and does not call provider APIs. To run a small real Nanobot eval after configuring provider environment:

```bash
python -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id real_nanobot_001 \
  --limit 20 \
  --overwrite
```
