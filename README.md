# Nanobot Benchmark Integration Workspace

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
- Hybrid benchmark pool：把 public source 和后续生成的 `private_telecom` benchmark 合并到统一 schema。
- Baseline runner：可用 `nanobot agent` 跑固定 task slice，也支持按 `source`、`track`、`ids`、`limit` 过滤。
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

## Public Benchmark 数据源清单

当前 public benchmark pool 由下面 6 个公开来源组成。`source id` 是 canonical pool、`--source` filter、summary report 里使用的名字；raw files 会下载或复制到 ignored `data/raw/<source>/`，不会进入 git。

| source id | 上游公开来源 | 当前读取内容 | 本地 raw / canonical 输出 | 默认 public baseline |
| --- | --- | --- | --- | --- |
| `ts_skill` | Hugging Face dataset `Anonymous-Dataset-H/TS-Skill` | `ts_skill_qa.jsonl`，并下载对应 `.h5` time-series assets 到本地 | `data/raw/ts_skill/tasks.jsonl` -> `outputs/benchmark_pool/canonical/ts_skill.jsonl` | 默认排除，留给 skill/intervention 对照 |
| `timeseries_exam` | Hugging Face dataset `AutonLab/TimeSeriesExam1` | `qa_dataset.json`，包含 time-series pattern / distribution / multiple-choice 问题 | `data/raw/timeseries_exam/tasks.jsonl` -> `outputs/benchmark_pool/canonical/timeseries_exam.jsonl` | 默认纳入 |
| `tablebench` | Hugging Face dataset `Multilingual-Multimodal-NLP/TableBench` | `TableBench.jsonl`，包含 table QA / table protocol 类任务 | `data/raw/tablebench/tasks.jsonl` -> `outputs/benchmark_pool/canonical/tablebench.jsonl` | 默认纳入 |
| `bird_interact` | Hugging Face dataset `birdsql/bird-interact-lite` | `bird_interact_data.jsonl`，并下载 schema / KB / column meaning support files | `data/raw/bird_interact_mini/tasks.jsonl` -> `outputs/benchmark_pool/canonical/bird_interact.jsonl` | 默认纳入 |
| `exathlon` | GitHub `exathlonbenchmark/exathlon` | `data/raw/ground_truth.zip` 中的 root-cause / effect interval ground truth | `data/raw/exathlon/tasks.jsonl` -> `outputs/benchmark_pool/canonical/exathlon.jsonl` | 默认纳入 |
| `petshop` | GitHub `amazon-science/petshop-root-cause-analysis` | `dataset/*/test/issue_*/` 下的 metrics、graph、target，用于 root-cause ranking | `data/raw/petshop/tasks.jsonl` -> `outputs/benchmark_pool/canonical/petshop.jsonl` | 默认纳入；可用 `--skip-petshop` 跳过 |

`private_telecom` 不是 public 数据源。它只从本地 ignored `outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl` ingest 已生成好的 canonical JSONL，不会从 raw private telecom tables 直接进入 `hybrid_benchmark/`。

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

这个 plan 默认排除：

- `private_telecom`：因为它来自私有链路，不应混入 public baseline。
- `ts_skill`：因为它更适合 skill/intervention 对照，不作为默认 public baseline。

用计划好的 ids 跑 Nanobot：

```bash
IDS=$(paste -sd, outputs/benchmark_pool/public50_baseline_plan/baseline_ids.txt)

python3 -m hybrid_benchmark.scripts.run_nanobot_pool \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --config nanobot_probe/configs/volcengine_no_thinking_100k.json \
  --workspace outputs/benchmark_pool/public50_baseline_workspace \
  --out outputs/benchmark_pool/public50_baseline_results.jsonl \
  --ids "$IDS" \
  --timeout-s 300 \
  --incremental \
  --resume \
  --parallel-workers 3
```

`--incremental` 会在每条 task 结束后立刻 append 到 `--out`，避免长跑中断后丢掉已完成结果；`--resume` 会跳过 `--out` 里已有的 `task_id`；`--parallel-workers` 会给每条 task 分配独立子 workspace，适合小并发跑 baseline slice。

推荐 baseline 使用入库的 `nanobot_probe/configs/volcengine_no_thinking_100k.json`：它显式设置 `maxTokens: 100000` 和 `reasoningEffort: none`，避免长题目被 reasoning budget 吃完后只留下 empty visible content。`nanobot/configs/volcengine.json` 是本地 ignored runtime config，不随仓库提交；如果临时使用它，必须确认同样设置了 `maxTokens: 100000` 和 `reasoningEffort: none`。

## 评估和汇总 Nanobot 输出

对 `run_nanobot_pool` 的结果做 deterministic scoring：

```bash
python3 -m hybrid_benchmark.scripts.evaluate_results \
  --pool outputs/benchmark_pool/benchmark_pool.jsonl \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --out outputs/benchmark_pool/public50_baseline_scores.jsonl
```

生成汇总报告：

```bash
python3 -m hybrid_benchmark.scripts.summarize_results \
  --results outputs/benchmark_pool/public50_baseline_results.jsonl \
  --scores outputs/benchmark_pool/public50_baseline_scores.jsonl \
  --out outputs/benchmark_pool/public50_baseline_summary.md
```

Summary 会报告：

- source counts
- `run_status`
- `run_error`
- evaluator status
- per-source matrix
- runner failure examples

它是 harness-level report，不会重新解释 domain correctness，也不会在报告里加入 source-specific 解题提示。

## 生成 HTML review report

当 `summary.md`、`results.jsonl`、`scores.jsonl` 和 Nanobot session trajectory 分散在不同路径时，可以生成一个静态 HTML review report，方便人工 review。这个 report 主语言用中文，但保留 `run_status`、`run_error`、`missing_final_answer`、`empty_content_length_exhausted`、`content_correct_needs_review` 等 technical labels / taxonomy tags。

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

Runner 会优先从 Nanobot session trajectory 里读取最后一个 assistant `Final answer:`，找不到时才回退到 wrapped stdout；review report 和 evaluator 都使用这个解析后的 `final_answer` 字段。Evaluator 目前会自动处理：`numeric` tolerance、`raw_json` parse、`ranked_list` top item、`interval` evidence term matching、SQL normalized exact match、TimeSeriesExam multiple-choice exact option matching、TableBench-style scalar exact / numeric matching；剩余 free-form 或 SQL non-exact case 仍保留 `needs_review`。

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

渲染某个 profile：

```bash
python -m skills.render_skill_prompt --profile v5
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
python -m pytest -q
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
