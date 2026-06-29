# Nanobot Industrial Time-Series Probe - 20-case Pilot

## 结论先行

这次不是完整 benchmark，而是一个 failure diagnosis probe。正式 VolcEngine 配置下，Nanobot 能稳定调用模型，20/20 无 runtime/provider error；但能力分层非常明显：

| Tier | Task type | Main run result | 观察 |
|---|---|---:|---|
| Tier 1 | single-variable temporal QA | 7/7 likely pass | trend / peak / simple average 基本稳定 |
| Tier 2 | cross-series reasoning | 7/7 likely pass | 简单 lead-lag / alignment / relative spike 可做 |
| Tier 3 | industrial multi-step SK3 | 1/6 likely pass | root-cause / sequence / variance / worst-window 触发 failure |

主实验路径：

- results: `TimeSeries/nanobot_probe/results/20260629-122454/results.jsonl`
- summary: `TimeSeries/nanobot_probe/results/20260629-122454/summary.md`
- config: `/Users/glenxin/Desktop/Nanobot/nanobot/configs/volcengine.json`

## 关键 Failure Mode

最主要的 failure 不是读不到数据，也不是 provider crash，而是 tool continuation / multi-step completion collapse：

- 失败的 Tier 3 case 都先调用了 `read_file`
- CSV 内容已经被 tool 正确返回
- 随后 Nanobot 返回统一 fallback：
  `I completed the tool steps but couldn't produce a final answer. Please try again or narrow the task.`

这说明 agent 在复杂 SK3 prompt 下，容易停在“工具已执行但最终答案未生成”的状态。

## Case Evidence

主实验里失败的 Tier 3：

- `T3-001`: root cause among `cpu_usage`, `memory_usage`, `disk_io_mb_s`
- `T3-002`: anomaly sequence / which variable changes first
- `T3-004`: highest variance during failure window
- `T3-005`: worst 10-minute performance window
- `T3-006`: structured diagnosis

唯一通过的 Tier 3：

- `T3-003`: high-latency rows `latency_ms >= 200`，计算 `cpu_usage` average = `87.0`

## Inline-CSV Ablation

为了区分 “模型不会 SK3” 和 “file-tool 后续链路断掉”，我把失败的 5 条 Tier 3 用 `--inline-csv` 重跑：

- results: `TimeSeries/nanobot_probe/results/20260629-122454-inline-t3-failures/results.jsonl`
- summary: `TimeSeries/nanobot_probe/results/20260629-122454-inline-t3-failures/summary.md`

结果：

| Case | Main run | Inline-CSV ablation | 解释 |
|---|---|---|---|
| T3-001 | failed | recovered | root-cause 能力存在，但 tool path 不稳定 |
| T3-002 | failed | failed | sequence construction 仍会 collapse |
| T3-004 | failed | failed | variance / calculation planning 仍会 collapse |
| T3-005 | failed | failed | worst-window scoring 仍会 collapse |
| T3-006 | failed | recovered | structured diagnosis 可通过 inline context 恢复 |

这个 ablation 支持一个更细的结论：Nanobot/VolcEngine 组合不是完全不会 SK3；它在某些 SK3 task 上可以回答，但复杂 planning + tool continuation 是明显薄弱点。

## 组会可讲的一句话

Nanobot 在工业多变量时序表格上，SK1/SK2 sanity check 表现很好；真正的问题出现在 SK3：一旦任务要求 root-cause、window aggregation、variance/scoring 或 structured diagnosis，agent 经常能完成 `read_file`，但无法从 tool result 继续合成 final answer，表现为 tool-use completion collapse。

## Next Step

下一步建议做两个最小实验：

1. Prompt-side fix: 明确要求 “after reading the file, always produce final JSON; do not stop after tool use”。
2. Agent-side logging: 记录 model finish_reason / tool loop state / fallback trigger，判断是 provider response、runner loop，还是 max-token/finish handling 问题。
