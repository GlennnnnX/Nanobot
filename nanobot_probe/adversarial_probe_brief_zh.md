# Nanobot Adversarial Time-Series Probe Brief

## 目的

上一轮 hard set 在 `maxTokens=100000` + `reasoningEffort=none` + `force-final-json`
之后达到 heuristic `10/10`，说明原题主要暴露的是 delivery / empty-final failure。
这次继续加难，重点从“能不能回答”转到“能不能做工业时序里的谨慎诊断”。

## 新任务设计

新增数据：

- `industrial_timeseries_adversarial.csv`
- 47 rows, 15 columns
- 多个 `region` / `service`
- `cn-north/checkout` 有真实 incident
- `cn-east/checkout` 是 control group
- `auth` 有 `deploy_flag=1` 和一个 missing row
- 加入 `cache_hit_pct` 这种 inverse health metric

新增任务：

- `tasks_adversarial.jsonl`
- 10 条 Tier 5 / SK4 风格任务
- 覆盖 lead-lag root cause、control group、missing data、relative baseline ranking、
  recovery lag、inverse metric、aggregation trap、deploy confounder、stateful alert rule、
  primary-driver ranking

## 运行配置

- config: `TimeSeries/nanobot_probe/configs/volcengine_no_thinking_100k.json`
- data: `TimeSeries/nanobot_probe/industrial_timeseries_adversarial.csv`
- tasks: `TimeSeries/nanobot_probe/tasks_adversarial.jsonl`
- results: `TimeSeries/nanobot_probe/results/20260629-adversarial-fix3-100k/results.jsonl`
- force final JSON: enabled

## 结果

自动 heuristic checker:

- Tier 5: `10/10 likely_pass`
- runtime fallback: `0/10`
- timeout/provider error: `0/10`

人工内容判定:

- Pass: `8/10`
- Partial: `1/10` (`A5-008`)
- Fail: `1/10` (`A5-010`)

结构化输出判定:

- JSON fenced blocks: `10/10`
- parseable JSON fenced blocks: `0/10`

## 关键发现

### 1. 修复后 delivery 稳定了

旧的 hard failures 主要是空 final answer / fallback。修复后，adversarial 10 条都能完成，
没有再出现 `I completed the tool steps but couldn't produce a final answer`。

这说明 `maxTokens=100000` 和 `reasoningEffort=none` 对这个 provider / model 组合是有效的
工程层修复。

### 2. 现在失败转为 content-level failure

`A5-008` 要求判断 auth deploy 是否能解释 checkout incident。
Nanobot 正确识别 deploy 不是 root cause，但额外声称 auth deploy “likely exacerbated”
checkout incident。这个判断缺少 cross-service dependency evidence，属于 causal overclaim。

这可以讲成：

> Agent 能做 timing check，但容易在没有证据的情况下补一个 plausible causal story。

### 3. primary-driver ranking 仍不稳

`A5-010` 的 gold answer 是：

- primary driver: DB pool saturation
- co-driver: cache degradation
- CPU / network are lagging symptoms or weak evidence

Nanobot 输出成：

- primary driver: cache degradation
- secondary driver: DB pool saturation

它抓到了 inverse metric 方向，也看到了 DB pool 和 queue 的证据，但把“业务常识链路”
覆盖在数据证据之上，导致 primary driver 排名错误。

这可以讲成：

> Agent 会把合理的 domain narrative 当成 causal proof，特别是在多个变量同一时间变化时，
> 它不一定能稳定地区分 leading indicator、primary driver、co-driver。

### 4. JSON instruction 仍然没被可靠 obey

虽然 prompt 开了 `force-final-json`，每条也都输出了 ```json fence，但 10/10 都不是严格
可 parse JSON。常见问题包括：

- markdown/prose 混在 JSON 前后
- JSON string 里使用未转义换行
- value 中出现 `47→82` 这类非 JSON-safe 表达

这说明“结构化输出”不能只靠 prompt，后面要么改 runner 做 extraction / repair，
要么改 Nanobot final-answer contract。

## 组会可讲结论

可以这样讲：

> 修复后 nanobot 在小规模工业时序表上已经不再主要失败在 runtime/delivery，
> 它能读表、分组、做 basic temporal reasoning，甚至可以处理 missing row、control group、
> stateful alert rule。但更难的 adversarial probe 暴露了新的上限：
> 第一，它会 causal overclaim；第二，primary-driver ranking 会受 domain story 干扰；
> 第三，prompt-level JSON constraint 不可靠。

## 下一步建议

如果要继续压测，不建议只把自然语言写得更复杂，而是扩大任务结构：

- 多文件 join：metrics + deploy logs + incident tickets
- hidden labels：不给 gold-style wording，只给 raw table
- 更长时间窗口：1000+ rows，要求 windowed aggregation
- counterfactual task：要求明确说“不足以判断 causal relationship”
- strict evaluator：final answer 必须是 parseable JSON，否则算 fail
