# Generator v3 实验一执行报告

## 1. 当前结论

截至 2026-07-16，三臂 paired materialization 和 18 个 DashScope baseline attempts
均已完成。实验一结论为 `NO-GO — runner-validity gate failed`：
`P1_business_contract` 只有 `1/6` runner-valid，低于 preregistered `4/6`；其余 5 条
都是 timeout，而不是 runner-valid reasoning error。当前结果不能证明隐藏完整解题流程
产生了 temporal planning hardness，也不能进入扩大实验。

本报告只覆盖实验一，不涉及 Generator v3.1、`P2_intent_only`、Hybrid Evaluator、
多数据集扩展或 formal stable-hard admission。

## 2. Frozen sample 与 renderer

Source pool：

`/private/tmp/public_mtts_v3_renderer_complete12_totalorder_20260715`

- `agent_tasks.jsonl` SHA256：
  `7eede38cb9b7f04ea36c2f79054f2f5ee529d56cc6f9920e1010be7e7cf137c7`
- `gold_key.jsonl` SHA256：
  `fd1a228cded3432f8b3c3a9017654057be395c6bc8b0e2e596d594557923e18e`
- selected task count：`6`
- selected programs：每个 distinct program 一条，与 preregistered plan 完全一致

新增 `P1_business_contract` deterministic renderer 只接受这 6 个 frozen
`program_sha256`。题面保留 business goal、最小 data catalog、唯一性所需的 metric
semantics、temporal boundary、eligibility、decision target 和 3–5 个 output fields；
不渲染 node ID、operator token、checkpoint provenance 或 ordered DAG trace。未知
program 以 `business_contract_unsupported_program` fail closed。

Control arms 使用 alias，renderer implementation 未改变：

- `P0_full_plan` → `T_semantic_explicit`
- `P0_5_constraints` → `S_semantic_compact`
- `P1_business_contract` → `business_contract_experiment_one_v1`

## 3. Paired materialization evidence

Primary artifact：

`/private/tmp/public_mtts_v3_experiment_one_paired_v3_20260716`

Repeat artifact：

`/private/tmp/public_mtts_v3_experiment_one_paired_v3_repeat_20260716`

两次独立 materialization 的全部 7 个文件 byte-identical，manifest SHA256 均为：

`a1a73aef550786c2e009ff71fcc7b37f0d8cbfbe74591fc0798f20c9e2411bcd`

Integrity result：

| check | result |
|---|---:|
| variants | `18` |
| tasks per arm | `6` |
| `paired_gold_parity` | `true` |
| rejected source tasks | `0` |
| repeated materialization | byte-identical |

Question length：

| arm | min | median | max |
|---|---:|---:|---:|
| `P0_full_plan` | 3300 | 4214.5 | 4519 |
| `P0_5_constraints` | 3487 | 4395.5 | 4704 |
| `P1_business_contract` | 2126 | 2405.0 | 2620 |

## 4. Verification

- dependency-complete venv：`109 passed` for
  `tests/public_mtts_generator/v3`
- `ruff check public_mtts_generator/v3 tests/public_mtts_generator/v3`：passed
- `git diff --check`：passed
- `ruff check .` 仍有 5 个 pre-existing
  `scripts/audit_public_mtts_v21.py:E402`，不属于本次 diff

## 5. Baseline run ledger

Preregistered common settings：baseline/no-skill、`timeout_s=600`、
`parallel_workers=5`、独立 workspace/session/run lineage。

最初 live config 解析为：

- provider：`volcengine`
- model：`deepseek-v4-flash`
- config SHA256：
  `575edc5e68fd40315dc535e6afd97a9f311a9a62f5117146382facd56cbdda4a`
- `maxTokens=100000`
- `reasoningEffort=none`

`P0_full_plan` run `generator-v3-exp1-p0-full-plan-r1` 的 6/6 attempts 均在 initial
request 阶段返回 `llm_error: Connection error`，无 visible model answer。manifest-bound
evaluation 只把它们记录为 runner failures：

`/private/tmp/public_mtts_v3_experiment_one_runs_20260716/p0_full_plan_summary.md`

随后用 fresh run lineage 在 escalated network 环境做单题 diagnostic probe；结果为
`provider_quota_exceeded`。这确认 Volcengine 当前不可用于本实验，不能把前述 6 条记录
解释为 task failure。

用户随后指定 Nanobot 统一改用阿里云百炼。Local DashScope-compatible config：

- config：`/Users/glenxin/Desktop/Nanobot/nanobot/configs/dashscope.json`
- SHA256：
  `913e94444ead8c3205b1c2c36ad4edde49175047f09b74829a28a54cb21f2b49`
- provider：`custom`（DashScope compatible endpoint）
- model：`deepseek-v4-flash`
- `maxTokens=100000`
- `reasoningEffort=none`

从用户指定的 ignored `/Users/glenxin/Desktop/Nanobot/.envrc` source 三个 env refs；
只验证非空，不读取或记录值。三个 arm 使用同一 config、model、`timeout_s=600` 和
`parallel_workers=5`，分别写入独立 run lineage：

`/private/tmp/public_mtts_v3_experiment_one_dashscope_20260716`

Aggregate result：

| arm | strict pass | runner-valid wrong | timeout |
|---|---:|---:|---:|
| `P0_full_plan` | 3 | 1 (`parse_mismatch`) | 2 |
| `P0_5_constraints` | 0 | 0 | 6 |
| `P1_business_contract` | 1 | 0 | 5 |

Paired outcome：

| task suffix | `P0_full_plan` | `P0_5_constraints` | `P1_business_contract` |
|---|---|---|---|
| `00b12667bc0ae3dfc3106005` | timeout | timeout | timeout |
| `25225f472179413fab56e893` | pass | timeout | timeout |
| `6cbef0c78fe84002116bcdac` | runner-valid `parse_mismatch` | timeout | timeout |
| `84aceadc0d81c467fa8bd182` | pass | timeout | timeout |
| `91e55afdbe3a1a329f3d69c4` | timeout | timeout | timeout |
| `a5abd50f14ad0363b950e77c` | pass | timeout | pass |

Timeout diagnostics：

- P0 的 2 条为 `timeout_with_observable_trajectory`，均停在 `agent_tool_loop`，分别有
  54 和 30 个 logged tool calls；`provider_transient_error_count=0`。
- P0.5 的 6 条均为 `timeout_without_observable_trajectory`：5 条
  `subprocess_startup`、1 条 `initial_model_response_pending`；
  `provider_transient_error_count=0`。
- P1 的 5 条均为 `timeout_without_observable_trajectory` 且停在
  `initial_model_response_pending`；`provider_transient_error_count=0`。

Artifact hashes：

| artifact | SHA256 |
|---|---|
| P0 results | `ce3af88bb9badd749d28790c03d9049f09d76f418df9e742dea672d4b5831e5c` |
| P0.5 results | `8144b2beec87b10c3173043263ae76ca99d16a2aa0deafe8110c11eec0f25833` |
| P1 results | `8f94b795c2e51b8a23d0d569549c8d429b5eddd614652b2369972f83685b95de` |
| P0 scores | `84096c941cc77c866b8e55efd57b869f8f7d643e060d38789c2993180b5d953a` |
| P0.5 scores | `6ce2786db6bcadb9a3d401facde549c63dea5a2a4b5c33b518f4d4bea637b3e1` |
| P1 scores | `6f7e433c783f0daf34dca04445d97fd1a21d45b8f216c6182744b47cc34dec09` |

## 6. Go / no-go

当前状态：`NO-GO — runner-validity gate failed`。

| preregistered gate | observed |
|---|---|
| P1 至少 4/6 runner-valid | fail：`1/6` |
| 至少 3 个 `P0 pass / P1 runner-valid wrong` | fail：`0` |
| P1 failure 主要属于 temporal reasoning taxonomy | fail：5 timeout，0 runner-valid wrong |
| 18 variants paired gold parity | `pass` |

Volcengine 的 7 个 provider-invalid attempts（完整 6 条加 1 条 diagnostic probe）不占用
每题每 arm 的 DashScope baseline attempt。DashScope 的 18 条是本实验的 first baseline
ledger；不能因为 timeout 或分数不理想而 replacement rerun。

## 7. Decision

本轮不进入 Generator v3.1、P2、Hybrid Evaluator 或扩大 stable-hard mining。若后续要
继续研究，必须先另立 runner/provider diagnostic experiment，解释为何短于 P0 的 P1
仍有 5/6 `initial_model_response_pending` timeout，以及为何 P0.5 6/6 无 observable
trajectory；该诊断不能作为本轮 replacement，也不能改变本轮 `NO-GO`。
