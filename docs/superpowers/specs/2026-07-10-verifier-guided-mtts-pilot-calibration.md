# Generator v2 / v2.1 Pilot Calibration Note

## v2.1 Current Status — 2026-07-11

Generator v2.1 的 code/gold validity path 已跑通，但预注册的 8-task global
stable-hard gate 仍是 **NO-GO**，不能进入 P2 locked split 或 P3 headline skill
experiment。完成 single-store recovery 诊断时的历史 candidate 是：

- root: `/private/tmp/public_mtts_v21_candidate_20260711_i`
- output tree: `6383aa86bd840e9562e220b35e6efb5460bb85632260580ae1b0810ce9f60914`
- generation manifest identity:
  `ff2eafbf413a90be8826b97bc27d0ecf9865586ae5fb2772775b5db02d101a16`
- automated checks: 8 base、16 variants、8/8 base dual oracle、16/16
  variant dual oracle/metamorphic、28 missing-table checks、28 semantic role
  counterfactual checks、64 scorer mutations rejected、0 leakage finding
- human review: `pending`；`headline_eligible=false`

### Latest Olist delay candidate

为了排除 binary late-share 与 exact-tie 对旧 Olist family 的影响，又实现了
`olist_delivery_delay_review_cascade`。它在 2017 六个固定 2-month blocks 上以
item-value-weighted mean delivery delay 的 median adjacent change 选择 scope，
再在 selected scope 的 2018 真正相邻月份中选择最大 signed weighted-delay
increase，同时输出 weighted review-score change。Agent-visible answer 仍只有 5 个
flat fields。

- final candidate: `/private/tmp/public_mtts_v21_candidate_20260711_p`
- output tree:
  `e6664835bfc640424c0d40c8307a69271e5c558826061e80b8034e2d0b38bf8f`
- manifest identity:
  `2da7c079df520a93796b522878a35bfc1326746b5dfdd1ddd4881d8eb284fb92`
- shape: 3 Olist delay + 4 unchanged Favorita；7 base + 14 variants
- automated checks: 7/7 base dual oracle、14/14 variant dual oracle/metamorphic、
  40 missing-table checks、40 semantic role counterfactual checks、56 scorer
  mutations rejected、0 leakage finding
- selected Olist contexts: `SP`、`RS`、`RJ`；`MG` 因无 eligible result 被拒绝
- Olist metadata: `required_join_count=7`，其中 `substantive_join_count=6`、
  `label_join_count=1`；`scanned_window_count=14` 拆为 6 blocks + 8 months
- baseline candidate: `/private/tmp/public_mtts_v21_candidate_20260711_n`
- Olist baseline: `/private/tmp/public_mtts_v21_n_delay_baseline_r1`
- Olist result: `3/3 runner-valid`、`3/3 strict pass`

三条 Olist task 分别有 23/2/10 个 Stage 1 candidates、7 个 Stage 2 adjacent
pairs，Stage 1 winner margin 为 0.349/4.542/3.706 days。即使 SP task 扫描 319
个 entity scopes，Agent 仍得到 exact answer。该 family 因此是
gold-reliable、valid-but-easy 的 negative control，不进入 stable-hard set，也不做
更多 repeats。Final `p` 与 baseline `n` 的三条 visible gold 完全一致；task ids 的
变化只来自题面消歧、checkpoint support 与 join/window metadata hardening。

### Three-repeat admission evidence

| family | tasks | no-skill result | runner validity | decision |
|---|---:|---|---|---|
| original M5 department→price cascade | 4 | r1 `3/4 pass`; r2 `4/4 pass` | `8/8 ok` | valid-but-easy，淘汰 |
| Favorita promotion→transaction cascade | 4 | 每题 `0/3 pass` | `2/3`, `3/3`, `2/3`, `2/3` | formal stable-hard，但 failure 很窄 |

Favorita 的 9 个 runner-valid non-pass 全部是 deterministic
`temporal_window_mismatch`；selection、numeric、parse、schema 均通过。它证明了
一个稳定的 temporal checkpoint failure，但 Agent 的 trajectory 已经正确找到
campaign、selected family、winning block、`sales_delta` 和 driver，只在 final
`current_window` grounding 上出错。因此这 4 条保留为 diagnostic stable-hard，
不能单独支撑“全面 multi-step reasoning hard”的论文主张。

旧 candidate `/private/tmp/public_mtts_v21_candidate_20260711_e` 上的 Favorita
agent/gold rows 与最终 candidate i 逐字节 canonical payload 相同，task ids 也相同；
其三轮 manifest-bound results 位于：

- `/private/tmp/public_mtts_v21_baseline_r1`
- `/private/tmp/public_mtts_v21_baseline_r2`
- `/private/tmp/public_mtts_v21_baseline_r3`

### M5 recovery revision and negative result

为避免继续堆 fixed windows，M5 Stage 2 被改为 data-dependent recovery cascade：
price event 需要完整 baseline 与 28-day eligibility horizon；`recovery_date` 是
首个 trailing-7 mean 回到 baseline 的 crossing；最终 effect 使用从 event 到
recovery 的动态 cumulative horizon 和 stable-price controls。最终 answer 仍只有
5 个 flat fields。

真实 baseline trajectory 发现过两个 oracle-question boundary gap：

1. oracle 要求完整观察 event..event+27，但题面最初没有明确“提前 recovery 仍需
   完整 28-day eligibility horizon”；
2. oracle 要求 baseline week 也完全位于 Stage 2，但题面最初可能被理解为
   Stage 2 首日 event 可以向前读取 baseline。

这两轮结果全部作废，没有计入 hardness。修复后的 contract 有回归测试、重新
hash，并再次通过 dual oracle/metamorphic gates。

随后扫描全部 10 个 M5 stores：7 个通过 oracle/difficulty gate，3 个因候选不足
被拒绝。7 个可行 contexts 的 no-skill mining 得到 5 个 exact pass、1 个
parse-only failure、1 个 timeout；没有确认到 runner-valid selection/numeric/
temporal reasoning failure。Artifacts：

- `/private/tmp/public_mtts_v21_m5_mining7_20260711`
- `/private/tmp/public_mtts_v21_recovery_i_baseline_r1`
- `/private/tmp/public_mtts_v21_recovery_i_baseline_r2`
- `/private/tmp/public_mtts_v21_m5_mining_new_r1`

### v2.1 conclusion

正式 8-task admission evidence 中仍只有 `4/8` tasks 满足形式 stable-hard，低于
预注册的 `6/8`；M5 recovery 与 Olist delay 又共同说明“更多 temporal operators +
更长 question”仍可被 coding Agent 编译成一个正确脚本。下一轮不应继续手工叠
同类 operator，而应把 generator 明确拆为：

1. validity-first candidate generation（dual oracle + metamorphic + necessity）；
2. broad context/recipe candidate pool；
3. one-repeat empirical failure mining；
4. 只对 runner-valid selection/numeric/temporal near-miss 做 3-repeat admission；
5. timeout、parse-only 和隐含 contract 条件一律不作为 hard evidence。

也就是说，v2.1 已找到 4 条可复现 diagnostic hard tasks，并验证了可靠 gold
pipeline；但“足够多、足够多样的 high-quality stable-hard set”尚未完成。

### Multi-store M5 follow-up

为检验“单 store scope 太小”这一解释，M5 Stage 1 又被扩展为跨
`store × department` selection。四个 contexts 分别覆盖 CA、TX、WI 和全部 10
stores；最大 task 扫描 30,490 个 `store×item` entities、70 个 Stage 1
candidates，bundle 21.5MB。Stage 2 仍只在 data-selected store-department 内运行。

- candidate: `/private/tmp/public_mtts_v21_candidate_20260711_j`
- output tree: `bacb83523a769f9df3ccd729f243c42576055fe8b20bb187df23d744c098f9fe`
- manifest identity:
  `ea84b344bc24d4893036e80ca84240ed9c4c009f544e6e7af9419d040436ce65`
- baseline: `/private/tmp/public_mtts_v21_multistore_j_baseline_r1`
- strict result: `4/4 pass`；runner-valid `4/4`

最大 ALL-stores task 151s exact pass，TX task 567s exact pass。结论是扩大数据量和
entity search scope 仍未产生 reasoning failure；该 M5 recipe line 到此停止，不再
用更多 repeats 或相似 operator 堆叠消耗预算。

## v2.0 Status

本次 calibration 的结论是：P0 validity foundation 与 P1 automated gold checks 可继续保留，但当前四个 Generator v2 families **未通过 difficulty gate**。因此不能扩大到正式 20×3 headline run，也不能进入 P2 locked test 或 P3 skill ablation。

当前结果只用于 diagnostic calibration。20 条 pilot 尚未完成真实 reviewer 的 `human_audit_checklist.csv`，其 `reporting.headline_eligible=false`。

## Protocol

- model: `deepseek-v4-flash`
- provider: `volcengine`
- reasoning mode: `none`
- intervention: `baseline` / no skill
- input: `/private/tmp/public_mtts_v2_pilot_final_20260710_e`
- runner: isolated per-task workspace/session, manifest-bound results
- scorer: deterministic component evaluator
- sample: 每个 family 一条高 candidate-count task；其中 transaction task 做 3 repeats
- sandbox 内的一次 `Connection error` 是 network failure，未计入 difficulty sample；同一 task 在联网执行环境 runner-valid

## Results

| probe | task | duration | tool calls | strict | failure |
|---|---|---:|---:|---|---|
| transaction r1 | `f16629...` | 173.82s | 22 | pass | none |
| transaction r2 | `f16629...` | 119.09s | 15 | fail | `temporal_window_mismatch` |
| transaction r3 | `f16629...` | 112.47s | 13 | pass | none |
| M5 revenue | `d6c1fb...` | 210.16s | 35 | pass | none |
| M5 price-control | `e71153...` | 94.10s | 12 | pass | none |
| Favorita promotion | `d42376...` | 116.25s | 19 | pass | none |

`transaction r1` 的 result 由旧 evaluator hash 绑定；修复 official subset evaluation 后只能作为 `unmanifested_auxiliary` 重新诊断。它的 final answer 与 gold 完全一致。其余 5 条均为修复后的 manifest-bound official scores。

Observed strict pass：

- post-fix official sample: `4/5 = 80%`
- including the diagnostic pre-fix repeat: `5/6 = 83.3%`
- transaction stable-hard check: `2/3 pass`，不满足 `pass_count <= 1/3`
- runner-valid: `6/6`
- parse/schema failures: `0/6`
- observed reasoning failure: `1 temporal / 6`

Artifacts:

- `/private/tmp/public_mtts_v2_family_probe_r1`
- `/private/tmp/public_mtts_v2_calibration_probe_postfix`
- `/private/tmp/public_mtts_v2_transaction_probe_r3`
- diagnostic pre-fix repeat: `/private/tmp/public_mtts_v2_calibration_probe_external`

## What The Probe Shows

1. **大表与长轨迹不等于 hard reasoning。** Tasks 触发了 12–35 次 tool calls，但 Agent 仍能把显式算法翻译成单个 Python workflow。
2. **Compact final answer 是正确方向。** 所有 runner-valid outputs 都通过 parse/schema；失败来自 temporal reasoning，而不是 JSON ceremony。
3. **当前 operator depth 是静态计数，不代表 latent dependency depth。** 多个 joins、groupby、window 与 argmax 可以在一个 flat script 中一次完成。
4. **candidate count 不是可靠难度 proxy。** 26、77 甚至 promotion 的 20 个 eligible candidates 都没有阻止正确求解。
5. **hidden checkpoints 目前只分解 gold，不约束或观测真实 trajectory。** 它们能定位 verifier failure，但不能单独让题变难。
6. **transaction family 最接近目标。** 它产生了真实 temporal near-miss，但 2/3 pass 仍不足以作为 stable-hard task。

## Generator v2.1 Design Options

### A. Data-Dependent Selection Cascades (recommended)

把一个 task 编译成 3–4 个有序、data-dependent stages：上一步选出的 entity/window 才能定义下一步的 candidate relation。例如先按 revenue regime 选择 department，再只在该 department 中寻找 price event，最后用 matched controls 计算 adjusted effect。最终仍只返回 3–5 个 compact fields。

优点：难度来自 latent dependency 与 branching search；每个 checkpoint 都可执行；Pandas/DuckDB 可从同一 declarative spec 独立编译。缺点：oracle implementation 和 question-equivalence audit 更复杂。

### B. Cross-Family Composition

将现有两个 validated primitives 串联，例如先选 promotion campaign，再对选中 `store × family` 做 transaction/Shapley attribution；或先选 M5 revenue reversal，再在 selected department 内做 same-store price-control。

优点：复用当前已验证 semantics，天然增加 required tables/joins。缺点：如果只是把两个答案拼起来，Agent 仍可能生成一个 flat SQL；需要确保 stage 2 的 search domain 真正依赖 stage 1 winner。

### C. Robust/Adversarial Winner Search

要求 winner 同时满足多个 shifted windows、matched-control stability 或 leave-one-period-out consistency，再按 worst-case margin / rank reversal 选择 final entity。

优点：增加 branching、verification 与 near-tie sensitivity。缺点：容易把难度变成数值脆弱性；必须用 margin floor、tie policy 和 metamorphic tests 控制 validity。

推荐采用 **A 为主、少量 C 作为 robustness layer**。B 可以作为后续 compositional split，但不应只机械拼接两个现有 family。

## Proposed v2.1 Admission Gate

先生成 8 条 candidate tasks（2 个 cascaded families × 4），不直接重做 20 条：

- dual-oracle full candidate search `8/8`
- metamorphic relations `16/16`
- real human audit `8/8`
- no-skill 3 repeats：每题 runner-valid 至少 `2/3`
- 至少 `6/8` tasks 的 strict `pass_count <= 1/3`
- parse/schema pass 至少 `90%`
- reasoning failures 占 non-pass 至少 `80%`
- timeout/OOM/provider failures 不计入 hard；某 family 不得依靠单一 contract failure 获得低分
- tool calls、tokens、trajectory length 记录为 behavior metrics，不作为 admission gate

只有 8-task probe 通过后，才扩为新的 20-task audited pilot，并重新评估 P2/P3 gate。

## Evaluator Integration Finding

真实 one-task run 暴露了 official evaluator 的 slice bug：manifest 已绑定单题 slice，但 evaluator 仍拿完整 `agent_tasks` / `gold_key` 与单条 result exact join。修复后 official path 会先按 manifest `selected_task_ids` 投影 agent/gold rows，再执行 exact join；回归测试覆盖 full artifacts + subset manifest 的调用方式。

## Olist pivot and ambiguity-controlled result

M5 multi-store 仍被正确求解后，v2.1 主 probe 改为 Olist + Favorita。Olist family
使用 8 tables、7 required joins、9-step operator DAG：Stage 1 在 2017 的六个
2-month blocks 上选择 seller-state/category，Stage 2 只在 selected scope 的
2018 months 中做 proportional payment allocation、late-share selection 与 weighted
review gap。Lateness 按 calendar date 判断；payment/review 先回到 order grain。

Candidate `k` 的 automated checks 全过，首轮 official score 是 `0/8`；但其中 3
条 Olist 轨迹已算对 winner、month 和 review gap，只把 `_pp` 输出成 0–1 fraction。
因为旧题面没有显式写 `100 × ratio`，这些 failures 被撤销为 contract ambiguity，
没有用来声称 hardness。

Candidate `l` 显式冻结 Stage 1/2 percentage-point formulas 后再次通过 8 base + 16
variants 的 automated gate：

- candidate: `/private/tmp/public_mtts_v21_candidate_20260711_l`
- output tree: `e48a06f6a9cf120191421a65c83970044df51539251b7580be21786c03cb3376`
- Olist run: `/private/tmp/public_mtts_v21_l_olist_baseline_r1`
- Olist result: `4/4 runner-valid`, `3/4 strict pass`
- RS failure: gold `SP/furniture_decor`，observed `SP/health_beauty`；两者 Stage 1
  median 都为 0，差异来自 lexical tie-break，因此不作 high-quality hard evidence。

Favorita 4 tasks 与旧 candidate 的 task identity/question/gold 完全一致；合并四批
manifest-bound runs 后，runner-valid strict failures 分别为 `3/4, 4/4, 2/4,
3/4`，均满足预注册的 `>=2/3 runner-valid`、`pass_count<=1/3` formal gate，但
共同弱点仍是 failure 过度集中在 temporal window grounding。当前 global 仍为
`4/8`，所以 P2/P3 继续关闭。

## Olist delay and cohort-DID stop decision

Final candidate `p` 的 delay family 修复了两个 validity 细节：题面显式声明只有六个
Stage 1 blocks 全部满足 order/value thresholds 的 scope 才 eligible；Pandas 与
DuckDB 都拒绝 non-numeric/non-finite non-null `review_score`。这些是 contract/oracle
hardening，不改变 `3/3 strict pass` 的 difficulty 结论。

随后对三个 selected scope/month pairs 做了 payment-installment cohort DID
feasibility audit。定义 `non_multi = payment_installments <= 1`、`multi >= 2`，按
`order × bucket` 聚合并用 allocated payment 加权。Gold 可以 deterministic
计算，但 cell support 不足：

- 只有使用 `orders >= 3`、`reviewed >= 3`、`allocated_payment >= 400`，三条任务的
  previous/current × multi/non_multi 四个 cells 才全部通过；
- 使用仍偏宽松但更可信的 `orders >= 5`、`reviewed >= 5`、
  `allocated_payment >= 500`，只剩 RS 通过；
- SP 两个 multi cells 都只有 4 orders，RJ current-multi 只有 3 orders，最大单笔
  payment weight 分别接近 48.3% 与 50.9%；RS 的 delay DID 在 leave-one-order-out
  下还会翻转符号。

因此不把 DID 直接接到当前 winner pairs 作为 Stage 3。若未来重启该 recipe，必须
从 pair selection 起施加四-cell support、最大单笔权重与 mutually-exclusive cohort
约束，再独立生成候选；不能先固定现有 winners 后用低 threshold 勉强补复杂度。
