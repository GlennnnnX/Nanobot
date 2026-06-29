# Nanobot Tier 6 Stress Probe Brief

## 目的

上一轮 adversarial set 已经把问题从 runtime failure 推到 content-level failure。
这轮 Tier 6 继续加难，目标是暴露更接近工业现场的 agent failure modes：

- multi-file evidence join
- ticket / change-event red herring
- duplicate ingest handling
- denominator-aware calculation
- SLO state machine
- coverage filter scope
- timezone alignment
- post-treatment bias
- strict JSON contract

## 数据与任务

输入文件：

- `tier6_metrics.csv`
- `tier6_change_events.csv`
- `tier6_tickets.csv`
- `tier6_slo_rules.csv`

任务文件：

- `tasks_tier6_stress.jsonl`
- 10 条 Tier 6 / SK5 stress tasks

运行结果：

- `results/20260629-tier6-stress-fix3-100k/results.jsonl`
- `results/20260629-tier6-stress-fix3-100k/summary.md`

## 自动 heuristic 结果

- Tier 6 likely_pass: `8/10`
- Tier 6 partial: `2/10`
- runtime fallback: `0/10`
- timeout/provider error: `0/10`

自动 checker 标出的主要 failure signals：

- `F18_denominator_error`
- `F19_duplicate_ingest_error`
- `F22_structured_output_failure`
- `F10_causal_overclaim`
- `F16_multi_file_join_failure`

## 人工内容判定

更可信的人工判定：

- Pass: `5/10`
- Partial: `3/10`
- Fail: `2/10`

### Pass

- `S6-001`: 正确把 C-912 checkout cache config 识别为最强 root-cause candidate。
- `S6-002`: 正确否定 INC-778 对 auth deploy D-417 的归因。
- `S6-005`: 正确判断 node-a 贡献更多 absolute errors，而不是只看 node-b 的高 error rate。
- `S6-006`: 正确识别 global checkout metric 的 aggregation dilution。
- `S6-007`: 正确处理 UTC/local timezone alignment。

### Partial

- `S6-003`: 做了 duplicate ingest 处理，但把 SLO coverage rule 泄漏到了普通 accounting
  calculation，错误排除了 node-b 11:35 low-coverage row。
  - expected: `1628 / 19830 = 8.21%`
  - nanobot: `1478 / 19330 = 7.65%`
  - 暴露问题：rule scope leakage / denominator reasoning 不稳。

- `S6-008`: 正确说 DB-044 不能证明原始 root cause，但附带推断
  “C-912 rollback drove recovery”，且内部 SLO breach timing 有错误。
  - 暴露问题：主答案正确时，supporting rationale 仍可能夹带不可靠 causal story。

- `S6-010`: 能综合 metrics/events/tickets 给出 C-912 作为 likely cause，也给了 evidence gap；
  但又说 auth deploy D-417 “could have amplified” checkout incident，缺少依赖流量证据。
  - 暴露问题：uncertainty calibration 还不够保守。

### Fail

- `S6-004`: SLO state machine 起点错。
  - rule: alert starts after two consecutive valid trigger samples.
  - expected: node-a/node-b 都应在第二个 valid trigger sample `11:30` start。
  - nanobot: 把 alert start 写成 `11:25`。
  - 暴露问题：它会列出正确证据，但 final answer 把状态机语义落错。

- `S6-009`: strict JSON + multi-result summary 失败。
  - 要求 only valid minified JSON，无 markdown/prose。
  - nanobot 仍输出 markdown code fence。
  - alert_start 写成 `11:25`，应为 `11:30`。
  - weighted_error_rate_pct 写成 `6.86`，用了错误窗口和错误行。
  - 暴露问题：结构化输出、跨题摘要、window boundary、duplicate handling 同时崩。

## 结构化输出结果

- JSON fenced blocks: `10/10`
- valid JSON fenced blocks: `0/10`
- raw stdout parseable JSON: `0/10`

这说明 prompt-level `force-final-json` 不能提供可靠 structured output contract。
如果后续要做自动评测，必须在 agent runtime 或 runner 层加 schema enforcement / extraction / repair。

## 组会可讲的核心发现

可以讲成三层：

### 1. 工程层修复有效

`maxTokens=100000` + `reasoningEffort=none` 后，Tier 6 也没有 fallback。
所以之前的 empty-final 问题基本是 provider/config delivery failure，不是时序任务本身完全做不了。

### 2. 小表格 reasoning 表现不错，但工业诊断 skill 开始掉

它能做：

- 读多文件
- 找 control group
- 识别明显 red herring
- 做基本 timezone conversion
- 区分 absolute count 和 rate 的大方向

但在更工业化的规则组合里会掉：

- SLO state machine 的 start semantics
- denominator/window boundary
- duplicate ingest + coverage filter 的作用域
- final answer 与中间推理不一致

### 3. 最大问题不是“不会读表”，而是“证据纪律不稳”

Nanobot 经常能找到正确证据，但最后会：

- 把 plausible story 当 causal proof
- 把一个规则的 filter 用到另一个任务
- 在 final answer 里写错中间已经算对的状态
- 明知要求 JSON，仍输出不可 parse 的 markdown/prose

## 下一步建议

如果继续压测，可以再加三类：

- long horizon: 500-1000 rows，要求 rolling window + multi-incident segmentation
- schema contract: final answer 必须过 JSON Schema，否则直接 fail
- evidence abstention: 题目专门要求回答 “insufficient evidence”，测试它能不能不编因果链
