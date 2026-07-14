# Public MTTS v2.1 题库交付报告

## 用人话说，我们现在有什么

现在不只是“能生成题”，而是已经有一个分层、可复查、可直接拿来做 intervention experiment 的题库。

- 14 条是最严格的 `stable-hard`：每条都有三次有效 baseline，至少两次是可归因的推理错误；
- 2 条是 `near-stable`：离严格门槛只差一点，适合测 skill 能否让表现稳定；
- 2 条是 `budget-hard`：Agent 已经开始分析，但在 600 秒内反复检查、没有收敛；
- 3 条是 `contract-stress`：题和 gold 都有效，但最终没有遵守 `raw_json` contract；
- 27 条是 `easy-control`：baseline 已经会做，用来检查 intervention 有没有副作用。

这 48 条不是混在一起报一个总分。每个 track 回答的问题不同：推理难度、稳定性、收敛、输出可靠性和回归风险必须分别报告。

## 推荐怎么用

第一轮 skill / prompt experiment 先跑 `starter_agent_tasks.jsonl` 的 29 条：

```text
14 stable-hard
 2 near-stable
 2 budget-hard
 3 contract-stress
 8 easy-control
-----------------
29 tasks
```

建议至少报告四组指标：

1. `stable-hard strict pass rate`：skill 是否真的解决推理问题；
2. `easy-control retention`：原本会做的题有没有退化；
3. `completion rate / duration / tool calls`：是否更快收敛、减少循环；
4. `raw_json contract pass rate`：最终输出可靠性有没有改善。

## 目前可以对外说什么

可以说：我们已经可靠生成并筛出一批能稳定难倒当前 baseline Agent 的多表时序题，并且题库同时保留边界样本、预算压力样本、输出契约样本和正确率回归对照。

可以说：按预先声明的每个 family 最多 4 条，strict portfolio 已达到 12/12；48/48 已完成 Codex model-assisted expert audit。

仍不能说：final publishable benchmark 已经冻结。因为 source-shaped data 的 redistribution review 尚未完成，而且 model-assisted audit 不等于 independent human annotation。

## 下一步冻结条件

- 若发表要求 independent human annotation，再安排真人 reviewer 复核最终 strict portfolio；
- 完成 dataset redistribution review 后，再决定哪些 source-shaped rows 可以公开发布；
- 满足以上条件后，冻结正式 `stable_hard_tasks.jsonl` 与 evaluator-only `gold_key.jsonl`。
