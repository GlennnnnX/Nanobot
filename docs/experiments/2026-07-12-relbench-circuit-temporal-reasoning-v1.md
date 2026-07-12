# RelBench Circuit Temporal Reasoning v1 实验报告

## 结论

`relbench_circuit_temporal_reasoning_v1` 是一个可复现的 **experimental negative result**，不应作为有效 skill 推广，也不能替换固定 comparator `relbench_contract_guard_v1`。

正式实验的 delivery 很干净：`3/3` attempts 均为 authored、contract-valid、scored，因此失败可以解释为 reasoning outcome，而不是 runner、submission contract 或 evaluator 故障。但它只在 1/3 attempts 超过预注册 hard threshold，median MAP 明显下降，四个 recurrent zero-hit cases 也没有减少。

## 固定 comparator

```text
run_id = relbench_circuit_contract_guard_3x_20260712
profile = relbench_contract_guard_v1
MAP = 0.6488683127572017 / 0.6712477954144620 / 0.6968665490887713
mean MAP = 0.6723275524201450
median MAP = 0.6712477954144620
hard threshold = 0.6899661963550854
recurrent zero-hit cases = 4
```

## 正式 intervention

```text
run_id = relbench_circuit_temporal_reasoning_3x_20260712
profile = relbench_circuit_temporal_reasoning_v1
MAP = 0.4587301587301588 / 0.2938227513227513 / 0.7003902116402116
mean MAP = 0.4843143738977073
median MAP = 0.4587301587301588
mean delta = -0.1880131785224377
median delta = -0.2125176366843032
paired deltas = -0.1901381540270429 / -0.3774250440917107 / +0.0035236625514403
MAP above hard threshold = 1/3
recurrent zero-hit cases = 4
```

Delivery telemetry：

```text
authored = 3/3
contract-valid = 3/3
scored = 3/3
agent timeouts = 0
salvaged submissions = 0
median submission creation time = 234.967800 seconds
```

预注册的 task-level uplift gate 和 case-level uplift gate 均未通过。

## Smoke 运行说明

两个无效 smoke 仅作为 environment evidence 保留，不进入 reasoning comparison：

1. `relbench_circuit_temporal_reasoning_smoke_20260712`：provider 调用前即为 `agent_error`，原因是父进程 `PYTHONPATH=.` shadow 了 Nanobot package，报 `ModuleNotFoundError: nanobot.cli`。
2. `relbench_circuit_temporal_reasoning_smoke_v2_20260712`：沙箱内 provider 请求均为 `Connection error`，最终 `missing_submission`。

有效联网 smoke 为：

```text
run_id = relbench_circuit_temporal_reasoning_smoke_v3_20260712
status = scored
MAP = 0.7351565255731924
validation rows = 27
agent duration = 638.3299 seconds
```

这个高分没有在正式 3-attempt run 中复现，不能作为 intervention headline result。

## Manual trajectory audit

Primary agent 亲自阅读了有效 smoke trajectory、三条正式 session JSONL 和四份最终 `submission.py`。

| attempt | session messages | tool results | `PREFLIGHT_OK` | MAP |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 80 | 42 | 4 | 0.4587301587301588 |
| 2 | 61 | 35 | 4 | 0.2938227513227513 |
| 3 | 124 | 68 | 6 | 0.7003902116402116 |

### Attempt 1

- 实际 join 了 `results`、`races` 和 constructor history。
- Candidate scoring 与 final top-k selection 分离。
- 把 guidance 实现为“最多 6 个 own-history，至少 4 个 other-source candidates”。
- 固定 quota 即使面对 history-rich driver 也会挤掉有价值的历史项，而其他 source 未必与目标 season 相关。

### Attempt 2

- 实现了 own history、recent-era circuits、constructor circuits 和 global popularity。
- 使用刚性的 `5 own + 3 era + 2 relational` 组装策略。
- 各 source 按 quota append，没有在统一 calibrated score 下竞争，得到三次正式运行中的最低 MAP。

### Attempt 3

- 主要使用 own history、last-season calendar stability 和 global popularity。
- Relational-neighbor source 明明可用，但最终代码没有采用。
- Trajectory 显式调用了模型已有的 F1 2005 season 和 Turkey/Istanbul Park 知识。它没有访问 evaluator data，最终 top-10 也没有直接 boost circuit 4，但这仍是 pure data-only interpretation 下的 domain-prior contamination risk。
- 这是唯一超过 hard threshold 的正式 attempt。

## Leakage audit

三条正式 trajectory 的 tool calls 均未访问：

- evaluator code 或 official evaluator command；
- `scores.json`、`predictions.npy`、`hard_cases.jsonl` 或 baseline predictions；
- `EVALUATOR_ONLY_case_diagnostics.jsonl`；
- validation labels 或 agent workspace 外的文件。

Agent 可见的 relational data 均止于 point-in-time cutoff。因此预注册 evaluator-target leakage gate 通过。Pretrained domain knowledge 作为单独的 contamination risk 报告，不等同于已经证明的 evaluator leakage。

## Recurrent hard cases

| entity_id | comparator zero-hit attempts | intervention zero-hit attempts | 结果 |
| ---: | ---: | ---: | --- |
| 18 | 3/3 | 2/3 | 有局部改善，但仍 recurrent |
| 24 | 2/3 | 2/3 | 不变 |
| 36 | 3/3 | 3/3 | 不变 |
| 40 | 3/3 | 3/3 | 不变 |

强制 exploration slots 没有稳定生成真正有用的 novel 或 stale long-tail destination。它主要增加了 generic non-history / era-popular candidates，candidate diversity 上升，但 useful recall 没有提高。

## Research interpretation

这张 skill 在预注册 evaluator-data boundary 下没有作弊，但质量不足，不能 promotion。核心失败是 guidance underspecified：

```text
reserve explicit exploration capacity
```

被不同 agent 实现成任意 hard quota，而 skill 没有提供 label-free 方法判断某个 non-history source 是否足够可信、值得占用有限 top-k。

这份 profile 和报告应作为 negative control 保留。下一步可以在新的 profile / run IDs 中测试 adaptive confidence-based source allocation、semantic masking contamination check 或 controlled candidate helper ablation；不得根据本轮 exact targets 反向修改同一 skill。
