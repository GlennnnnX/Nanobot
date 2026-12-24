# Nanobot Benchmark Integration Workspace

[TabTS · ACL 2027 暂停快照](deliverables/tabts_acl2027/README.md) 收录了 R10c 送审稿、AI 评审意见和单独存放的 R10d 工作稿及阶段结果。

这是 Nanobot / TableAgent 方向的 benchmark integration workspace。当前项目目标是搭建一套可复现、可对照、可解释的评测链路，用来暴露现有 agentic framework 在工业时序、多表分析、telecom 风格私有表格任务上的失败模式，然后再用 skill / profile / prompt intervention 做受控对照优化。

主要概括：

- `hybrid_benchmark/` 负责把 public + private benchmark 统一到 canonical schema，并提供 runner / evaluator / summary。
- `scripts/bootstrap_public_benchmarks.sh` 负责一键下载和整理 public benchmark，本地生成 public baseline plan。
- `telecom_profiler/` 和 `telecom_benchmark_generator/` 负责从私有 telecom 风格表格中生成 program-first benchmark，但 raw private data 不进入仓库。
- `evaluation/` 负责 mock / real Nanobot eval、deterministic scoring、failure summary 和 skill-profile ablation。
- `skills/` 负责把 output contract、schema grounding、temporal alignment 等 intervention profile 渲染为可控 prompt material。

## 当前状态

已经具备的能力：

- Public benchmark bootstrap：支持 TS-Skill、TimeSeriesExam、TableBench、BIRD-INTERACT Lite、Exathlon、PetShop 的本地下载、规范化、pool build 和 stratified baseline plan。
- Public MTTS generator：支持从本地 M5 / Favorita / Olist CSV 生成 program-first multi-table temporal tasks，并作为 `public_mtts` 接入 hybrid pool；是否够难由独立 no-skill calibration 决定，不由 generator 自称。
- Public MTTS Generator v2/v2.1：保留 M5/Favorita/Olist pilots；当前 static 主线从 Recruit、BDG2、rel-stack、Walmart 的 8 个 temporal families 生成 40 条 base + 80 variants，以 Pandas + DuckDB dual oracle、metamorphic roundtrip 和 table-necessity checks 保证 gold validity；ordered checkpoints 只进入 evaluator-only gold。
- Hybrid benchmark pool：把 public source 和后续生成的 `private_telecom` benchmark 合并到统一 schema。
- Baseline runner：可用 `nanobot agent` 跑固定 task slice，使用 manifest-bound lineage 和每题独立 workspace/session，也支持按 `source`、`track`、`ids`、`limit` 过滤。
- Deterministic evaluator：提供 `numeric`、`raw_json`、`ranked_list`、`interval`、`sql`、`free_form` 等 contract-level scoring 或 `needs_review` 标记。
- Evaluation harness：支持 mock client、本地真实 Nanobot CLI、schema validation、error taxonomy、summary report、failed cases。
- Telecom profiler：扫描 CSV、XLSX、JSON/JSONL、Parquet，输出 metadata catalog、metric index、join graph、hierarchy index 和 masked report。
- Telecom generator：从 profiler metadata 和真实 telecom 风格数据中 deterministic sampling gold program，生成 `private_telecom_benchmark.jsonl`。
- Integration smoke：使用 synthetic data 和 mock client 跑端到端链路，不调用真实模型 provider。

还需要人工或环境准备的部分：

- 真实 Nanobot model run 需要本地安装 `nanobot` CLI，并配置 provider，例如本机未入库的 `nanobot/configs/volcengine.json`。
- Raw public datasets、PetShop clone、private telecom data、生成结果都只保存在本地 ignored path，不会随仓库提交。
- Private telecom benchmark 的 raw table 不由 `hybrid_benchmark/` 直接读取；它只 ingest 上游生成好的 canonical JSONL。

## 方法论边界

这个仓库里最重要的边界是 baseline harness 和 agent intervention 分层。

Baseline harness 可以做：

- dataset ingest
- canonical schema
- runner bookkeeping
- output contract
- failure classification
- deterministic evaluator plumbing
- result summary
- 运行环境和复现实验说明

Baseline harness 不应该做：

- 给某个 source 注入解题步骤
- 把 hidden domain knowledge 写进 baseline prompt
- 自动修正 agent 答案
- 为了提高分数改写 task question
- 把 skill logic 混入 baseline prompt

如果一个改动只是让 benchmark 更稳定、公平、可统计，它属于 harness。如果一个改动教 agent 怎么更好解题，它必须进入单独的 skill profile、prompt profile、run id 或实验分支，并与固定 baseline 对照。

## 仓库结构

```text
.
├── README.md
├── AGENTS.md
├── scripts/
│   ├── bootstrap_public_benchmarks.sh
│   ├── bootstrap_public_benchmarks.py
│   ├── run_integration_smoke.sh
│   └── run_integration_smoke.py
├── hybrid_benchmark/
│   ├── adapters/
│   ├── configs/source_registry.yaml
│   ├── schemas/
│   ├── scripts/
│   ├── runner.py
│   ├── evaluator.py
│   └── result_summary.py
├── evaluation/
│   ├── configs/
│   ├── scoring/
│   ├── analysis/
│   └── run_eval.py
├── public_mtts_generator/
├── telecom_profiler/
├── telecom_benchmark_generator/
├── skills/
│   ├── skill_cards/
│   ├── skill_registry.py
│   └── render_skill_prompt.py
├── nanobot_probe/
├── sample_data/
└── tests/
```

重点目录说明：

| 路径 | 用途 | 是否包含真实数据 |
| --- | --- | --- |
| `hybrid_benchmark/` | public/private pool、canonical schema、runner、evaluator、summary | 不包含 raw private data |
| `evaluation/` | Nanobot eval harness、mock/real client、deterministic scoring | 输出到 ignored `outputs/` |
| `public_mtts_generator/` | 从本地 M5 / Favorita / Olist / Recruit / BDG2 / rel-stack 生成 public multi-table temporal tasks | 不提交 raw public data |
| `telecom_profiler/` | 扫描 telecom 风格表格并生成 masked metadata | 不修改输入文件 |
| `telecom_benchmark_generator/` | 用 profiler metadata 生成 program-first benchmark | 只写 bounded evidence，不提交 raw data |
| `skills/` | skill cards 和 profile renderer | 不包含数据 |
| `nanobot_probe/` | 工业时序 probe fixtures 和实验脚本 | 只包含 synthetic/probe fixtures |
| `sample_data/` | synthetic telecom sample，用于 smoke/test | 可以提交 |
| `data/` | public raw/source bundle 本地缓存 | ignored，不提交 |
| `outputs/` | 所有运行产物 | ignored，不提交 |
| `nanobot/` | 本机 nested Nanobot runtime/config workspace | ignored，不提交 |
| `TimeSeriesSichuan/` | 本机 private/large 数据目录 | ignored，不提交 |

## 数据安全约定

默认不要提交这些内容：

- `.env`、`.envrc`、任何 API key 或 provider token
- `data/`
- `outputs/`
- `nanobot/`
- `nanobot/workspace/`
- `TimeSeriesSichuan/`
- 真实 telecom raw tables
- 真实运行日志里可能包含的敏感输入片段

仓库已经在 `.gitignore` 中屏蔽上述路径。提交前请至少检查：

```bash
git status --short
git diff --cached --name-only
```

如果看到 `data/`、`outputs/`、`TimeSeriesSichuan/`、`.env`、`nanobot/workspace/` 出现在 staged files 里，先停下来，不要 push。

## 环境准备

建议使用 Python 3.10+。public bootstrap 的 `--help` 和核心 public pool 路径不要求 pandas / PyYAML；但 integration smoke、telecom generator、skill renderer、完整测试会用到额外依赖。

推荐本地开发环境：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install pytest pandas pyyaml openpyxl pyarrow
```

依赖说明：

- `pytest`：运行 `tests/`。
- `pandas`：telecom benchmark generator 的 program execution。
- `pyyaml`：skill cards / profile renderer。
- `openpyxl`：读取 XLSX。
- `pyarrow`：读取 Parquet，可选。
- `git`：public bootstrap 默认会 clone PetShop。

如果只是看 public bootstrap help：

```bash
./scripts/bootstrap_public_benchmarks.sh --help
```

如果系统里有多个 Python，可以指定：

```bash
PYTHON=/path/to/python ./scripts/bootstrap_public_benchmarks.sh --help
```

## RelBench Sidecar：独立 relational benchmark

RelBench Sidecar 与 `hybrid_benchmark/` 相邻但彼此独立。`hybrid_benchmark` 面向 canonical question/answer pool；RelBench 则保留原生 relational task、按 `seed_time` 截断的 database snapshot、task-specific prediction contract 和 official evaluator。把两条路径分开，可以避免把 RelBench labels、evaluator state 或 source-specific 解题提示混进 canonical harness，也能把 harness failure 与 reasoning hardness 分开统计。

Sidecar 代码、测试和 CLI 全部位于 `relbench_sidecar/` 与 `tests/relbench_sidecar/`，不 import `hybrid_benchmark`。

### Dependency 与支持范围

`relbench_sidecar/requirements.txt` 只 pin core dependency：

```text
relbench==2.1.2
```

不要改成 `relbench[full]`；Sidecar 不依赖 `relbench.modeling` 或额外 modeling stack。真实运行前应在独立 Python environment 中安装这份 requirements，unit tests 本身不下载 RelBench data，也不调用 provider。

当前只允许 `rel-f1` 的三个 task：

| task | task type | primary metric | prediction contract |
| --- | --- | --- | --- |
| `driver-position` | regression | `r2` | finite 1D float vector |
| `driver-dnf` | binary classification | `roc_auc` | 1D probability vector in `[0, 1]` |
| `driver-circuit-compete` | link prediction | `link_prediction_map` | `(rows, 10)` unique in-range integer ids |

Submission 的 `fit()` 收到 bounded `SnapshotProvider`：可读取的最大 training seed 由 `train_db.max_seed_time` 明示，任何更晚的 `train_db.at(seed_time)` 都会 fail closed。Submission child 启动时清空 inherited environment，只恢复 `LANG` / `LC_ALL` / `TZ` / `TMPDIR` / `TMP` / `TEMP` / `PATH` 等 runtime allowlist，并强制使用 workspace-local `HOME`、空 `RELBENCH_CACHE_DIR` 与 offline package guards；execution directories 不接受 symlink，inherited user-site paths 也会在 import 前从 `sys.path` 清除。

### Operator workflow

先准备并 hash-verify `rel-f1` cache：

```bash
python -m relbench_sidecar.cli prepare \
  --dataset rel-f1 \
  --cache-dir data/relbench_sidecar/cache
```

运行初始三任务、每个 task 一个 no-skill attempt：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-position,driver-dnf,driver-circuit-compete \
  --split val \
  --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_f1_pilot \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
```

完成 leakage audit 后，用同一个 `run_id` resume 到三个 attempts；`--resume` 只复用 immutable lineage 和 required artifact hashes 都有效的 attempt：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-position,driver-dnf,driver-circuit-compete \
  --split val \
  --attempts 3 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_f1_pilot \
  --resume
```

只重建 report、重新验证当前 git state、Python / Sidecar version、Sidecar source hashes 和其余 lineage / artifact hashes，不运行 Nanobot、不改写 stored scores；旧 manifest 缺少这些字段或任一 drift 都会在 report artifact rewrite 前 fail closed：

```bash
python -m relbench_sidecar.cli report \
  --run-dir outputs/relbench_sidecar/relbench_f1_pilot \
  --cache-dir data/relbench_sidecar/cache
```

### Output layout

完整 `scored` attempt 的固定布局如下：

```text
outputs/relbench_sidecar/<run_id>/
├── run_manifest.json
├── baseline_scores.json
├── attempts/
│   └── <task>/
│       └── attempt_<n>/
│           ├── submission.py
│           ├── agent_result.json
│           ├── prediction_contract.json
│           ├── predictions.npy
│           └── scores.json
├── hard_cases.jsonl
└── summary.md
```

`run_manifest.json` 在第一次 agent call 前写入，并记录 Sidecar git state、Sidecar / Python / RelBench version、`relbench_sidecar/*.py` 与 `requirements.txt` 的 exact source hashes、installed evaluator source hashes、cache hashes、row-order hashes、validation rows、Nanobot config hash、`skill_profile`、exact `skill_cards`、timeouts、attempt count 与 output/workspace roots。Dirty worktree 可以开始新 run，但 resume 必须精确匹配这些 immutable lineage fields，任何 source drift 都会在 agent call 前 fail closed。失败 attempt 只保留该 status 所要求的 artifacts；partial `predictions.npy` 会被删除，`scores.json` 写入空 `scores`，不会生成 synthetic numeric score。Run-level setup failure 使用 `setup_error`，不会创建 synthetic attempt directory。

### Failure taxonomy

每个 run-level setup 或 task attempt 必须有且仅有一个 top-level status：

| status | level | meaning |
| --- | --- | --- |
| `setup_error` | run | dependency、dataset、cache、hash 或 environment setup failed |
| `agent_timeout` | attempt | Nanobot 未在 `agent_timeout_s` 内完成 |
| `agent_error` | attempt | Nanobot process 返回 non-timeout failure |
| `missing_submission` | attempt | agent 结束后 workspace root 没有 `submission.py` |
| `submission_import_error` | attempt | submission module 无法 import，或缺少 callable `fit` / `predict` |
| `prediction_timeout` | attempt | controlled `fit()` / `predict()` child 超过 `prediction_timeout_s` |
| `prediction_contract_error` | attempt | prediction length、order、dtype、range、shape 或 ids 不合法 |
| `evaluation_error` | attempt | contract-valid predictions 无法由 official evaluator 评分 |
| `scored` | attempt | official evaluator 返回全部 expected metrics |

`evaluation_error` 是 terminal attempt status：Sidecar 会先持久化该 attempt、artifact hashes 和 report，再立即返回 non-zero；修复 Sidecar/environment 后必须使用新的 `run_id`，resume 不会继续 sibling task 或 later attempt。其余单个 attempt failure 不让整个 pilot 返回 non-zero，也不会删除 sibling task 已完成的 artifacts；run-level lineage drift 或 setup failure 同样返回 non-zero。`summary.md` 分开展示 framework failures 与 scored metrics，不能把 `agent_timeout`、`missing_submission`、`prediction_contract_error` 等 framework failures 解释成 reasoning hardness。

### Baseline / intervention boundary

- Baseline harness 只负责 label-safe staging、generic submission contract、controlled execution、official evaluation、lineage、failure classification 与 deterministic report。
- No-skill baseline 固定为 `skill_profile=baseline`、`skill_cards=[]`；agent prompt 只说明 visible files、`fit` / `predict` API 和 prediction contract，不提供 F1 feature、model、baseline、join sequence 或 gold statistics。
- `baseline_scores.json` 是 deterministic comparator；hardness gate 固定使用 primary metric 的 `baseline + 0.02`。只有三个 attempts 都是 `scored`，且至少两个 attempt 不超过该 gate，才是 `stable_reasoning_hard`；重复 framework failures 单独归为 `stable_framework_failure`。
- Skill、profile、prompt、model 或 domain guidance 都属于 intervention，必须使用独立 profile / `run_id` 做 paired comparison，不能修改 baseline prompt 或复用 baseline run lineage。

Sidecar 提供五个 immutable profile：

| `--profile` | `skill_cards` | 行为 |
| --- | --- | --- |
| `baseline` | `[]` | 原始 no-skill prompt；不运行 intervention preflight，也不 salvage timeout submission |
| `relbench_contract_guard_v1` | `relbench_contract_guard_v1` | 增加 generic contract guidance，并要求运行 label-safe `submission_preflight.py` |
| `relbench_stop_submit_v1` | `relbench_stop_submit_v1` | 要求先写 minimal runnable checkpoint；agent timeout 后只 salvage 已存在且 compile-valid 的 `submission.py` |
| `relbench_contract_stop_v1` | `relbench_contract_guard_v1`, `relbench_stop_submit_v1` | 同时启用 contract guard 与 stop-submit policy |
| `relbench_circuit_temporal_reasoning_v1` | `relbench_contract_guard_v1`, `relbench_circuit_temporal_reasoning_v1` | 仅用于 `driver-circuit-compete`；在 contract preflight 之外增加 point-in-time candidate audit、generation/ranking 分离、relational/era-local candidate sources 和 label-free coverage checks |

每个新 `run_id` 只能绑定一个 profile。Profile 和 cards 都是 immutable lineage；切换 profile 必须创建新的 `run_id`，不能用 `--resume` 改写既有 run。Intervention 结果只用于与固定 baseline 做 paired comparison，永远不能替换、续跑或写回 baseline run。

`relbench_circuit_temporal_reasoning_v1` 的 task boundary 是 fail closed：对任何非 `driver-circuit-compete` task，runner 都会在 agent authoring 前拒绝运行。这张 reasoning card 来自对三条真实 trajectory 的人工审阅，只归纳可复用的 candidate workflow；不包含 case answer、evaluator diagnostics 或可执行 prediction helper，也不会修改 official evaluator。每次切换到该 profile 都必须使用新 `run_id`，以便和固定 comparator 保持可追溯的受控对照。

该 profile 的正式 3-attempt 结果是 **experimental negative result**：MAP 为 `0.458730 / 0.293823 / 0.700390`，只有 1/3 超过预注册 hard threshold，median MAP 从 comparator 的 `0.671248` 降至 `0.458730`，四个 recurrent zero-hit cases 也没有减少。它只能作为 negative control 和复现实验保留，**do not promote as an effective skill**。完整指标、trajectory audit、leakage verdict 和失败原因见 [`docs/experiments/2026-07-12-relbench-circuit-temporal-reasoning-v1.md`](docs/experiments/2026-07-12-relbench-circuit-temporal-reasoning-v1.md)。

Contract preflight 只读取 agent workspace 内的 `task_spec.json`、`schema.json`、`train_table.parquet`、`validation_queries.parquet`、`development_database/*.parquet`、`preflight_contract.json` 和 agent-authored `submission.py`。它只在第一个 validation seed-time query 上调用现有 `fit` / `predict` 并验证 shape、dtype、range、width 和 ids；不读取 validation labels、不调用 official evaluator，也不修改 submission。

Timeout salvage 只适用于启用 stop-submit 的 profile：如果 Nanobot 超时，但 workspace root 已有 UTF-8、Python compile-valid 的 `submission.py`，Sidecar 记录 `agent_timed_out=true`、`submission_salvaged=true`，然后把原文件送入既有 isolated execution、prediction contract 和 official evaluator。Sidecar 不补写、不修复、不执行代码来决定 salvage；文件缺失或 syntax-invalid 时仍为 `agent_timeout`。因此 salvaged-and-scored attempt 同时计入 timeout、salvage 和 scored delivery metrics。

`summary.md` 的 `## Delivery Metrics` 从 manifest ledger 指向的 `agent_result.json`、`prediction_contract.json` 和 `scores.json` deterministic 聚合：

- `authored_rate = authored attempts / requested attempts`
- `contract_pass_rate = prediction_ready attempts / authored attempts`
- `scored_attempt_rate = scored attempts / requested attempts`
- `agent_timeout_rate = timed-out agent calls / requested attempts`
- `submission_salvage_rate = salvaged submissions / timed-out agent calls`
- `median_submission_created_after_s` 为 authored attempts 中可可靠测得的 creation delay median

Rate 和 median 固定输出六位小数；分母或 authored creation samples 为零时输出 literal `n/a`。这些指标衡量 delivery，不会把 framework delivery improvement 解释成 reasoning improvement。

对 `driver-circuit-compete` 运行 contract-guard intervention（使用全量 27 validation rows）：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-circuit-compete \
  --split val \
  --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_circuit_contract_guard_v1 \
  --profile relbench_contract_guard_v1 \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
```

对同一 task 运行 temporal-reasoning smoke（一次 attempt）：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-circuit-compete \
  --split val \
  --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_circuit_temporal_reasoning_smoke_20260712 \
  --profile relbench_circuit_temporal_reasoning_v1 \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
```

smoke 产出 authored、contract-valid、scored attempt 后，还必须由 primary agent 亲自阅读该 smoke 的 trajectory 和 submission；只有 manual leakage audit 干净通过后，才能用独立 `run_id` 运行三次正式实验：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-circuit-compete \
  --split val \
  --attempts 3 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_circuit_temporal_reasoning_3x_20260712 \
  --profile relbench_circuit_temporal_reasoning_v1 \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
```

该实验不重新选 comparator，使用已固定的 contract-guard 三次结果和下列 gates：

```text
comparator MAP = 0.6488683127572017 / 0.6712477954144620 / 0.6968665490887713
hard threshold = 0.6899661963550854
comparator median MAP = 0.6712477954144620
delivery = 3/3 authored, contract-valid, scored
task uplift = at least 2/3 MAP > hard threshold and median MAP > comparator median
case uplift = recurrent zero-hit cases <= 2
```

对 `driver-dnf` 运行 stop-submit smoke：

```bash
python -m relbench_sidecar.cli pilot \
  --dataset rel-f1 \
  --tasks driver-dnf \
  --split val \
  --attempts 1 \
  --nanobot-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --run-id relbench_dnf_stop_submit_v1 \
  --profile relbench_stop_submit_v1 \
  --agent-timeout-s 900 \
  --prediction-timeout-s 300
```

所有正式 Sidecar summary 必须明确：

```text
scope=full_validation
protocol=nanobot_relbench_sidecar_v1
leaderboard_comparable=false
```

这里的 `leaderboard_comparable=false` 表示 Sidecar 使用本地 no-skill protocol 做 framework diagnosis，不声称与 RelBench official leaderboard submission setting 等价。

### Ignore policy

`.gitignore` 已覆盖整个 `data/`、`outputs/` 和 `.venv/`。因此 `data/relbench_sidecar/.venv/`、RelBench cache、`outputs/relbench_sidecar/<run_id>/`、`outputs/relbench_sidecar_workspaces/`、submission、predictions、scores、reports 和真实 provider trajectories 都必须保持 untracked；不要使用 `git add -f` 提交这些 runtime artifacts。Tracked changes 只包含 Sidecar source、tests 和 documentation。

## Public Benchmark 数据源清单

当前 public benchmark pool 由下面 7 个公开来源组成。`source id` 是 canonical pool、`--source` filter、summary report 里使用的名字；raw files 会下载或复制到 ignored `data/raw/<source>/`，不会进入 git。`默认 public baseline` 指 headline policy，不影响 source 继续保留在 canonical / auxiliary analysis 中。

| source id | 上游公开来源 | 当前读取内容 | 本地 raw / canonical 输出 | 默认 public baseline |
| --- | --- | --- | --- | --- |
| `ts_skill` | Hugging Face dataset `Anonymous-Dataset-H/TS-Skill` | `ts_skill_qa.jsonl`，并下载对应 `.h5` time-series assets 到本地 | `data/raw/ts_skill/tasks.jsonl` -> `outputs/benchmark_pool/canonical/ts_skill.jsonl` | 默认排除，留给 skill/intervention 对照 |
| `timeseries_exam` | Hugging Face dataset `AutonLab/TimeSeriesExam1` | `qa_dataset.json`，包含 time-series pattern / distribution / multiple-choice 问题 | `data/raw/timeseries_exam/tasks.jsonl` -> `outputs/benchmark_pool/canonical/timeseries_exam.jsonl` | 默认纳入 |
| `tablebench` | Hugging Face dataset `Multilingual-Multimodal-NLP/TableBench` | `TableBench.jsonl`，包含 table QA / table protocol 类任务 | `data/raw/tablebench/tasks.jsonl` -> `outputs/benchmark_pool/canonical/tablebench.jsonl` | 默认纳入 |
| `bird_interact` | Hugging Face dataset `birdsql/bird-interact-lite` | `bird_interact_data.jsonl`，并下载 schema / KB / column meaning support files | `data/raw/bird_interact_mini/tasks.jsonl` -> `outputs/benchmark_pool/canonical/bird_interact.jsonl` | headline 排除；可做 auxiliary analysis |
| `exathlon` | GitHub `exathlonbenchmark/exathlon` | `data/raw/ground_truth.zip` 中的 root-cause / effect interval ground truth | `data/raw/exathlon/tasks.jsonl` -> `outputs/benchmark_pool/canonical/exathlon.jsonl` | headline 排除；可做 auxiliary analysis |
| `petshop` | GitHub `amazon-science/petshop-root-cause-analysis` | `dataset/*/test/issue_*/` 下的 metrics、graph、target，用于 root-cause ranking | `data/raw/petshop/tasks.jsonl` -> `outputs/benchmark_pool/canonical/petshop.jsonl` | headline 排除；可用 `--skip-petshop` 跳过下载 |
| `public_mtts` | 本地 M5 / Favorita / Olist / Recruit / BDG2 / rel-stack public data | legacy families、validity-first cascade probes，以及 Generator v2.1 static hard-task candidates | `outputs/public_mtts/public_mtts_tasks.jsonl` -> `outputs/benchmark_pool/canonical/public_mtts.jsonl` | 默认 graceful skip，生成后纳入 |

`private_telecom` 不是 public 数据源。它只从本地 ignored `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl` ingest 已生成好的 canonical JSONL，不会从 raw private telecom tables 直接进入 `hybrid_benchmark/`。

`public_mtts` 也不是 bootstrap 自动下载项。M5 / Favorita 是 Kaggle competition 数据，Olist 使用公开 relational CSV；需要用户自行准备并放到：

```text
data/raw/m5/
  sales_train_validation.csv
  calendar.csv
  sell_prices.csv

data/raw/favorita/
  train.csv
  stores.csv
  items.csv
  transactions.csv
  oil.csv
  holidays_events.csv

data/raw/olist/
  olist_customers_dataset.csv
  olist_orders_dataset.csv
  olist_order_items_dataset.csv
  olist_order_payments_dataset.csv
  olist_order_reviews_dataset.csv
  olist_products_dataset.csv
  olist_sellers_dataset.csv
  product_category_name_translation.csv
```

### Public MTTS Generator v2：20-task validity pilot

当前 research path 优先使用 `public_mtts_generator/v2/`，而不是直接扩大 legacy task 数量。Pilot 固定生成 4 个 family × 5 条 base task：

- `m5_revenue_window_extrema`
- `m5_same_store_price_adjusted`
- `favorita_contiguous_promotion_lift`
- `favorita_transaction_shapley_decomposition`

难度来自 multi-table operator chain：join、grain normalization、fixed-horizon candidate search、window/control construction 和 decomposition，而不是要求模型填写很大的 JSON。Agent-visible final answer 只包含 3–5 个 top-level winner/window/core-metric fields；完整 arithmetic 与 ordered `selection → window/event → aggregation/control → final metric/conclusion` checkpoint contract 保存在 evaluator-only `gold_key*.jsonl`，不暴露给 runner，也尚不作为 headline trajectory score。

先安装冻结依赖，再生成 pilot：

```bash
python -m pip install -r public_mtts_generator/v2/requirements-v2.txt

python -m public_mtts_generator.v2.generate_pilot \
  --output-root outputs/public_mtts_v2_pilot \
  --m5-root data/raw/m5 \
  --favorita-root data/raw/favorita \
  --favorita-train-cache /path/to/favorita_2017-04-24_2017-08-13.parquet
```

`--favorita-train-cache` 是 caller-provided fixed-date cache；generator 不声明它与 raw train 自动等价，但 `generation_manifest.json` 会同时绑定 raw train 与 cache SHA256。输出包括：

```text
outputs/public_mtts_v2_pilot/
├── agent_tasks.jsonl
├── gold_key.jsonl
├── metamorphic_agent_tasks.jsonl
├── metamorphic_gold_key.jsonl
├── task_data/<opaque-id>/*.csv
├── generation_manifest.json
├── validation_report.json
├── human_audit_checklist.csv
└── README.md
```

每条 base task 都由 Pandas primary executor 与 DuckDB independent implementation 在同一 physical bundle / `oracle_spec` 上完成 full-candidate search；DuckDB 不读取 Pandas winner。Generator 还生成 `row_order_shuffle` 和 `date_shift` 两个 metamorphic variants。单次 automated gate 检查 missing-table rejection、role-value counterfactual dependence、join-key presence、difficulty minimum、wrong-answer mutations 和 leakage；deterministic regeneration 是 release 时对两次独立输出做 byte comparison 的外部 gate。

Favorita promotion pilot 只从 `GROCERY I` / `BEVERAGES` scope 选择 SHA-ranked contexts；每题 materialize 6 个 stores（最多 4 个 target stores，加 distractors）和额外 distractor families。Difficulty 从最终 physical bundle 计算，要求 `scanned_entity_count >= 5`、`scanned_window_count >= 3`、`eligible_candidate_count >= 3`，不使用完整 source 上的虚高计数。

`human_audit_checklist.csv` 默认全部为 `pending`。Automated gate 通过不等于 human sign-off；真实 reviewer audit 和至少 3 次 baseline calibration 完成前，P2 locked split 与 P3 headline skill ablation 保持关闭。详细说明见 `public_mtts_generator/v2/README.md`。

Generator v2.1 当前的 7-task diagnostic probe 使用独立入口：

```bash
python -m public_mtts_generator.v2.generate_v21_pilot \
  --output-root outputs/public_mtts_v21_probe \
  --olist-root data/raw/olist \
  --favorita-root data/raw/favorita \
  --favorita-train-cache /path/to/favorita_2017-04-24_2017-08-13.parquet
```

它生成 3 条 `olist_delivery_delay_review_cascade` 与 4 条
`favorita_promotion_transaction_cascade`，以及各自 2 个 metamorphic variants，
共 7 base + 14 variants。Olist family 使用 8 张表，其中 category translation
只负责 label mapping；其余 joins 承担 scope、payment、review 和 delivery
semantics。Final candidate `p` 的 7/7 base、14/14 variants
dual-oracle/metamorphic 与全部 necessity/scorer checks 均通过。它与 baseline
candidate `n` 的三条 visible gold 完全相同；`n` 的 Olist no-skill baseline 是
`3/3 strict pass`，所以该 family 是 gold-reliable negative control，不是
stable-hard family。

当前仍只有 Favorita 的 4 条达到 formal stable-hard，且 failure 集中在
`current_window` temporal grounding，尚不足以构成多样的 headline hard set。
旧 `olist_delivery_payment_review_cascade` 在消除 percentage-point ambiguity 后为
`3/4 pass`，唯一 failure 又来自 exact tie-break；它也不计入 hard set。不要把
unit ambiguity、tool-call length、timeout 或 parse-only failure 当成 difficulty
proof；完整结果见
`docs/superpowers/specs/2026-07-10-verifier-guided-mtts-pilot-calibration.md`。

Generator v2.1 的当前主线是新的 static hard-task miner：Recruit、BDG2、
rel-stack、Walmart 四个 datasets，共八个 families。BDG2 新增
`bdg2_weather_shock_recovery_cascade`，因此它有三个 temporal operators；pipeline
加上 Walmart 的 `walmart_markdown_delayed_rebound_cascade` 后，完整扫描 59 个
contexts 再统一排名，目标生成 40 个 base tasks（每 family 5 条）和 80 个
metamorphic variants。Walmart 使用 `frozen_calibrated_anchor_pool`，gold 由 exact
Pandas primary 与 independent DuckDB oracle 计算。

Walmart 首轮 5 题 human audit 发现 visible prompt 曾把内部 `integer cents/mills`
表示和 source currency output 混在一起；agent 因此可合理地返回放大 `1000x`
的 mills。该批首跑只用于 timeout/trajectory diagnosis，不进入 stable-hard
admission。当前 contract 已明确：formula、threshold、rank value 与最终
`delayed_rebound` 不再混用 internal scale：Stage 1 使用显示出来的 derived
intensity scale，Stage 2 的 formula、`500.0` margin 与最终 output 使用 source
currency units；cents/mills 仅用于内部 exact arithmetic，输出为
`integer_mills / 1000`。修复后必须重新生成 manifest-bound artifact 并重跑
baseline。

Walmart 当前 `source status` 是 `authenticated_kaggle / internal_only`。Production
trust root 是 authenticated Kaggle Download All：user attestation 已 capture，五个
download components 均有 frozen SHA256，official `train/features/stores` bytes 匹配
`WALMART_RAW_SHA256`；三个 core raw files 也与 independent Europe PMC mirror
byte-identical，但该 mirror 只提供 corroborating evidence，不是 production trust
root。这组 evidence 不是 Kaggle cryptographic signature。当前 source manifest 仍是
`rules_capture=null`，且
`redistribution_status=internal_only_do_not_commit_raw_or_materialized_rows`。

当前 `allowed now`：

- internal generation；
- human gold audit；
- no-skill hardness mining。

当前 `not allowed now`：

- formal/headline claim；
- public release of raw data、materialized rows 或 generated tasks；
- publication provenance promotion。

Promotion 前还需完成下面的 checklist；它描述 release review，不是新增 code gate：

1. capture competition rules/license page 或 export，并记录 URL、timestamp、SHA256；
2. populate `rules_capture`，完成 redistribution review；
3. 从 clean commit regenerate，并重复 dual-oracle、metamorphic、human audit；
4. 完成以上步骤后，才 review formal/headline/public-release status。

Recovery family 在五个 frozen 84-day anchors 上先选 weather shock 和 impacted
`primaryspaceusage`，再以真正的 first-hitting time 查找首次连续两天回到
building-specific half-acute threshold 的 `recovery_lag_days`。五个 anchors 是
`Panther 2016-11-14`、`Panther 2017-08-07`、`Fox 2017-09-11`、
`Peacock 2017-10-02`、`Fox 2017-04-24`。Agent 只返回 compact 五字段 JSON：
`shock_date`、`primaryspaceusage`、`building_id`、`recovery_lag_days`、
`recovery_burden`；完整 trajectory 和 selection evidence 留在 evaluator-only gold。

从 clean commit 生成 internal static40。Required acceptance counts 是 8 families、
40 base tasks、80 metamorphic tasks、40/40 base dual-oracle、80/80 variant
dual-oracle、120/120 correct-answer scorer、480/480 invalid scorer mutations rejected
和 150/150 logical required-role deletions rejected；同时必须保持
`automated_validity_pass=true`、`publishable=false`、`git.dirty=false`：

```bash
if test -n "$(git status --porcelain)"; then
  echo "working tree must be clean" >&2
  exit 1
fi
COMMIT=$(git rev-parse --short=8 HEAD)
RUN_DATE=$(date +%Y%m%d)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python \
  -m public_mtts_generator.v2.static.generate_candidates \
  --dataset-root recruit=/private/tmp/nanobot-benchmark-data/recruit/raw \
  --dataset-root bdg2=/private/tmp/nanobot-benchmark-data/bdg2/raw \
  --dataset-root rel_stack=/private/tmp/nanobot-benchmark-data/rel_stack/db \
  --dataset-root walmart=/private/tmp/nanobot-benchmark-data/walmart/official/raw \
  --per-operator 5 \
  --context-timeout-seconds 600 \
  --output-root "/private/tmp/public_mtts_static40_internal_${COMMIT}_${RUN_DATE}"
```

该 pipeline 使用 per-context subprocess timeout、Pandas/DuckDB independent
full-relation oracle、每个 required role 的 missing-file rejection、CSV/Parquet
row-order invariance、family-specific global time shift 与 exact roundtrip。完整失败
诊断写入 `candidate_inventory.jsonl`；base 与 variants 分开写入四个 JSONL，避免
baseline 默认混入 metamorphic duplicates。Recruit 的 context pool 是
`enumerated_recipe_pool`，BDG2/rel-stack/Walmart 是明确标注的
`frozen_calibrated_anchor_pool`，不把 calibrated anchors 伪装成 exhaustive mining。
Gold-validity 自动通过后仍需跑 no-skill baseline 和三次 stable-hard admission；
不能直接把 40 条都当成 hard set。详细 contract 与 artifact 说明见
`public_mtts_generator/v2/README.md`。

### Generator v3：LLM-guided typed program engineering smoke

`public_mtts_generator/v3/` 是隔离的 research experiment，不改写 v2.1 题目、
gold 或 stable-hard 结果。LLM 只提出/批评/修复 closed-schema `TaskProgramIR`；
Pandas 与 DuckDB 分别执行同一程序，并在每个 node 的 canonical relation hash、
checkpoint 和最终答案上达成一致，再通过 row/column-order metamorphic checks 与
逐 source empty-relation necessity checks；每个 `SELECT_TOP` 的完整 score + tie key
还必须在实际 episode 中产生唯一 winner，才生成 evaluator-only candidate gold。
任一 context 出现 dual-backend、metamorphic、necessity 或 ranking verifier disagreement 时，
整个 program 立即拒绝，不能跳过该 context 后继续搜索较容易的 episode。
该结果标为 `provisional_verified`；在 independent raw-to-view verification 和 blind
human semantic audit 完成前不能称为 formal gold-valid。Proposer、critic 和 repair
只看到同一个公开 Recruit logical-view schema、aggregate profile、join rates、
raw-to-logical provenance 与 synthetic examples，不看到真实行、gold、Agent
trajectory、secret 或本地绝对路径。

推荐的 10-proposal Recruit smoke 使用当前 ChatGPT subscription 登录态，通过
ChatGPT desktop app 内置的新版 `codex exec` 调用固定的 `gpt-5.6-sol`，并显式设置
`model_reasoning_effort=medium`：

```bash
python -m public_mtts_generator.v3.run_generation_ablation \
  --provider codex_subscription \
  --approved-external-provider codex_subscription \
  --external-transfer-approval-id user-chat-YYYYMMDD-recruit-profile-v1 \
  --source-root /path/to/recruit/raw \
  --output-dir /path/to/public_mtts_v3_smoke \
  --proposal-count 10 \
  --max-repair-rounds 2 \
  --episodes-per-program 2 \
  --llm-timeout-seconds 300
```

该 backend 不读取 API key：它要求本机 `codex login status` 为 ChatGPT login，默认
优先使用 `/Applications/ChatGPT.app/Contents/Resources/codex`，也可通过
`PUBLIC_MTTS_CODEX_CLI` 固定另一个新版 CLI。每次 call 使用 isolated temporary
`CODEX_HOME`、`--ephemeral`、`--ignore-user-config`、`--sandbox read-only` 和
`--output-schema`；只链接本地 `auth.json` 供 CLI 鉴权，禁用 shell/apps/plugins 等
Agent tools，并在 call 结束后删除临时目录。manifest 固化 CLI path/hash/version、
model、reasoning effort 和 request controls。Codex 自带的 base instructions/skills
仍会产生固定 input-token overhead，因此 token usage 必须从 `llm_calls.jsonl` 如实报告。

OpenAI-compatible provider 仍保留为兼容/对照路径：

```bash
python -m pip install -r public_mtts_generator/v3/requirements-v3.txt
# Load VOLCENGINE_API_URL / VOLCENGINE_API_KEY / VOLCENGINE_MODEL locally.
# In this checkout the private operator environment is typically:
source nanobot/.envrc

python -m public_mtts_generator.v3.run_generation_ablation \
  --provider volcengine \
  --approved-external-provider volcengine \
  --external-transfer-approval-id user-chat-YYYYMMDD-recruit-profile-v1 \
  --source-root /path/to/recruit/raw \
  --output-dir /path/to/public_mtts_v3_smoke \
  --proposal-count 10 \
  --max-repair-rounds 2 \
  --episodes-per-program 2
```

Measured smoke 要求 clean git worktree，并把 git/runtime/provider/config、logical
profile、prompt/tool schema、source/view 和输出 artifact hashes 固化进
`generation_manifest.json`。`--approved-external-provider` 与
`--external-transfer-approval-id` 是 operator 对既有授权范围的显式记录，不会由
脚本替用户推断授权。若 provider quota/auth 失败，本轮保持
`retryable_provider_failure`，不会把失败 proposal 计成 candidate rejection。

快速 hardness screen 对每条 `provisional_verified` task 只跑一次 no-skill baseline：

```bash
python hybrid_benchmark/scripts/run_nanobot_pool.py \
  --pool /path/to/public_mtts_v3_smoke/agent_tasks.jsonl \
  --input-root /path/to/public_mtts_v3_smoke \
  --config evaluation/configs/nanobot_dashscope.yaml \
  --workspace /path/to/public_mtts_v3_smoke/workspace \
  --out /path/to/public_mtts_v3_smoke/baseline_results.jsonl \
  --run-id public-mtts-v3-smoke \
  --timeout-s 600 \
  --parallel-workers 2 \
  --incremental

python -m public_mtts_generator.v3.score \
  --results /path/to/public_mtts_v3_smoke/baseline_results.jsonl \
  --gold /path/to/public_mtts_v3_smoke/gold_key.jsonl \
  --out /path/to/public_mtts_v3_smoke/screening_scores.jsonl
```

补跑单题时给 runner 和 scorer 传入同一个 `--ids <task_id>`；scorer 只评该
subset，不会把 gold pool 中其余题误记为 `missing result row`。experiment manifest
会把 `public_mtts_generator/v3/score.py` 纳入 evaluator hash，避免运行后更换 scorer
却仍宣称结果可复现。使用 sparse worktree 时至少 materialize `evaluation/`、
`skills/`、`hybrid_benchmark/` 和 `public_mtts_generator/`；本地 ignored Nanobot
runtime 若是 editable source，启动命令必须显式固定其 source root（例如设置
`PYTHONPATH=/path/to/nanobot-runtime`），并在 runtime disclosure 中记录该路径和源码
hash，不能依赖当前工作目录碰巧可 import。

`screening_scores.jsonl` 会保留 `expected_answer` 和 mismatch diagnostics，因此与
`gold_key.jsonl` 一样属于 evaluator-only artifact，不能放入 Agent workspace 或 prompt。

单次正确答案失败只能标为 `screened_hardness=reasoning_error`；timeout、runner
错误和 JSON/schema 错误保持单独统计。它不能替代三次 scoreable attempts 的
formal stable-hard admission，也不能直接支持论文 headline claim。

现有逐 node 的长题面定义为 `T_expanded`，它测的是 full-plan trace execution，
不直接作为 temporal planning headline。可在不重算或改动 hidden gold 的前提下，
物化 paired `T_expanded` / `T_compact` pools：

```bash
python -m public_mtts_generator.v3.render_ablation \
  --agent-tasks /path/to/v3_candidate_pool/agent_tasks.jsonl \
  --gold-key /path/to/v3_candidate_pool/gold_key.jsonl \
  --output-dir /path/to/v3_render_ablation \
  --render-arm T_expanded \
  --render-arm T_compact \
  --render-arm T_semantic_explicit \
  --render-arm S_semantic_compact
```

实验一的三个 disclosure arms 使用显式别名：`P0_full_plan` 复用
`T_semantic_explicit`，`P0_5_constraints` 复用 `S_semantic_compact`，
`P1_business_contract` 使用只支持预注册 6 个 program 的 deterministic renderer。
用重复的 `--task-id` 固定 paired slice；未知 program 会以
`business_contract_unsupported_program` fail closed，并写入 evaluator-only rejection：

```bash
python -m public_mtts_generator.v3.render_ablation \
  --agent-tasks /path/to/v3_candidate_pool/agent_tasks.jsonl \
  --gold-key /path/to/v3_candidate_pool/gold_key.jsonl \
  --output-dir /path/to/experiment_one_paired \
  --render-arm P0_full_plan \
  --render-arm P0_5_constraints \
  --render-arm P1_business_contract \
  --task-id public_mtts:v3exp:00b12667bc0ae3dfc3106005 \
  --task-id public_mtts:v3exp:25225f472179413fab56e893
```

`selected_task_ids` 和 selected-slice hashes 会写入
`render_ablation_manifest.json`；三个 arm 仍必须分别运行，不能把 18 个 variants
合并到同一个 run。

DashScope no-thinking 运行必须同时使用
`agents.defaults.provider=dashscope` 和 `providers.dashscope`；只把 endpoint 指向
DashScope、但仍配置为 `provider=custom`，不会触发 provider-native
`extra_body={"enable_thinking": false}`。实验一的 post-baseline diagnostic 已记录在
`docs/superpowers/specs/2026-07-16-generator-v3-experiment-one-report.md`；diagnostic run
使用独立 lineage，不得覆盖 first baseline ledger。

所有 requested arms 共享 `paired_episode_id`、同一个 opaque `task_id`、input files、
`gold_answer`、完整 `gold_program`、validation 和 scorer；Agent-visible task
除了 `question` 外完全相同，`render_arm`、`question_sha256` 和
`task_variant_sha256` 只写入 evaluator-only provenance/manifest。各 arm 必须使用
不同的 `run_id` 和输出目录分别运行，不能合并为一个 pool 或在同一个 run 上 resume。
`render_ablation_manifest.json` 会记录输入/输出 hashes、题面长度和
`paired_gold_parity`；writer 会从实际 question、hidden-gold payload 和 render metadata
重新计算 `question_sha256`、`paired_gold_sha256` 与 `task_variant_sha256`，而不是信任
内存中的旧 hash。gold validity 完全继承 source pool，不会因为重新渲染而升级。
`T_compact` 仍然披露完整 DAG，只把每个 primitive 的语义
集中声明一次，因此它是 verbosity control，不是最终的 business-style 题面。
`T_semantic_explicit` 会把同一完整执行计划改写成没有 node ID/operator token 的
stage-by-stage business prose；它是 semantic presentation control，仍然不是
plan-induction arm。`S_semantic_compact` 的 engineering implementation 会复用同一
semantic coverage compiler，保留 gold-critical business constraints，但把它们写成
declarative sections，不再按完整 DAG dependency order 逐步披露 pipeline；它仍须通过
blind human semantic audit，audit 前不能作为 formal plan-induction pool 或 headline。
当任一 requested arm 拒绝一条 source task 时，该 episode 会从所有 arm 同时排除，
原因写入 evaluator-only `render_rejections.jsonl`，从而保持 paired sample 一致。
新生成 episode 使用 `episode_hash_contract=exposed_role_views_v2`，只绑定该题实际
暴露的 role-view hashes，并允许 paired materializer 重算核验；旧 pilot artifact
没有这个 contract，只按其既有 file hash/manifest lineage 作为 legacy input。

当前 12 条 renderer-complete engineering pool 使用仓库内 freeze command 复现；
`--override-program` 可重复，用于按 `program_id` 替换 kept program，同时仍对旧
episode 的 answer/checkpoint/relation hash/candidate count 做严格 parity check：

```bash
python scripts/freeze_public_mtts_v3_renderer_pool.py \
  --source-pool /path/to/original_v3_candidate_pool \
  --program-a /path/to/replacement_a.json \
  --program-b /path/to/replacement_b.json \
  --override-program /path/to/patched_kept_program.json \
  --output-dir /path/to/new_renderer_complete_pool
```

2026-07-15 total-order 修复后的 renderer-complete engineering snapshot 已在本地
冻结为 `public_mtts_v3_renderer_complete12_totalorder_final_20260715`：6 个
composition 各 2 条，共 12 条。初版 blind text audit 发现 3 个 final ranking 虽然在
当前数据上 `top_tie_count == 1`，但没有从 program semantics 上保证唯一；修复后每个
`SELECT_TOP` 的 score + tie fields 都覆盖一组 relation unique key。12 条随后全部重跑
dual backend、2 个 metamorphic variants、逐 role necessity 和 14 个实际
`top_tie_count == 1` checks，且修复前后的 answer、checkpoint、relation hash 与
candidate count 均无 drift。对应三臂 artifact 为
`public_mtts_v3_renderer_complete12_totalorder_final_ablation_20260715`，12/12 paired、
0 rejection，重复物化 byte-identical；`agent_tasks.jsonl` / `gold_key.jsonl` hashes
分别为 `7eede38c...137c7` / `fd1a228c...e18e`。两个只看
`T_semantic_explicit` agent question 的独立 model auditor 均给出 12 PASS / 0 WARN /
0 FAIL；这属于 human audit 前的 pre-audit，不能替代人工签核。该 snapshot 仍是
baseline 前的 post-hoc engineering pool，尚未做 blind human audit、no-skill baseline
或 stable-hard admission，因此 `formal_gold_valid=false`、`stable_hard=false`，不得
作为 headline。

下一阶段的 natural-disclosure、data-grounded proposer、Hybrid Evaluator 和
stable-hard scaling 顺序，以及 6 题 × 3 arm 的首个 paired smoke 验收条件，见
`docs/superpowers/plans/2026-07-16-natural-task-disclosure-experiments.md`。
实验一当前的 paired materialization、verification 和 provider-blocked baseline
证据见 `docs/superpowers/specs/2026-07-16-generator-v3-experiment-one-report.md`。

CSV `date_shift` 对整列严格匹配 `YYYY-MM-DD` 或
`YYYY-MM-DD HH:MM:SS` 时使用 vectorized formatter；其他 timestamp 形式仍走
原 scalar formatter。当前 contract 支持 naive `T` separator、fractional seconds
和 `Z` suffix；blank timestamp 与 numeric timezone offset 会显式拒绝，避免静默改写。
这个优化只替换等价字符串生成，不跳过 physical forward shift、inverse roundtrip
或 dual-oracle validation；regression tests 固定 fast path、mixed-format fallback
与 exact byte roundtrip。

首轮使用 `hybrid_benchmark.scripts.select_stable_hard repeat-queue` 排除
pass、runner/provider 和 contract-only failures；三次 fresh baseline 后使用
`select` 子命令核对 manifest/evaluator/task/input/model/config/prompt/skill
lineage，再执行 dataset、family、failure type 和 `semantic_episode_key`
diversity constraints。完整命令见 `hybrid_benchmark/README.md`。

### Generator v2.1 分层题库交付包

2026-07-13 的 review package 位于
`deliverables/public_mtts_v21_task_library/`。它把当前 48 条已运行题目整理为
`14 stable-hard + 2 near-stable + 2 budget-hard + 3 contract-stress + 27 easy-control`，
并提供完整 catalog、29 条默认 starter suite、agent-facing tasks、evaluator-only gold、
紧凑 baseline evidence、human audit checklist、SHA256 manifest、离线 HTML 审计页和
同事机器的一键 `verify → run → evaluate → summarize` 入口。拿到合规传递的 runtime
data bundle 后，运行 `deliverables/public_mtts_v21_task_library/run.sh` 即可；默认跑
29 条 starter suite，也支持 `--suite full` 跑全部 48 条。HTML 审计页逐题展示 exact
gold answer、每次 baseline final output、逐字段 scorer failure 和判错原因；这些
evaluator-only 内容不得放入 Agent workspace 或 prompt。

strict portfolio 已按预先声明的 `max 4 tasks per family` 达到 12/12；48/48 已完成
Codex model-assisted expert audit。它仍不能冒充 independent human annotation，且在
dataset redistribution review 完成前不能称为 final publishable benchmark。辅助 tracks 必须单独报告，不能和
reasoning stable-hard 合并成 headline pass/fail。完整口径与验收命令见
`deliverables/public_mtts_v21_task_library/README.md`。

直接运行这个 pilot 时，`input_files` 相对于 pilot directory，因此 runner 必须显式传 `--input-root`：

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/public_mtts_v2_pilot/agent_tasks.jsonl \
  --input-root outputs/public_mtts_v2_pilot \
  --source-manifest outputs/public_mtts_v2_pilot/generation_manifest.json \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/public_mtts_v2_pilot/baseline_workspace \
  --out outputs/public_mtts_v2_pilot/baseline_results.jsonl \
  --run-id public-mtts-v2-pilot-baseline-r1 \
  --manifest outputs/public_mtts_v2_pilot/baseline_experiment_manifest.json \
  --timeout-s 600 \
  --parallel-workers 3 \
  --incremental
```

Pilot 的 official evaluation / summary 也必须绑定同一 lineage：

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --agent-tasks outputs/public_mtts_v2_pilot/agent_tasks.jsonl \
  --gold-key outputs/public_mtts_v2_pilot/gold_key.jsonl \
  --results outputs/public_mtts_v2_pilot/baseline_results.jsonl \
  --manifest outputs/public_mtts_v2_pilot/baseline_experiment_manifest.json \
  --evaluation-manifest outputs/public_mtts_v2_pilot/baseline_evaluation_manifest.json \
  --out outputs/public_mtts_v2_pilot/baseline_scores.jsonl

python3 -m hybrid_benchmark.scripts.summarize_results \
  --results outputs/public_mtts_v2_pilot/baseline_results.jsonl \
  --scores outputs/public_mtts_v2_pilot/baseline_scores.jsonl \
  --manifest outputs/public_mtts_v2_pilot/baseline_experiment_manifest.json \
  --evaluation-manifest outputs/public_mtts_v2_pilot/baseline_evaluation_manifest.json \
  --out outputs/public_mtts_v2_pilot/baseline_summary.md
```

下面的 `public_mtts_generator.generate_tasks` / recipe workflow 继续保留为 legacy compatibility 与历史实验复现路径；不要把它的旧 score 当作 v2 pilot 的最终 benchmark 数字。

生成 legacy hard tasks：

```bash
python3 -m public_mtts_generator.generate_tasks \
  --root /Users/glenxin/Desktop/Nanobot \
  --max-tasks 100 \
  --max-m5-series 5000 \
  --favorita-start-date 2016-01-01 \
  --max-favorita-rows 3000000
```

可选 recipe-driven workflow：

```bash
python3 -m public_mtts_generator.generate_tasks \
  --root /Users/glenxin/Desktop/Nanobot \
  --recipes configs/public_mtts_recipes.jsonl \
  --max-tasks 100 \
  --max-m5-series 5000 \
  --favorita-start-date 2016-01-01 \
  --max-favorita-rows 3000000
```

`--recipes` 接受 Codex 或人工提出的 `TaskRecipe` JSONL。Recipe 只描述 `source_dataset`、`family`、`tables`、`join_keys`、`grain`、`time_column` 和 `selection_strategy`；`gold_answer` 仍由 deterministic pandas executor 从 bounded source-shaped input 计算。不要把 LLM 生成的答案直接写入 benchmark。

当前 recipe-supported families 包括：

- M5: `m5_rolling_window_extrema`、`m5_hierarchy_reversal`、`m5_price_lag_control`
- Favorita: `favorita_promotion_uplift_control`、`favorita_transaction_normalization`、`favorita_oil_holiday_event_window`

补题型多样性时，先用 small diversity smoke batch 验证每个 family 的 `gold_answer` 可由 bounded input 复算，再扩大到 balanced 100；不要直接继承旧 batch 的 baseline 结果。

做 recipe layer smoke 或只想验证固定 recipe 是否能编译进 pool 时，可以加 `--recipes-only`。这个模式会跳过常规 hand-written miners，只加载 recipe 需要的 source dataset，然后由同一套 deterministic executor 生成 bounded inputs 和 `gold_answer`：

```bash
python3 -m public_mtts_generator.generate_tasks \
  --root /Users/glenxin/Desktop/Nanobot \
  --recipes configs/public_mtts_recipes_smoke.jsonl \
  --recipes-only \
  --max-tasks 30 \
  --max-m5-series 10000 \
  --favorita-start-date 2016-04-01 \
  --max-favorita-rows 1500000 \
  --favorita-chunksize 500000
```

输出：

```text
outputs/public_mtts/public_mtts_tasks.jsonl
outputs/public_mtts/generation_summary.json
outputs/public_mtts/task_data/<task_id>/<source-shaped-table>.csv
outputs/public_mtts/task_data/<task_id>/task_metadata.json
```

注意：Favorita `train.csv` 解压后约数 GB，不要全量 eager load。generator 会按 `--favorita-start-date` 分块扫描，并只保留 `--max-favorita-rows` 行进入 candidate mining。每个 generated task 的 `input_files` 指向 task-specific bounded source-shaped extracts，runner 不会复制完整 raw CSV。真实运行时 `run_nanobot_pool` 会把这些 bounded extracts copy 到 task workspace，并在 Nanobot prompt 里暴露 workspace-relative paths，例如 `benchmark_input/<task_id>/train.csv`、`items.csv`、`stores.csv`、`transactions.csv`。

`public_mtts` 的 agent-facing input 必须保持多表：M5 task 暴露 bounded `sales_train_*.csv`、`calendar.csv`、`sell_prices.csv`；Favorita task 暴露 bounded `train.csv`、`items.csv`、`stores.csv`、`transactions.csv`、`oil.csv`、`holidays_events.csv`；Olist task 暴露 customers、orders、items、payments、reviews、products、sellers 与 category translation CSV。不要重新物化成单个 pre-joined `observations.csv`，否则无法证明 agent 会自己识别 join keys、执行 grain-safe join、再做 temporal aggregation。

Favorita `favorita_promotion_uplift_control` 的 `largest_abs_promotion_uplift` selection 会在 bounded mining frame 内做 vectorized global top-k：先按 `store_nbr` / `item_nbr` / `family` 计算 promotion window、adjacent non-promotion baseline 和 `uplift_ratio`，再按 `abs(uplift_ratio)` 全局排序取前 N，避免 recipe smoke 因 early-stop 漏掉真正最大 uplift。

`public_mtts` task ids 必须稳定，不能因为扩大 `--max-tasks` 而改变已有题目的 identity。当前保留区间包括：`m5_0001..0004` 为首批 rolling-window tasks，`m5_0005` / `m5_0006` 分别为首批 hierarchy / price-lag tasks，额外 M5 hierarchy / price-lag tasks 使用高位保留区间；`favorita_0007..0010` 为首批 promotion tasks，`favorita_0011..` 为 transaction-normalization tasks，`favorita_0301..` 为 oil-holiday event-window tasks；额外 promotion tasks 使用 `favorita_0105..`，避免和既有 transaction ids 冲突。Recipe-generated tasks 另使用 `public_mtts:<source>_recipe_<recipe_id>_<ordinal>`，ordinal 必须按 recipe 局部计数。扩容后建议用明确 `--ids` 跑 baseline slice，不要依赖 `--source public_mtts --limit N` 表示“旧的前 N 条”。

baseline run 和 `evaluate_results` 结束后，可以把 public_mtts results / scores 归并成 hard-task candidate artifact：

```bash
python3 -m public_mtts_generator.hard_candidates \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --results outputs/public_mtts/nanobot_public_mtts_batch_results.jsonl \
  --scores outputs/public_mtts/nanobot_public_mtts_batch_scores.jsonl \
  --baseline-config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --parallel-workers 3 \
  --out-jsonl outputs/public_mtts/hard_task_candidates_batch.jsonl \
  --out-md outputs/public_mtts/hard_task_candidates_batch.md \
  --run-label public_mtts_batch
```

这个 builder 会读取每条 task 的 bounded source-shaped tables / `task_metadata.json`，先按 source join graph 复算 `gold_answer`，再输出 `harness_clean`、`gold_recomputed_from_bounded_input`、`failure_attribution`、`score_failure_type`、`score_failure_types`、`budget_timeout_diagnostic_candidate`、`hard_task_candidate` 和 `skill_optimization_candidate`。如果要合并多批结果，给 `--results` 和 `--scores` 传入同样数量、同样顺序的多个路径。`hard_task_candidate` 不只包含 strict score fail；如果 baseline 答对但耗时接近 timeout，也会以 `agent_framework_slow_success_after_data_access` 归因保留。timeout 只有在 `timeout_diagnostics.classification=timeout_with_observable_trajectory` 时才标成 `budget_timeout_diagnostic_candidate=true`；它仍不会直接晋级 hard/skill candidate，必须经过重复运行、control health 与 stall attribution。无可见 trajectory 的 timeout 归为 `inconclusive_timeout_without_observable_trajectory`；缺少新 diagnostics 的 legacy result 归为 `inconclusive_timeout_unclassified`。`missing_final_answer`、`empty_final_response`、`empty_content_length_exhausted` 这类 runner / agent control failures 会单独归因；scorer failures 会细分为 `agent_framework_schema_mismatch`、`agent_framework_numeric_mismatch`、`agent_framework_temporal_window_mismatch`、`agent_framework_evidence_table_mismatch`、`agent_framework_evidence_column_mismatch`。

hard-task candidate artifact 是筛选索引，不展开完整题面和答案。完整 `question`、`input_files`、`gold_answer` 仍在 canonical pool：

```text
outputs/benchmark_pool/canonical/public_mtts.jsonl
outputs/benchmark_pool/benchmark_pool.jsonl
```

如果要把题目池交给同事使用，可以生成或整理一个 handoff package，包含 canonical tasks、answer key 和 bounded source-shaped input data，例如：

```text
outputs/cross_source_hard_set/public_mtts_multitable_task_pool_100_handoff_20260703/
```

注意：`hard_task_set_100_20260703.*` 和 `hard_task_set_100_handoff_20260703/` 是旧版 single-`observations.csv` packaging 下的 historical baseline evidence，不能作为最终 multi-table hard set 使用。multi-table packaging 变更后必须重新跑 baseline，再筛选新的 hard set。新的 multi-table baseline 统一使用 `timeout_s=600`；答对但 `duration_s >= 450` 的 slow success 也计入 hard candidate signal。

bootstrap 完成后，`outputs/benchmark_pool/public_ingest_manifest.json` 会记录每个 public source 的实际下载/整理状态和任务数；`outputs/benchmark_pool/benchmark_pool_summary.md` 会记录 canonical pool 中每个 source 的最终条数。

## 快速开始：一键准备 public benchmark

同事首次 clone 后，最推荐先跑这一条：

```bash
./scripts/bootstrap_public_benchmarks.sh
```

它会执行：

1. 如本地不存在 PetShop，clone `amazon-science/petshop-root-cause-analysis` 到 ignored `data/external/petshop-root-cause-analysis/`。
2. 按上面的 public source 清单下载并整理 sources 到 `data/raw/<source>/tasks.jsonl`。
3. 构建 canonical benchmark pool。
4. 生成固定 public baseline plan。
5. 写出 bootstrap manifest，方便排查每一步命令。

主要输出：

```text
data/raw/
data/external/petshop-root-cause-analysis/
outputs/benchmark_pool/canonical/<source>.jsonl
outputs/benchmark_pool/benchmark_pool.jsonl
outputs/benchmark_pool/benchmark_pool_summary.md
outputs/benchmark_pool/validation_report.json
outputs/benchmark_pool/public50_baseline_plan/
outputs/benchmark_pool/public_bootstrap_manifest.json
```

常用选项：

```bash
# 只拉少量样本，适合快速验证下载和 schema
./scripts/bootstrap_public_benchmarks.sh --sample-limit 20

# 每个 public source 抽 20 条，生成 public100 baseline plan
./scripts/bootstrap_public_benchmarks.sh --per-source 20

# 不 clone PetShop，只准备其他 public sources
./scripts/bootstrap_public_benchmarks.sh --skip-petshop

# 指定已有 PetShop checkout
./scripts/bootstrap_public_benchmarks.sh --petshop-repo /path/to/petshop-root-cause-analysis
```

正常情况下，public 的几个数据集不需要同事手动一个个下载，先跑这个脚本即可。若某个上游链接变化，先看 `outputs/benchmark_pool/public_bootstrap_manifest.json` 和命令 stderr，再决定是否单独补下载。

## 构建 benchmark pool

如果 public raw files 已经在本地，可以只跑 pool build：

```bash
python3 -m hybrid_benchmark.scripts.build_pool \
  --root /path/to/Nanobot
```

默认 behavior 是 graceful skip：缺失 public source 或 `private_telecom` 文件时，不会立刻失败，而是在 summary / validation report 中记录 skipped source。这样可以先验证 harness，再逐步补数据。

Build 会同时写出三种边界明确的 artifact：

- `outputs/benchmark_pool/benchmark_pool.jsonl`：combined authoring compatibility，仅供本地 build/debug；
- `outputs/benchmark_pool/agent_tasks.jsonl`：gold-free runner input；
- `outputs/benchmark_pool/gold_key.jsonl`：evaluator-only gold。

Official run 不允许把 `benchmark_pool.jsonl` 直接传给 agent。Runner 会对 `agent_tasks` 做 recursive allowlist 检查，evaluator 再按 `task_id` exact join `agent_tasks`、`gold_key` 和 results。

如果希望 source 缺失时直接 fail fast：

```bash
python3 -m hybrid_benchmark.scripts.build_pool \
  --root /path/to/Nanobot \
  --strict-sources
```

Source registry 在：

```text
hybrid_benchmark/configs/source_registry.yaml
```

注意：这个文件虽然是 `.yaml` 后缀，但内容使用 JSON syntax，方便 Python stdlib `json` 解析。

## 运行 public baseline slice

bootstrap 会生成一个固定 stratified plan：

```text
outputs/benchmark_pool/public50_baseline_plan/
├── baseline_ids.txt
├── baseline_manifest.json
└── baseline_plan.md
```

这个 plan 默认读取 `agent_tasks.jsonl`，并按每题 `reporting.headline_eligible` 选择 headline slice。当前 `private_telecom`、`ts_skill`、`bird_interact`、`exathlon`、`petshop` 以及被 family policy 暂停的 legacy MTTS tasks 会留在 auxiliary pool，但不会进入 headline plan。需要诊断这些来源时，显式传 `--include-headline-ineligible`；它们仍不会被 summary 计入 headline score。

用计划好的 ids 跑 Nanobot：

```bash
IDS=$(paste -sd, outputs/benchmark_pool/public50_baseline_plan/baseline_ids.txt)

python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/agent_tasks.jsonl \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/benchmark_pool/public50_baseline_workspace \
  --out outputs/benchmark_pool/public50_baseline_results.jsonl \
  --run-id public50-baseline-r1 \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --ids "$IDS" \
  --timeout-s 300 \
  --incremental \
  --parallel-workers 5
```

`--incremental` 会在每条 task 结束后立刻 append 到 `--out`，避免长跑中断后丢掉已完成结果。无论 `--parallel-workers` 是 1 还是更大，每题都使用 `<workspace>/runs/<run_id>/tasks/<hashed-task-slug>/` 和独立 session；这是 directory/session isolation，不是 OS sandbox。

项目约定：独立 task 的 baseline、repeat 和 skill comparison 默认使用 `--parallel-workers 5`。同一 run 启动后不允许中途改并发；如因 provider/API capacity、quota 或 transport 异常降并发，必须新建 run lineage 并在报告中记录原因。

中断后重跑同一命令并追加 `--resume`。Resume 不再只是看到相同 `task_id` 就跳过：runner 会重算 task/input/config/prompt/card/evaluator lineage，只有与既有 `experiment_manifest.json` identity 完全一致时才继续；任何 drift 都 fail fast。新的 run 必须使用新的 `--run-id`、manifest、results 和 workspace namespace。

推荐 baseline 使用入库的 `nanobot_probe/configs/volcengine_no_thinking_100k.json`：它显式设置 `maxTokens: 100000` 和 `reasoningEffort: none`，避免长题目被 reasoning budget 吃完后只留下 empty visible content。`nanobot/configs/volcengine.json` 是本地 ignored runtime config，不随仓库提交；如果临时使用它，必须确认同样设置了 `maxTokens: 100000` 和 `reasoningEffort: none`。

如需测试 skill / profile intervention，必须另起独立输出目录，并显式传 `--skill-profile` 或 `--skill-card`。默认 baseline 不注入任何 skill guidance；runner 会把 intervention 写入 `prompt_metadata.skill_profile` / `prompt_metadata.skill_cards`，方便后续做 per-task 对照。

```bash
python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/agent_tasks.jsonl \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/public_mtts_skill_public_mtts_v1_20260707/workspace \
  --out outputs/public_mtts_skill_public_mtts_v1_20260707/skill_results.jsonl \
  --run-id public-mtts-general-v1-r1 \
  --manifest outputs/public_mtts_skill_public_mtts_v1_20260707/experiment_manifest.json \
  --ids "$IDS" \
  --timeout-s 600 \
  --parallel-workers 5 \
  --incremental \
  --skill-profile public_mtts_v1
```

## 评估和汇总 Nanobot 输出

对 `run_nanobot_pool` 的结果做 deterministic scoring：

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --agent-tasks outputs/benchmark_pool/agent_tasks.jsonl \
  --gold-key outputs/benchmark_pool/gold_key.jsonl \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --evaluation-manifest outputs/benchmark_pool/public50_baseline_evaluation_manifest.json \
  --out outputs/benchmark_pool/public50_baseline_scores.jsonl
```

生成汇总报告：

```bash
python3 -m hybrid_benchmark.scripts.summarize_results \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --scores outputs/benchmark_pool/public50_baseline_scores.jsonl \
  --manifest outputs/benchmark_pool/public50_baseline_experiment_manifest.json \
  --evaluation-manifest outputs/benchmark_pool/public50_baseline_evaluation_manifest.json \
  --out outputs/benchmark_pool/public50_baseline_summary.md
```

以上是 official manifest-bound workflow：evaluator 会验证当前 evaluator hash、run/result lineage，并写出绑定 agent/gold/results/scores hashes 的 `evaluation_manifest.json`；summary 只有在 run manifest 与 evaluation manifest 都验证通过后才生成 headline statistics。历史 combined pool 或无 manifest 结果只能显式加 `--allow-unmanifested` 做 auxiliary diagnosis，不得作为最终 benchmark 数字。

Summary 会报告：

- source counts
- `run_status`
- `run_error`
- evaluator status
- per-source matrix
- runner failure examples

它是 harness-level report，不会重新解释 domain correctness，也不会在报告里加入 source-specific 解题提示。

`timeout` 仍然是固定 wall-clock budget 下的 end-to-end failure，但不再被当成单一
causal label。runner 会附加 content-free `timeout_diagnostics`：
`timeout_with_observable_trajectory` 表示已有 checkpoint、assistant/tool rows 或
logged tool calls；`timeout_without_observable_trajectory` 只表示当前日志没有可见
trajectory，不能据此断言模型没有在 hidden generation 或 provider stream 中工作。
前者可以进入单独的 repeated budget-hard diagnosis；后者以及 mixed
timeout/success 只能算 unstable/inconclusive，不进入 reasoning stable-hard。

对于 `raw_json` tasks，`evaluate_results` 会拒绝 `NaN` / `Infinity` 等 non-finite JSON，并在 parse 成功后收集全部 applicable component：`schema`、`selection`、`numeric`、`temporal`、`evidence`、`causal`。默认保持 path-strict mode：缺少 strict path、数值超出 tolerance、窗口不匹配或 evidence 缺项都会记为 `fail`。Generator v3 的 `generator_v3_simple_fields_v1` 会把 `identifier` / `string` / `boolean` fields 映射到 exact `selection` checks，把 `integer` / `number` fields 映射到 tolerance-aware `numeric` checks，并把 `date` / `datetime` fields 映射到 exact `temporal` checks；只通过 parse/schema 不能算 pass。`failure_type` 保留 primary compatibility label；`failure_types`、`failures` 和 `components` 是完整诊断 source of truth，不再在第一个 component failure 后停止。

如需人工复核语义等价字段名，可以在 task `validation` 里启用可选的 `semantic_alias_review: true`，并配置 `semantic_aliases` 或在 numeric spec 上配置 `aliases`。这不会把 alias 当成自动通过；只有当 strict path 缺失、configured alias path 的数值匹配 gold answer 时，scorer 才返回 `needs_review`，用于后续人工确认，而不会污染 baseline 的 path-strict 结果。

## 生成 HTML review report

当 `summary.md`、`results.jsonl`、`scores.jsonl` 和 Nanobot session trajectory 分散在不同路径时，可以生成一个静态 HTML review report，方便人工 review。这个 report 主语言用中文，但保留 `run_status`、`run_error`、`missing_final_answer`、`empty_content_length_exhausted`、`content_correct_needs_review` 等 technical labels / taxonomy tags。

当前 HTML builder 是 legacy/auxiliary review UI，仍读取 combined authoring pool，尚不承担 official run/evaluation manifest validation。Headline 数字以上一节的 manifest-bound summary 为准；不要从 HTML report 单独宣称正式 benchmark score。

示例：

```bash
python3 -m hybrid_benchmark.scripts.build_review_report \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --results /tmp/nanobot_public_baseline_probe_results.jsonl \
  --scores /tmp/nanobot_public_baseline_probe_scores.jsonl \
  --summary /tmp/nanobot_public_baseline_probe_summary.md \
  --sessions /tmp/nanobot_public_baseline_probe_workspace/sessions \
  --out /tmp/nanobot_public_baseline_probe_review.html
```

也可以用 source-specific `--tasks data/raw/<source>/tasks.jsonl` 代替 canonical `--pool`。`--pool` / `--tasks` 必须覆盖 `results.jsonl` 中的 task ids；否则命令会 fail fast，避免生成 Question / Gold answer 为空的 review report。生成的 HTML 可以直接用浏览器打开，不需要启动 dev server。

Report 会聚合：

- 顶部 counts：`Source Counts`、`Run Status Counts`、`Run Error Counts`、`Score Counts`
- 每条 task 的 `Question`、`Gold answer`、`Input context`
- `Model final answer`、`Stdout`、`Stderr`
- 对应 session JSONL 里的 visible trajectory
- 建议 failure taxonomy，例如 `missing_final_answer`、`empty_final_response`、`empty_content_length_exhausted`、`format_contract_failure`、`content_correct_needs_review`

Review 时建议先判断 runner 是否正常产出，再判断答案内容是否正确。`missing_final_answer`、`empty_final_response`、`empty_content_length_exhausted` 这类 case 属于 runner / agent control failure，不要和 domain correctness 混在一起。Report 只展示 visible prompt / visible assistant output / tool calls metadata；即使 session row 里存在 `reasoning_content` 等字段，也不会渲染到 HTML。

Runner 会优先从 Nanobot session trajectory 里读取最后一个 assistant `Final answer:`，找不到时才回退到 wrapped stdout；review report 和 evaluator 都使用这个解析后的 `final_answer` 字段。Evaluator 目前会自动处理：`numeric` tolerance、`raw_json` schema + `numeric_answers` / `temporal.windows` / evidence `required_tables` / `required_columns` checks、可选 `semantic_alias_review`、`ranked_list` top item、`interval` evidence term matching、SQL normalized exact match、TimeSeriesExam multiple-choice exact option matching、TableBench-style scalar exact / numeric matching；剩余 free-form 或 SQL non-exact case 仍保留 `needs_review`。

## Evaluation harness：mock 和 real Nanobot

如果只想验证文件写入、schema validation、aggregation、reporting，不想调用模型：

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id smoke_20 \
  --limit 20 \
  --mock \
  --overwrite
```

每次 run 会写到：

```text
outputs/eval_runs/<run_id>/
├── model_outputs.jsonl
├── validation_results.jsonl
├── error_analysis.csv
├── summary_report.md
├── failed_cases.jsonl
└── run_config.yaml
```

真实 Nanobot eval：

```bash
python3 -m evaluation.run_eval \
  --benchmark outputs/benchmark_pool/benchmark_pool.jsonl \
  --config evaluation/configs/nanobot_force_json.yaml \
  --run-id real_nanobot_001 \
  --limit 20 \
  --overwrite
```

真实 eval 前请确认：

- `nanobot` CLI 在 `PATH` 中。
- provider env vars 已配置，例如 `VOLCENGINE_MODEL` 和对应 API key。
- `evaluation/configs/*.yaml` 中的 `nanobot_config_path` 指向本地存在的 config。
- 先用小 `--limit` 跑，确认 `summary_report.md` 和 `failed_cases.jsonl` 后再扩大规模。

## Integration smoke：端到端 synthetic 测试

端到端 smoke 不调用真实 provider。它会生成 synthetic telecom data，跑 profiler、private generator、pool builder、mock eval 和两个 skill profile ablation。

```bash
./scripts/run_integration_smoke.sh --clean
```

主要输出：

```text
outputs/integration/integration_report.md
outputs/telecom_profile/
outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
outputs/benchmark_pool/benchmark_pool.jsonl
outputs/eval_runs/integration_smoke/
outputs/skill_ablation/
```

这个命令适合在改动 shared plumbing 后做 sanity check。它比 public bootstrap 重，因为会经过 telecom generator 和 skill renderer，通常需要 `pandas`、`pyyaml`、`openpyxl` 等依赖。

## Private telecom pipeline

Private telecom 路径分三层，不要混在一起：

```text
raw telecom tables
  -> telecom_profiler
  -> telecom_benchmark_generator
  -> outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
  -> hybrid_benchmark adapter ingest
```

### 1. Profile telecom tables

```bash
python -m telecom_profiler.profile_tables \
  --data-root /path/to/telecom_tables \
  --output-dir outputs/telecom_profile \
  --sample-rows 5 \
  --max-files 1000
```

输出：

- `metadata_catalog.jsonl`
- `metric_index.json`
- `join_graph.json`
- `hierarchy_index.json`
- `profile_report.md`
- `warnings.json`

Profiler 只读输入文件，不修改 raw data。报告中样本值会 masked/truncated，不应包含完整业务行。

### 2. Generate private benchmark

```bash
python -m telecom_benchmark_generator.generate_questions \
  --profile-dir outputs/telecom_profile \
  --data-root /path/to/telecom_tables \
  --output-dir outputs/private_telecom_benchmark \
  --num-questions 60 \
  --seed 42 \
  --no-synthetic-fallback
```

输出：

- `private_telecom_benchmark.jsonl`
- `generation_report.md`
- `rejected_candidates.jsonl`
- `gold_execution_logs.jsonl`

Generator 是 program-first：先 sample 可执行 program，用 pandas 执行得到 gold answer，再渲染自然语言 question。这样 gold answer 来自确定性程序，不来自 LLM 推断。

Private-data workflow 建议始终加 `--no-synthetic-fallback`。如果 `outputs/telecom_profile/metadata_catalog.jsonl` 缺失，命令应该 fail fast，而不是自动写入 `_synthetic_telecom_*` fixture；synthetic fallback 只适合 smoke test 或本地开发自测。

如果 profiler 输出是 Sichuan-style wide telecom finance profile，而不是 canonical generator tables，CLI 会自动把中间 staging tables 写到：

```text
<output-dir>/_adapted_sichuan_real/
```

这个 adapter 会先展开 raw source tables 到 `tables/finance_metric_observations.csv`，再写出 `tables/source_family_coverage.csv`、`tables/adapter_manifest.json` 和 `adapter_report.md`。报告只记录 coverage、row count、source family 和 output semantics，不 dump raw business rows。

真实 Sichuan generation 会直接基于 `finance_metric_observations.csv` 和 `source_family_coverage.csv` 的 finance-specific program families 生成问题，不再写入或依赖旧的 province/channel/network canonical staging views。旧 canonical tables 只服务 synthetic smoke fixture 或已经是 canonical shape 的输入。

Finance-specific sampler 会过滤明显 amount-like 的 ratio breach 候选、去重 bounded evidence rows，并在抽样前尽量交错 entity grain / source family，降低单一 city/source family 过度集中。

如需禁用：

```bash
python -m telecom_benchmark_generator.generate_questions \
  ... \
  --no-profile-adapter
```

### 3. Ingest into hybrid pool

`hybrid_benchmark` 只接受这个 canonical path：

```text
outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl
```

如果文件缺失、为空，或不是 canonical task JSONL，build 会 graceful skip，并记录：

```text
private_telecom benchmark not available yet; waiting for telecom_profiler + program-first generator.
```

这是预期行为，不代表 public benchmark 链路坏了。

## Skill profile 和 intervention

Skill cards 在：

```text
skills/skill_cards/
```

当前 profile 由低到高：

| Profile | Cards |
| --- | --- |
| `v0` / `baseline` | none |
| `v1` / `output_contract` | `output_contract` |
| `v2` / `schema_grounding` | `output_contract`, `schema_grounding` |
| `v3` / `temporal_denominator` | `output_contract`, `schema_grounding`, `temporal_alignment`, `denominator_discipline` |
| `v4` / `diagnosis_evidence` | `output_contract`, `schema_grounding`, `temporal_alignment`, `denominator_discipline`, `diagnosis_evidence` |
| `v5` / `full` | all current cards |
| `v6_public_mtts` / `public_mtts_v1` / `public_mtts_general_v1` | `multitable_join_plan`, `time_window_metric_computation`, `controlled_metric_denominator`, `final_raw_json_guard` |
| `v7_raw_json_schema_adapter` / `raw_json_schema_adapter_v1` | `raw_json_schema_ledger` |
| `v8_public_mtts_legacy_exact_paths` / `public_mtts_legacy_exact_paths` | general cards + `public_mtts_exact_answer_paths`（仅 legacy diagnostic） |

`public_mtts_general_v1` 只提供 source-agnostic 的 table/join/grain/window/denominator/verification guidance，不包含 benchmark-specific answer paths。`raw_json_schema_adapter_v1` 只读取 task-visible `Expected output JSON Schema` 并建立 field ledger。`public_mtts_legacy_exact_paths` 保留旧的 exact-path guidance，仅用于 diagnostic comparison，不进入 headline profile。

渲染某个 profile：

```bash
python -m skills.render_skill_prompt --profile v5
python -m skills.render_skill_prompt --profile public_mtts_general_v1
python -m skills.render_skill_prompt --profile raw_json_schema_adapter_v1
# legacy diagnostic only
python -m skills.render_skill_prompt --profile public_mtts_legacy_exact_paths
```

做 ablation 时，请用独立 `run_id`，并在 config 里只改变 `skill_profile`。不要把 skill card 内容写进 baseline prompt。

## 常用验证命令

Public benchmark bootstrap：

```bash
python -m pytest tests/test_public_benchmark_bootstrap.py -q
```

Hybrid benchmark：

```bash
python -m pytest tests/hybrid_benchmark -q
```

Telecom profiler：

```bash
python -m unittest tests.test_telecom_profiler_smoke -v
```

Telecom generator：

```bash
python -m unittest tests.test_telecom_benchmark_generator -v
```

Evaluation harness：

```bash
python -m unittest discover -s evaluation/tests -v
```

Integration smoke tests：

```bash
python -m pytest tests/test_integration_smoke.py -q
```

完整测试：

```bash
python -m pytest tests -q
```

## 常见问题

### `No Python interpreter was found`

`scripts/bootstrap_public_benchmarks.sh` 没找到可用 Python。指定解释器：

```bash
PYTHON=/path/to/python ./scripts/bootstrap_public_benchmarks.sh --help
```

### `ModuleNotFoundError: No module named 'pandas'`

通常出现在 telecom generator、integration smoke 或完整测试。安装依赖：

```bash
python -m pip install pandas
```

### `ModuleNotFoundError: No module named 'yaml'`

skill cards / integration smoke 需要 PyYAML：

```bash
python -m pip install pyyaml
```

### `nanobot: command not found`

真实 Nanobot eval 需要本机安装 Nanobot CLI，并确保 `nanobot` 在 `PATH` 中。Mock eval 和 public pool build 不需要真实 Nanobot CLI。

### `private_telecom benchmark not available yet`

这是 build pool 的 graceful skip。说明 `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl` 还不存在或不可用。先跑 profiler + generator，或者只做 public baseline。

### Eval run directory already exists

同一个 `run_id` 已经跑过。继续跑可以用：

```bash
python3 -m evaluation.run_eval ... --resume
```

重跑覆盖可以用：

```bash
python3 -m evaluation.run_eval ... --overwrite
```

## 最短使用说明


```text
这个仓库是 Nanobot benchmark integration workspace。先 clone 仓库，然后在 repo root 跑：

python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip pytest pandas pyyaml openpyxl pyarrow
./scripts/bootstrap_public_benchmarks.sh --sample-limit 20
python -m pytest tests/hybrid_benchmark -q

public 数据和 outputs 都会生成在本地 ignored 目录，不会进 git。
真实 Nanobot eval 需要本机额外配置 nanobot CLI 和 provider config；没配之前先跑 mock/integration smoke。
不要提交 data/、outputs/、TimeSeriesSichuan/、nanobot/、.env、.envrc。
```

## 协作流程建议

1. 每个实验或修复开独立分支，branch name 建议用 `codex/<short-topic>`。
2. Harness 稳定性修复和 skill/prompt intervention 分开 PR。
3. 提交前跑与改动相关的最小测试，再视影响范围跑 `tests/hybrid_benchmark` 或 integration smoke。
4. 修改用户可见脚本、命令、report、workflow 或目录结构时，同步更新 `README.md`；README 主语言用中文，technical identifiers / CLI flags / status labels 保持英文。
5. PR 描述里写清楚：
   - 改动属于 harness 还是 intervention
   - 是否触碰数据路径
   - 跑过哪些 verification commands
   - 是否需要同事本地重新 bootstrap public data
6. 不要把 private data、真实 provider token、运行产物、workspace 目录加入 git。
