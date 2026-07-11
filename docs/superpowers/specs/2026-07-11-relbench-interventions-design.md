# RelBench Contract and Stop-Submit Interventions Design

## 背景与证据

固定 baseline `relbench_f1_pilot_hardened` 已经说明 RelBench Sidecar 能正确隔离 labels、future rows、真实 cache 和 evaluator，但三次运行仍主要暴露 delivery failure：

- `driver-circuit-compete` 只有 1/3 attempts 得分；另外两次把 `pandas.DataFrame` 当作 predictions 返回，得到 `(27, 3)`，而 contract 要求 `(27, 10)` 的 unique integer ids。
- `driver-dnf` 有 1 次 `agent_timeout` 和 2 次把 `SnapshotProvider` 当作 mapping 使用的 `prediction_contract_error`。超时 attempt 的 workspace 中实际已经存在 `submission.py`，但 baseline 按 timeout status 丢弃了它。
- `driver-position` 有 2/3 attempts 得分，另一次同样误用 `SnapshotProvider`。

因此这轮不修改 baseline，而是新增两个独立 intervention，分别回答两个问题：明确的 contract preflight 能否提高 contract pass rate；提前 checkpoint 并在 response timeout 后保留完整 submission，能否提高 scored attempt rate。

## 方案选择

考虑过三种实现：

1. 只追加 prompt 提示。改动最小，但无法证明 agent 真正用真实 task data 跑过 `fit/predict`。
2. Prompt 加 label-safe local preflight，并把 timeout submission salvage 作为独立 stop policy。能直接针对本轮失败原因，也能保持 evaluator 和 baseline 不变。本设计采用此方案。
3. Sidecar 自动读取错误并让 agent 二次修复。成功率可能更高，但会引入 repair loop、额外 token budget 和新的 agent turns，难以判断提升来自 contract awareness 还是自动纠错，本轮不做。

## Profile 边界

CLI 新增 `--profile`，只允许以下稳定值：

- `baseline`：行为与当前 `nanobot_relbench_sidecar_v1` 完全一致，默认值不变。
- `relbench_contract_guard_v1`：增加 contract guidance 和 label-safe preflight；不改变 timeout policy。
- `relbench_stop_submit_v1`：增加 early checkpoint guidance，并允许 timeout 后 salvage 已存在且可编译的 `submission.py`；不增加 contract preflight。
- `relbench_contract_stop_v1`：同时启用上述两个 intervention，用于诊断单项 intervention 不足时的组合实验。

每个 run 只能选择一个 profile。`run_manifest.json` 的 `skill_profile` 记录 exact profile name，`skill_cards` 记录组成 intervention，且这些字段继续参与 resume lineage validation。不同 profile 必须使用新的 `run_id`，不能 resume 到 baseline 或其他 profile。

这些 profile 只影响 Nanobot authoring workspace、prompt 和 timeout submission handling。它们不得改变：

- RelBench task、validation rows、row order 或 target table；
- official evaluator、baseline predictions、hardness margin 或 classification taxonomy；
- submission child 的 label/future/cache/network isolation；
- `leaderboard_comparable=false`；
- `hybrid_benchmark`、public pool、manifest 或统一 report。

## `relbench_contract_guard_v1`

Sidecar 在 agent workspace 额外写入 `submission_preflight.py` 和 `preflight_contract.json`。它们只包含 contract metadata、`num_destination_nodes`、schema、现有 label-free parquet 和与 runtime 等价的 `SnapshotProvider` public interface；不包含 validation targets、evaluator、baseline predictions 或真实 RelBench cache path。

Preflight 执行以下真实调用链：

1. 从 `train_table.parquet` 计算 training seed bound。
2. 从 `development_database/*.parquet` 和 `schema.json` 构造 bounded `SnapshotProvider`。
3. import 当前 workspace 的 `submission.py`，检查 callable `fit` / `predict`。
4. 用 bounded provider 和真实 train table 调用 `fit(...)`。
5. 取 validation queries 的第一个 seed-time batch，用 point-in-time snapshot 调用 `predict(...)`。
6. 校验与 official execution 相同的 shape、finite、range 和 per-row uniqueness contract。
7. 成功时只打印 `PREFLIGHT_OK`；失败时 non-zero 并输出 bounded exception，不输出 labels 或 scores。

Prompt 明确要求先读 `SUBMISSION_API.md`，不得对 `train_db` 使用 mapping access，`predict` 必须直接返回 NumPy-compatible prediction batch 而不是带 key columns 的 `DataFrame`，并在 final response 前运行 `python submission_preflight.py`。Sidecar 不自动修复 submission，也不把 preflight failure 伪装成得分。

## `relbench_stop_submit_v1`

Prompt 要求 agent 先写一个最小、contract-shaped、可运行的 `submission.py` checkpoint，再做可选 modeling 改进；一旦已有可用版本就停止扩展并提交 final answer。它不提供 source-specific 解题步骤或 metric optimization hint。

如果 Nanobot command 正常结束，行为与 baseline 相同。如果达到原 `agent_timeout_s`：

- workspace 没有 `submission.py`：仍为 `agent_timeout`；
- `submission.py` 存在但 Python compile 失败：仍为 `agent_timeout`；
- `submission.py` 存在且 Python compile 成功：记录 `status=authored`、`returncode=124`、`agent_timed_out=true`、`submission_salvaged=true`，随后进入现有 isolated submission execution 和 official evaluation。

Salvage 只保留 agent 自己已经写出的文件，不补写、不改写、不修复 submission。Contract 或 runtime 失败仍按现有 `submission_import_error`、`prediction_timeout`、`prediction_contract_error` 分类。

## Observability 与 report

`agent_result.json` 新增：

- `profile`
- `agent_timed_out`
- `submission_salvaged`
- `submission_created_after_s`，无法可靠获得时为 `null`

`summary.md` 在原 task scores 和 hardness classification 之外，按整个 run 输出：

- `authored_rate = authored attempts / requested attempts`
- `contract_pass_rate = prediction_ready attempts / authored attempts`
- `scored_attempt_rate = scored attempts / requested attempts`
- `agent_timeout_rate = timed-out agent calls / requested attempts`
- `submission_salvage_rate = salvaged submissions / timed-out agent calls`
- authored attempts 的 median `submission_created_after_s`

分母为零时显示 `n/a`。Report 继续把 framework failure 和 scored metrics 分开，不把 intervention 提高 delivery rate 解释成 reasoning improvement。

## 实验顺序与 promotion gate

所有实验使用新的 run id，并保持 RelBench 2.1.2、Nanobot config、timeouts、full validation rows 和 evaluator hashes 不变。

1. 对 `driver-circuit-compete` 运行 `relbench_contract_guard_v1` 1 attempt。该 task 只有 27 validation rows，因此 full validation 本身就是小切片，不新增会破坏 official evaluator 语义的 row slicing。
2. 若该 attempt 为 `scored`，再用新 run id 跑同 profile 3 attempts。
3. 对 `driver-dnf` 运行 `relbench_stop_submit_v1` 1 attempt，检查 timeout submission 是否进入 execution。
4. 只有单项 intervention 仍因另一类 delivery failure 失效时，才运行 `relbench_contract_stop_v1`；不默认扩大实验矩阵。

`driver-circuit-compete` 只有在 3/3 attempts contract-valid，且至少 2/3 的 `link_prediction_map <= 0.6899661963550854`（固定 history baseline `0.6699661963550854` 加 margin `0.02`）时，才提升为 `stable_reasoning_hard`。否则只报告 delivery improvement、framework failure 或 inconclusive evidence。

## Testing 与 acceptance criteria

所有 automated tests 使用 synthetic fixtures，不调用 provider、不下载 RelBench data。按 TDD 覆盖：

1. `baseline` prompt、workspace files、timeout status 和 manifest 值保持不变。
2. Contract profile 才生成 preflight files；synthetic valid submission 输出 `PREFLIGHT_OK`，SnapshotProvider mapping misuse、DataFrame-shaped link output、wrong width、out-of-range ids 和 duplicate ids 均 non-zero。
3. Stop profile 只 salvage timeout 后存在且可编译的 submission；缺失或 syntax-invalid submission 保持 `agent_timeout`。
4. Profile 和 intervention cards 写入 immutable manifest，cross-profile resume fail closed。
5. Report rate 的 numerator、denominator、`n/a` 和 median 计算正确。
6. `python -m pytest tests/relbench_sidecar -q`、full tracked test suite、Ruff 和 `git diff --check` 全部通过。
7. README 用中文说明 profile CLI、baseline boundary、metrics 和新 run-id 要求。

