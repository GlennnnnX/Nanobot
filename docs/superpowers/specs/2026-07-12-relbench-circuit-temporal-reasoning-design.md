# RelBench Circuit Temporal Reasoning Intervention Design

## 背景与目标

`rel-f1 / driver-circuit-compete` 已在 `relbench_contract_guard_v1` 下完成 3 次独立 full-validation attempts。三次均为 `authored`、contract-valid、`scored`，MAP 分别为：

```text
0.6488683127572017
0.6712477954144620
0.6968665490887713
```

固定 history baseline MAP 为 `0.6699661963550854`，hard threshold 为 `0.6899661963550854`。因此当前问题不是 submission delivery failure，而是稳定存在的 relational-temporal reasoning gap。

本轮新增独立 profile `relbench_circuit_temporal_reasoning_v1`，只测试 agent-safe reasoning guidance 能否改善 candidate recall 和 top-k coverage。它不提供算法 helper，不修改 baseline harness、official evaluator、task rows、history baseline、hardness threshold 或 report taxonomy。

## Trajectory-grounded evidence

Skill 内容必须来自对真实 agent trajectory 的人工审阅，而不是从 evaluator-only targets 反推。设计前由主 agent 亲自阅读以下三条 session trajectory 及其最终 `submission.py`：

```text
outputs/relbench_sidecar_workspaces/relbench_circuit_contract_guard_3x_20260712/driver-circuit-compete/attempt_1/sessions/relbench_driver-circuit-compete_attempt-1.jsonl
outputs/relbench_sidecar_workspaces/relbench_circuit_contract_guard_3x_20260712/driver-circuit-compete/attempt_2/sessions/relbench_driver-circuit-compete_attempt-2.jsonl
outputs/relbench_sidecar_workspaces/relbench_circuit_contract_guard_3x_20260712/driver-circuit-compete/attempt_3/sessions/relbench_driver-circuit-compete_attempt-3.jsonl
```

审阅得到的 agent 行为证据：

1. attempt 1 使用 recency-weighted driver history 与 global circuit popularity，并在 own-history 与 fallback 间设置不同权重。
2. attempt 2 使用 own history、Jaccard similar drivers 与 global popularity，但 own-history 具有明显更高的固定权重。
3. attempt 3 直接把 driver latest circuit set 放在前面，再用 global popularity 补足 top-10。
4. 三次都读取或观察到了 relational schema，但最终预测逻辑主要依赖 `train_table` 聚合历史；`races`、`results`、`constructor` 等 time-safe relational evidence 没有真正成为 candidate source 或 era compatibility signal。
5. 三次都把 ranking 与 candidate generation 混在一个 score 或 ordered list 中。历史候选会优先占满有限 top-10，unseen、rare 或 time-local candidate 只有在 popularity fallback 足够高时才有机会进入。

这些现象支持一个通用 intervention：要求 agent 在写模型前完成 candidate-source audit，分离 high-recall generation 与 ranking，并对不同来源保留明确容量。它不支持把任何具体 validation driver 或 target circuit 写进 skill。

## 方案选择

考虑过三种方案：

1. **纯 skill/profile intervention**：只注入 trajectory-grounded reasoning workflow，保留 agent 自己实现模型的自由。本轮采用。
2. **Sidecar 提供 candidate-generation helper**：更容易稳定执行，但测到的是新增工具或算法能力，不是纯 skill uplift，本轮不做。
3. **直接训练 RelBench GNN / recommender**：可能得到更高分，但成本与变量数量显著增加，不适合作为第一轮 skill ablation。

## Profile 与 task boundary

新增 profile：

```text
relbench_circuit_temporal_reasoning_v1
```

其 `skill_cards` 必须按顺序记录：

```text
relbench_contract_guard_v1
relbench_circuit_temporal_reasoning_v1
```

Profile 组合现有 contract preflight 与新的 reasoning guidance，并满足以下限制：

- 只允许 `driver-circuit-compete`；用于其他 task 时在 agent authoring 前 fail closed。
- 不改变默认 `baseline` 或任何已有 profile 的行为。
- 使用独立 `run_id`，不得 resume 到其他 profile 的 manifest。
- `run_manifest.json` 继续记录 exact `skill_profile` 和 `skill_cards`，并参与 lineage validation。
- 不进入 `hybrid_benchmark`、public pool、其 manifest 或统一 report。

## Skill guidance

Skill 是 workflow guidance，不是 case-specific recipe。Prompt 中必须要求 agent：

### 1. 先做 point-in-time candidate-source audit

在写最终 scoring logic 前，列出并实际检查以下 time-safe source 是否可用：

- entity 自身历史 destinations；
- cutoff 前的 time-local active destinations；
- 与 entity 在相近 era 活跃的 peers 所连接的 destinations；
- 可从 relational paths 得到的 constructor、race、result 或其他 schema-defined neighborhood；
- 历史稀疏或完全 unseen entity 的 cold-start fallback。

不能只因为 `train_table` 已经方便聚合，就忽略 development database 的 relational tables。所有表必须通过 bounded `SnapshotProvider` / `db_snapshot` 使用，不得访问 future rows。

### 2. 分离 generation 与 ranking

Candidate generation 先追求 recall，创建带 source tags 的 union；ranking 再对 union 排序。至少区分：

- `own_history`
- `era_local`
- `relational_neighbor`
- `global_fallback`

如果某来源在当前 schema 中确实不可用，submission 可以跳过，但 agent 必须根据实际 columns / joins 做判断，不能凭空假设。

### 3. 保留 source coverage

Top-k 不能先被 own-history 或 popularity 一次性占满。Agent 应为非历史来源保留明确的 exploration capacity，再用综合 score 排剩余位置。Guidance 不规定具体 gold-aware 配额，也不规定具体 driver 的特殊分支；submission 必须根据 `width` 和可用候选设计通用 deterministic allocation。

### 4. 使用可解释的 ranking signals

Ranking 可以组合：

- frequency；
- recency relative to query seed time；
- entity activity gap / career-era compatibility；
- time-local destination activity；
- relational-neighbor support；
- global popularity 仅作为一个 fallback signal。

禁止让 global popularity 成为 unseen candidate 的唯一来源，也禁止用一个极大的 own-history constant 让其他来源事实上无法进入 top-k。

### 5. 做 label-free ablation checks

提交前不看 labels，只检查生成行为：

- 对 history-rich entity，top-k 是否仍包含至少一个非历史来源候选；
- 对 history-sparse entity，是否真正触发 cold-start / relational fallback；
- top-k 是否全部被单一 source 占满；
- 对相同输入是否 deterministic；
- shape、dtype、range、row-level uniqueness 是否通过 contract preflight。

这些检查只验证 candidate diversity 和 contract，不计算 validation score，也不读取 gold。

## Leakage boundary

以下内容不得进入 skill source、prompt、workspace 或 agent trajectory：

- validation target circuit IDs；
- evaluator-only target ranks；
- `EVALUATOR_ONLY_case_diagnostics.jsonl` 内容；
- 针对 `driverId=18`、`24`、`36`、`40` 的答案或特殊分支；
- baseline predictions、attempt predictions 或按 gold 计算的 per-case hit/miss；
- 根据正式 3-attempt 结果自动重写 skill 的 feedback loop。

主 agent 可以在实验结束后使用 evaluator-side diagnostics 判断 intervention 是否改善 recurrent cases，但不能把该信息反馈给同一轮 authoring agent。

Leakage audit 必须检查：profile source、rendered prompt、每个 workspace 的 agent-visible files、三条新 session trajectory 和最终 `submission.py`。若发现上述内容，整轮实验 invalid，不报告 reasoning uplift。

## Implementation boundary

最小实现范围：

1. 在 `relbench_sidecar/interventions.py` 注册新 profile，并为 profile 增加 task allowlist 或等价 fail-closed validation。
2. 在现有 authoring prompt 组合路径中加入一张静态 reasoning card；不生成 executable helper。
3. CLI、manifest、resume lineage 和 report 继续复用现有 profile plumbing。
4. 更新 tests 和中文 README 中的 profile 说明与实验命令。

不新增通用 skill registry，不重构 Sidecar architecture，不修改 evaluator 或 baseline implementation。

## 实验流程

### Smoke gate

使用新的 run id 对 `driver-circuit-compete` 跑 1 次 full 27-row validation：

```text
profile = relbench_circuit_temporal_reasoning_v1
attempts = 1
agent_timeout_s = 900
prediction_timeout_s = 300
```

只有 attempt 同时为 `authored`、contract-valid、`scored`，且 leakage audit 通过，才进入正式 3-attempt run。Smoke 分数只用于检查明显回退，不加入正式 3-attempt summary。

### Formal comparison

正式 run 使用另一个新 run id，保持 dataset、task、split、Nanobot config、timeouts、RelBench version、cache hashes、evaluator hashes 和 full validation rows 与 comparator 一致，只改变 profile。

固定 comparator 为：

```text
run_id = relbench_circuit_contract_guard_3x_20260712
profile = relbench_contract_guard_v1
MAP = 0.6488683127572017 / 0.6712477954144620 / 0.6968665490887713
median MAP = 0.6712477954144620
recurrent zero-hit cases = 4
```

## 判定顺序

1. **Delivery gate**：3/3 `authored`、contract-valid、`scored`。否则只报告 framework / delivery outcome。
2. **Task-level uplift**：至少 2/3 MAP `> 0.6899661963550854`，且 median MAP `> 0.6712477954144620`。
3. **Case-level uplift**：recurrent zero-hit cases 从 4 降到最多 2。
4. **Leakage gate**：profile、prompt、workspace、trajectory 和 submission 均无 evaluator-only target evidence。

解释规则：

- delivery gate 未过：不能判断 reasoning skill。
- 3 次有效但 task-level gate 未过：结论为无明确 task-level uplift。
- task-level gate 通过但 case-level gate 未过：只能称 aggregate uplift，不能声称解决目标 recurrent failure mode。
- leakage gate 未过：整轮 invalid。

## Testing 与 acceptance criteria

Automated tests 使用 synthetic fixtures，不调用 provider、不下载数据：

1. 新 profile 精确组合 contract card 与 reasoning card。
2. 新 profile 只接受 `driver-circuit-compete`；其他 task 在 authoring 前 fail closed。
3. Rendered prompt 包含 candidate-source audit、generation/ranking separation、source coverage、point-in-time 和 label-free checks。
4. Rendered prompt 不包含任何 concrete validation driver ID、target ID、evaluator path 或 gold-aware condition。
5. 现有四个 profile 的 prompt、workspace、manifest 和 timeout semantics 不变。
6. Cross-profile resume 继续 fail closed。
7. `python -m pytest tests/relbench_sidecar -q`、full tracked test suite、Ruff 和 `git diff --check` 全部通过。
8. Smoke 与正式实验按上述 gate 执行；主 agent 亲自阅读新 trajectories 并完成 leakage audit 后才能报告结果。

## Out of scope

- 自动生成候选或预测的 helper library；
- 使用 validation labels 做 prompt tuning；
- 多轮 evaluator feedback / repair loop；
- 更换 provider、model 或 Nanobot config；
- leaderboard 或 SOTA claim；
- 合并进 public benchmark pool。
