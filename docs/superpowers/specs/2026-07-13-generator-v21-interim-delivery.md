# Generator v2.1 interim delivery (2026-07-13)

**Status:** 13 tasks pass the reasoning-only stable-hard gate. The strict
diversity-capped portfolio remains `NO-GO` at 11/12. Post-interim update: 46/46 tasks completed a Codex model-assisted expert audit; this is not independent human annotation.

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

The original interim snapshot had `human_review_status=pending`. The current delivery now records a completed model-assisted expert audit, but the 11/12 diversity cap still means this is not a final publishable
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
11. `public_mtts:v2:4f15d13f08473406658a8314`
12. `public_mtts:v2:fd30dc016e61ed828d55c75f`
13. `public_mtts:v2:3553195a732cb792f4f0e66a`

## Favorita frozen evidence

The three Favorita candidates were rerun from clean commit `b5d2cf62` with the
same model, config, prompt, inputs, `timeout_s=600`, and
`parallel_workers=5`. All three pass the formal selector with `0/3` strict pass:

- `public_mtts:v2:4f15d13f08473406658a8314`;
- `public_mtts:v2:fd30dc016e61ed828d55c75f`;
- `public_mtts:v2:3553195a732cb792f4f0e66a`.

Two tasks used exactly three valid attempts. The remaining task used four total
attempts because one run timed out with 97 tool calls and 70 repeated calls; the
selector excluded that timeout and admitted only the three runner-valid
`temporal_window_mismatch` results. No provider retry was counted as reasoning.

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
  `/private/tmp/public_mtts_v21_favorita3_frozen_b5d2cf62_20260713`.

SHA256:

- `agent_tasks.jsonl`: `4a726269b880b6fdd0b928d838c9bd21510ed2612ae2aa1642b2eb742c95e43f`;
- `gold_key.jsonl`: `c9ba5d9774ccf1fee0d279c49976bbbd861db7e7d1f2f4fe172ca04642a4a480`;
- `qualified_pool.jsonl`: `08aa057137ca6194086e7ff2f408207893550c9e8b373cfe9def79cd2996b757`.
- Favorita `stable_hard.jsonl`: `51c901cc0c3f3c6464fd2b6d371748445b66a1edf7c55d75ff78291ce540d01a`.

Implementation checkpoint: commit `d06a4881`, PR #23. Relevant tests:
`685 passed, 6 skipped`.

## Next gate

1. Add at least one stable-hard task from another family so the predeclared
   maximum of four tasks per family can produce a 12-task portfolio.
2. Reduce family/failure concentration where possible.
3. If the publication venue requires independent human annotation, add a human reviewer after the final 12-task portfolio is frozen.
4. Then freeze formal `stable_hard_tasks.jsonl` and evaluator-only
   `gold_key.jsonl`.

## Stable-hard evidence

Thirteen tasks satisfy the reasoning-only gate: among exactly three runner-valid,
manifest-bound baseline attempts, at least two fail for an admitted reasoning
failure and at most one passes. Invalid runner/contract attempts are reported
and replaced, not counted as reasoning failures.

| Dataset | Family | Qualified | 0/3 pass | 1/3 pass |
|---|---|---:|---:|---:|
| BDG2 | `bdg2_post_shock_load_deviation` | 6 | 3 | 3 |
| Recruit | `recruit_holiday_genre_leadtime_cascade` | 3 | 2 | 1 |
| Rel-stack | `rel_stack_competing_outcome` | 1 | 1 | 0 |
| Favorita | `favorita_promotion_transaction_cascade` | 3 | 3 | 0 |
| **Total** | **4 families** | **13** | **9** | **4** |

Across the 39 admitted valid attempts, the scorer recorded 24
`selection_mismatch`, 8 `temporal_window_mismatch`, and 3 `numeric_mismatch`
failures. Three runner attempts and one contract-invalid attempt were excluded
and replaced. The qualified count exceeds 12, but the predeclared maximum of
four tasks per family limits the strict portfolio to 11 because six tasks come
from one BDG2 family.
