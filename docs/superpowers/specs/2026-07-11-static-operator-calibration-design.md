# Generator v2.1 Real-Data Operator Calibration

**Status:** Approved design amendment under the authorized static hard-task mining plan  
**Scope:** `recruit`, `bdg2`, and `rel_stack`; five base tasks per operator; 30 base candidates total

## 1. 目标与判断标准

这一轮不是追求“模板数量”，而是找到一批同时满足以下条件的 `gold-reliable` hard-task candidates：

- 问题必须体现真实的 relational-temporal reasoning，而不是把多表预先 flatten 成普通 tabular analysis；
- 每个 operator 至少使用三张 physical tables、两个 substantive joins，并包含显式的 temporal ordering、lag、window、event sequence 或 time-aligned hierarchy；
- context horizon 在 candidate search 前固定，不能围绕 gold winner 裁剪；
- agent-visible answer 只保留 3–5 个字段，完整中间计算进入 evaluator-only `gold_key`；
- Pandas 与 DuckDB 独立枚举完整 candidate relation，并对 `candidate_count`、winner、runner-up、margin、full answer 与 canonical relation hash 达成一致；
- 真实数据上必须存在至少五个可用 contexts；不能靠降低到单候选、单实体或脆弱 margin 来硬凑。

## 2. 被真实数据淘汰的设计

### Recruit `hpg_store_info` 不是 required table

`store_id_relation` 有 150 个有效映射，但 `hpg_store_info` 只覆盖其中 63 个。把它设为 required role 会丢弃 87 个合法 mapped stores 和 14,655 条 mapped HPG reservations。Cross-platform family 使用五个 roles：`visits`、`air_reserve`、`hpg_reserve`、`air_store`、`store_relation`；holiday family 额外使用 `calendar`。`calendar` 不进入 cross-platform metadata，因为该公式不使用 holiday 属性，不能把 validation dependency 冒充 semantic necessity。

### Store-level holiday lead-time 太稀疏

原设计要求单店 holiday date 至少 20 条预约，完整 visit baseline 后全局只剩 4 个候选，无法形成五个可信 contexts。替代方案改为先在 `genre × holiday_date` 做 pooled lead-time selection，再在 winning group 内选择 visit response store。

### BDG2 direction reversal 不足以成为 production family

Calendar-week 版本几乎只剩一个 Panther episode；daily-boundary 版本虽可计算，但 eligible relation 通常只有 2–4 行，相邻 candidates 共享 13/14 天观测，margin 与 hardness 都被 autocorrelation 污染。它保留为 exploratory operator，不进入 initial 30。

### rel-stack 两表 lifecycle 不满足 relational necessity

仅用 `posts + postHistory` 的 lifecycle 有 192 个 candidates，但第三张表只是装饰。加入严格位于 edit 与 answer 之间的 first question comment 后仍有 93 个 candidates，而且删除 51.6% 原 relation、在两个固定 contexts 改变 winner，因此 `comments` 是真实 temporal checkpoint。

## 3. Frozen Operator Set

### 3.1 `recruit_cross_platform_disagreement`

每个 context 的 question 固定一个 `air_genre_name`，event window 为 `2016-11-01..2017-04-22`，完整 materialized horizon 为 `2016-10-04..2017-04-22`。Bundle 保留该 horizon 内的 national source slice、distractor genres 与 unmapped HPG rows；不能先按 winning/eligible entities 裁剪。Reservation rows 只按 inclusive `visit_datetime::date` 截取，即使其 `reserve_datetime` 早于 horizon 也必须保留。

`store_id_relation` 必须在 air/hpg 两侧都是 one-to-one；重复 relation row 或 many-to-one mapping fail fast，但 unmapped HPG rows 合法。Exact duplicate bookings 不去重。对 `air_store_id × event_date × platform` 聚合 `reserve_visitors`。当前值相对前四个 same-weekday dates 的固定四项均值计算 fractional change；允许 baseline 中缺失 platform-day 贡献零，但要求每个平台至少出现在 3/4 lag dates 且四天 baseline reserved-visitors sum 至少 10。当前日每个平台至少两条 raw booking rows，actual visits 必须有 current 与全部四个 lag observations。

Candidate 要求 air/hpg reservation changes 异号，按 `abs(g_air-g_hpg)` 降序排名；最终再判断 actual visit change 的符号与哪个 platform 对齐。五个 genre contexts 的 candidate counts 为 15–43，winner margin 为 0.679–5.667。

Visible answer：`air_store_id`、`event_date`、`platform_gap`、`aligned_source`。

### 3.2 `recruit_holiday_genre_leadtime_cascade`

Context recipe 预先枚举连续两个 calendar months，并 materialize `[window_start-28d, window_end]`。Stage 1 candidate 为 `air_genre_name × holiday_date`：

1. `calendar.holiday_flg == 1`；
2. current pooled booking rows 至少 20，且每个平台至少 3；
3. baseline 只使用 `t-7,t-14,t-21,t-28`，pooled rows 至少 20，每个平台至少出现在三个 lag dates；
4. `lead_time_increase_days = median(current lead_days) - median(baseline lead_days) > 0`；
5. winning group/date 必须至少有三个 Stage-2-eligible stores。

Booking-level `lead_days` 精确定义为 `(visit_datetime-reserve_datetime).total_seconds()/86400`；fractional days 与 zero lead 合法，negative lead fail fast。Stage 2 universe 是 selected genre 中通过 relation 映射、且当日从任一 platform 至少贡献一条 reservation 的 stores；不要求单店同时出现两个 platforms。对这些 stores 计算 `current_visitors / mean(previous four same-weekday visitors) - 1`，要求 current 与四个 baseline visits 全部存在。按 uplift 降序、`air_store_id` 升序排名；只要求 best uplift 为正，runner 可以非正。

恰好五个固定 windows 通过：`2016-04..05`、`2016-11..12`、`2016-12..2017-01`、`2017-01..02`、`2017-02..03`。在上述 store-universe 定义下 Stage-1 candidate counts 为 `3,9,9,5,6`，Stage-1 margins 为 0.896–8.188 days；Stage-2 eligible stores 为 3–18。中间两个 overlapping contexts 共享 `Italian/French × 2017-01-02` episode，必须写入同一个 evaluator-only `semantic_episode_key`；可以保留为两个 base candidates，但 stable-hard portfolio 最多接收其中一个。

Visible answer：`air_genre_name`、`holiday_date`、`air_store_id`、`lead_time_increase_days`、`visit_uplift`。

### 3.3 `bdg2_post_shock_load_deviation`

每个 context 是单 site、Monday 00:00 开始的半开 84-day nominal-local horizon `[start,start+84d)`，恰好包含 2,016 个 electricity timestamps。Initial five contexts 固定为 `Panther@2016-11-14`、`Panther@2017-06-26`、`Wolf@2017-03-06`、`Fox@2017-09-11`、`Robin@2017-05-08`；`Fox@2017-04-24` 只进入 reserve inventory。

Materialized bundle 保留该 site 的全部 raw electricity meter columns 及原 header order、全部 site metadata rows、以及 horizon 内原始 weather rows；不能预先裁成 quality cohort。Weather missing row/null 必须原样保留供 oracle 判定 invalid week/day，不能插值或让 adapter 整体拒绝。

Fixed quality cohort 由两个 oracles 独立重算：finite count 至少 `1996/2016`；`zero_share=exact_zero_count/finite_count<=.01`；按 timestamp 排序后的 identical finite raw-float run 长度必须 `<168`，non-finite 会中断 run；`primaryspaceusage` non-null/non-empty。Raw meter universe 是 wide electricity header 中除 timestamp 外的 columns，并必须与 `metadata.electricity=="Yes"` rows 按 building ID exact bijection；missing/duplicate mapping fail fast。每个 raw meter 的 `sqm` 必须 finite 且 `>0`，否则 source/context invalid。Meter-count denominator 是全部 raw site meters；sqm denominator 是这些 raw site meters 的全部 sqm sum，即使某 meter 因 usage/load quality 未进入 cohort，其 sqm 仍保留在 denominator。Extra non-electric metadata rows不进入 denominator。两个 retention ratios 均按未 round 值要求 `>=.9`。Cohort 至少 30 meters。

Shock candidates 固定为 `[start+27d,end-4d]` inclusive；每个 candidate 要求 shock day 与 previous seven days 共 `8×24` finite temperatures。Shock day 最大化 daily mean temperature 相对前七天 daily-mean average 的绝对差；score 在 round-to-12 后相同则选择最早日期。三个 post-shock windows 是 shock 后第 1/2/3 个完整 calendar day，`lag_hours ∈ {0,24,48}`；每个 date 与其前 7/14/21/28 天的完整日均 load 比较。这样不存在旧 `{0,6,12,24,48}` 定义中的 window overlap。

每个 building/lag candidate 要求 post-shock day `24/24` non-null、至少 `23/24` positive；四个 baseline days 合计 `96/96` non-null、至少 `92/96` positive。Meter 的 84-day reference median 只使用 `24/24` non-null 且 positive-mean 的 complete days；每个 baseline-day mean 至少为该 median 的 50%。四个 baseline-day means 的 `CV = stddev_pop(values) / mean(values)`，要求不超过 `.25`。`baseline_mean` 是四个 complete daily means 的算术均值；`load_deviation_ratio=post_shock_mean/baseline_mean-1` 保留符号，但按 absolute ratio 排名。Identity 为 `(building_id,lag_hours)`，winner margin 为 top-two absolute ratios 之差。每个 lag 至少保留 `max(10, ceil(0.5 × cohort_size))` candidates，总 relation 至少 `ceil(0.6 × 3 × cohort_size)`，winner margin 至少 0.01。该 metric 只描述 temporal deviation，不作 causal-response claim。

Pandas 与 DuckDB 的 source parser/aggregate 在 frozen real losing rows 上观察到最大约 `1e-12` 的 IEEE-754 accumulation noise。为避免这些 anchors 出现 false oracle mismatch，lag gate/rank/winner-margin 仍使用 round-to-12 values；agent-visible `load_deviation_ratio` 与完整 relation digest 使用 frozen `1e-10` guard grid。Relation hash 覆盖 identity、post date、post/baseline means、CV、reference median、ratio 与 support counts；regression 证明选定的 observed-like `4e-12` perturbation hash-invariant，而 `2e-9` 变化会改变 hash。这不是对任意 decimal boundary 附近 perturbation 的 universal tolerance guarantee。该 exception 只适用于 lag relation，不改变 shape operator 的 `ndjson_fixed12_v1`。

Visible answer：`building_id`、`shock_date`、`lag_hours`、`load_deviation_ratio`。

### 3.4 `bdg2_temperature_matched_load_shape_divergence`

Initial five contexts 固定为 `Fox@2017-06-26`、`Peacock@2017-10-02`、`Robin@2017-02-13`、`Robin@2017-07-10`、`Panther@2017-08-07`，全部使用相同的 half-open 84-day convention。把 context 从 start 切为十二个 context-aligned、非重叠 seven-day blocks。只比较 mean-temperature difference 不超过 1°C 的 unordered week pairs，并 canonicalize 为 `week_a_start < week_b_start`。按 nominal-local `hour_of_week=0..167` 构造 site 与 `primaryspaceusage` group 的 normalized load-shape profile：

```text
intensity_w(h) = sum(load_b,h) / sum(sqm_b)
profile_w(h)   = intensity_w(h) / sum_h intensity_w(h)
site_tv        = 0.5 * sum_h abs(site_profile_a(h) - site_profile_b(h))
group_tv       = 0.5 * sum_h abs(group_profile_a(h) - group_profile_b(h))
excess_tv      = group_tv - site_tv
```

Group support 在 fixed cohort 上一次性计算，要求至少三个 meters 且覆盖 cohort sqm 的 5%。一个 week 只有在每个 cohort meter 均有 `168/168` non-null load、positive weekly total，且 weather 有 `168/168` temperatures 时才有效，因此 profile denominator 始终使用完整 cohort sqm，不存在 observed-sqm 漂移。`>=5` temperature-matched pairs 是 shape gates 前的 distinct week-pair count；`candidate_count>=10` 是应用 `site_tv<=.15`、`group_tv>=.03`、`excess_tv>=.015` 后的 relation rows。Identity 为 `(week_a_start,week_b_start,primaryspaceusage)`；排序为 `excess_tv DESC, group_tv DESC, week_a_start ASC, week_b_start ASC, primaryspaceusage ASC`，margin 只比较 top-two `excess_tv`，要求至少 `.001`。Broad scan 有 70 个 admitted contexts，initial five 覆盖四个 sites 与五个 distinct winner episodes。

BDG2 relation hash 冻结为已用于 real-data anchors 的 `ndjson_fixed12_v1`。Rows 按 `(week_a_start,week_b_start,primaryspaceusage)` 升序，每行只包含 `excess_tv`、`group_meter_count`、`group_sqm_share`、`group_tv`、`primaryspaceusage`、`site_tv`、`temperature_diff`、`week_a_start`、`week_b_start`。五个 derived numerics 使用 `f"{value:.12f}"` 作为保留 trailing zeros 的 JSON strings；`group_meter_count` 是 JSON integer，日期是 `YYYY-MM-DD` strings。舍入顺序固定为先分别 round `temperature_diff/site_tv/group_tv/group_sqm_share`，再用已 round 的 `group_tv-site_tv` round 得到 `excess_tv`。每行执行 `json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=False)`，以单个 `\n` 连接且无 trailing newline，再对 UTF-8 bytes 做 SHA256。Pandas/DuckDB 可共享该纯 serializer，但不能共享 cohort、candidate construction 或 ranking。Golden regression 至少固定 `Fox@2017-06-26 -> 3dc056c607faf02e944dc5aa9237f52357bb4eb5687f09c2cb3c42952921f0b2`，expected digest 不能由 test runtime 生成。

Visible answer：`site_id`、`week_a_start`、`week_b_start`、`primaryspaceusage`、`excess_tv`。

### 3.5 `rel_stack_ordered_lifecycle`

使用 `posts`、`postHistory`、`comments`，只投影 IDs、types、timestamps 与 `ParentId`。严格 event chain 为：

```text
question creation
< first edit after creation, type in {4,5,6}
< first question comment after that edit
< first valid answer
< first close, type 10
< first reopen, type 11
< creation + 30 days
```

所有事件由两个 oracles 分别过滤为 strictly after question creation；真实 source 中 31 个 strictly-pre-creation answers 与 224 个 equal-creation answers 都必须排除，adapter 仍要按 entity scope 保留它们作为 anomalies。`first edit`、`first valid answer`、`first close`、`first reopen` 都是过滤后相对 question creation 的 global first event；`first question comment after edit` 是严格晚于已选 first edit 的 first comment。各 first event 按 `(CreationDate,Id)` 选取，再检查 strict chain；不能跳过一个顺序不合格的 earlier answer/close/reopen 去选 later event。按 reopen elapsed hours 降序、question ID 升序排名。

五个预先固定且不重叠的 half-open contexts 为 `[2014-01-01,2016-01-01)`、`[2016-01-01,2018-01-01)`、`[2018-01-01,2020-01-01)`、`[2020-01-01,2022-01-01)`、`[2022-01-01,2023-08-04)`；candidate counts 为 12–23，margins 为 11.106–340.467 hours。最后一个 cutoff 保证完整 30-day follow-up。所有 global-first event 必须先按 question creation 做合法性过滤并选择，再检查完整 chain；不能跳过一个 earlier out-of-order event 去使用 later event。

Visible answer：`question_id`、`first_answer_at`、`reopened_at`、`elapsed_hours`。

### 3.6 `rel_stack_competing_outcome`

使用 `posts`、`postHistory`、`comments`、`votes`。Question cohort 按 creation month 定义，并且只有 snapshot 中具备完整 30-day observation horizon 的 questions 才进入。First valid answer 与 first close 只在严格区间 `(creation, creation+30d)` 内搜索；更晚事件视为 absent，ties 与 neither 排除，因此 `hours_to_outcome < 720`。Stage 1 在固定 year context 中选择 `answer_before_close` share 变化最大的 adjacent month pair。

Stage 1 normalized relation 保留每一个两个月均至少 200 个 resolved questions 的 support-valid adjacent pair，并先在这个完整 relation 上排名；只有排完后才检查 winner 的 `abs_share_delta>=.01`，不能预先删除任何 losing row。Winner 与 full support-valid relation runner 的 absolute-delta margin 至少 `.0025`。Stage-1 identity 为 `(earlier_month,selected_month)`，其中 `selected_month` 是 later month；按 `abs_share_delta DESC,selected_month ASC` 排名。Stage 2 为每个 Stage-1 later month 构造并 hash 一个 group，即使该 group 为空；最终 winning-month questions 还必须满足以下 engagement gates：

- 至少一个 left-closed exact `[creation, creation+48h)` question comment；
- 至少一个 `VoteTypeId in {2,3}` 且 vote date 为 creation date 或 next calendar date。

Vote timestamps 只有 date precision；type 2/3 vote 不额外要求 timestamp 严格晚于 creation，因此该指标必须叫 `two-calendar-day vote proxy`，不能声称 exact 48 hours。Stage 2 至少 250 个 candidates，按 `hours_to_outcome DESC, question_id ASC` 选择，winner margin 至少 8 hours。五个 years 为 2014、2016、2017、2018、2021；strict Stage-2 candidates 为 276–439，margins 为 8.439–101.405 hours。Combined hash payload 固定为 `{"stage1":[...],"stage2_by_stage1":[{"stage1_key":"YYYY-MM","rows":[...]}]}`，并覆盖所有 Stage-1 rows。

Visible answer：`selected_month`、`question_id`、`outcome`、`hours_to_outcome`。

## 4. Gold Reliability Contract

每个 operator 的 Pandas 与 DuckDB 实现必须从 materialized source-shaped tables 独立完成以下步骤：

1. 应用完全相同但分别实现的 data-quality 与 temporal-validity filters；
2. 枚举完整 Stage-1/Stage-2 candidate relations；
3. 使用显式 stable tie-breaks；
4. 所有 derived numerics 先 round 到 12 decimals 再 gate 与 rank；timestamps 使用 ISO strings，relation rows 不含 null/non-finite。Hash 默认使用 round-to-12，唯一 exception 是 §3.3 明确冻结的 BDG2 lag `1e-10` guard grid；
5. Single-stage payload 为 identity-sorted rows；multi-stage payload 固定为 `{"stage1": [...], "stage2_by_stage1": [{"stage1_key": ..., "rows": [...]}]}`，并覆盖每个 Stage-1 candidate 的 Stage-2 relation，而非只覆盖 final winner；
6. 比较 full answer 中的 visible fields 与 hidden stage counts/winners/runners/margins/support；
7. 对 top-level `candidate_count`、winner、runner-up、margin 与 relation hash exact agreement。Multi-stage operators 的 top-level fields 明确属于 Stage 1，Stage 2 summaries 全部放入 dual-verified `full_answer`，artifact checkpoints 只能从该 full answer 派生。

`candidate_relation_sha256` 必须覆盖所有影响 data-dependent path 的 stage relations；不能只 hash 最终 winner。BDG2 使用 frozen `ndjson_fixed12_v1` relation serializer；nested cascades 使用上面的 fixed JSON payload。所有 anomaly cleaning、candidate exclusions、support counts、stage winners 与 margins 都写入 evaluator-only checkpoints。Artifact builder 不再信任独立 caller-supplied checkpoint values：它必须按 `metadata.checkpoint_names` 直接从已通过 dual-oracle comparison 的 `OracleRun.full_answer` 派生，或 exact-validate caller input 与这些 fields 相等；缺失或不一致立即拒绝。

## 5. 实现顺序

1. Recruit adapter + 两个 operators，先用 source-shaped fixtures 完成 RED/GREEN，再跑真实五 contexts dual-oracle；
2. BDG2 adapter + 两个 operators，保留 nominal-local/DST 规则与 anti-sentinel cohort；
3. rel-stack adapter + 两个 operators，冻结 pre-creation anomaly filters 与 vote precision wording；
4. generic 30-candidate pipeline、metamorphic validation、human audit；
5. one-pass baseline，只把 runner-valid reasoning failures 送入三次 stable-hard repeats。

这份 amendment 替代原 plan 中稀疏 holiday-store、BDG2 direction-reversal 和 two-table lifecycle 的语义；其余 baseline/intervention boundary、output contract 与 stable-hard admission rule 不变。
