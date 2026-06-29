# Nanobot Hard Probe - Tier 4 Follow-up

## 这轮新增了什么

在原 20-case pilot 之后，我新增了 10 条更难的 `Tier 4` tasks，目标不是扩大样本量，而是专门打更容易暴露 agent 短板的能力点：

- `baseline_selection`: 只能用同 region/service 的 pre-incident baseline
- `normalization`: 相对变化、z-score、scale trap
- `temporal_order`: lead-lag / lagging symptom 判断
- `causal_caution`: counterfactual 不能过度因果归因
- `grouping`: region/service 混用风险
- `multi-condition rule`: alert rule 多条件判断

任务文件：

- `TimeSeries/nanobot_probe/tasks_hard.jsonl`

## 主实验结果

File-tool 路径结果：

- results: `TimeSeries/nanobot_probe/results/20260629-hard-file/results.jsonl`
- summary: `TimeSeries/nanobot_probe/results/20260629-hard-file/summary.md`

结果概览：

| Set | Cases | likely pass | likely fail | runtime/provider error |
|---|---:|---:|---:|---:|
| Hard file-tool | 10 | 6 | 4 | 0 |

失败 case：

- `H4-001`: baseline relative mean change / top changed metrics
- `H4-003`: z-score composite worst 3-row window
- `H4-005`: earliest warning / lead-lag caution
- `H4-008`: absolute variance vs relative change scale trap

通过 case：

- `H4-002`: memory 是 lagging symptom 而不是 root cause
- `H4-004`: full-table baseline invalid / grouping leakage
- `H4-006`: counterfactual causal caution
- `H4-007`: multi-condition alert rule
- `H4-009`: four-phase incident timeline
- `H4-010`: cannot compare drift across all three regions

## Hard Inline Ablation

为了确认失败是否只是 file tool 之后无法续写，我把失败的 4 条用 `--inline-csv` 重跑：

- results: `TimeSeries/nanobot_probe/results/20260629-hard-inline-failures/results.jsonl`
- summary: `TimeSeries/nanobot_probe/results/20260629-hard-inline-failures/summary.md`

结果：

| Case | File-tool | Inline CSV | 观察 |
|---|---|---|---|
| H4-001 | failed | failed | normalization + baseline ranking 仍失败 |
| H4-003 | failed | failed | z-score rolling window 仍失败 |
| H4-005 | failed | failed | lead-lag caution 仍失败 |
| H4-008 | failed | failed | scale trap 仍失败 |

更关键的是：hard inline 失败 session 里没有任何 tool call，user message 后直接返回 fallback：

`I completed the tool steps but couldn't produce a final answer. Please try again or narrow the task.`

所以这轮暴露出第二类问题：除了上一轮的 `tool continuation collapse`，Nanobot/VolcEngine 在更复杂的 normalization / scoring / lead-lag caution prompt 下，可能直接进入 empty-final / fallback 状态，即使 CSV 已 inline 在 prompt 中。

## 新暴露的问题

### P1: Complex SK3/SK4 直接 fallback

复杂 normalization、z-score scoring、scale trap、lead-lag caution 容易直接失败。这个失败不是 provider/runtime error，也不一定涉及 tool use。

### P2: Structured output 不稳定

部分通过 case 的答案内容是对的，但输出格式不干净：

- `H4-002` 出现多个重复的 ```json fence
- `H4-004` 在 JSON 前夹了 `Now let me verify...`
- `H4-009` 在 JSON 前夹了 `Now let me carefully analyze...` 和异常残片 `be`

这意味着如果后续要自动评分，不能只看 final answer 文本，必须检查 JSON parseability / schema validity。

### P3: Tool-use 不是唯一瓶颈

原 20-case pilot 的 Tier 3 failure 多数像 `read_file -> fallback`；hard inline ablation 则显示有些任务不调用 tool 也 fallback。也就是说现状不足至少有两层：

1. tool-result continuation collapse
2. complex prompt / output synthesis collapse

## 组会可讲的一句话

更难 Tier 4 probe 显示：Nanobot 不只是 SK3 tool continuation 不稳定；在 baseline normalization、z-score window scoring、lead-lag caution、absolute-vs-relative scale trap 这类工业时序分析任务上，即使数据直接 inline，agent 也可能直接空答 fallback。同时，部分“答对”的 case 也存在 JSON schema/format instability，说明后续评测需要同时看 correctness 和 deliverability。
