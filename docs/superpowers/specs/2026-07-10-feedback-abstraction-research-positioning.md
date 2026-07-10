# Feedback Abstraction For Transferable Temporal Skills: Research Positioning

**Status:** Reserve research memo. Generator v2.1 的 stable-hard task discovery 是当前唯一主线；本文档不授权启动 skill induction、locked test 或新增 benchmark run。

## Executive Positioning

当前不能把以下命题作为论文 novelty：

- 复杂 Agent task 的失败不应只压缩成 binary pass/fail；
- 从 success/failure trajectories 自动归纳 reusable skills；
- 使用 verifier feedback、step-level attribution 或 re-execution 改进 skill；
- 证明 skill 可以跨 task、model 或 domain transfer。

这些方向已经分别被 [ExpeL](https://arxiv.org/abs/2308.10144)、[Agent Workflow Memory](https://arxiv.org/abs/2409.07429)、[SkillGen](https://arxiv.org/abs/2605.10999)、[Trace2Skill-EDA](https://arxiv.org/abs/2605.21810)、[Trace2Skill](https://arxiv.org/abs/2603.25158)、[SkillAdaptor](https://arxiv.org/abs/2606.01311) 和 [SkillRevise](https://arxiv.org/abs/2606.01139) 占据。`Failure Contract` 只是命名，不能单独构成方法贡献；[ContractBench](https://arxiv.org/abs/2605.17281) 也已经展示 programmatic contract taxonomy 可以成为 actionable feedback。

本文建议保留的核心研究问题是：

> **在 trajectories、skill inducer、token budget、base model 和 agent scaffold 保持不变时，哪一种 verifier feedback abstraction 最能生成可迁移、低负迁移的 skills？**

候选方法贡献进一步收窄为：

> **Executable Constraint-Difference Supervision**：task compiler 为 relational-temporal task 构造 gold semantics 与可执行 near-miss candidate lattice；当 Agent 失败时，verifier 程序化定位最接近 observed answer 的 counterexample，并返回区分它与 gold semantics 的 minimal violated invariant set，而不是让 LLM 自由总结整条 trajectory。

论文故事不是“我们也会从失败生成 skill”，而是：

> **Transfer 可能取决于 feedback 的 abstraction level。过粗的 binary signal 无法指出错误，过细的 dataset/path-specific diagnosis 容易过拟合；minimal executable invariant difference 可能位于二者之间。**

这仍然是待证 hypothesis，不是当前已经成立的 contribution。

推荐候选标题：

> **Which Feedback Teaches Agents Transferable Skills? Executable Constraint Differences for Multi-Table Temporal Tasks**

一句话 thesis：

> Existing systems show that trajectories and verifier feedback can produce skills; we test whether the semantic abstraction of that feedback causally determines transfer, using executable temporal near misses that isolate the minimal invariant separating a failed answer from the task semantics.

[SkillsBench](https://arxiv.org/abs/2602.12670) 发现 curated skills 平均有效，但 self-generated skills 平均没有收益且存在 negative deltas。这个结果不是我们的竞争性 novelty，而是为什么必须把 `repair` 与 `regression` 分开、并研究 feedback abstraction 的直接动机。

## Falsifiable Hypotheses

- **H1 — Transfer:** 在相同 trajectories、inducer 和 execution budget 下，`constraint_difference` skill 在 unseen entity/time、composition 和 OOD dataset 上优于最强的 simpler learned-feedback arm。
- **H2 — Specificity:** 增益主要出现在与所归纳 invariant 对应的 temporal failure components，而不是 parse/schema 或无关 task family。
- **H3 — Safety:** `constraint_difference` 在提升 repair rate 的同时，不产生更高 regression rate 或 dataset/schema literal leakage。

H1 是 method-first story 的必要条件；H2/H3 失败意味着即使总 pass rate 上升，也不能声称学到了 portable temporal procedure。

## Claim Ledger

| Candidate claim | Novelty status | Closest overlap | 我们必须提供的差异证据 |
|---|---|---|---|
| Complex tasks need richer-than-binary feedback | 不可主打 | Trace2Skill-EDA dense verifier feedback | 仅作为 motivation |
| Automatically induce skills from failures | 不可主打 | SkillGen、Trace2Skill、SkillAdaptor | 仅作为 system component |
| Step-localized failure attribution | 不可主打 | SkillAdaptor first actionable fault | 必须证明 programmatic semantic localization 比 first-step summary 更强 |
| Re-execute and retain useful skills | 不可主打 | SkillGen、SkillRevise、SkillCAT | 作为必要 evaluation hygiene |
| Cross-task/model/OOD skill transfer | 不可单独主打 | AWM、Trace2Skill、SkillGen、SkillRevise | 必须是新 supervision 的受控增量，而非只报告 transfer |
| Programmatic minimal violated temporal invariants | 潜在方法贡献 | dense diagnostics 与 step attribution 最接近 | deterministic localization、near-miss precision、无 LLM judge、无 exact gold exposure |
| Controlled causal comparison of feedback abstractions | 潜在 empirical contribution | 现有工作多比较完整 pipelines | 相同 trajectories/inducer/budget，仅替换 feedback representation |
| Multi-table temporal transfer benchmark for skill induction | 潜在 benchmark contribution | temporal/data-agent benchmarks 已存在 | data-dependent temporal cascades、executable gold、schema/time/recipe/dataset isolation |

在实验完成前，论文中应使用 `we study`、`we test`、`we introduce a controlled setting`，避免使用 `the first`。

## Core Insight

### Feedback 的两个失败极端

1. **Too coarse**：`pass/fail`、总分或 generic reflection 无法区分 window、lag、grain、join eligibility、denominator、cutoff 等不同语义错误。
2. **Too specific**：exact JSON path、dataset column、task ID、gold-selected entity/window 或自由生成的 full solution 可以修当前题，却难以迁移，并可能只是 answer leakage。

目标 abstraction 是一个不含 exact answer 的最小语义差异：

```json
{
  "first_divergence": "baseline_window",
  "violated_invariants": ["calendar_contiguity", "pre_event_cutoff"],
  "counterexample": {
    "included_date_role": "post_event",
    "expected_relation": "baseline_date < event_date"
  }
}
```

该 contract 描述“什么关系被违反”，不告诉 Agent winner、gold number、真实列路径或完整解题程序。

### 为什么这不是普通 data analysis

方法只对下列 order-sensitive、time-indexed invariants 建立 headline claims：

- `calendar_contiguity`：连续时间区间不同于任意 N 行；
- `causal_cutoff` / `future_leakage`：event 后信息不得进入 baseline；
- `lag_alignment`：calendar lag 不等于 row offset；
- `event_segmentation`：campaign/event 必须按相邻日期和边界切分；
- `window_completeness`：比较窗口必须有完整 temporal coverage；
- `time_varying_join`：price、promotion、transaction 等关系必须在正确 effective date 上 join；
- `temporal_grain_preservation`：跨表 aggregation 后仍保持题目要求的 entity × time grain；
- `ordered_stage_dependency`：前一 stage 的 data-dependent winner 决定后一 stage 的 search domain。

如果题目把日期列随机打乱后答案不变，或者可以忽略 temporal order 只做静态 groupby，则不计入 temporal headline set。

## Proposed Method Boundary

### 1. Declarative task compiler

Generator v2.1 从 declarative stage graph 编译：

```text
fixed context
  -> stage-1 temporal/entity selection
  -> stage-2 dependent candidate relation
  -> stage-3 matched comparison/decomposition
  -> compact final answer
```

Pandas 与 DuckDB 独立执行同一 semantic spec，保证 gold correctness。难度必须来自 data-dependent branching，而不是大 JSON、模糊题面或 timeout。

### 2. Near-miss candidate lattice

对每个 gold program，只允许通过一个预注册 invariant mutation 产生 near miss，例如：

- 把 contiguous days 换成 last N observed rows；
- 把 pre-event cutoff 移到 event 后；
- 把 calendar lag 换成 row lag；
- 把 same-store controls 放宽为 cross-store controls；
- 在 join 前后切换 aggregation grain；
- 替换 denominator cohort；
- 将 stage-2 search domain 从 stage-1 winner 放宽到全局。

每个 mutation 都必须重新执行并产生 candidate answer、violated invariant set 和 provenance。不能由 LLM 凭空编写 near miss。

### 3. Deterministic failure localization

Observed final answer 与 lattice candidates 按 typed fields、tolerance 和 temporal identity 匹配：

- 唯一近邻：返回其 minimal violated invariant set；
- 多个等距近邻：返回 `ambiguous_localization`，不得让 LLM 猜；
- 无可信近邻：返回 `unlocalized_failure`；
- parse/schema failure：保留为 contract failure，不伪装成 reasoning failure。

`localization_coverage` 和 `localization_precision` 必须单独报告。低 coverage 可以说明 lattice 不完整；错误 localization 会直接否定方法有效性。

### 4. Skill induction

固定同一个 inducer，只改变 feedback arm。输出 skill 必须：

- 不包含 dataset、task ID、真实 column path、entity/date literal 或 gold value；
- 限制相同最大长度和模块数；
- 对 discovery failures 归纳 reusable procedure 与 verification checks；
- 在 dev 上选择一次版本后冻结，不允许查看 locked test/OOD feedback。

### 5. Transfer evaluation

Headline transfer 依次隔离 unseen entities/windows、unseen recipe composition、unseen schema realization、held-out dataset、second model 与 second agent scaffold。

必须同时报告 `repair_rate`、`regression_rate` 和 `net_gain`。只报告 pass-rate 上升不足以证明 skill 可迁移。

## Candidate Contributions

只有 go/no-go confirmatory experiment 通过后，才允许将以下内容写成 contribution：

1. **Method**：一种不依赖 LLM judge、从 executable task semantics 中生成 minimal constraint-difference feedback 的 failure localizer。
2. **Scientific finding**：在控制 trajectories、inducer 和 budgets 后，feedback abstraction 对 skill transfer 与 negative transfer 有可测的因果影响。
3. **Benchmark/compiler**：一组具有 data-dependent temporal stage dependency、dual-oracle gold 与 near-miss semantics 的 multi-table temporal tasks。
4. **Empirical taxonomy**：哪些 temporal invariants 可以通过 portable skills 修复，哪些错误仍然依赖 dataset/scaffold-specific intervention。

如果 minimal constraint-difference 没有显著优于 component vector 或 step-localized feedback，则第 1、2 点不能主打；项目应降级为 benchmark/diagnostic paper。

## Falsification And Pivot Rules

以下任一现象都应主动削弱或放弃 method-first claim：

- 增益只出现在 discovery/dev，不迁移到 unseen recipe 或 OOD dataset；
- simpler component/first-fault feedback 与 proposed method 表现相当；
- skill 依赖具体 schema path、entity、date 或 task family literal；
- repair gains 被 regressions 抵消；
- localizer precision 不足；
- 强 human generic skill 已达到相同效果；
- 效果只在单一 model/scaffold 成立；
- 难度主要来自 parse/schema、timeout 或题面歧义，而不是 temporal reasoning。

Pivot 后仍可保留的论文价值是：可靠 gold 的 hard multi-table temporal benchmark、failure taxonomy、skill negative-transfer study，以及“long trajectory 不等于 hard reasoning”的 empirical finding。

## Relationship To The Current Mainline

当前顺序保持不变：

1. Generator v2.1 先找到并审计 stable-hard tasks；
2. 只有通过 v2.1 admission gate，才实现 near-miss lattice 的最小 prototype；
3. 只有低成本 mechanism pilot 达到 go threshold，才扩大 task pool、加入第三 dataset 并运行 confirmatory study；
4. 在此之前，不创建正式 locked test，不消耗主线 API 预算做 skill ablation。

详细执行与停止条件见 [Feedback Abstraction Go/No-Go Experiment Plan](../plans/2026-07-10-feedback-abstraction-go-no-go.md)。
