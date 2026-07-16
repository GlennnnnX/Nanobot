# Generator v3 P2 Intent-only Feasibility Pilot

## 1. Preregistration

本实验是独立的 4-task feasibility pilot，不属于实验一或 Confirm-10 的 replacement / repeat。
目标是观察只提供 business intent 与最小 data catalog 时，Nanobot 是否能自主提出并执行
一个可操作、自洽、明确承认 under-specification 的分析方案。

P2 不再假设 source hidden gold 是题面的唯一正确答案，因此不得使用 field-level exact
match 作为主 evaluator。原 gold 只作为 evaluator-only non-unique reference 保留，不提供给
runner 或 semantic judge。

### 1.1 Frozen sample

从 Confirm-10 的 10 条 task 中按 `task_id` 排序，greedy 选择前 4 个不同
`program_sha256`，不使用 observed P0/P1 performance：

1. `public_mtts:v3exp:00b12667bc0ae3dfc3106005`
2. `public_mtts:v3exp:25225f472179413fab56e893`
3. `public_mtts:v3exp:6cbef0c78fe84002116bcdac`
4. `public_mtts:v3exp:84aceadc0d81c467fa8bd182`

Source pool：

`/private/tmp/public_mtts_v3_renderer_complete12_totalorder_20260715`

- source `agent_tasks.jsonl` SHA256：
  `7eede38cb9b7f04ea36c2f79054f2f5ee529d56cc6f9920e1010be7e7cf137c7`；
- source `gold_key.jsonl` SHA256：
  `fd1a228cded3432f8b3c3a9017654057be395c6bc8b0e2e596d594557923e18e`。

### 1.2 P2 artifact

Primary：`/private/tmp/public_mtts_v3_p2_intent_pilot4_20260716`

Repeat：`/private/tmp/public_mtts_v3_p2_intent_pilot4_repeat_20260716`

两次独立 materialization 的 3 个文件 byte-identical：

| artifact | SHA256 |
|---|---|
| `p2_intent_manifest.json` | `70aa93fb86e49a299b530d2850946cf4a6c33d9bd783368fe4ad324cf3c4226b` |
| `agent_tasks.p2_intent_only.jsonl` | `ca4a35c64dd198142c92884ead58d431a4160f55bccbc519b350c9755ff42870` |
| `gold_key.p2_intent_only.jsonl` | `3dc14f5a75bb19a6e2d87106fd9ac2cb93c23a65184c637b2e5677e66d4f7c05` |

`intent_only_feasibility_v1` 只披露 natural business objective、source role/column/key/time
catalog、analysis window 与 5-field output contract；明确不指定 metric formula、eligibility、
temporal anchor、join order 或 ranking。Live text audit 未发现 `Metric contract:`、
`Decision target:`、operator/node ID、ordered successor pipeline 或 checkpoint provenance。

Agent 必须返回一个 raw JSON object：

- `decision`
- `metric_definition`
- `temporal_scope`
- `evidence`（2–6 条）
- `uncertainties`（1–4 条）

### 1.3 Hybrid Evaluator freeze

运行前 evaluator aggregate SHA256：

`78eecca6b64b13a8bb6d05561e6e99139f0d91b33da756c2d0a83b5e453eb0e9`

Run manifest 必须绑定该 hash。Hybrid Evaluator 分两层：

1. deterministic：runner status、strict raw JSON、closed schema、non-empty scalar fields、
   evidence/uncertainty count 与 non-empty items；
2. semantic：source-blind rubric 对 `intent_alignment`、`metric_operationality`、
   `temporal_coherence`、`evidence_support`、`uncertainty_handling` 各打 0–2 分。

Local admission rule 固定为每个 dimension ≥1 且 total ≥7。Judge 不接收 hidden gold 或
gold program；`evidence_support` 只判断提交内容内部是否支持 decision，不声称独立验证原始
dataset facts。

Semantic judge freeze：

- provider/model：`dashscope` / `deepseek-v4-flash`；
- endpoint SHA256：
  `5891aed827c4e67b2d7c0c73ea819327ce3f2b6ef72213cd79669486a26b1ead`；
- request controls SHA256：
  `927d7946a6ca59dc9fa3676989b7a9eda57ef9d7c4017523496abe1fc6c05a4a`；
- prompt version：`p2_coherent_analysis_judge_v1`；
- system prompt SHA256：
  `57871921482177187011373769dd6083077fd0ef0b058e3ac8847fc19f3740fa`；
- `temperature=0.0`、`max_tokens=1800`、最多 3 attempts。

Agent 与 judge 使用同一 model，因此本实验只能衡量 same-model coherent-analysis
feasibility，不能作为独立 judge validity 或 headline evidence。

### 1.4 Runner freeze 与 gate

- DashScope no-thinking config SHA256：
  `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a`；
- isolated Nanobot wrapper SHA256：
  `80119e8e9225767f2f6fcef354c6f8b00404d716482931a0de3358b92e6b796b`；
- provider/model：`dashscope` / `deepseek-v4-flash`；
- baseline/no-skill、`parallel_workers=5`、`timeout_s=600`、retries=0；
- 每题一次，共 4 attempts；不 replacement。

Pilot gate：至少 3/4 runner-valid，且至少 2/4 得到 Hybrid Evaluator `pass`。timeout、
deterministic invalid output、semantic failure 与 judge provider failure 分开统计。该 gate 只决定
是否值得继续 P2 evaluator research，不构成 benchmark admission。

## 2. Execution result

Pending.

