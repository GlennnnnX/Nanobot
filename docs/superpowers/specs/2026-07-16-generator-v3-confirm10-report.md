# Generator v3 P0/P1 Confirm-10 实验报告

## 1. Preregistration

本实验是实验一之后的独立 confirmatory run，不替换或合并 Round 1–3 ledger。目标是用
10 条 verified Recruit episodes 比较 `P0_full_plan` 与 `P1_business_contract`，观察隐藏
完整执行计划后的 runner-valid temporal planning gap。

### 1.1 Frozen sample

Source engineering pool：

`/private/tmp/public_mtts_v3_renderer_complete12_totalorder_20260715`

- source tasks：12；6 个 program 各 2 条；
- `agent_tasks.jsonl` SHA256：
  `7eede38cb9b7f04ea36c2f79054f2f5ee529d56cc6f9920e1010be7e7cf137c7`；
- `gold_key.jsonl` SHA256：
  `fd1a228cded3432f8b3c3a9017654057be395c6bc8b0e2e596d594557923e18e`；
- source status：`provisional_verified_not_hardness_screened`，不是 formal gold-valid 或
  stable-hard pool。

Sample 包含实验一原有 6 条：

1. `public_mtts:v3exp:00b12667bc0ae3dfc3106005`
2. `public_mtts:v3exp:25225f472179413fab56e893`
3. `public_mtts:v3exp:6cbef0c78fe84002116bcdac`
4. `public_mtts:v3exp:84aceadc0d81c467fa8bd182`
5. `public_mtts:v3exp:91e55afdbe3a1a329f3d69c4`
6. `public_mtts:v3exp:a5abd50f14ad0363b950e77c`

新增任务在任何 model attempt 前，从剩余 6 条 verified episodes 中按 `task_id`
lexicographic order 取前 4 条，避免按预期难度或 observed model performance 选择：

7. `public_mtts:v3exp:8c9707269ee7da56d0087e81`
8. `public_mtts:v3exp:9e3a726d97c27ac2ad53d55e`
9. `public_mtts:v3exp:a6678ee0e17a7195b4f63763`
10. `public_mtts:v3exp:bcfe383c80b496954a811aec`

这 4 条覆盖 4 个不同 program。Source revalidation 对每条均记录 pandas/DuckDB node
agreement、2 个 metamorphic checks、全部 declared source-role necessity checks 和
`SELECT_TOP` total order。

### 1.2 Paired materialization

Primary artifact：

`/private/tmp/public_mtts_v3_confirm10_p0_p1_20260716`

Repeat artifact：

`/private/tmp/public_mtts_v3_confirm10_p0_p1_repeat_20260716`

两次独立 materialization 的 5 个文件 byte-identical，manifest SHA256 均为：

`a2530f0d038a6695a309f6d16c2820e685bc714d372b14926700542f77c6e835`

| check | result |
|---|---:|
| arms | `P0_full_plan`, `P1_business_contract` |
| tasks per arm | 10 |
| total variants | 20 |
| `paired_gold_parity` | `true` |
| rejected source tasks | 0 |
| repeat materialization | byte-identical |

### 1.3 Scorer freeze

运行前 evaluator aggregate SHA256 固定为：

`31e5eef899670c115fc098cf73bdaadc5b178793149e9d5d5f9458f6184092a5`

其中 `hybrid_benchmark/evaluator.py` SHA256 为：

`52815eb405c9ebbb17e36837eb312092093c5c8ce40ee6c9b363d40a0e5d7f73`

该 evaluator 原生消费 `generator_v3_simple_fields_v1`：identifier/string/boolean 做
exact `selection` checks，integer/number 做 tolerance-aware `numeric` checks，
date/datetime 做 exact `temporal` checks。每个 run manifest 必须在 attempts 开始前记录
该 aggregate hash；evaluation 时若 hash drift 必须 fail closed。最终 scores 与 summary
必须是 `manifest_bound`，不得使用 `--allow-unmanifested` 支撑结论。

### 1.4 Runtime freeze

- config：
  `/Users/glenxin/.codex/worktrees/8326/Nanobot/nanobot_probe/configs/dashscope_no_thinking_100k.json`；
- config SHA256：
  `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a`；
- provider/model：`dashscope` / `deepseek-v4-flash`；
- `reasoningEffort=none`，runtime request 应使用
  `extra_body={"enable_thinking": false}`；
- isolated executable：
  `/private/tmp/nanobot_round3_runtime3_20260716/bin/nanobot`；
- wrapper SHA256：
  `80119e8e9225767f2f6fcef354c6f8b00404d716482931a0de3358b92e6b796b`；
- Nanobot `0.2.1`、Python `3.11.15`、dependency lock SHA256
  `24d27cad6cf3d0c2222a806a8e667fb36d0bcae60cb410df59a262209aa23888`。

两个 arms 都固定 baseline/no-skill、`parallel_workers=5`、`timeout_s=600`、retries=0；
每题每 arm 只跑一次，共 20 attempts。两个 arms 使用独立 run ID、manifest、results、
workspace 和 session namespace。不得在 run 中途修改并发、timeout、provider 或 model。

### 1.5 Analysis contract

Primary paired metrics：

- P0/P1 各自的 runner-valid、strict pass、runner-valid wrong、timeout counts；
- `P0 pass / P1 runner-valid wrong` paired count；
- `P0 pass / P1 pass`、`P0 non-pass / P1 pass` 和含 timeout 的 paired counts；
- 原有 6 条与新增 4 条分层结果；
- runner/provider/timeout/JSON-schema 与 field-level reasoning failure 分开统计；
- P1 runner-valid wrong 按 selection/ranking、join/mapping、temporal anchor/scope、
  aggregation/metric 分类。

这是 descriptive confirmatory experiment，不预注册 formal stable-hard admission threshold。
结果不得与实验一 Round 3 合并成独立 attempts，也不得称为 headline。

## 2. Execution result

两个 arms 均完成，未 resume、未 replacement、未在 run 中途修改 settings：

| item | `P0_full_plan` | `P1_business_contract` |
|---|---|---|
| run ID | `generator-v3-confirm10-p0-full-plan-r1` | `generator-v3-confirm10-p1-business-contract-r1` |
| manifest identity | `11f4a54c7c4f52b869488316f23cb91a8400ff9d0579cf068555077aaf43b88b` | `e5831b2adc23e4f4f5caf889d3244728ac0285360ee5a60d9ff5ceeef8d11359` |
| evaluation identity | `78c365ccd166ca5dfa0401f8d50f34314670f6c1ba575749c9788d167fe73dee` | `d40215f647a708beb4316241372a0cb9906258bce320e18ea6022dd81c20682e` |
| evaluator SHA256 | `31e5eef899670c115fc098cf73bdaadc5b178793149e9d5d5f9458f6184092a5` | same |
| config SHA256 | `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a` | same |
| `parallel_workers` | 5 | 5 |
| `timeout_s` | 600 | 600 |
| evaluation trust | `manifest_bound` | `manifest_bound` |

两个 manifests 都绑定 clean git commit `ef0d5adc8dde93f4632f90c1a1804cecdb19316e`、
provider/model `dashscope` / `deepseek-v4-flash` 和 baseline/no-skill profile。

## 3. Aggregate result

| arm | runner-valid | strict pass | runner-valid wrong | timeout |
|---|---:|---:|---:|---:|
| `P0_full_plan` | 8/10 | 6/10 | 2/10 | 2/10 |
| `P1_business_contract` | 4/10 | 2/10 | 2/10 | 6/10 |

从 P0 到 P1：

- runner-valid rate：80% → 40%，下降 40 percentage points；
- strict pass rate：60% → 20%，下降 40 percentage points；
- runner-valid wrong 数量相同，均为 2；
- timeout：2 → 6，增加 4。

P0 的两个 runner-valid wrong 分别为 `parse_mismatch` 和
`selection + numeric + temporal mismatch`。P1 的两个 runner-valid wrong 都是
`selection + numeric + temporal mismatch`。

全部 8 个 timeout（P0 两个、P1 六个）均为
`timeout_with_observable_trajectory`，最后阶段是 `agent_tool_loop`，
`provider_transient_error_count=0`。它们是 agent loop/non-convergence，不是 provider、
startup、hidden thinking、JSON-schema 或无轨迹 runner failure。

## 4. Paired matrix

| cohort | task suffix | P0 | P1 |
|---|---|---|---|
| existing | `00b12667bc0ae3dfc3106005` | runner-valid `parse_mismatch` | timeout |
| existing | `25225f472179413fab56e893` | runner-valid wrong | pass |
| existing | `6cbef0c78fe84002116bcdac` | pass | timeout |
| existing | `84aceadc0d81c467fa8bd182` | pass | pass |
| new | `8c9707269ee7da56d0087e81` | pass | timeout |
| existing | `91e55afdbe3a1a329f3d69c4` | pass | runner-valid wrong |
| new | `9e3a726d97c27ac2ad53d55e` | timeout | runner-valid wrong |
| existing | `a5abd50f14ad0363b950e77c` | timeout | timeout |
| new | `a6678ee0e17a7195b4f63763` | pass | timeout |
| new | `bcfe383c80b496954a811aec` | pass | timeout |

Paired outcome counts：

| outcome | count |
|---|---:|
| `P0 pass / P1 pass` | 1 |
| `P0 pass / P1 runner-valid wrong` | 1 |
| `P0 pass / P1 timeout` | 4 |
| `P0 runner-valid wrong / P1 pass` | 1 |
| `P0 runner-valid wrong / P1 timeout` | 1 |
| `P0 timeout / P1 runner-valid wrong` | 1 |
| `P0 timeout / P1 timeout` | 1 |

在 6 个 P0 strict-pass pairs 中，P1 只有 1 pass、1 runner-valid wrong、4 timeout。
因此 observed gap 主要来自 P1 non-convergence，而不是 runner-valid wrong 增多。

## 5. Existing/new cohort split

| cohort | arm | pass | runner-valid wrong | timeout |
|---|---|---:|---:|---:|
| existing 6 | P0 | 3 | 2 | 1 |
| existing 6 | P1 | 2 | 1 | 3 |
| new 4 | P0 | 3 | 0 | 1 |
| new 4 | P1 | 0 | 1 | 3 |

新增 4 条里，P1 没有 strict pass，但 3/4 是 timeout；唯一 runner-valid wrong
`9e3a7...` 的 P0 也是 timeout，所以新增 cohort 没有形成 clean
`P0 pass / P1 runner-valid wrong` pair。

## 6. P1 reasoning failure taxonomy

`91e55...` 是唯一 clean `P0 pass / P1 runner-valid wrong` pair。P1 选错映射后的
Air/HPG pair，将 HPG episode start 从 `2017-03-10` 错为 `2017-03-11`，visit successor
从 `2017-03-11` 错为 `2017-03-12`，并把 visitors 从 85 错为 65。这属于
join/mapping + selection/ranking + temporal anchor 的 cascading planning error。

新增 `9e3a7...` 的 P1 也出现 substantive error：选错 `store_id` 和 booking/visit
anchors，并把 `lead_time_gap` 从 `2.4236...` 算成 `-5.0032...`、`response_change` 从
30 算成 43。但其 P0 timeout，不能用于 clean disclosure-effect pair。

## 7. Interpretation

本轮显示隐藏完整 plan 会显著降低 end-to-end completion：P1 runner-valid 与 strict-pass
rates 都比 P0 低 40 percentage points。但 evidence 更接近
`planning-induced non-convergence / budget hardness`：P1 多出 4 个 observable tool-loop
timeouts，而 clean `P0 pass / P1 runner-valid wrong` 只有 1/10。

因此当前结论是：

- 有 disclosure-sensitive execution-hardness signal；
- 有 1 个干净、机制一致的 temporal planning error pair；
- 尚无强证据表明 P1 稳定地产生 runner-valid temporal reasoning errors；
- 不能把 timeout 差异称为 formal reasoning hardness 或 stable-hard；
- 该 10-task result 保持 engineering/descriptive，`headline_total_scores=0`。

## 8. Artifact hashes

Output root：

`/private/tmp/public_mtts_v3_confirm10_dashscope_no_thinking_20260716`

| artifact | SHA256 |
|---|---|
| P0 experiment manifest | `0571010c5ebbad137000bdab0feb7e8d8af05ecab12b78c2b7f572569fb99fb2` |
| P0 results | `375201eba6b6351ea242f332a161543cd792fdb03617c01906f665951501ee38` |
| P0 scores | `e0c85481e2867bed1de42efb2842509ff77c43b69da700f02fa8e769674ceb8b` |
| P0 evaluation manifest | `747416c119b7f4231e51f4a6ddd2128a1d9981e7194a3166f480ca71875e49e1` |
| P1 experiment manifest | `a6993fccdb7da8d756c3e49a80b40ad2c7df9acdd6e3f91622039df6f561ebbf` |
| P1 results | `a09c0cfafe6f550b1697317d731299c42af8dfb0595ced21afcad5cd22457d4a` |
| P1 scores | `ffbb7679d93b6c7106e3541b39fd5c99bd0c7c1d824b7bb27f8fe1fe93260802` |
| P1 evaluation manifest | `9b7853cff5b3dfd11dc3274f51ccfa4bd39199f9769068407a8658babbfd19bc` |

## 9. Verification

- `python3 -m pytest -q tests/hybrid_benchmark`：`346 passed`；
- dependency-complete venv：`109 passed` for `tests/public_mtts_generator/v3`；
- targeted `ruff check`：passed；
- both summaries：`trust_status=manifest_bound`；
- both evaluation manifests validated current evaluator and exact result/score lineage；
- `git diff --check`：passed。
