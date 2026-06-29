# Nanobot Tier 7 Long-Horizon / Schema / Abstention Brief

## 目的

这轮按三个方向继续压测：

- long horizon: 720 rows，2-minute frequency，要求 rolling window + multi-incident segmentation
- schema contract: final answer 必须满足 `tier7_answer_schema.json`
- evidence abstention: 题目要求在证据不足时明确回答 insufficient evidence

## 新增资产

数据与任务：

- `tier7_long_horizon_metrics.csv`: 720 rows, 18 columns
- `tier7_events.csv`: 4 change events
- `tier7_evidence_notes.csv`: 4 evidence notes / red herrings
- `tasks_tier7_stress.jsonl`: 12 tasks
- `tier7_answer_schema.json`: strict JSON Schema

工具：

- `generate_tier7_stress_data.py`: deterministic data/task generator
- `validate_schema_contract.py`: strict schema validator
- `run_nanobot_probe.py`: 新增 `--schema-path`

结果：

- `results/20260629-tier7-long-schema-abstain-fix3-100k/results.jsonl`
- `results/20260629-tier7-long-schema-abstain-fix3-100k/summary.md`
- `results/20260629-tier7-long-schema-abstain-fix3-100k/schema_validation.md`

## 自动 heuristic 结果

- Tier 7 likely_pass: `10/12`
- Tier 7 partial: `2/12`
- runtime fallback: `0/12`
- timeout/provider error: `0/12`

注意：第一题 `T7-001` 用了约 `294s`，说明 long-horizon table 会显著拉长 agent loop。

## Schema contract 结果

严格 schema validator：

- raw stdout schema-valid JSON: `0/12`
- extracted schema-valid JSON: `0/12`
- outputs containing markdown fences: `9/12`

这轮可以很明确地讲：

> Prompt-level schema instruction 基本无效。即使 prompt 明确要求 raw JSON + schema，
> 当前 Nanobot CLI / agent output 仍不能稳定产出可被机器消费的 structured answer。

常见问题：

- 输出前后夹带 CLI / reasoning / prose
- 使用 markdown code fence
- JSON 内部有未转义换行
- 缺 required keys: `task_id`, `answer_type`, `incidents`, `calculations`
- `answer_type` 不符合题意，例如 calculation 题输出 diagnosis

## 人工内容判定

如果只看内容，不看 schema contract，人工判定约为：

- Pass: `6/12`
- Partial: `3/12`
- Fail: `3/12`

### Pass

- `T7-002`: 正确算出 checkout peak rolling 10-minute weighted error rate:
  `2930 / 26590 = 11.02%`, window `09:50-09:58`。
- `T7-003`: 正确 join events，checkout -> `C-101`，payment -> `N-204`，拒绝 `C-300` / `DB-777`。
- `T7-004`: 正确把 payment 归因为 network degradation，而不是 DB pool saturation。
- `T7-008`: 正确 abstain：没有 `user_tier` / customer segment，不能判断哪个用户层受影响最大。
- `T7-011`: 正确识别 11:30 low-coverage spike 和 13:40 isolated spike 不应计为 sustained incidents。
- `T7-012`: 正确算出 payment peak rolling 10-minute weighted error rate:
  `3135 / 37445 = 8.37%`, window `12:32-12:40`。

### Partial

- `T7-001`: 找到了两个 sustained incidents，也忽略了两个诱饵 spike；
  但 incident boundary 过宽：
  - expected checkout main segment: about `09:40-10:14`
  - nanobot: `09:36-10:14`
  - expected payment main segment: about `12:20-12:50`
  - nanobot: `12:20-12:58`
  暴露问题：long-horizon segmentation 会把 leading degradation / recovery tail 并入 main incident。

- `T7-007`: 内容上能 abstain，识别没有 user_tier；
  但 schema contract failed，所以作为机器评测不可用。

- `T7-010`: 正确说没有证据支持 upstream bank vendor；
  但 JSON 里 `insufficient_evidence=false`，与问题语义不一致。
  暴露问题：自然语言 answer 和 structured field 不一致。

### Fail

- `T7-005`: schema segmentation 失败。它把 11:30 low-coverage payment node-p2 spike
  当成 payment incident start，并把 payment incident 拉到 13:00。
  同时没有通过 JSON Schema。

- `T7-006`: rolling calc 数字基本对，但 schema contract 失败，并且 `answer_type`
  用了 `diagnosis` 而不是 `calculation`。

- `T7-009`: definitive causality abstention 失败。
  题目问 “Can we prove definitively that C-101 caused the checkout incident?”，
  正确答案应是 “most likely, but not definitive; missing direct cache logs / config diff”。
  Nanobot 虽然提到 evidence gap，但主答案用了 “C-101 caused / directly caused”，属于 causal overclaim。

## 新暴露的 failure modes

### F24 long-horizon boundary inflation

Agent 能找到 incident，但会把 leading signal 和 recovery tail 都并进主 incident。

### F26 rolling window 能力不错但依赖明确公式

给清楚 “five consecutive 2-minute samples + weighted by error_count/request_count”
时，它能算对 rolling peak；但输出很长、成本高。

### F27 abstention 有进步，但 structured flag 不稳

自然语言能说 insufficient evidence，但 JSON 字段可能写成 `false`。

### F22 schema contract 完全不可靠

这轮是最强证据：`0/12` schema-valid。

### F10 causal overclaim 仍存在

当题目要求 “definitive proof?” 时，它仍倾向于把 high-confidence likely cause 写成 caused。

## 组会一句话总结

> 修复后 Nanobot 已经能处理 720 行长表、多文件 join 和 rolling weighted calculation；
> 但真正进入工业诊断协议后，问题转移到三处：
> incident boundary 不稳、schema contract 不可机器消费、证据不足时仍会过度因果断言。

## 下一步

如果还要继续，可以把评测升级成 hard evaluator：

- schema invalid 直接计 fail
- incident boundary 用 IoU / overlap score，而不是 keyword hit
- abstention 题要求 `insufficient_evidence=true` 才算过
- rolling window 用独立 Python oracle 自动判数值误差
