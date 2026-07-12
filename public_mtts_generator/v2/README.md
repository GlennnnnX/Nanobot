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

## Generator v2.1 static hard-task mining（当前主线）

当前主线不再只从 M5/Favorita 的 legacy recipes 扩题，而是先用四个
relational-temporal datasets 和八个不同 temporal operators 生成一批
gold-reliable candidates：

- Recruit Restaurant：`cross_platform_disagreement`、
  `holiday_genre_leadtime_cascade`；
- Building Data Genome 2：`post_shock_load_deviation`、
  `temperature_matched_load_shape_divergence`、
  `weather_shock_recovery_cascade`；
- rel-stack：`ordered_lifecycle`、`competing_outcome`；
- Walmart：`walmart_markdown_delayed_rebound_cascade`。

每个 operator 的 final answer 仍只有 4–5 个 fields，但完整求解需要多表 join、
fixed horizon、temporal support gates、full-candidate enumeration、deterministic
ranking 和多阶段 selection。Gold 由 Pandas primary 与 independent DuckDB
implementation 对同一 source-shaped bundle 分别计算；checkpoint 只能从已完成
dual-oracle agreement 的 `full_answer` 派生，不能由 caller 注入。
Walmart runtime 使用 `frozen_calibrated_anchor_pool`，其 exact Pandas primary 与
independent DuckDB oracle 都从同一组三张 source-shaped CSV tables 计算完整两阶段
relation。

Walmart 当前 `source status` 是 `authenticated_kaggle / internal_only`。Production
trust root 是 authenticated Kaggle Download All：user attestation 已 capture，五个
download components 均有 frozen SHA256，official `train/features/stores` bytes 匹配
`WALMART_RAW_SHA256`；三个 core raw files 也与 independent Europe PMC mirror
byte-identical，但该 mirror 只提供 corroborating evidence，不是 production trust
root。这组 evidence 不是 Kaggle cryptographic signature。当前 source manifest 仍是
`rules_capture=null`，且
`redistribution_status=internal_only_do_not_commit_raw_or_materialized_rows`。

当前 `allowed now`：

- internal generation；
- human gold audit；
- no-skill hardness mining。

当前 `not allowed now`：

- formal/headline claim；
- public release of raw data、materialized rows 或 generated tasks；
- publication provenance promotion。

Promotion 前还需完成下面的 checklist；它描述 release review，不是新增 code gate：

1. capture competition rules/license page 或 export，并记录 URL、timestamp、SHA256；
2. populate `rules_capture`，完成 redistribution review；
3. 从 clean commit regenerate，并重复 dual-oracle、metamorphic、human audit；
4. 完成以上步骤后，才 review formal/headline/public-release status。

新增的 `bdg2_weather_shock_recovery_cascade` 使用三个 source-shaped tables，先
冻结 weather shock，再在 8-day building trajectories 上选择 impacted
`primaryspaceusage`，最后比较 building recovery。它采用真正的 first-hitting time
semantics：`recovery_lag_days` 是 `k in {3,4,5,6,7}` 中首次出现连续两天都回到
building-specific half-acute threshold 内的日期；没有 sustained recovery 的 impacted
building 保留在 full relation，但不进入 Stage-2 ranking。Agent-visible output 仍是
compact JSON，只含 `shock_date`、`primaryspaceusage`、`building_id`、
`recovery_lag_days`、`recovery_burden` 五个 fields，完整 trajectory、winner/runner 与
relation hash 只进入 evaluator-only gold。

该 family 冻结五个 84-day production anchors：`Panther 2016-11-14`、
`Panther 2017-08-07`、`Fox 2017-09-11`、`Peacock 2017-10-02`、
`Fox 2017-04-24`；`Panther 2017-06-26` 仅作为 reserve。它们属于
`frozen_calibrated_anchor_pool`，不是 exhaustive mining claim。

从 clean commit 生成 internal static40。Required acceptance counts 是 8 families、
40 base tasks、80 metamorphic tasks、40/40 base dual-oracle、80/80 variant
dual-oracle、120/120 correct-answer scorer、480/480 invalid scorer mutations rejected
和 150/150 logical required-role deletions rejected；同时必须保持
`automated_validity_pass=true`、`publishable=false`、`git.dirty=false`：

```bash
if test -n "$(git status --porcelain)"; then
  echo "working tree must be clean" >&2
  exit 1
fi
COMMIT=$(git rev-parse --short=8 HEAD)
RUN_DATE=$(date +%Y%m%d)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
  -m public_mtts_generator.v2.static.generate_candidates \
  --dataset-root recruit=/private/tmp/nanobot-benchmark-data/recruit/raw \
  --dataset-root bdg2=/private/tmp/nanobot-benchmark-data/bdg2/raw \
  --dataset-root rel_stack=/private/tmp/nanobot-benchmark-data/rel_stack/db \
  --dataset-root walmart=/private/tmp/nanobot-benchmark-data/walmart/official/raw \
  --per-operator 5 \
  --context-timeout-seconds 600 \
  --output-root "/private/tmp/public_mtts_static40_internal_${COMMIT}_${RUN_DATE}"
```

Pipeline 会完整扫描 59 个 contexts，再按
`winner_margin DESC,candidate_count DESC,canonical_context_key ASC` 排名，不能在
找到五条后提前停止。Recruit 的 pool 标记为 `enumerated_recipe_pool`；BDG2、
rel-stack 与 Walmart 明确标记为 `frozen_calibrated_anchor_pool`，不声称 exhaustive
mining。
每个 context 在独立 subprocess 中运行，timeout/rejection 不阻断后续扫描，且每条
都会进入 `candidate_inventory.jsonl`。

`candidate_inventory.jsonl` 的 `duration_ms` 是 run telemetry，因此 exact artifact
hash/manifest identity 可以随运行变化；`semantic_identity_sha256` 排除 timing，只绑定
source、operator、episode 与 task identity，用它检查 semantic regeneration。

每个 selected base 还必须通过：

- 每个 required role 缺失时，两个 executors 都拒绝；
- CSV/Parquet deterministic row shuffle 后完整 `OracleRun` 不变；
- family-specific global date shift 后 semantic answer inverse-normalize 回 base；
- CSV date shift 仅对整列严格匹配 `YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM:SS`
  使用 byte-equivalent vectorized formatting；naive `T`、fractional seconds 与
  `Z` suffix 保留 scalar fallback，blank 与 numeric timezone offset 显式拒绝，且仍
  执行 physical forward/inverse roundtrip；
- 再反向 shift 后完整 answer、winner/runner、margin 与 relation hash 全部恢复。

`per_operator=5` 时输出固定为 40 条 base、80 条 variants，并将两者分开写入四个
JSONL：

```text
agent_tasks.jsonl
gold_key.jsonl
metamorphic_agent_tasks.jsonl
metamorphic_gold_key.jsonl
candidate_inventory.jsonl
generation_manifest.json
validation_report.json
human_audit_checklist.csv
task_data/
```

`semantic_episode_key` 只写 evaluator-only gold；Task 5 保留重复 episode，最终
stable-hard selector 才去重。Automated validity pass 证明 gold 可复算，不证明任务
已经 stable-hard；下一步仍需先跑 no-skill first pass，再只对 runner-valid reasoning
failures 做三次 repeat admission。
因此成功生成时 `automated_validity_pass=true`，但在人审与 baseline admission 前
`publishable=false`、`human_review_status=pending`。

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
