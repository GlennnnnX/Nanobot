# Public MTTS v2.1 一键运行

## 同事机器的最小依赖

- Python 3.10+；
- `nanobot` CLI 已在 `PATH`；
- 一个可用的 Nanobot provider config；
- 本目录所在的 Nanobot benchmark repo checkout；
- 经过 `input_manifest.jsonl` 验证的 runtime data bundle。

不需要安装或运行 Generator、Pandas Oracle、DuckDB Oracle、candidate mining 或 metamorphic validation。它们只用于重新出题和重新证明 gold。

| 组件 | 跑现成题是否需要 | 本包位置 |
| --- | --- | --- |
| agent-facing questions + metadata | 需要 | `starter_agent_tasks.jsonl` / `agent_tasks.jsonl` |
| source-shaped tables | 需要 | 单独传递的 runtime data bundle |
| provider/model config | 需要 | `--config` 指定；secret 只放环境变量 |
| Nanobot runner | 需要 | `hybrid_benchmark.scripts.run_nanobot_pool` |
| evaluator-only gold | 评分阶段需要 | `starter_gold_key.jsonl` / `gold_key.jsonl` |
| strict scorer | 评分阶段需要 | repo 内 `hybrid_benchmark/evaluator.py` 与 `evaluation/scoring/` |
| experiment/evaluation manifest | 需要 | `run.sh` 自动生成并绑定 hashes |
| Generator / candidate mining | 不需要 | 只有重新出题时使用 |
| Pandas + DuckDB Oracles | 不需要 | 只有重算和验证 gold 时使用 |
| metamorphic variants | 默认不需要 | `metamorphic/`，用于 robustness experiment |

## 一条命令运行

默认使用 28 条 starter suite、`timeout=600`、`parallel_workers=5`：

```bash
./deliverables/public_mtts_v21_task_library/run.sh \
  --data-root /path/to/public_mtts_v21_runtime_data \
  --config /path/to/nanobot-config.json
```

运行全部 46 条：

```bash
./deliverables/public_mtts_v21_task_library/run.sh \
  --suite full \
  --data-root /path/to/public_mtts_v21_runtime_data \
  --config /path/to/nanobot-config.json \
  --output-root outputs/public_mtts_v21_collaborator/full
```

中断后使用完全相同的参数并添加 `--resume`。脚本先验证每个 source-shaped table 的 SHA256，然后依次完成 runner、manifest-bound evaluator 和 summary。

只检查数据是否完整，不调用模型：

```bash
./deliverables/public_mtts_v21_task_library/run.sh \
  --suite full \
  --data-root /path/to/public_mtts_v21_runtime_data \
  --verify-only
```

如果使用入库的 Volcengine config，需要设置：

```bash
export VOLCENGINE_API_KEY=...
export VOLCENGINE_API_URL=...
export VOLCENGINE_MODEL=deepseek-v4-flash
```

不同 provider/model 的结果可以用于兼容性检查，但不能和冻结 baseline 数字直接做 controlled comparison。

## Runtime data 为什么不在 PR

完整数据包包含 Recruit、Walmart、Favorita 的 Kaggle competition-derived materialized rows。对应 source manifests 仍限制 redistribution，因此不能 commit 到 PR，即使仓库是 private。维护者可以从 frozen generation outputs 创建 exact bundle：

```bash
python3 scripts/package_public_mtts_v21_data.py \
  --tasks deliverables/public_mtts_v21_task_library/agent_tasks.jsonl \
  --input-manifest deliverables/public_mtts_v21_task_library/input_manifest.jsonl \
  --static-root /path/to/static43-generation-root \
  --favorita-root /path/to/favorita-generation-root \
  --output-root /path/to/public_mtts_v21_runtime_data
```

生成的数据包必须通过 approved internal channel 传递，不能 `git add`。拿到数据包后，运行者不需要 Generator/Oracle。
