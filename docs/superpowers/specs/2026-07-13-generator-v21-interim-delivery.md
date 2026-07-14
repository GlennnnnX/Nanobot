# Generator v2.1 interim delivery (2026-07-13)

**Status (completion update):** 14 tasks pass the reasoning-only stable-hard gate. The strict
diversity-capped portfolio is now `GO` at 12/12. A total of 48/48 tasks completed a Codex model-assisted expert audit; this is not independent human annotation.

## Automated validity

The completed static Generator v2.1 batch contains 44 base tasks across 8
relational-temporal families, plus 88 metamorphic variants. Numeric gold is
computed independently by Pandas and DuckDB.

- dual-oracle base agreement: `44/44`;
- dual-oracle variant agreement: `88/88`;
- metamorphic relations: `88/88`;
- missing-required-table rejection: `161/161`;
- scorer acceptance of gold: `132/132`;
- scorer rejection of invalid mutations: `528/528`;
- agent-visible leakage findings: `0`.

The original interim snapshot had `human_review_status=pending`. The current delivery records a completed model-assisted expert audit and a 12/12 diversity-capped portfolio. Redistribution review still prevents describing it as a final publishable benchmark.

Qualified task ids:

1. `public_mtts:v2:static:0f70e7c88a155d27cdde7771`
2. `public_mtts:v2:static:1154c353e6ed48ade611e1b2`
3. `public_mtts:v2:static:2664fd37a7d0152bca126ba6`
4. `public_mtts:v2:static:55ca2c910fadbf34648d2d1a`
5. `public_mtts:v2:static:6b6cea9a31102ca60445b828`
6. `public_mtts:v2:static:6f50016a90b02bcf9c9f980e`
7. `public_mtts:v2:static:9f5429e7341e9f0b5ca26400`
8. `public_mtts:v2:static:c6630dc9b9ccf48b362801ae`
9. `public_mtts:v2:static:f6e3724c10554967bd9614d9`
10. `public_mtts:v2:static:f9e6fae5de802881408c6558`
11. `public_mtts:v2:4f15d13f08473406658a8314`
12. `public_mtts:v2:fd30dc016e61ed828d55c75f`
13. `public_mtts:v2:3553195a732cb792f4f0e66a`
14. `public_mtts:v2:878e69256635da850607e4fc`

## Favorita frozen evidence

The first three Favorita candidates were rerun from clean commit `b5d2cf62` with the
same model, config, prompt, inputs, `timeout_s=600`, and
`parallel_workers=5`. All three pass the formal selector with `0/3` strict pass:

- `public_mtts:v2:4f15d13f08473406658a8314`;
- `public_mtts:v2:fd30dc016e61ed828d55c75f`;
- `public_mtts:v2:3553195a732cb792f4f0e66a`.

Two tasks used exactly three valid attempts. The remaining task used four total
attempts because one run timed out with 97 tool calls and 70 repeated calls; the
selector excluded that timeout and admitted only the three runner-valid
`temporal_window_mismatch` results. No provider retry was counted as reasoning.

The fourth Favorita task, `public_mtts:v2:878e69256635da850607e4fc`, was rerun under the current frozen baseline. Runs r1, r3, and replacement r4 were valid `temporal_window_mismatch` failures; r2 timed out and was excluded. The formal selector therefore admits it at `0/3` pass without counting the timeout.

## Evidence and hashes

Local artifacts:

- generation root:
  `/private/tmp/public_mtts_static43_internal_working_20260713`;
- qualified pool:
  `/private/tmp/public_mtts_static43_new3_repeats_working_20260713/qualified_pool.jsonl`;
- capped portfolio:
  `/private/tmp/public_mtts_static43_new3_repeats_working_20260713/capped_portfolio.jsonl`;
- repeat evidence:
  `/private/tmp/public_mtts_static40_reasoning_repeats_970cfdd2_20260713`;
- Favorita frozen repeats:
  `/private/tmp/public_mtts_v21_favorita3_frozen_b5d2cf62_20260713`;
- completion static root:
  `/private/tmp/public_mtts_static44_complete_working_20260713`;
- fourth Favorita evidence:
  `/private/tmp/public_mtts_v21_favorita4_completion_20260713`.

Original interim SHA256 (retained for historical traceability; current delivery hashes are in `deliverables/public_mtts_v21_task_library/SHA256SUMS`):

- `agent_tasks.jsonl`: `4a726269b880b6fdd0b928d838c9bd21510ed2612ae2aa1642b2eb742c95e43f`;
- `gold_key.jsonl`: `c9ba5d9774ccf1fee0d279c49976bbbd861db7e7d1f2f4fe172ca04642a4a480`;
- `qualified_pool.jsonl`: `08aa057137ca6194086e7ff2f408207893550c9e8b373cfe9def79cd2996b757`.
- Favorita `stable_hard.jsonl`: `51c901cc0c3f3c6464fd2b6d371748445b66a1edf7c55d75ff78291ce540d01a`.

Implementation is tracked in PR #23. Latest focused suites:
`746 passed, 6 skipped`.

## Next gate

1. Complete dataset redistribution review.
2. Reduce family/failure concentration where possible.
3. If the publication venue requires independent human annotation, add a human reviewer after the final 12-task portfolio is frozen.
4. Then freeze formal `stable_hard_tasks.jsonl` and evaluator-only
   `gold_key.jsonl`.

## Stable-hard evidence

Fourteen tasks satisfy the reasoning-only gate: among exactly three runner-valid,
manifest-bound baseline attempts, at least two fail for an admitted reasoning
failure and at most one passes. Invalid runner/contract attempts are reported
and replaced, not counted as reasoning failures.

| Dataset | Family | Qualified | 0/3 pass | 1/3 pass |
|---|---|---:|---:|---:|
| BDG2 | `bdg2_post_shock_load_deviation` | 6 | 3 | 3 |
| Recruit | `recruit_holiday_genre_leadtime_cascade` | 3 | 2 | 1 |
| Rel-stack | `rel_stack_competing_outcome` | 1 | 1 | 0 |
| Favorita | `favorita_promotion_transaction_cascade` | 4 | 4 | 0 |
| **Total** | **4 families** | **14** | **10** | **4** |

Across the 42 admitted valid attempts, the scorer recorded 24
`selection_mismatch`, 11 `temporal_window_mismatch`, and 3 `numeric_mismatch`
failures. Three runner attempts and one contract-invalid attempt were excluded
and replaced. The qualified count exceeds 12, but the predeclared maximum of
four tasks per family now produces the complete 12-task strict portfolio.
