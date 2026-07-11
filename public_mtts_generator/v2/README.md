# Public MTTS Generator v2 / v2.1

这个 path 用于生成 validity-first 的 20-task pilot。它不扩展 legacy
`generate_tasks.py`，而是固定四个修复后 family：

- `m5_revenue_window_extrema`
- `m5_same_store_price_adjusted`
- `favorita_contiguous_promotion_lift`
- `favorita_transaction_shapley_decomposition`

核心目标不是靠复杂 JSON 难倒模型，而是让难度来自真实的 multi-table
operator chain：join、grain normalization、fixed-horizon candidate search、window
comparison、control/baseline construction、decomposition 和 deterministic
selection。Agent-visible final answer 只保留 3–5 个 top-level fields；完整
arithmetic 和 ordered checkpoint contract 只进入 evaluator-only
`gold_key*.jsonl`，当前不作为 headline trajectory score。

## Gold validity

每题先从 source-shaped CSV bundle 运行 Pandas primary executor，再由 DuckDB SQL
independent implementation 从同一 physical bundle 和 `oracle_spec` 执行 full
candidate search。DuckDB 不读取 Pandas winner 或 answer。Generator 还执行：

- 每张 required table 的 missing-file rejection；
- role-exclusive value counterfactual dependence 与 join-key presence；
- logical-CSV-record row-order invariance；Favorita 使用 +364-day，Olist 使用
  +365-day temporal equivariance；
- wrong selection / numeric / window / schema / non-finite scorer mutations；
- agent artifact leakage scan；
- non-empty table / join / operator-depth gate；
- physical bundle 上 `scanned entities >= 5`、`scanned windows >= 3`、
  `eligible candidates >= 3`；旧 Olist late-share family 的 Stage 2 floor 为 2；
  当前 Olist delay family 还要求至少 2 个 Stage 1 candidates 和
  `stage1_winner_margin_days >= 0.25`。

Favorita promotion context 只从 `GROCERY I` / `BEVERAGES` 中选择；context 按
`SHA256(seed|family|context)` 排序并取前 5 个通过 gate 的结果。每题固定
materialize 6 个 stores（最多 4 个 target stores，加 distractors）和两个
distractor families。拒绝的 context 会写入 manifest/report。

## Run

```bash
python -m public_mtts_generator.v2.generate_pilot \
  --output-root outputs/public_mtts_v2_pilot \
  --m5-root data/raw/m5 \
  --favorita-root data/raw/favorita \
  --favorita-train-cache /path/to/favorita_2017-04-24_2017-08-13.parquet
```

`--favorita-train-cache` 是 caller-provided fixed-date local cache；generator 不
自动证明它与 raw `train.csv` 等价，但 manifest 同时记录 raw train 和 cache
SHA256。Exact runtime pins 见 `requirements-v2.txt`。

输出固定包含：

```text
agent_tasks.jsonl
gold_key.jsonl
metamorphic_agent_tasks.jsonl
metamorphic_gold_key.jsonl
task_data/<opaque-id>/*.csv
generation_manifest.json
validation_report.json
human_audit_checklist.csv
README.md
```

`human_audit_checklist.csv` 默认全部是 `pending`。Automated gate 通过不等于
human sign-off；完成真实人工审计和至少 3 次 baseline calibration 前，不打开
P2 locked test，也不运行 P3 headline skill ablation。

## Generator v2.1 cascade probe

v2.1 当前 probe 使用两个 data-dependent cascade families：

- `olist_delivery_delay_review_cascade`：在 8 张 Olist tables 上先要求 scope 的
  六个 2-month blocks 全部达标，再以 weighted delivery-delay change 选择
  seller-state/category；Stage 2 只在该 scope 的真正相邻月份中选择最大 signed
  delay increase，并同时输出 review-score change。payment/review 在 join 前回到
  order grain，避免 many-to-many amplification；category translation 只用于 label
  mapping，不把它夸大成 substantive analytical join；
- `favorita_promotion_transaction_cascade`：先按 lag-7/14/21/28 的 worst-case
  uplift 选择 promotion campaign，再只对 selected store × family 做 14-day
  transaction decomposition。

```bash
python -m public_mtts_generator.v2.generate_v21_pilot \
  --output-root outputs/public_mtts_v21_probe \
  --olist-root data/raw/olist \
  --favorita-root data/raw/favorita \
  --favorita-train-cache /path/to/favorita_2017-04-24_2017-08-13.parquet
```

该 CLI 固定请求 3 条 Olist delay + 4 条 Favorita，生成 7 base tasks 和 14
variants。Automated validity pass 不等于 stable-hard pass；必须另跑
manifest-bound no-skill calibration。Final candidate `p` 的 automated gate 全过；
它与 baseline candidate `n` 的三条 visible gold 完全相同，而 `n` 的 Olist delay
baseline 是 `3/3 strict pass`。这说明更多 continuous temporal metrics、更多
candidates 和更长 operator list 仍可被 Agent 编译成一个正确脚本。

当前 2026-07-11 calibration 只有 Favorita 的 4 条达到 formal stable-hard，且共同
failure 仍集中在 `current_window` grounding。旧 Olist late-share family 在消除
percentage-point ambiguity 后为 `3/4 pass`，唯一 failure 是 exact tie；两条 Olist
recipe line 都不进入 stable-hard set，因此 P2/P3 仍为 `NO-GO`。详见
`docs/superpowers/specs/2026-07-10-verifier-guided-mtts-pilot-calibration.md`。

一次 payment-installment cohort DID feasibility audit 也没有直接升级当前 3 条
Olist tasks：只有把四个 month×cohort cells 放宽到 `orders/reviewed >= 3`、
`allocated_payment >= 400` 才能全部成立；更可信的 `orders >= 5`、
`reviewed >= 5`、`allocated_payment >= 500` 只剩 RS 一条。DID 仅保留为后续从
pair selection 起施加 support constraints 的独立 recipe，不作为当前 Stage 3。

Determinism 不由单次 `validation_report.json` 宣称；release gate 必须对相同
source/config/seed 的两次独立生成做 byte-level comparison。

## Checkpoint policy

当前 pilot 使用 hidden checkpoints：最终回答保持短，gold 中按顺序保留
`selection → window/event → aggregation/control → final metric/conclusion`。这样可
分别统计中间能力，又不会强迫某一种 Agent scaffold 按固定对话协议交卷。

后续可以在同一 semantic task 上增加一个小规模 interactive-checkpoint overlay，
但它应作为 secondary protocol：否则会把 scaffold orchestration failure 与
multi-table temporal reasoning failure 混在同一个 headline score 中。
