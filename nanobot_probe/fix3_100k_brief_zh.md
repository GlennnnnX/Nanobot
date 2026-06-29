# Nanobot Probe Fix-3 Ablation - no thinking + 100k maxTokens + final JSON prompt

## 改了什么

这轮只做 prompt/config 层修法，不改 Nanobot 核心源码：

1. `reasoningEffort: "none"`，关闭 VolcEngine thinking。
2. `maxTokens: 100000`。
3. probe prompt 增加 `--force-final-json`：要求始终输出 final JSON，不要停在 analysis / tool use 后。

配置文件：

- `TimeSeries/nanobot_probe/configs/volcengine_no_thinking_100k.json`

Runner 改动：

- `TimeSeries/nanobot_probe/run_nanobot_probe.py` 新增 `--force-final-json`

## 先测原先 4 条 hard failure

原先 4 条稳定失败：

- `H4-001`: baseline relative mean change
- `H4-003`: z-score composite worst-window
- `H4-005`: earliest warning / lead-lag caution
- `H4-008`: absolute variance vs relative change scale trap

结果路径：

- `TimeSeries/nanobot_probe/results/20260629-fix3-100k-hard-failures/results.jsonl`
- `TimeSeries/nanobot_probe/results/20260629-fix3-100k-hard-failures/summary.md`

结果：4 条全部不再 fallback，3 条 likely pass，1 条 partial。

## 完整 Tier 4 hard set

结果路径：

- `TimeSeries/nanobot_probe/results/20260629-fix3-100k-hard-full/results.jsonl`
- `TimeSeries/nanobot_probe/results/20260629-fix3-100k-hard-full/summary.md`

对比：

| Setting | Cases | likely pass | partial | likely fail | fallback count |
|---|---:|---:|---:|---:|---:|
| original hard file-tool | 10 | 6 | 0 | 4 | 4 |
| fix-3 hard full | 10 | 10 | 0 | 0 | 0 |

这说明这三条修法对 `empty_final_response` / fallback 问题非常有效。之前的 failure 很大程度不是数据读不到，也不是 hard task 没有正确答案，而是当前 `reasoningEffort=low + maxTokens=1024` 设置下，复杂任务容易空答。

## 仍然没修好的点

虽然 correctness heuristic 变成 10/10，但 strict JSON deliverability 仍不稳定：

- fixed full 的 10 条都没有 fallback；
- 但自动抽取 ```json fence 后，0/10 能直接 `json.loads`；
- 常见原因是 JSON 前夹了自然语言分析，或 JSON string 里有不合法换行。

所以当前结论应该分开讲：

- **回答能力 / failure recovery**：明显改善，hard set 从 6/10 到 10/10。
- **机器可评分交付格式**：仍未解决，需要下一步做 `raw JSON only` prompt 或 schema validator / repair。

## 建议

短期推荐把 probe / eval 配置固定成：

- `reasoningEffort: "none"`
- `maxTokens: 100000`（或之后再做 8k/16k/32k 梯度，找性价比点）
- `--force-final-json`

下一步如果要进入自动评测，优先做 JSON schema deliverability 修复，而不是继续扩题。
