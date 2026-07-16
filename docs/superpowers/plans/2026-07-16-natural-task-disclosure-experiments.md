# Generator v3 自然题面与灵活评分实验方案

## 1. 目标

当前 Generator v3 已能把同一份 verified `TaskProgramIR` 渲染成多种题面，但现有
`T_expanded`、`T_compact` 和 `T_semantic_explicit` 都披露完整执行计划；
`S_semantic_compact` 只隐藏 dependency order，仍披露所有 gold-critical join、filter、
successor、ranking 和 tie-break 约束。因此它测的是
`constraint-to-plan induction`，还不是 autonomous business analysis。

下一阶段需要分开回答三个问题：

1. 少披露执行流程，是否会产生 runner-valid reasoning hardness？
2. 让强出题模型探索真实公开数据，是否能提出更多可执行且多样的 temporal programs？
3. 当题目允许多个合理分析口径时，Hybrid Evaluator 能否公平、稳定地判断答案？

这三个问题必须按顺序做小样，避免同时改变 generator、question 和 evaluator 后无法归因。

## 2. 总体实验结构

同一份 verified episode 保持 input、context、gold、scorer 和 output schema 不变，只改变
Agent-visible `question`：

| Arm | Agent-visible information | 解释 |
| --- | --- | --- |
| `P0_full_plan` | 完整、自然语言化的执行计划 | specification-execution control |
| `P0_5_constraints` | 完整约束，但不按 dependency order 展开 | constraint-to-plan induction diagnostic |
| `P1_business_contract` | 自然业务目标、最小 data catalog 和必要 metric contract | 主要 temporal planning track |
| `P2_intent_only` | 业务目标和数据说明，允许自行选择合理口径 | exploratory autonomous analysis track |

`P0_full_plan` 可由当前 `T_semantic_explicit` 承担；`P0_5_constraints` 使用当前
`S_semantic_compact`。`P1_business_contract` 需要新增 deterministic renderer。
`P2_intent_only` 只有在 Hybrid Evaluator 校准通过后才可进入正式评分。

## 3. 实验一：6 题 × 3 disclosure arms 快速验证

### 3.1 样本

从现有 12 条 Recruit renderer-complete engineering pool 中，每个 distinct program
选择一条，共 6 条：

- `public_mtts:v3exp:00b12667bc0ae3dfc3106005`
- `public_mtts:v3exp:25225f472179413fab56e893`
- `public_mtts:v3exp:6cbef0c78fe84002116bcdac`
- `public_mtts:v3exp:84aceadc0d81c467fa8bd182`
- `public_mtts:v3exp:91e55afdbe3a1a329f3d69c4`
- `public_mtts:v3exp:a5abd50f14ad0363b950e77c`

Source artifact：

`/private/tmp/public_mtts_v3_renderer_complete12_four_arm_20260716`

该 artifact 当前包含 12/12 `T_expanded`、`T_compact`、`T_semantic_explicit`、
`S_semantic_compact` paired tasks，且 `paired_gold_parity=true`。它仍是 engineering pool，
不是 formal gold-valid 或 stable-hard pool。

### 3.2 `P1_business_contract` 披露边界

必须保留：

- 自然业务目标；
- 最小 data catalog：每张表的业务实体、时间字段和必要 grain；
- gold 唯一性所需的 metric semantics、时间边界、eligibility 和 decision target；
- 3–5 个最终输出字段及简单 raw JSON contract。

不得披露：

- operator name、node ID 或完整 DAG；
- join 顺序、中间 relation 或 stage 划分；
- 逐步 successor pipeline；
- 代码结构和 checkpoint provenance；
- 将完整 plan 换词后按原 dependency order 重述。

若一个 program 无法在不披露完整执行计划的情况下保持唯一语义，renderer 必须
fail closed，并把原因写入 evaluator-only rejection artifact，不能临时补充伪代码。

### 3.3 Paired integrity

三臂除 `question` 和 evaluator-only render provenance 外必须 byte-equivalent：

- 相同 opaque `task_id` / `paired_episode_id`；
- 相同 input files、context、expected output schema；
- 相同 `gold_answer`、`gold_program`、validation 和 scorer；
- manifest 记录 question hashes、task variant hashes、题面字符数和
  `paired_gold_parity`；
- 每个 arm 使用独立 output directory 和 `run_id`。

### 3.4 快速 baseline

使用同一个 no-skill Agent/model/provider/config：

- `6 tasks × 3 arms = 18 attempts`；
- 第一轮每个 pair 只跑一次；
- timeout、runner、provider、JSON/schema 和 reasoning error 分开统计；
- 暂不做三次 stable-hard admission；
- 不把 engineering smoke 结果写成正式 benchmark headline。

### 3.5 Go / no-go

进入扩大实验需同时满足：

- 6 条中至少 4 条 `P1_business_contract` runner-valid；
- 至少 3 个 pair 出现 `P0_full_plan=pass` 且
  `P1_business_contract=runner-valid wrong`；
- P1 的有效失败主要来自 join、temporal anchor、scope、aggregation 或 ranking，
  而不是 formatting/runner；
- 所有 18 个 task variants 保持 paired gold parity。

结果解释：

- `P0 pass / P1 wrong`：Agent 会执行 specification，但不会自主恢复 temporal plan；
- `P0_5 pass / P1 wrong`：难点主要是业务目标到计算计划，而非 dependency ordering；
- 三臂全 pass：任务对当前模型偏简单；
- 三臂全错：执行难度已经饱和，无法隔离 planning effect；
- P1 主要 invalid：先修 task contract/runner，不能标 reasoning-hard。

## 4. 实验二：Generator v3.1 data-grounded proposer

实验一出现 planning signal 后，再让 `gpt-5.6-sol medium` 通过只读 DuckDB/data-profile
工具探索公开数据。Proposer 可查看 schema、样例行、coverage、join rates、candidate
counts、successor availability、quantiles 和 tie counts，并迭代 `TaskProgramIR`。

Gold 仍由 independent Pandas/DuckDB executors、metamorphic checks、source necessity 和
ranking uniqueness 共同确认；LLM 看到或猜到的答案不构成 gold evidence。

先在 Recruit 生成 20 个 proposals，目标保留 6–10 个 verified programs。每个候选要求：

- 至少 3 个真正 necessary roles；
- 至少 2 次 temporal anchor change；
- intermediate selection 会改变后续 anchor 或 scope；
- 不只是已有 template 更换 entity/window；
- dual backend、metamorphic、necessity 和 total-order checks 全部通过。

## 5. 实验三：`P2_intent_only` 与 Hybrid Evaluator pilot

只在实验一成立后，从同一批任务生成 `P2_intent_only`。Agent 返回轻量的
`method`、`conclusion` 和 `evidence`。评分遵循：

1. LLM judge 判断方法是否符合业务目标、是否有 temporal leakage；
2. method normalizer 将方法映射到 parameterized Oracle config；
3. deterministic Oracle 检查 winner、数字和 evidence；
4. LLM 不得 override deterministic numeric mismatch；
5. 无法映射但可能合理的方法标记 `needs_adjudication`，不自动 pass。

先收集约 30–40 个 answers，并由 blind human labels 校准。Go 条件：

- Hybrid 与 human verdict 一致率至少 85%；
- 同一回答重复 judge 的 verdict 一致率至少 90%；
- deterministic numeric error 拦截率 100%；
- 能接受预先定义的合理 alternative methods；
- 不出现明显 verbosity/model-identity bias。

校准通过前，`P2_intent_only` 只报告 exploratory component scores，不进入 strict
headline score。

## 6. 实验四：扩大 stable-hard mining

前述小样通过后，扩展到 Recruit、Walmart、M5、Favorita 和至少一个 held-out dataset：

- 生成 30–50 条 gold-reliable candidates；
- 主要使用 `P1_business_contract`，保留 paired `P0_full_plan` control；
- 每题先跑一次 no-skill baseline；
- 仅把 runner-valid reasoning errors 进入三次 stable-hard admission；
- 目标保留 12–20 条 stable-hard tasks；
- 覆盖至少 3 个数据集、4 种 temporal mechanisms 和多种 failure types。

论文报告应同时保留 strict success 和 component failures，重点分析
`P0_full_plan → P0_5_constraints → P1_business_contract` 的 disclosure/planning gap；
`P2_intent_only` 在 evaluator 校准完成前不作为 headline。

