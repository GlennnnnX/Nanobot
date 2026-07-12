# RelBench Sidecar Runner Design

## 背景

Nanobot 当前的 public benchmark execution path 以 `hybrid_benchmark` 为中心，主要处理 one-task / one-answer 的 agent tasks。RelBench v2 则是面向 relational databases 的 native batch prediction benchmark：model 基于 primary-key / foreign-key 关联的多表数据，对 entity classification、entity regression 或 link prediction task 输出整批 predictions，再由 task-specific evaluator 计算 metrics。

本次决定不把 RelBench 强行转换成 canonical QA，也不把它接入 `hybrid_benchmark`。新增一条独立的 Sidecar execution path，把 Nanobot 当作 data-science agent：Nanobot 为一个原生 RelBench task 编写 `submission.py`，Sidecar 在 evaluator-controlled、label-free 的输入环境中执行 submission，并调用 RelBench evaluator 评分。

首轮目标不是复现 RelBench leaderboard，也不是训练官方 PyG / GNN baseline，而是验证当前 Nanobot 是否能独立完成 relational prediction workflow，并从真实 `rel-f1` validation tasks 中找到稳定的 framework failures 或 reasoning/modeling hard cases。

## 已确认决策

- 采用独立 `relbench_sidecar/`，不接入 `hybrid_benchmark`。
- 初版只支持 `rel-f1`。
- 固定 `relbench==2.1.2`，使用 core package；不安装 `relbench[full]`，不引入 PyTorch Geometric / PyTorch Frame。
- Nanobot 生成 `submission.py`，不在聊天 final answer 中输出长 prediction list。
- Sidecar 使用完整 validation split，按官方 row order 和 task evaluator 计算 metrics。
- validation labels、未来 rows 和 evaluator-only metadata 不进入 Nanobot workspace。
- baseline prompt 只描述数据接口、submission contract 和输出要求，不注入 F1-specific feature engineering 或 modeling steps。
- 首轮是 no-skill baseline。任何 skill / prompt intervention 必须使用独立 run id 和 workspace。

## Goals

- 提供一个可复现的 RelBench Sidecar CLI，完成 `prepare -> agent authoring -> controlled execution -> official evaluation -> report`。
- 在 `rel-f1` 上覆盖 regression、binary classification 和 link prediction 三种 native task shape。
- 保留 RelBench 的 task definition、validation split、prediction shape 和 metric semantics。
- 对 temporal data 强制 point-in-time snapshot，避免 validation prediction 看到 seed time 之后的 rows。
- 将 environment failure、agent failure、submission contract failure 与 reasoning/modeling difficulty 分开统计。
- 计算 deterministic history baselines，并用预注册规则识别 `stable_reasoning_hard` tasks 和 persistent entity-level hard cases。
- 记录 version、dataset/task/split、row order、input hashes、Nanobot config、submission hash 和 score lineage。
- 实际下载 `rel-f1` 并完成真实 no-skill pilot，而不只提供 mock implementation。

## Non-Goals

- 不修改 `hybrid_benchmark` 的 schema、source registry、runner、evaluator、manifest 或 report。
- 不把 Sidecar 结果混入现有 public baseline headline numbers。
- 不声明 Sidecar validation score 是 RelBench leaderboard test score。
- 不在 MVP 支持 `rel-amazon`、`rel-stack`、`rel-trial`、`rel-salt`、`rel-arxiv`、`rel-ratebeer`、MIMIC-IV、CTU、4DBInfer 或 TGB integrations。
- 不实现或复跑官方 GNN baseline。
- 不自动搜索超参数，不让 Sidecar 替 Nanobot 补写、修复或优化 `submission.py`。
- 不执行 source-specific intervention prompt。
- 不以 timeout、missing file 或 invalid prediction 作为 reasoning-hard 证据。

## Repository Boundary

Tracked changes 限定在：

```text
relbench_sidecar/
tests/relbench_sidecar/
docs/superpowers/specs/2026-07-11-relbench-sidecar-design.md
docs/superpowers/plans/2026-07-11-relbench-sidecar.md
README.md
```

Dependency pin 放在 `relbench_sidecar/requirements.txt`。Dataset cache、generated workspaces、gold artifacts 和 run outputs 都保持 ignored，不提交 repository。

实现工作使用独立 branch / worktree，避免污染当前存在未提交改动的 `main` checkout。

## Module Layout

MVP 采用少量职责清晰的 modules：

```text
relbench_sidecar/
├── __init__.py
├── cli.py
├── catalog.py
├── prepare.py
├── submission_api.py
├── runner.py
├── evaluator.py
├── baselines.py
├── reporting.py
└── requirements.txt
```

- `catalog.py`：保存 allowlisted dataset/tasks、task type、primary metric、prediction contract 和 license note。
- `prepare.py`：加载 hash-verified RelBench cache，生成 label-safe development metadata，并构造 temporal snapshot provider。
- `submission_api.py`：定义 Nanobot 必须实现的 `fit()` / `predict()` contract 以及 runtime-side validation helpers。
- `runner.py`：创建独立 workspace、调用 Nanobot、定位 `submission.py`、在 child process 中执行 submission、记录 failure taxonomy。
- `evaluator.py`：恢复 evaluator-only validation target table，验证 prediction shape/order，再调用 `task.evaluate()`。
- `baselines.py`：实现三项 deterministic history baselines。
- `reporting.py`：生成 `summary.md`、`hard_cases.jsonl` 和 machine-readable score artifacts。
- `cli.py`：提供唯一 command entrypoint 和 subcommands。

Sidecar 不 import `hybrid_benchmark`。可以复用 Python stdlib patterns，但不共享其 internal models 或 evaluator state。

## Runtime and Dependency Policy

- Pin: `relbench==2.1.2`。
- 使用 RelBench core dependencies，包括 pandas、NumPy、PyArrow、DuckDB、scikit-learn 和 Pooch。
- 不安装 `relbench[full]`。
- `RELBENCH_CACHE_DIR` 指向 repo-local ignored cache，例如 `data/relbench_sidecar/cache/relbench`。
- CLI 在启动时记录 Python version、RelBench version、installed package metadata 和 cache artifact hashes。
- Nanobot authoring process 和 submission execution child process 都使用包含 pandas、NumPy、DuckDB 和 scikit-learn 的 pinned Sidecar runtime；只有 Nanobot authoring process 保留 provider 所需的 network credentials。
- Dependency/bootstrap failure 记为 `setup_error`，不得生成空 score 或继续标记 hard task。

## MVP Task Catalog

| task | task type | prediction contract | official metrics | primary metric |
| --- | --- | --- | --- | --- |
| `driver-position` | regression | one finite float per validation row | `r2`, `mae`, `rmse` | `r2` |
| `driver-dnf` | binary classification | one finite probability in `[0, 1]` per validation row | `average_precision`, `accuracy`, `f1`, `roc_auc` | `roc_auc` |
| `driver-circuit-compete` | link prediction | integer destination ids shaped `(num_rows, 10)` | `link_prediction_precision`, `link_prediction_recall`, `link_prediction_map` | `link_prediction_map` |

三项 task 都使用 official `rel-f1` task classes 和完整 validation split。MVP 不改变 task SQL、prediction horizon、entity filtering、`eval_k` 或 official metric functions。

## Agent Submission Contract

Nanobot 必须在 task workspace 根目录创建 `submission.py`，实现：

```python
def fit(train_db, train_table, task_spec):
    ...


def predict(model, db_snapshot, query_table, task_spec):
    ...
```

Contract semantics：

- `train_db` 是 Sidecar 提供的 bounded point-in-time snapshot provider。`train_db.max_seed_time` 明示最大 training seed；Submission 可按不晚于该 bound 的 seed time 请求 database view，任何更晚的 `train_db.at(seed_time)` 都会 fail closed，且不能直接取得未截断 database object。
- `train_table` 包含 official training rows 和 labels。
- `task_spec` 只包含 agent-visible task metadata，例如 task type、time/entity columns、target column name、metric names、prediction horizon、`eval_k` 和 prediction contract；不包含 validation labels、gold statistics 或 baseline outputs。
- `fit()` 返回任意 in-memory model/state。
- Sidecar 按 validation seed time 分组，每次只向 `predict()` 传入截至该 seed time 的 `db_snapshot` 和 label-masked `query_table`。
- `predict()` 返回当前 query batch 的 NumPy-compatible values；Sidecar 按 original validation row index 拼接最终 predictions。
- Submission 不负责读取 evaluator gold、不负责调用 `task.evaluate()`、不负责写 score。
- Submission execution child 先清空 inherited environment，再只恢复 `LANG`、`LC_ALL`、`TZ`、`TMPDIR`、`TMP`、`TEMP`、`PATH` runtime allowlist；同时强制使用 workspace-local `HOME`、空 `RELBENCH_CACHE_DIR`、`PYTHONNOUSERSITE=1`、`PIP_NO_INDEX=1` 和 `UV_OFFLINE=1`。Workspace-local execution directories 必须是 empty、non-symlink 且 resolved containment 有效，inherited user-site paths 也会在 submission import 前从 `sys.path` 清除。缺少 package 时应失败并进入 taxonomy，而不是运行时下载 dependency。

Nanobot prompt 可以说明 API 和文件位置，但不能给出 F1 feature suggestions、join plan、historical aggregation recipe、model choice 或 task-specific shortcut。

## Temporal and Gold Isolation

### Agent-visible development data

Nanobot workspace 只包含：

- task description 和 public task metadata；
- relational schema、table names、primary/foreign key metadata 和 timestamp metadata；
- official labeled training table；
- label-masked validation query schema / row count；
- submission API documentation；
- agent-owned `submission.py` 和本地 scratch artifacts。

### Evaluator-only data

以下内容不复制到 Nanobot workspace：

- validation target column；
- future rows relative to a prediction seed time；
- deterministic baseline predictions / scores；
- full evaluator target table；
- hard-case labels；
- evaluator-side row-order ledger。
- hash-verified evaluator cache 的真实路径。

### Snapshot behavior

- 对有 `time_col` 的 database table，只返回 `row_time <= seed_time` 的 rows。
- 对没有 `time_col` 的 static entity table，返回完整 table。
- Training feature access 也通过 `train_db.at(seed_time)` 获取 point-in-time view。
- Validation execution 按 ascending seed time 调用，但最终 predictions 必须恢复到 official validation table 的 original row order。
- Snapshot unit tests 必须使用 future sentinel rows 证明 cutoff 生效。

Nanobot authoring process 和 submission child process 都只收到空的 agent-side RelBench cache path。真实 hash-verified cache 只由 parent evaluator process 使用。

这套隔离防止 accidental leakage；清除 network credentials 和 proxy variables 也避免普通 submission 发起下载，但它不是针对恶意 arbitrary Python 的 OS-level filesystem/network sandbox。报告必须明确这个 threat-model boundary。

## Data Flow

```text
relbench==2.1.2 downloads and hash-verifies rel-f1 cache
  -> prepare loads official database and task train/val tables
  -> prepare writes agent-visible schema and masked task metadata
  -> runner creates one clean Nanobot workspace per task/attempt
  -> Nanobot writes submission.py under a generic no-skill prompt
  -> runner imports submission.py in a child process
  -> fit() receives labeled train rows plus point-in-time train_db provider
  -> predict() runs once per validation seed-time snapshot
  -> runner restores official validation row order
  -> contract validator checks dtype/range/shape/entity ids
  -> evaluator calls task.evaluate(pred, validation_target_table)
  -> deterministic baselines are scored on the same target table
  -> reporting writes attempt scores, failure classes, hard cases and summary
```

## Prediction Validation and Evaluation

Before any metric call, Sidecar validates：

- submission module imports successfully；
- required callables exist；
- `fit()` and `predict()` complete within configured timeouts；
- each prediction batch length equals its query batch length；
- concatenated prediction order exactly matches the row-order ledger；
- regression predictions are finite numeric values；
- binary predictions are finite numeric values in `[0, 1]`；
- link prediction output shape is `(num_rows, 10)`；
- link destination ids are integer-like, in range, and unique within each top-10 row。

Valid predictions are passed to the official task object：

```python
scores = task.evaluate(predictions, validation_target_table)
```

Sidecar saves every returned metric without renaming or recomputing it. Primary metric selection only affects the hardness gate；all official metrics remain visible in `scores.json` and `summary.md`。

The report labels score scope as：

```text
dataset=rel-f1
split=val
scope=full_validation
protocol=nanobot_relbench_sidecar_v1
leaderboard_comparable=false
```

## Deterministic History Baselines

Baselines use only training labels and database rows available before each validation seed time。

### `driver-position`

- Predict each driver's historical mean finishing position。
- If the driver has no usable history, fall back to the global training mean。
- Score with the same `r2`, `mae`, and `rmse` functions。

### `driver-dnf`

- Predict each driver's historical DNF rate。
- If the driver has no usable history, fall back to global training prevalence。
- Score with the same `average_precision`, `accuracy`, `f1`, and `roc_auc` functions。

### `driver-circuit-compete`

- Rank circuits by the driver's historical competition frequency, then recency as deterministic tie-breaker。
- Fill remaining positions from global circuit popularity；final deterministic tie-breaker is ascending `circuitId`。
- Score the resulting `(num_rows, 10)` array with the same link-prediction metrics。

Baseline code is evaluator-side and is never exposed to Nanobot。

## Hardness Protocol

### Attempt cadence

1. Run one no-skill attempt for all three tasks。
2. `scored` tasks，以及以 `agent_timeout`、`agent_error`、`missing_submission`、`submission_import_error`、`prediction_timeout` 或 `prediction_contract_error` 结束的 tasks，均可在 fresh workspace 重复。
3. `setup_error` 或 `evaluation_error` 必须先修复 Sidecar/environment，并使用新的 run id 重新开始；它们不能通过重复 agent attempt 消除。
4. Repeat eligible tasks until they have three independent attempts under the same Nanobot config。
5. Do not reuse or repair an earlier `submission.py` across attempts。

### Stable reasoning/modeling difficulty

A task is `stable_reasoning_hard` only if：

- all `3/3` attempts reach `scored`；
- all attempts use the same dataset/task/split, Sidecar version, RelBench version and Nanobot config；
- there is no temporal/gold leakage violation；
- in at least `2/3` attempts, the primary metric is no more than deterministic baseline primary metric `+ 0.02`。

Primary metrics are higher-is-better：`r2`、`roc_auc`、`link_prediction_map`。

The `+0.02` margin is preregistered and must not be changed after observing pilot results。Secondary metrics are diagnostic only and do not change the gate。

### Framework difficulty

- Attempt-level timeouts、missing files、import errors、invalid shape/range 和 evaluator crashes are reported separately。
- A task with framework/contract failure in at least `2/3` attempts may be summarized as `stable_framework_failure`。
- `stable_framework_failure` is not a reasoning-hard task and cannot enter the reasoning hard-case list。

### Entity-level hard cases

For tasks that reach `scored`：

- regression：在每个 attempt 中取 absolute residual 的 top 10%，且该 residual 大于同一 row 的 deterministic baseline residual；同一 row 至少两次满足时才 report；
- binary classification：report label `0` with prediction `>= 0.8` or label `1` with prediction `<= 0.2` in at least two attempts；
- link prediction：report rows where none of the true circuits appears in top 10 in at least two attempts。

`hard_cases.jsonl` includes entity id、seed time、task、attempt count、prediction summary and error type。Gold values stay in evaluator/report artifacts and never return to agent workspaces。

## Failure Taxonomy

Run-level setup 和每个 task attempt 都必须有且仅有一个 top-level status。`setup_error` 是 run-level terminal status，不创建 synthetic attempt score；其余 statuses 属于 task attempt：

| status | meaning |
| --- | --- |
| `setup_error` | dependency、dataset、cache、hash 或 environment setup failed |
| `agent_timeout` | Nanobot did not finish within agent timeout |
| `agent_error` | Nanobot process returned a non-timeout failure |
| `missing_submission` | agent run ended without workspace-root `submission.py` |
| `submission_import_error` | module cannot be imported or required callables are missing |
| `prediction_timeout` | `fit()` / `predict()` child process exceeded prediction timeout |
| `prediction_contract_error` | prediction length、order、dtype、range、shape 或 ids are invalid |
| `evaluation_error` | valid-looking predictions could not be evaluated by the official task evaluator |
| `scored` | evaluator returned all expected metrics |

Sidecar never converts an invalid attempt into a synthetic numeric score。`evaluation_error` 会先持久化 attempt artifacts、hash ledger 和 report，再立即以 non-zero 结束；resume 检测到该 terminal status 后要求修复并使用新的 run id，不运行 later attempt 或 sibling task。`summary.md` displays failure counts separately from scored-task metrics。

## Run Manifest and Lineage

Each run writes `run_manifest.json` before the first agent call。Required fields：

- `run_id` and creation timestamp；
- git commit / dirty flag for Sidecar code；
- Sidecar、Python and RelBench versions；
- deterministic SHA256 map for `relbench_sidecar/*.py` and `relbench_sidecar/requirements.txt`；
- SHA256 hashes for installed `relbench/tasks/f1.py`、`relbench/base/task_entity.py`、`relbench/base/task_recommendation.py` and `relbench/metrics.py`；
- dataset name、task allowlist、split and validation row counts；
- RelBench cache artifact hashes；
- row-order ledger hash per task；
- Nanobot config path and config hash；
- no-skill profile marker；
- agent and prediction timeouts；
- attempts requested；
- output/workspace roots。

Resume verifies git state、Python / Sidecar versions、Sidecar source hashes 和其余 immutable fields before reusing a run id。Dirty runs are allowed because exact source hashes are recorded；any later mismatch fails before agent authoring instead of appending incomparable attempts。

## Output Layout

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

Nanobot scratch workspaces live under a separate ignored workspace root。Evaluator-only labels may be cached under an evaluator state root but must not be copied into attempt workspace directories。

## CLI Shape

Single entrypoint：

```bash
python -m relbench_sidecar.cli <subcommand> ...
```

Prepare hash-verified `rel-f1` cache：

```bash
python -m relbench_sidecar.cli prepare \
  --dataset rel-f1 \
  --cache-dir data/relbench_sidecar/cache
```

Run the initial three-task no-skill pilot：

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

Resume and expand valid tasks to three attempts：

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

`pilot` evaluates completed attempts incrementally and regenerates report artifacts。`report` subcommand rebuilds reports from existing artifacts without re-running Nanobot；it cannot reinterpret scores or modify the preregistered hardness margin。

## Error Handling

- Dataset/network/hash failures fail `prepare` with non-zero exit and `setup_error` details。
- Missing Nanobot executable/config fails before creating attempt directories。
- Each task/attempt uses a fresh workspace and child prediction process。
- Agent stdout、stderr、return code、duration and timeout state are preserved in `agent_result.json`。
- Prediction exceptions preserve exception class and a bounded traceback in `prediction_contract.json`；secrets and full environment variables are not dumped。
- A failure in one task does not erase completed artifacts from other tasks。
- `--resume` skips only attempts whose immutable manifest fields and required artifact hashes validate。
- Partial prediction arrays are never scored。

## Testing Strategy

All automated tests are offline and use tiny synthetic fixtures；unit tests never download RelBench data or call a real provider。

### Unit tests

- catalog allowlist and exact task contracts；
- temporal snapshot cutoff with future sentinel rows；
- static-table passthrough；
- validation-label masking；
- official row-order restoration across multiple timestamps；
- regression finite-value validation；
- binary probability range validation；
- link `(rows, 10)` shape、integer range and uniqueness validation；
- missing/invalid `submission.py` taxonomy；
- child-process timeout taxonomy；
- three deterministic history baselines；
- run-manifest hashing and resume mismatch rejection；
- `stable_reasoning_hard` and `stable_framework_failure` gates；
- persistent entity-level hard-case extraction。

### Synthetic integration test

- Build a tiny RelBench-like database/task fixture in memory。
- Use a deterministic fake Nanobot runner that writes a valid `submission.py`。
- Execute `fit -> per-seed predict -> row reorder -> evaluate -> report` end to end。
- Verify evaluator-only labels never appear under the agent workspace root。

### Repository verification

- Run focused `tests/relbench_sidecar` suite first。
- Run the full tracked repository test tree without recursively collecting ignored outputs：

```bash
python -m pytest tests -q
```

- Run formatter/linter used by the repository and `git diff --check`。

### Real pilot verification

- Install the pinned runtime in an isolated environment。
- Download and hash-verify `rel-f1`。
- Run one real no-skill attempt for each approved task。
- Inspect agent trajectories and generated submissions for accidental task leakage or hidden intervention。
- Expand scored tasks to three attempts and produce the final stable-hard report。

## Documentation

Update root `README.md` in Chinese with：

- why RelBench is a separate Sidecar；
- supported tasks and score scope；
- dependency/bootstrap command；
- prepare/pilot/resume commands；
- output paths and failure taxonomy；
- explicit statement that Sidecar validation scores are not merged into `hybrid_benchmark` headline results；
- baseline-vs-intervention boundary。

Technical identifiers、CLI flags、status names and metric names remain English。

## Acceptance Criteria

Implementation is complete only when：

1. `relbench_sidecar` has no dependency on `hybrid_benchmark` and does not modify its tracked files。
2. Offline tests cover temporal isolation、gold masking、three prediction contracts、three baselines、manifest resume and hardness gates。
3. A fake end-to-end run writes the documented output layout and deterministic report。
4. `prepare` downloads and hash-verifies `rel-f1` with `relbench==2.1.2`。
5. Real Nanobot no-skill attempts are run for `driver-position`、`driver-dnf` and `driver-circuit-compete` on full validation scope。
6. Every attempt ends in exactly one documented failure/status class；invalid attempts have no numeric score。
7. Scored tasks and repeat-eligible agent/submission failures are expanded to three independent attempts；scored tasks are compared against deterministic baselines。
8. `summary.md` truthfully reports whether any `stable_reasoning_hard` task or persistent entity-level hard case was found；finding none is a valid result。
9. Root `README.md` documents the Sidecar workflow and non-comparability boundary。
10. Focused tests、full repository tests、format/lint checks and `git diff --check` pass。

## Official References

- RelBench website: <https://relbench.stanford.edu/>
- RelBench repository and package usage: <https://github.com/stanford-star/relbench>
- `rel-f1` dataset/task catalog and CC BY 4.0 license note: <https://relbench.stanford.edu/datasets/rel-f1/>
- Official F1 task definitions: <https://github.com/stanford-star/relbench/blob/main/relbench/tasks/f1.py>
- Entity-task evaluator contract: <https://github.com/stanford-star/relbench/blob/main/relbench/base/task_entity.py>
- Recommendation-task evaluator contract: <https://github.com/stanford-star/relbench/blob/main/relbench/base/task_recommendation.py>
- RelBench metrics: <https://github.com/stanford-star/relbench/blob/main/relbench/metrics.py>
