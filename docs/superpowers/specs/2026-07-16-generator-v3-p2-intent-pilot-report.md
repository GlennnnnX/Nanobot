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

Run ID：`generator-v3-p2-intent-pilot4-r1`

| frozen field | observed |
|---|---|
| run manifest identity | `fb320b60cc07fb56e92264e8276319ed189d9edd667fc7ba321b10f12ae2ecba` |
| evaluator SHA256 | `78eecca6b64b13a8bb6d05561e6e99139f0d91b33da756c2d0a83b5e453eb0e9` |
| git commit | `d7d8cc13b8797af90a6a32e3f199a498d74b50e4`，clean |
| provider/model | `dashscope` / `deepseek-v4-flash` |
| config SHA256 | `f91c6e0b648793267ab7f2bd002b7a815ad758321a2bf644156c0e9c72ebf45a` |
| `parallel_workers` | 5（4 tasks 同时运行） |
| `timeout_s` | 600 |
| attempts | 4/4 newly run，0 resume/replacement |

Runner result：`4/4 runner-valid`，没有 timeout、provider、runner 或 empty-answer failure。

## 3. Hybrid Evaluation result

Evaluation manifest identity：

`46b00ead93a7ecc91f4968cac02c9355f4930fd37563c7a503821e21fcb23bd9`

| task suffix | deterministic | semantic judge | final |
|---|---|---|---|
| `00b12667bc0ae3dfc3106005` | `schema_mismatch` | not called | fail |
| `25225f472179413fab56e893` | pass | 7/10，all dimensions ≥1 | pass |
| `6cbef0c78fe84002116bcdac` | `schema_mismatch` | not called | fail |
| `84aceadc0d81c467fa8bd182` | pass | 9/10，all dimensions ≥1 | pass |

Aggregate：

- runner-valid：4/4；
- deterministic-valid：2/4；
- semantic judge pass：2/2 eligible；
- final Hybrid Evaluator pass：2/4；
- judge provider failure：0；两次 judge calls 都在 attempt 1 成功。

两个 deterministic failures 都生成了完整的 5-field analysis content，但 final answer 带
`json` prefix / closing Markdown fence，违反 strict raw JSON contract。它们未进入 semantic
judge，也没有被后处理为 pass。

`25225...` 的 judge scores：

| dimension | score |
|---|---:|
| `intent_alignment` | 1 |
| `metric_operationality` | 1 |
| `temporal_coherence` | 2 |
| `evidence_support` | 1 |
| `uncertainty_handling` | 2 |

该答案刚好达到 total=7。Judge 指出：分析没有比较多个 episode 就声称 strongest，
aggregation definition 不够明确，evidence 支持 holiday episode identification，但没有直接
支持 claimed response conclusion。

`84ace...` 的 judge scores：

| dimension | score |
|---|---:|
| `intent_alignment` | 1 |
| `metric_operationality` | 2 |
| `temporal_coherence` | 2 |
| `evidence_support` | 2 |
| `uncertainty_handling` | 2 |

该答案 total=9。Judge 认为 metric、temporal scope、evidence 与 uncertainties 较完整，但
指出它额外限制到 `Western food`，而该 restriction 并非 business intent 明示要求。

## 4. Gate 与 interpretation

| preregistered gate | observed | result |
|---|---:|---|
| 至少 3/4 runner-valid | 4/4 | pass |
| 至少 2/4 Hybrid Evaluator pass | 2/4 | pass |

Pilot gate 通过，说明 P2 intent-only 在当前 4 条上不是必然 timeout：Nanobot 能自主提出
metric、temporal scope、evidence 和 uncertainty contract，并有一半 outputs 同时满足 strict
format 与最低 semantic coherence threshold。

> 该段是 preregistered v1 gate 的原始判定。后续 independent blind audit 已推翻
> `2/4 evaluator-valid` interpretation；详见第 7 节。`4/4 runner-valid` 仍成立。

但这只是 feasibility signal：

- 2/4 被 formatting 淘汰，说明 raw JSON contract robustness 仍是明显瓶颈；
- 一个 semantic pass 仅刚好达到 7/10，且 evidence 对 conclusion 的支持不充分；
- judge 与 agent 使用同一 `deepseek-v4-flash`，不是 independent validation；
- judge 不读取 source data，只评内部 coherence，不能确认 evidence 中的数值事实；
- P2 output/evaluator contract 与 P0/P1 不同，不能直接比较 strict pass rates；
- source pool 仍是 engineering pool，结果不进入 headline 或 stable-hard admission。

因此下一步应是 evaluator calibration，而不是立刻扩大 P2 task count：对 4 条 outputs 做
blind human audit，并用 audit labels 检查 rubric threshold、factual-evidence requirement 与
same-model judge bias。该 calibration 应单独预注册。

## 5. Artifact hashes

Output root：

`/private/tmp/public_mtts_v3_p2_intent_pilot4_dashscope_20260716`

| artifact | SHA256 |
|---|---|
| experiment manifest | `452921d613f99adc1b6bf362da84c857d4f74185c9a1b08db9d593fc9bb11117` |
| results | `a5fda9a9dac324b8af908e6760144dad965d1fbfda12db9d301047ed8c472016` |
| Hybrid scores | `7a91dd21a65b4f6f5af146663b22580f385443a3a08b0dd93ab891c45d08b51a` |
| Hybrid evaluation manifest | `144a6ee9e3054b227835deb25eee6977f04d3a1449b95d5c0f0fc1fc957f012e` |

## 6. Verification

- `python3 -m pytest -q tests/hybrid_benchmark`：`346 passed`；
- dependency-complete venv：`113 passed` for `tests/public_mtts_generator/v3`；
- targeted/full relevant `ruff check`：passed；
- primary/repeat P2 materialization：byte-identical；
- run manifest：clean git + frozen evaluator/config/runtime；
- Hybrid evaluation manifest 绑定 exact agent/gold/results/scores hashes；
- `git diff --check`：passed。

## 7. Independent blind audit 与 evaluator calibration

### 7.1 Audit boundary

独立 subagent 在不知道 hidden gold、P0/P1 outputs、v1 Hybrid scores、experiment report 和
prior conversation 的条件下，只读取 agent-visible P2 tasks、raw P2 results 与 Recruit source
CSVs。完整 audit artifact：

`/private/tmp/public_mtts_v3_p2_intent_pilot4_dashscope_20260716/blind_human_audit.md`

SHA256：`e1367d3c52ad08f0942b0e0830accebd03857c447d51f1694f96c8b213e67152`。

结构化 labels 已冻结在
`reports/generator_v3_p2_intent_pilot4_blind_audit_labels.jsonl`，SHA256：
`2ea43ef3acfbed980afbef403046bed7fb42f1cbfca39a1a10e80776c545b1f2`。每条 label 绑定
`task_id`、strict contract、五维 human scores、rubric status、factual evidence status、
rationale、evidence checks 与 `audit_protocol=blind_source_csv_v1`。

### 7.2 Human result

| task suffix | strict | human rubric | factual evidence | audited final |
|---|---|---|---|---|
| `00b126...` | fail | pass | partially_verified | fail |
| `25225...` | pass | fail | partially_verified | fail |
| `6cbef0...` | fail | fail | contradicted | fail |
| `84ace...` | pass | fail | contradicted | fail |

Aggregate：strict contract `2/4`，human rubric `1/4`，factual `verified=0`、
`partially_verified=2`、`contradicted=2`，combined audited pass `0/4`。主要错误不是
under-specification 本身，而是 wrong genre/entity mapping、跨 entity splice、不可复现算术、
eligibility coverage 不完整和 false winner。

### 7.3 v1 calibration matrix

`public_mtts_generator.v3.p2_calibration` 对原始 v1 scores 与 human labels 做只读 post-hoc
comparison。它不会覆盖原始 score 或伪装为 original manifest-bound evaluation：

|  | human audited pass | human audited non-pass |
|---|---:|---:|
| v1 pass | TP=0 | FP=2 |
| v1 fail | FN=0 | TN=2 |

v1 pass precision=`0.0`，calibration gate=`fail`。因此原 pilot 的 `2/4 Hybrid pass` 是
same-model source-blind false-positive signal；只保留 `4/4 runner-valid` 的执行可行性结论。

Post-hoc artifacts：

| artifact | SHA256 / identity |
|---|---|
| calibration rows | `394102540c9b13421fa7b9877108ea9d70d79a86a4339044040e8029316ca4c3` |
| calibration manifest file | `18577d63ff1015d9acc5f0c5a8dfe69c9728a7cbb029539eb141c3e89f09dfe9` |
| calibration identity | `d86e20a88663a19ca96d9b0bae641b9cd628c14423a8fe8f21432a6f86a3e2f7` |

Manifest 明示
`trust_status=posthoc_human_calibration_not_original_run_score`，并绑定原 v1 evaluation
identity、v1 scores hash、human labels hash 和 calibration rows hash。

### 7.4 Calibrated v2 policy

`p2_coherent_analysis_judge_v2` 仍只做 source-blind triage：每个 dimension ≥1、total ≥8、
`evidence_support=2` 才达到 triage threshold；即使达到也只能返回 `needs_review`，不能独立
产生 final pass。

传入 manifest-bound `--human-audit-labels` 后，final pass 必须同时满足：

1. deterministic strict contract pass；
2. source-blind triage threshold pass；
3. independent human rubric pass；
4. `factual_evidence_status=verified`。

`contradicted` 或 human rubric fail 返回 `fail`；`partially_verified` / `not_verifiable` 返回
`needs_review`。evaluation manifest 使用 `p2_hybrid_v2` schema，并绑定 human label SHA256。
原 4-task run 不做追溯性 v2 rescore，也不升级为 formal benchmark evidence。
