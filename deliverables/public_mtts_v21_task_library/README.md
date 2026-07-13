# Public MTTS v2.1 分层题库交付包

这是一个面向 review 与 intervention experiment 的完整轻量交付包。它把当前 46 条已运行题目整理为互斥 tracks，同时保留题面、evaluator-only gold、紧凑运行证据、human audit 表和离线 HTML 浏览页。

当前状态仍不是 final benchmark：13 条题满足 reasoning-only `stable-hard` gate，46/46 已完成 Codex model-assisted expert audit，但按预先声明的 `max 4 tasks per family` 只能组成 11/12 的 strict portfolio。该 audit 不得表述为 independent human annotation。

## 交付内容

| 文件 | 用途 |
| --- | --- |
| `task-library.html` | 离线题库审计页；可按 track、family 和 starter suite 浏览，并逐次对照 gold、model output 与 scorer failure reason |
| `run.sh` / `RUNTIME.md` | 同事机器的一键 verify、run、score、summary 入口 |
| `DATA_SOURCES.md` | 每个 dataset 的获取方式与 redistribution boundary |
| `catalog.jsonl` | 全部 46 条题的统一分层 catalog；不含 gold answer |
| `catalog.csv` | 便于人工筛选和批注的扁平索引 |
| `starter_suite.jsonl` | 默认 28 条实验套件：13 + 2 + 2 + 3 + 8 controls |
| `agent_tasks.jsonl` | 46 条 agent-facing 完整题面与 input contract |
| `gold_key.jsonl` | 46 条 evaluator-only gold；不得暴露给被测 Agent |
| `starter_agent_tasks.jsonl` / `starter_gold_key.jsonl` | 可直接运行和评测的 28 条 starter slice |
| `input_manifest.jsonl` | 46 条题全部 source-shaped inputs 的 exact path / SHA256 contract |
| `evidence/stable_hard.jsonl` | 13 条 strict stable-hard 的冻结 admission evidence |
| `evidence/run_attempts.jsonl` | 去除 stdout/stderr、保留 final model output 和逐字段 scorer failures 的紧凑 baseline attempt 证据 |
| `evidence/capped_portfolio.jsonl` | 应用 `max 4 tasks per family` 后的 11/12 portfolio |
| `evidence/expert_audit.jsonl` / `expert_audit_summary.json` | 46 条逐题 expert audit、复算证据与状态 |
| `EXPERT_AUDIT_REPORT.md` | 面向 technical reviewer 的审计结论、方法、限制和下一步 |
| `expert_audit_notebook.ipynb` | 已执行的 audit coverage / status / consistency companion notebook |
| `evidence/*_validation_report.json` / `*_generation_manifest.json` | Generator validity 与 source lineage |
| `metamorphic/agent_tasks.jsonl` / `gold_key.jsonl` | static 43 条 base 对应的 86 条 robustness variants；不计入 46 条主 catalog |
| `human_audit_checklist.csv` | 46 条题的逐项 checklist；当前标记 `completed_by_model_assisted_expert_audit` |
| `delivery_summary.json` | 数量、状态和 source roots 摘要 |
| `delivery_manifest.json` / `SHA256SUMS` | 文件大小与 SHA256 完整性校验 |

`gold_key.jsonl` 与 `evidence/` 必须和 agent workspace 隔离。运行 baseline 时只给 `agent_tasks.jsonl` 和相应 source-shaped tables；评测阶段再单独读取 gold。

同事拿到 runtime data bundle 后，直接执行：

```bash
./deliverables/public_mtts_v21_task_library/run.sh \
  --data-root /path/to/public_mtts_v21_runtime_data \
  --config /path/to/nanobot-config.json
```

完整依赖、`--suite full`、`--resume` 和 `--verify-only` 说明见 `RUNTIME.md`。

## Track 口径

| Track | 数量 | 可以支持的结论 |
| --- | ---: | --- |
| `stable-hard` | 13 | 主要 hardness 和 skill improvement；9 条 `0/3 pass`，4 条 `1/3 pass` |
| `near-stable` | 2 | 稳定性边界与 skill 是否降低波动；不进 strict headline |
| `budget-hard` | 2 | completion、duration、tool calls、重复循环；timeout 不直接算 reasoning error |
| `contract-stress` | 3 | `raw_json` / structured-output reliability；不支撑时序推理难度结论 |
| `easy-control` | 26 | intervention regression control，防止原本会做的题退化 |

完整 catalog 保留 26 条 easy controls；默认 `starter_suite.jsonl` 只选 8 条，覆盖 Recruit、BDG2、Rel-stack、Walmart 的 7 个 family。这样默认套件共 28 条，同时控制重复运行成本。

## 运行与验收

重新构建 review package：

```bash
python3 scripts/build_public_mtts_v21_delivery.py \
  --output-root deliverables/public_mtts_v21_task_library \
  --fragment /path/to/public-mtts-task-library.html
```

默认 source roots 指向 2026-07-13 的 frozen `/private/tmp` artifacts；可以用 CLI flags 替换。构建器只整理现有证据，不重新生成 gold，也不重新运行 Agent。

校验 package：

```bash
cd deliverables/public_mtts_v21_task_library
shasum -a 256 -c SHA256SUMS
```

## Raw data 边界

本目录是 self-contained review/evidence package，但不是 2GB+ 的 executable data bundle。原因有两点：

- source-shaped CSV bundles 很大，且 Walmart 当前为 `internal_only_do_not_commit_raw_or_materialized_rows`；
- 把 raw rows 放进 PR 会违反现有 redistribution boundary。

执行这些题时应从 `delivery_summary.json` 记录的 frozen source roots 读取原始 bundle，并校验 task-visible table SHA256。需要对外发布 raw/materialized rows 前，必须先完成对应 dataset 的 license / redistribution review。

## 仍未完成

- 从其他 family 再补至少 1 条 strict stable-hard，使 diversity-capped portfolio 从 11/12 达到 12/12；
- 46 条 `human_audit_checklist.csv` 已由本轮 model-assisted expert audit 完成；若研究方案要求双人 blind review，再由独立人类 reviewer 复核最终 strict portfolio；
- redistribution review 和 12/12 diversity-capped portfolio 完成前，不得把本包描述为 final publishable benchmark。若投稿规范要求真人 reviewer 或 inter-rater agreement，仍需额外 human sign-off。
