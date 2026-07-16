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

Pending.

