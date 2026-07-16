# Generator v3 实验一执行报告

## 1. 当前结论

截至 2026-07-16，三臂 paired materialization 和使用修正 DashScope no-thinking config 的
Round 3 共 18 个 baseline attempts 均已完成。三个 arm 都固定
`parallel_workers=5`、`timeout_s=600`、retries=0、baseline/no-skill。

当前实验决策为 `NO-GO — paired hardness gate failed`。Round 3 的
`P1_business_contract` 达到 `4/6` runner-valid，其中 `2 pass + 2 runner-valid wrong`；
`P0_full_plan` 为 `6/6` runner-valid 且 post-hoc gold-bound 全对。因此只有 2 个
`P0 pass / P1 runner-valid wrong` paired cases，低于 preregistered 3 个。另有 2 条 P1
timeout，均是 observable `agent_tool_loop` / non-convergence，不计为 planning evidence。

同时发现 preregistered generic evaluator 没有消费
`generator_v3_simple_fields_v1` 的 field-level gold，只验证 parse/schema。原 Round 3
manifest-bound scores 因而不能用于正确性结论；修正 evaluator 后触发预期的
`evaluator drift` fail-closed。下文的 field-level scores 明确标为
`unmanifested_auxiliary`，只能支持本轮 engineering decision，不能称为 formal headline。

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

- `python3 -m pytest -q tests/hybrid_benchmark`：`346 passed`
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

## 6. Round 1 go / no-go

Round 1 状态：`NO-GO — runner-validity gate failed`。

| preregistered gate | observed |
|---|---|
| P1 至少 4/6 runner-valid | fail：`1/6` |
| 至少 3 个 `P0 pass / P1 runner-valid wrong` | fail：`0` |
| P1 failure 主要属于 temporal reasoning taxonomy | fail：5 timeout，0 runner-valid wrong |
| 18 variants paired gold parity | `pass` |

Volcengine 的 7 个 provider-invalid attempts（完整 6 条加 1 条 diagnostic probe）不占用
每题每 arm 的 DashScope baseline attempt。DashScope 的 18 条是本实验的 first baseline
ledger；不能因为 timeout 或分数不理想而 replacement rerun。

## 7. Round 1 decision

本轮不进入 Generator v3.1、P2、Hybrid Evaluator 或扩大 stable-hard mining。若后续要
继续研究，必须先另立 runner/provider diagnostic experiment，解释为何短于 P0 的 P1
仍有 5/6 `initial_model_response_pending` timeout，以及为何 P0.5 6/6 无 observable
trajectory；该诊断不能作为本轮 replacement，也不能改变本轮 `NO-GO`。

## 8. Post-baseline runner/provider diagnostic

该 diagnostic 使用全新 run lineage，不计入或覆盖上述 18 attempts。用户确认旧配置虽然
指向 DashScope-compatible endpoint，但使用了 `provider=custom` / `providers.custom`；
因此 Nanobot 没有命中 DashScope-specific `thinking_style=enable_thinking`。修正后直接复用：

`/Users/glenxin/.codex/worktrees/8326/Nanobot/nanobot_probe/configs/dashscope_no_thinking_100k.json`

Config SHA256 为
`f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a`，其
`agents.defaults.provider=dashscope`、唯一 provider block 为 `providers.dashscope`，
`reasoningEffort=none`。Live manifest 解析为 provider `dashscope`、model
`deepseek-v4-flash`；runtime request 使用 `extra_body={"enable_thinking": false}`。

Short health probes 均返回 exact payload 且无 provider error：

| probe | success | duration range |
|---|---:|---:|
| workers=5 concurrent | 5/5 | 3.9436–4.9418s |
| workers=1 sequential | 5/5 | 3.3442–4.4637s |

同一条先前 timeout 的 exact P1 task
`public_mtts:v3exp:25225f472179413fab56e893` 在 workers=1、300s diagnostic 中仍 timeout，
但已从 initial-response wait 转为 observable `agent_tool_loop`：initial response 5.383s，
`reasoning_deltas=0`，41 logged tool calls，checkpoint iteration 35，
`provider_transient_error_count=0`。结果 SHA256：
`a64f58da8a190aa60d97617fa39aaa3c67298db7679a3ba76782e2d80c43b386`。

对原先五条 P1 initial-response timeout task 做 workers=5、120s diagnostic 后，5/5 都在
5.178–8.211s 完成 initial response，且全部进入 `agent_tool_loop`；没有
`reasoning_deltas` 或 provider transient error。它们仍全部达到 120s diagnostic timeout，
但分别产生 12–55 logged tool calls，checkpoint iteration 为 8–13。结果 SHA256：
`79aba4fd52a1a4cd216dfdc6f6d207d657c5f586f9cfe034e6e72fe92ce73040`。

结论：旧 P1 的 `initial_model_response_pending` 主要由 provider identity 配置错误导致；
改为原生 `dashscope` 后该故障不再复现。剩余 timeout 是可观察的 agent tool-loop /
non-convergence 问题，仍不构成 runner-valid temporal planning failure。因此原实验保持
`NO-GO`，下一轮正式 baseline 可以使用修正配置重新预注册，但不能与旧结果合并。

## 9. Round 2 preregistration — DashScope no-thinking

Round 2 是新的完整 18-attempt baseline，不是 Round 1 replacement 或 resume。开始任何
attempt 前固定以下 lineage：

- paired artifact：
  `/private/tmp/public_mtts_v3_experiment_one_paired_v3_20260716`；
- paired manifest SHA256：
  `a1a73aef550786c2e009ff71fcc7b37f0d8cbfbe74591fc0798f20c9e2411bcd`；
- config：
  `/Users/glenxin/.codex/worktrees/8326/Nanobot/nanobot_probe/configs/dashscope_no_thinking_100k.json`；
- config SHA256：
  `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a`；
- effective provider/model：`dashscope` / `deepseek-v4-flash`；
- `reasoningEffort=none`，runtime request 必须包含
  `extra_body={"enable_thinking": false}`；
- baseline/no-skill、`timeout_s=600`、`parallel_workers=5`、retries=0；
- 每个 task 每个 arm 只运行一次，共 18 attempts；
- output root：
  `/private/tmp/public_mtts_v3_experiment_one_dashscope_no_thinking_round2_20260716`；
- run IDs：
  `generator-v3-exp1-r2-p0-full-plan`、
  `generator-v3-exp1-r2-p0-5-constraints`、
  `generator-v3-exp1-r2-p1-business-contract`。

Round 2 继续使用 Round 1 的 preregistered gate：P1 至少 4/6 runner-valid；至少 3 个
`P0 pass / P1 runner-valid wrong` paired cases；P1 valid failures 主要属于 join、temporal
anchor、scope、aggregation 或 ranking；全部 18 variants 保持 paired gold parity。
timeout、provider、runner、JSON/schema 与 reasoning failure 分开统计。Round 2 只与自身三个
arms 做 paired comparison，不与 Round 1 或 post-baseline diagnostic 合并计数。

## 10. Round 2 execution incident — shared runtime contention

Round 2 的 `P0_full_plan` 开始后发现另一个独立 Codex session 正在同机运行
`public-mtts-v21-thinking-control-fix-transfer8-explicit-off-baseline`，并共享
`/Users/glenxin/Desktop/Nanobot/nanobot/.venv` 与同一 no-thinking config。该外部 run
不是本实验的一部分，且在 P0 启动前未被报告或纳入 preregistration。

P0 的前五个 workers 均启动了 Nanobot process，但 600s 内没有 provider TCP socket、
assistant output、tool call 或 runtime checkpoint。Read-only `sample` / `lsof` evidence
显示 process 阻塞于读取共享 venv 的 Python bytecode，例如
`click/__pycache__/decorators.cpython-311.pyc`。第六条在前五条 timeout 后启动，也阻塞于
读取 `openai/types/responses/__pycache__/*.pyc`，同样没有 provider request。最终 6/6：

- `run_error=timeout`；
- `classification=timeout_without_observable_trajectory`；
- `last_observable_phase=initial_model_response_pending`；
- `provider_transient_error_count=0`；
- `logged_tool_call_count=0`。

P0 results SHA256：
`599d5e4486a941de515974f95ba546b4cc4c6ef3c367ecae97a0b4bf82da8ced`。

这些 attempts 保留为 Round 2 environment-invalid ledger，不替换、不计为 planning evidence。
为避免把已确认的 shared-runtime I/O contention 扩散到另外 12 attempts，P0.5 与 P1 在
外部 v2.1 run 释放共享 runtime 前没有启动。Round 2 因此尚未形成完整 paired baseline。

## 11. Round 3 preregistration — clean released runtime

用户确认外部 v2.1 run 已结束。开始任何 Round 3 attempt 前，read-only process check
未发现 `nanobot agent` 或 `run_nanobot_pool`；Round 3 output root 不存在。Round 2 保留为
environment-invalid ledger，不 resume、不补跑、不与 Round 3 合并。

Round 3 固定：

- paired artifact 与 manifest SHA256 沿用 Round 2 preregistration；
- no-thinking config SHA256：
  `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a`；
- provider/model：`dashscope` / `deepseek-v4-flash`；
- baseline/no-skill、`timeout_s=600`、`parallel_workers=5`、retries=0；
- 三个 arms 顺序启动，每个 arm 内使用 5 workers；
- 每个 task 每个 arm 一次，共 18 attempts；
- output root：
  `/private/tmp/public_mtts_v3_experiment_one_dashscope_no_thinking_round3_20260716`；
- run IDs：
  `generator-v3-exp1-r3-p0-full-plan`、
  `generator-v3-exp1-r3-p0-5-constraints`、
  `generator-v3-exp1-r3-p1-business-contract`。

Admission gate 与 failure taxonomy 不变：P1 至少 4/6 runner-valid；至少 3 个
`P0 pass / P1 runner-valid wrong`；P1 valid failures 主要属于 join、temporal anchor、
scope、aggregation 或 ranking；18 variants paired gold parity 必须保持。timeout、provider、
runner、JSON/schema 与 reasoning failure 分开统计。

### 11.1 Runtime preflight addendum

外部 process 释放后，原共享 `.venv` 仍出现 host-level slow read：serial
`nanobot agent --help` 在 300s 内未完成。Round 3 尚未开始 attempts，因此在保持 config、
model、task、timeout 和 concurrency 不变的前提下，使用同一 `uv.lock` 构建独立 runtime：

- executable：`/private/tmp/nanobot_round3_runtime3_20260716/bin/nanobot`；
- Python：`3.11.15`；Nanobot：`0.2.1`；
- dependency lock SHA256：
  `24d27cad6cf3d0c2222a806a8e667fb36d0bcae60cb410df59a262209aa23888`；
- frozen source snapshot aggregate SHA256：
  `92719cd3def9a9c79b05dbefe5566a06cdbd474b95b3aba9cb2b10d87e595712`；
- wrapper SHA256：
  `80119e8e9225767f2f6fcef354c6f8b00404d716482931a0de3358b92e6b796b`。

Local CLI startup 为 3.3242s；同一 no-thinking config 的 network preflight 在 4.9238s
返回 exact payload，且无 provider error。三个 Round 3 arms 必须全部使用该 executable；
不得在 arm 之间切回 shared venv。

## 12. Round 3 execution result

Round 3 使用上述 isolated runtime 和同一修正 config 完成全部 18 attempts。Manifest
逐 arm 记录 `runner.parallel_workers=5`、`timeout_s=600`、retries=0；没有在 run 中途
修改并发或替换 attempt。

Runner result：

| arm | runner-valid | timeout | timeout attribution |
|---|---:|---:|---|
| `P0_full_plan` | 6 | 0 | n/a |
| `P0_5_constraints` | 3 | 3 | observable `agent_tool_loop` / non-convergence |
| `P1_business_contract` | 4 | 2 | observable `agent_tool_loop` / non-convergence |

P0.5 timeout task suffix 为 `25225f...`、`91e55a...`、`a5abd5...`；P1 timeout 为
`00b126...`、`91e55a...`。所有 5 条 timeout 均有 persisted prompt、logged tool calls 和
runtime checkpoint，`provider_transient_error_count=0`。因此它们不是 provider、startup、
JSON-schema 或 invisible reasoning failure，也不计入 runner-valid wrong。

Artifact hashes：

| artifact | SHA256 |
|---|---|
| P0 manifest | `c3c60d84af03d1e1d384c18407c72f0130fac2b8ae1b6b9308f49c3f59ba6e16` |
| P0 results | `c480d889f0bcf2cf5d529dad268aa7ed308a8276242178d901deba8128add863` |
| P0.5 manifest | `8ea37c3638a4e308a741218a14b91ab549ca300ade6c5e6c085edae3b4391743` |
| P0.5 results | `479e8eaefdeadfb4ff30d83e99072405dcaf4ae50db6fa0e864a1a7d78734b9d` |
| P1 manifest | `c63915b1e515e8b30363f773356dcdae1ccf5f66967b253a03df9158a7c0bade` |
| P1 results | `27ce4cdc7ff6a039eb1d3af5f63230f0e65c3453a98bd8f20ac920302cc1d0c6` |

## 13. Scorer audit、paired analysis 与 decision

Run 后审计发现 generic `raw_json` evaluator 只从 legacy
`numeric_answers` / `temporal.windows` / exact specs 读取 field checks，没有把 Generator v3
的 `scoring.contract=generator_v3_simple_fields_v1` 映射到 gold-bound components。于是原
manifest-bound `${arm}_scores.jsonl` 把所有 runner-valid、schema-valid JSON 都错误标为
pass。它们保留为审计 evidence，但明确 superseded，不用于本节 correctness 或 gate。

最小 deterministic adapter 只识别该 contract：

- `identifier` / `string` / `boolean` → exact `selection`；
- `integer` / `number` → tolerance-aware `numeric`；
- `date` / `datetime` → exact scalar `temporal`。

由于 adapter 是 run 后修改，official evaluation 正确拒绝并报
`evaluator drift: manifest=feffa4a3... current=31e5eef8...`。因此使用
`--allow-unmanifested` 生成独立 `${arm}_goldbound_aux_scores.jsonl`，summary 的
`trust_status=unmanifested_auxiliary` 且 `headline_total_scores=0`。没有修改 run manifest、
source task、gold、validation、scorer metadata 或 expected output schema。

Auxiliary field-level paired result：

| task suffix | `P0_full_plan` | `P0_5_constraints` | `P1_business_contract` |
|---|---|---|---|
| `00b12667bc0ae3dfc3106005` | pass | pass | timeout |
| `25225f472179413fab56e893` | pass | timeout | runner-valid wrong |
| `6cbef0c78fe84002116bcdac` | pass | pass | runner-valid wrong |
| `84aceadc0d81c467fa8bd182` | pass | pass | pass |
| `91e55afdbe3a1a329f3d69c4` | pass | timeout | timeout |
| `a5abd50f14ad0363b950e77c` | pass | timeout | pass |

两个 P1 runner-valid wrong 都是 substantive、cascading planning errors：

- `25225f...` 选错 `store_id`，把 `segment_end` 从 `2016-05-05` 错定为
  `2016-05-04`，`visitor_to_reserved_ratio` 从 `1.8333...` 算成 `3.3333...`；
- `6cbef0...` 选错 `store_id` 和 booking/visit temporal anchor，继而把
  `lead_time_gap` 从 `0.4583...` 算成 `18.9401...`、`response_change` 从 40 算成 43。

Gate decision：

| preregistered gate | Round 3 observed | result |
|---|---|---|
| P1 至少 4/6 runner-valid | `4/6` | pass |
| 至少 3 个 `P0 pass / P1 runner-valid wrong` | `2` | **fail** |
| P1 valid failures 主要属于 planning taxonomy | 2/2 为 selection/ranking + temporal scope/anchor + downstream aggregation | pass，但样本少 |
| 18 variants paired gold parity | `true` | pass |

最终状态：`NO-GO — paired hardness gate failed`。Round 3 提供了 2 个符合预期机制的
paired signal，但未达到预注册阈值；另外 scorer preregistration gap 使 field-level score
只能作为 post-hoc auxiliary evidence。不得将本轮称为 formal stable-hard 或 headline，
也不应进入 Generator v3.1、P2、Hybrid Evaluator 或多数据集扩展。

Gold-bound auxiliary hashes：

| artifact | SHA256 |
|---|---|
| P0 scores | `78f462e6a33daaa353403177465411f3b77e81e3125d5eab189c83fc72cc8417` |
| P0.5 scores | `0e8206bc94f16a8f5739cbd8c8088a85b0a60b5bf7bec14a08138ce7cc9692e4` |
| P1 scores | `d5a9207741b788da187f65a2ac04cfeb2f098f448de5f580fb9a99fe70da42b1` |
