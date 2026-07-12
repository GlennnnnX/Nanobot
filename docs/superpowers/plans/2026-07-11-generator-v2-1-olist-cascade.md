# Generator v2.1 Olist Cascade Plan

**Goal:** 用 Olist 的 8 张 relational tables 生成 4 条 gold-reliable、data-dependent
multi-table temporal tasks，替换 empirically easy 的 M5 family，并进入真实
no-skill stable-hard admission。

## Frozen task semantics

- Context：customer state 为 `SP/RJ/MG/RS`，固定 purchase horizon
  `2017-01-01..2018-08-31`。
- Grain：先将 item rows 聚合到
  `order_id × seller_state × product_category`；order-level payment/review 必须先
  pre-aggregate，禁止直接与 items 做 many-to-many join。
- Lateness：只比较 actual / estimated delivery 的 calendar date，预计日期当天
  送达不算 late。
- Stage 1：2017 年六个连续 2-month blocks；每个 scope/block 至少 8 orders、
  item value 至少 500。计算 value-weighted late-delivery share 的五个 adjacent
  changes，以 median change 最大者选 scope，tie-break seller state/category；share
  与 output 的 `_pp` 字段都显式定义为 `100 × ratio`。
- Stage 2：2018-01..2018-08，只保留 selected scope。将 order payment 按
  `scope_item_value / total_order_item_value` 分摊；每月要求至少 10 orders、
  allocated payment 500、late reviewed orders 2、on-time reviewed orders 5。
  选择 allocated-payment-weighted late share 最大的 month，tie-break month。
  同月输出 late 与 on-time 的 allocated-payment-weighted review-score gap。
- Visible answer：`selected_seller_state`、`selected_category`、
  `selected_month`、`late_payment_share_pp`、`review_score_gap`，全部 flat。

## Implementation and verification

1. RED tests：compact schema、8-table source materialization、synthetic
   grain-safe Pandas/DuckDB agreement、payment/review multiplicity fixture。
2. Implement `OlistSource`、`olist_families.py`、artifact/checkpoint/validation dispatch。
3. 将 `V21_PILOT_FAMILIES` 切为 Olist + Favorita；M5 executor 保留为 diagnostic
   family，但不再进入主 probe。
4. Real generation：4 Olist + 4 Favorita、16 variants；要求 dual oracle、
   metamorphic、table necessity、scorer mutations 全过。
5. One-repeat empirical mining；只对 runner-valid selection/numeric/temporal
   failures 做 3-repeat admission。timeout、parse-only、contract ambiguity 不计 hard。

## 2026-07-11 calibration checkpoint

- Candidate `k`：8 base + 16 variants 全部 automated pass，但首次 Olist question
  没有显式写出 `_pp = 100 × ratio`。no-skill 的 3 条 factor-100 failures 被判定为
  contract ambiguity，不计 hardness。
- Candidate `l`：补齐 percentage-point 公式后重新生成，output tree
  `e48a06f6a9cf120191421a65c83970044df51539251b7580be21786c03cb3376`。
  Olist 首轮为 `3/4 strict pass`；唯一 RS failure 来自两个 Stage 1 candidates 的
  median 都为 0 后选错 lexical tie-break。该 failure 不足以作为高质量 hard-task
  证据，因此当前 two-stage Olist family 仍是 diagnostic，不进入 stable-hard set。
- Favorita 的 4 条保持 formal stable-hard，但共同失败集中在 temporal window
  grounding；下一步优先增加 non-tie-driven 的第三个 data-dependent stage，而不是
  继续扩大表或 entity 数量。

## 2026-07-11 delay revision and stop decision

为避免把 binary late-share、percentage-point unit 或 exact tie 当作难度，新建
`olist_delivery_delay_review_cascade`：Stage 1 改为 continuous weighted delay
change，并要求 winner margin 至少 0.25 days；Stage 2 只比较真正相邻 eligible
months。当前 wrapper 请求 3 Olist + 4 Favorita，因为 `MG` 无合法两阶段结果，不能
为了凑 4 条降低 validity threshold。

- Final candidate `p`：7 base + 14 variants；7/7 base 与 14/14 variants 的 dual oracle、
  metamorphic、necessity 和 scorer-mutation gates 全过。
- Olist contexts：`SP/RS/RJ`；Stage 1 candidates 分别 23/2/10，Stage 2 都有 7 个
  adjacent pairs。
- baseline candidate `n` 与 `p` 的三条 visible gold 完全相同；其 no-skill
  baseline 为 `3/3 strict pass`，因此该 revision 是 valid-but-easy，停止 repeats，
  不进入 stable-hard set。
- payment-installment DID audit：共同成立只能采用四-cell
  `orders/reviewed >= 3` 的脆弱 threshold；使用 `orders >= 5` 只剩 RS。当前 winners
  不直接追加 Stage 3，避免用小样本偶然性制造表面难度。

下一轮若继续 Olist，必须作为新 recipe 在 candidate search 时预先加入 robust
four-cell support 与 leave-one-order-out stability，而不是在已知 winners 后追加
operator。当前主线结论仍是只有 4 条 Favorita diagnostic stable-hard，P2/P3 不打开。
