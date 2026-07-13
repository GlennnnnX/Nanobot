# Generator v2.1 interim delivery (2026-07-13)

**Status:** Engineering milestone complete; stable-hard benchmark target remains
`NO-GO` until at least 12 tasks qualify and human audit is complete.

## Automated validity

The static Generator v2.1 batch contains 43 base tasks across 8
relational-temporal families, plus 86 metamorphic variants. Numeric gold is
computed independently by Pandas and DuckDB.

- dual-oracle base agreement: `43/43`;
- dual-oracle variant agreement: `86/86`;
- metamorphic relations: `86/86`;
- missing-required-table rejection: `156/156`;
- scorer acceptance of gold: `129/129`;
- scorer rejection of invalid mutations: `516/516`;
- agent-visible leakage findings: `0`.

`human_review_status` remains `pending`, so this is not a final publishable
benchmark.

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

## Favorita replacement status

Three Favorita candidates produced runner-valid reasoning failures in both the
first and second fresh repeats:

- `public_mtts:v2:4f15d13f08473406658a8314`;
- `public_mtts:v2:fd30dc016e61ed828d55c75f`;
- `public_mtts:v2:3553195a732cb792f4f0e66a`.

The third repeat is not admissible. One task timed out after an observable
55-tool-call trajectory with repeated candidate checking and provider retries;
two local attempts failed before valid execution because of a broken CLI path;
and a clean replacement was blocked before process startup by the external
execution approval service. None is counted as a reasoning result.

These tasks remain `pending replacement`, not stable-hard. A clean third valid
attempt could raise the qualified pool to 13, but that must be measured, not
inferred.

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
- Favorita pending repeats:
  `/private/tmp/public_mtts_v21_favorita3_fresh_working_20260713`.

SHA256:

- `agent_tasks.jsonl`: `4a726269b880b6fdd0b928d838c9bd21510ed2612ae2aa1642b2eb742c95e43f`;
- `gold_key.jsonl`: `c9ba5d9774ccf1fee0d279c49976bbbd861db7e7d1f2f4fe172ca04642a4a480`;
- `qualified_pool.jsonl`: `08aa057137ca6194086e7ff2f408207893550c9e8b373cfe9def79cd2996b757`.

Implementation checkpoint: commit `d06a4881`, PR #23. Relevant tests:
`685 passed, 6 skipped`.

## Next gate

1. Obtain a clean Favorita replacement repeat.
2. Reach at least 12 qualified tasks without weakening admission rules.
3. Reduce family/failure concentration where possible.
4. Complete the human audit checklist.
5. Then freeze formal `stable_hard_tasks.jsonl` and evaluator-only
   `gold_key.jsonl`.

## Stable-hard evidence

Ten tasks satisfy the reasoning-only gate: among exactly three runner-valid,
manifest-bound baseline attempts, at least two fail for an admitted reasoning
failure and at most one passes. Invalid runner/contract attempts are reported
and replaced, not counted as reasoning failures.

| Dataset | Family | Qualified | 0/3 pass | 1/3 pass |
|---|---|---:|---:|---:|
| BDG2 | `bdg2_post_shock_load_deviation` | 6 | 3 | 3 |
| Recruit | `recruit_holiday_genre_leadtime_cascade` | 3 | 2 | 1 |
| Rel-stack | `rel_stack_competing_outcome` | 1 | 1 | 0 |
| **Total** | **3 families** | **10** | **6** | **4** |

Across the 30 admitted valid attempts, the scorer recorded 23
`selection_mismatch` and 3 `numeric_mismatch` failures. Two runner attempts and
one contract-invalid attempt were excluded and replaced. This evidence is
stable-hard, but too selection-heavy to claim the intended diverse 12--20 task
benchmark.
