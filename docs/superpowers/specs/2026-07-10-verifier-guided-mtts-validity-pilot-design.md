# Verifier-Guided MTTS Validity Foundation And 20-Task Pilot Design

## 背景与研究定位

本项目最终定位为：

> **Verifier-Guided Skill Induction for Multi-Table Temporal Agents**

核心研究问题是：agent failures 能否被转换为 reusable、verifier-grounded skills，并迁移到 unseen schemas、time windows、datasets 与 agent scaffolds。

在进入 skill induction 之前，benchmark 必须先满足 construct validity。当前 `public_mtts` 已有 M5 / Favorita 的 program-first 生成骨架、canonical pool、Nanobot runner 和 deterministic scorer，但仍存在以下阻断性问题：

- permissive JSON parsing 允许 `NaN` / `Infinity` 绕过 numeric checks；
- agent 只能看到 generic `answer` object，scorer 却使用 hidden nested paths；
- scorer first-failure short-circuit，无法区分 contract、reasoning、temporal 与 evidence failures；
- canonical task、agent input 与 evaluator gold 混在同一 JSON object；
- sequential runner 复用 workspace/session；
- result 缺少可复现的 code/task/input/config/prompt/evaluator hashes；
- `bird_interact`、`exathlon`、`petshop` 当前不具备 headline evaluator validity；
- 旧 generator 的部分 family 存在语义错误，且 bounded context 由 gold entity/window 反向裁剪；
- 当前 recipe contract 多数字段没有真正驱动 compilation。

因此，本设计先交付两个独立阶段：

1. **P0 Benchmark Validity Foundation**：修复 scorer、contract、artifact boundary、runner isolation、manifest 与 reporting validity。
2. **P1 Generator v2 20-Task Pilot**：在不重写旧 generator 的前提下，新增一个可执行、双 oracle、可做 metamorphic validation 的 pilot path。

P2 locked split 和 P3 skill experiment 只有在 P0/P1 的 objective gate 全部通过后才启动。

## 方案比较

### 方案 A：只修 scorer exploit

只拒绝 non-finite JSON，并补一个 regression test。

优点是改动最小；缺点是 hidden schema、gold leakage、workspace contamination 与 experiment drift 仍然存在，不能支撑 method-first 研究结论。

### 方案 B：全量重写 canonical benchmark stack

彻底拆除 combined task，重写 adapters、pool、runner、evaluator、hard-candidate builder 和所有历史 artifacts。

边界最干净，但会同时打断现有 public adapters、hard-set workflow 和历史结果。P0 的目标是建立可信基础，不是一次性重写整个仓库，因此风险过高。

### 方案 C：Compatibility-first projection（采用）

内部 adapters 暂时保留 combined authoring task；新增严格 JSON、component scoring、安全 agent/gold views、immutable manifest、per-task isolation 与 source reporting policy。Generator v2 作为独立 path 生成新 pilot artifacts，旧 generator 保留为 legacy compatibility path。

该方案能让每个改动独立测试、逐步迁移现有 workflow，并把 baseline harness 与 skill intervention 保持分层。

## 总体数据流

```text
source datasets
  -> deterministic candidate/context selection
  -> source-shaped bounded bundle
  -> pandas primary executor
  -> DuckDB independent oracle
  -> metamorphic validation
  -> combined authoring task (local only)
  -> agent_tasks.jsonl + gold_key.jsonl
  -> isolated runner + experiment_manifest.json
  -> component evaluator
  -> verifier counterexamples
  -> later skill induction
```

## P0：Benchmark Validity Foundation

### P0.1 Strict JSON 与 finite numeric

所有 benchmark-owned JSON/JSONL 入口必须拒绝非有限数：

- raw tokens：`NaN`、`Infinity`、`-Infinity`；
- overflow：`1e999`；
- numeric strings：`"NaN"`、`"Infinity"`；
- non-finite gold expected / tolerance；
- JSONL writer 中的 Python `float("nan")` / `float("inf")`。

实现一个共享 `strict_json_loads()`，使用 `parse_constant` 拒绝 JSON constants，并递归检查所有 float `math.isfinite()`。JSONL writer 必须使用 `allow_nan=False`。

非法 model output 归类为 `parse_mismatch`；非法 gold/config 属于 `invalid_gold` / invalid benchmark，不得伪装为普通 agent failure。

### P0.2 Agent-visible nested output contract

每条 `raw_json` task 必须把完整 nested JSON Schema 暴露在 baseline task contract 中。Schema 只包含 key、type、required、additionalProperties 等 contract 信息，不包含 gold values。

Generator 由实际 answer shape 生成 nested schema：

- top-level required：`answer`、`evidence`、`causal_language`；
- `answer` 的全部 nested keys 显式列在 `properties` / `required`；
- nested objects 默认 `additionalProperties=false`；
- evidence 使用结构化 object array，至少包含 `tables` 与 `columns`；
- runner 在 prompt 中单独渲染 `expected_output_schema`，不能只依赖 `input_context` 的隐式序列化。

完整 schema 属于 baseline harness 的公平 contract，不属于 intervention。旧 `public_mtts_exact_answer_paths` 只能作为 legacy diagnostic adapter，不能进入 general-skill headline。

### P0.3 Component evaluator

`raw_json` evaluator 返回完整 component vector，保持现有 top-level compatibility fields：

```json
{
  "status": "fail",
  "failure_type": "schema_mismatch",
  "failure_types": ["schema_mismatch", "numeric_mismatch"],
  "failures": [
    {"component": "schema", "path": "answer.delta", "reason": "missing required field"},
    {"component": "numeric", "path": "answer.sales_delta", "reason": "observed value outside tolerance"}
  ],
  "components": {
    "parse": {"status": "pass"},
    "schema": {"status": "fail"},
    "numeric": {"status": "fail"},
    "temporal": {"status": "pass"},
    "evidence": {"status": "not_applicable"}
  }
}
```

规则：

- precedence：`fail > needs_review > pass`；
- parse failure 后其余 components 为 `not_evaluated`；
- parse 成功后，即使 schema failure，仍继续检查 numeric、temporal、evidence；
- `failure_type` 保留第一 primary failure，兼容现有 hard-candidate taxonomy；
- `failure_types`、`failures`、`components` 是新的 source of truth；
- semantic alias 只能产生 `needs_review`，不能覆盖其他真实 failures。

P0 不实现 LLM-based causal judge 或 executable evidence lineage；这些在 P1/P2 另行推进。

### P0.4 Agent task 与 gold key 分离

新增 allowlist-based task projection：

- `agent_tasks.jsonl`：runner 唯一允许读取的 task artifact；
- `gold_key.jsonl`：evaluator-only artifact；
- `benchmark_pool.jsonl`：暂时保留为 local authoring compatibility artifact，runner 默认拒绝直接执行。

`agent_tasks.jsonl` 不允许包含：

- `gold_answer`
- `gold_evidence`
- `gold_program`
- private validation expected values
- `failure_modes` / `required_skills`
- `provenance.original_row`
- gold-specific required tables/columns 或 answer-derived metadata

它可以包含完整 visible output schema、公开 dataset schema、PK/FK 和 source-level reporting metadata。

`gold_key.jsonl` 保存 `task_id`、gold、validation specs、oracle provenance。Agent tasks、gold key 与 results 必须 exact one-to-one join；missing、duplicate 或 unknown IDs 均 fail fast。

### P0.5 Immutable experiment manifest

每次 run 在调用模型前写出 `experiment_manifest.json`，最低包含：

- `manifest_schema_version`
- `run_id`
- git commit SHA 与 dirty content hash
- selected task IDs 与 selected agent-task slice hash
- 每个 input file 的 SHA256 与 size
- dataset/generator version
- sanitized resolved provider/model/config 与 config file SHA256
- rendered skill prompt SHA256
- effective card names 与每张 card SHA256
- per-task prompt SHA256
- timeout、parallel workers、retries、seed capability/status
- evaluator aggregate SHA256
- manifest identity fingerprint

Secret keys (`apiKey`、token、secret、password、credential 等) 必须递归 redaction；manifest 不记录 secret env values。

Manifest write-once：

- 非 resume 遇到现存 manifest 时失败；
- resume 时重算 identity fingerprint；task、input、config、prompt、card、evaluator 任一漂移都拒绝 resume；
- evaluator 可验证 manifest 中的 evaluator hash，避免事后换 scorer 重评却不留痕。

### P0.6 Per-task isolated workspace/session

无论 `parallel_workers` 是 1 还是大于 1，每题都使用：

```text
<base_workspace>/runs/<run_id>/tasks/<sanitized_task_id>/
```

新执行的 task 必须从 fresh directory 开始；resume 跳过的 completed task 不清理、不重跑。Session ID 必须包含 `run_id` 与 `task_id`，result 记录 run/session/workspace identity 和 `workspace_isolated=true`。

P0 只做 directory/session isolation，不引入 container sandbox。

### P0.7 External headline policy

Source registry 增加显式 reporting policy：

```json
"reporting": {
  "headline_eligible": false,
  "exclusion_reason": "label leakage / evaluator unavailable"
}
```

P0 将以下 sources 标记为 headline ineligible：

- `bird_interact`
- `exathlon`
- `petshop`

这些 tasks 仍保留在 all-source / auxiliary analysis 中，不得静默删除。Baseline planner 默认跳过 headline-ineligible sources，显式 auxiliary run 仍允许选择。Summary 同时展示 all-source、headline-only 与 exclusion reasons。

### P0.8 Skill profile hygiene

恢复并固定 general 与 schema adaptation 的边界：

- `baseline`：无 cards；
- `public_mtts_general_v1`：只含 schema-agnostic table/join/grain/window/denominator/verification guidance；
- `raw_json_schema_adapter_v1`：只要求读取 task-visible schema，不含 hard-coded family/path；
- legacy `public_mtts_exact_answer_paths`：仅 diagnostic，不进入 headline profile。

P0 只完成 profile separation 和 lineage tests，不运行新的 model ablation。

## P1：Generator v2 20-Task Pilot

### P1.1 Parallel V2 path

不在 P1 继续扩展 1556-line legacy `generate_tasks.py`。新增聚焦模块：

- `public_mtts_generator/v2/models.py`：`TaskSpec`、`FamilySpec`、`OracleResult`、`MetamorphicRelation`；
- `public_mtts_generator/v2/sources.py`：raw source discovery、candidate context selection、source-shaped materialization；
- `public_mtts_generator/v2/executor.py`：Pandas primary executor；
- `public_mtts_generator/v2/oracle.py`：DuckDB independent oracle；
- `public_mtts_generator/v2/metamorphic.py`：row-order 与 date-shift variants；
- `public_mtts_generator/v2/validation.py`：dual-oracle、necessity、leakage、determinism gates；
- `public_mtts_generator/v2/generate_pilot.py`：20-task orchestration CLI。

DuckDB 是固定 benchmark dependency，必须声明版本范围并在缺失时给出明确安装错误；不允许静默回退到与 primary executor 相同的实现。

### P1.2 四个 pilot families

每个 family 生成 5 个 base tasks：

1. `m5_revenue_window_extrema`
   - 读取 wide sales、calendar、sell prices；
   - 在固定 context 中寻找 adjacent windows 的最大 revenue change；
   - 必需 joins：sales-to-calendar、sales/calendar-to-price。

2. `m5_same_store_price_lag_adjusted`
   - 在固定 `store_id × dept_id` context 中搜索 eligible price-change events；
   - treated/control 必须保持同一 `store_id + dept_id` grain；
   - control items 在完整 pre/post periods 内价格稳定，且每题至少 5 个 controls；
   - 输出 treated change、control median change 与 adjusted percentage-point change；
   - 必需 joins：sales-to-calendar、sales/calendar-to-price。

3. `favorita_contiguous_promotion_lift`
   - 先按连续日期 segmentation promotion campaign；
   - baseline 不包含 post-treatment dates；
   - 必需 joins：train-to-items、train-to-stores；
   - campaign 必须满足 minimum active days、baseline coverage 和 denominator floor。

4. `favorita_transaction_shapley_decomposition`
   - 比较两个 calendar-complete windows；
   - 将 sales change 分解为 transaction contribution、sales-per-transaction contribution 与 interaction allocation；
   - scorer 检查 dominant driver label 与 numeric contributions；
   - 必需 joins：train-to-items、train-to-stores、train-to-transactions。

P1 暂停：

- holiday/oil family；
- legacy 跨-store M5 price-lag control；V2 只允许上述 same-store repaired family；
- disjoint promotion min/max family；
- 任何依赖 missing-as-zero 的 metric。

### P1.3 Context 与难度约束

每个 base task 必须满足：

- context horizon 固定为 family config，不从 gold window endpoints 反向裁剪；
- 至少 3 张 non-empty source-shaped tables；
- 至少 2 个必要 joins；
- 至少 5 个 candidate entities；
- 至少 3 个 candidate windows；
- context 中包含 distractor entities/windows，但不暴露 target family/recipe ID；
- agent-facing metadata 只提供 dataset-level schema/PK-FK，不提供 gold-specific join plan；
- `materialized_table_count`、`required_table_count`、`required_join_count` 分开记录；
- stable ID 使用 semantic content hash，不使用 ordinal-only ID。

### P1.4 Primary executor 与 independent oracle

Primary executor 使用 Pandas 从 materialized agent-visible tables 计算完整 answer。Independent oracle 使用 DuckDB SQL 重新读取同一 bundle，并独立完成：

- joins 与 cardinality checks；
- entity/candidate selection；
- window selection；
- exact labels；
- numeric metrics。

Oracle 不能读取 primary answer 作为 query parameters；只能读取 `TaskSpec` 中公开的 family configuration。Validator 比较完整 answer，而不是只用 gold-selected entity/window 复算 arithmetic。

### P1.5 Metamorphic variants

每个 base task 输出两个 variants，且 base/variants 共用 `semantic_task_group_id`：

1. `row_order_shuffle`：所有 source tables 以固定 seed shuffle，answer 必须 invariant。
2. `date_shift`：所有 date-like columns 与 expected windows 同步平移固定天数，numeric/entity/conclusion invariant，temporal answer equivariant。

Artifacts 分开保存：

- 20 base `agent_tasks.jsonl` / `gold_key.jsonl`；
- 40 metamorphic `metamorphic_agent_tasks.jsonl` / `metamorphic_gold_key.jsonl`；
- combined local authoring artifact 仅用于 validator。

### P1.6 Human audit checklist

生成 `human_audit_checklist.csv` 与说明文档，逐题包含：

- question 与 visible schema 是否一致；
- 是否存在 label/gold leakage；
- entity、grain、join cardinality；
- context horizon 与 candidate coverage；
- gold answer 与两个 oracle；
- table necessity；
- metamorphic relation；
- causal wording；
- reviewer、status、notes。

自动检查可以预填 evidence，但 `human_review_status` 默认为 `pending`。AI 自审不能伪装为 human sign-off；进入论文级 locked test 前需要至少一位真实 reviewer，正式发布前建议第二位 reviewer 独立复核。

### P1.7 Pilot artifacts

Pilot output directory固定包含：

```text
agent_tasks.jsonl
gold_key.jsonl
metamorphic_agent_tasks.jsonl
metamorphic_gold_key.jsonl
task_data/<task_id>/*.csv
generation_manifest.json
validation_report.json
human_audit_checklist.csv
README.md
```

`generation_manifest.json` 记录 code/source/config/seed hashes、family counts、base/variant counts、context policy 与 oracle version。

## Objective Gates

### P0 Gate

必须全部满足：

- non-finite exploit suite 为 0 pass；
- evaluator 返回完整 component vector；
- visible schema 覆盖所有 scored paths；
- agent artifact 无 gold leakage；
- sequential/parallel workspace 全隔离；
- manifest drift/resume tests 通过；
- Bird/Exathlon/PetShop 不进入 headline；
- clean focused test suite 通过。

任一失败：不运行新的 model baseline。

### P1 Automated Gate

必须全部满足：

- 20 base tasks，4 families 各 5；
- 40 variants，relation validation 40/40；
- Pandas 与 DuckDB entity/window/label 20/20 一致；
- numeric 全部在预声明 tolerance 内；
- required tables leave-one-out 20/20 按预期失败；
- 每题满足 context/entity/window/table/join minimum；
- 两次相同 seed 生成的 tasks、bundles、hashes byte-identical；
- scorer mutation/exploit suite 对错误答案 0 pass；
- artifact leakage scan 0 findings。

### 进入 P2/P3 的额外 Gate

- `human_audit_checklist.csv` 完成真实 reviewer sign-off；
- baseline 至少 3 repeats；
- provider/runtime failure 不高于 5%；
- parse+schema pass 至少 90%；
- strict pass 建议落在 5%–50%；
- 不允许单一 contract failure 占全部失败 70% 以上。

P0/P1 自动 gate 通过但 human/baseline gate 未完成时，可以实现 P2 split tooling，但不能打开 locked test 或运行 P3 headline ablation。

## P2/P3 预留边界

P2 使用 `semantic_task_group_id` 作为 split unit，base 与 metamorphic variants 永远同 split。正式 strata：

- `discovery`
- `dev`
- `test.entity_time`
- `test.compositional`
- `ood_dataset`

P3 最小 profile matrix：`B0 / length-matched placebo / general / generic schema adapter / general+adapter`。只有 discovery trajectories 可进入 skill induction；test/OOD trajectories、gold 与 verifier counterexamples保持 locked。

新增 dataset 的 admission rule：自然存在至少 3 张 non-empty relational tables、2 个必要 joins、明确 temporal axis 与 entity hierarchy、固定 version/license/checksum，并且至少两个 abstract operator families 无需新增 dataset-specific skill 即可编译。

## Non-Goals

本阶段不做：

- native BIRD/Exathlon/PetShop evaluator；
- LLM semantic judge；
- executable row-level evidence verifier；
- container sandbox；
- 大于 20 base tasks 的正式 benchmark；
- 新 dataset 下载与 OOD benchmark generation；
- model baseline 或 skill ablation，除非所有 gate 已满足；
- 删除 legacy authoring artifacts 或 hard-candidate workflow。

## Testing Strategy

所有 behavior changes 按 TDD 执行：先写单一 behavior 的 failing test，确认 failure reason，再写最小实现。

测试层次：

1. Unit：strict JSON、component aggregation、schema generation、projection、hash/redaction、workspace path、family executor、oracle、variants。
2. Integration：tiny M5/Favorita fixtures 生成 base/variants，Pandas/DuckDB agreement，agent/gold artifact join。
3. Mutation：non-finite、wrong entity、wrong numeric、shifted window、missing schema key、fabricated evidence。
4. Real-data pilot：本机 M5/Favorita raw data生成 20 base + 40 variants。
5. Determinism：相同 source/config/seed 双生成 byte comparison。
6. Regression：相关 hybrid benchmark、generator、runner、skill renderer tests。

## Documentation

任何用户可见 CLI、workflow、artifact layout、profile name 或 report 变化必须同步更新：

- `README.md`
- `hybrid_benchmark/README.md`
- `public_mtts_generator/README.md`（新增）

文档主语言使用中文，technical identifiers、CLI flags、field names、state names 与 error codes 保持 English。
