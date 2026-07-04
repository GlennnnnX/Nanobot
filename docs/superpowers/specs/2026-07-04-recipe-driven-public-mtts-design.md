# Recipe-Driven Public MTTS Design

## 背景

当前 `public_mtts_generator` 的 M5 / Favorita hard tasks 由 Python miner 手写生成：代码读取本地 Kaggle CSV，执行 join / groupby / rolling / window selection，计算 `gold_answer`，再用模板渲染 `question`。这保证了 gold answer 可复算，但 task family 的扩展速度受限于每次都要手写一整套 miner。

下一步目标是让更强模型参与“出题设计”，但不让模型成为真值来源。Codex 或其他强模型只生成结构化 `TaskRecipe` 候选；Python generator 负责验证 recipe、执行 deterministic program、计算 gold answer、物化 bounded source-shaped tables，并输出现有 canonical task JSONL。

## Goals

- 支持从 JSONL 导入 `TaskRecipe`，作为 `public_mtts_generator` 的额外 task source。
- `TaskRecipe` 只描述题型意图、source tables、join keys、grain、time column、selection strategy、answer contract 和 evidence requirements。
- 继续由 deterministic pandas executor 从 bounded input 计算 `gold_answer`。
- 保持 agent-facing input 为多张 source-shaped CSV，不生成 pre-joined `observations.csv`。
- 保持 baseline harness 与 skill / prompt intervention 分离；recipe proposer 不给 baseline Nanobot 提供解题提示。
- 第一版不自动调用 Codex CLI；Codex 可在外部生成 recipe JSONL，generator 只负责 import / validate / compile。

## Non-Goals

- 不接受 LLM 直接生成的 `gold_answer`。
- 不执行 LLM 生成的任意 Python / pandas code。
- 不引入 source-specific solving prompt 到 baseline runner。
- 不在第一版支持 private raw data 直接发给 Codex。
- 不重写现有 hand-written miners；recipe path 是增量入口。

## TaskRecipe Contract

第一版 recipe 是 JSON object，一行一个：

```json
{
  "recipe_id": "favorita_tx_norm_top_spt_delta",
  "source_dataset": "favorita",
  "family": "favorita_transaction_normalization",
  "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
  "join_keys": [
    {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
    {"left": "train.csv", "right": "stores.csv", "keys": ["store_nbr"]},
    {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]}
  ],
  "grain": ["store_nbr", "family"],
  "time_column": "date",
  "selection_strategy": "largest_sales_per_transaction_delta",
  "question_style": "diagnostic_decomposition",
  "limit": 10
}
```

Required fields:

- `recipe_id`: stable identifier for provenance.
- `source_dataset`: `m5` or `favorita`.
- `family`: one supported deterministic family.
- `tables`: source-shaped CSV names required by the task.
- `join_keys`: declared table relationships.
- `grain`: grouping keys used by candidate mining.
- `time_column`: date-like column.
- `selection_strategy`: deterministic executor mode.

Optional fields:

- `question_style`: template variant understood by the executor.
- `limit`: max accepted tasks for this recipe.
- `min_table_depth`: defaults to `2`.
- `required_columns`: explicit columns required in model evidence.
- `metadata`: arbitrary provenance-safe recipe notes.

## Supported MVP Families

The MVP compiles recipe variants only for existing deterministic families:

- `m5_rolling_window_extrema`
- `m5_hierarchy_reversal`
- `m5_price_lag_control`
- `favorita_promotion_uplift_control`
- `favorita_transaction_normalization`

This intentionally avoids arbitrary generated programs. New families can be added later by implementing new deterministic compiler/executor functions plus tests.

## Validation

Recipe validation rejects a recipe before task generation if:

- required fields are missing or have wrong types;
- `source_dataset` / `family` pair is unsupported;
- `tables` has fewer than `min_table_depth` source tables;
- `join_keys` references tables not listed in `tables`;
- `grain` or `time_column` is empty;
- `selection_strategy` is not allowed for the family.

Compilation rejects generated candidates if:

- source tables are unavailable locally;
- bounded source-shaped input cannot be materialized;
- `gold_answer` cannot be recomputed from bounded input;
- task metadata reports `table_depth < min_table_depth`;
- generated task lacks `required_tables` / `required_columns` evidence metadata.

## Data Flow

```text
Codex or human proposes recipe JSONL
  -> public_mtts_generator.recipes validates TaskRecipe
  -> generate_tasks loads M5 / Favorita source tables
  -> recipe compiler maps supported family + strategy to deterministic miner
  -> miner computes answer, numeric specs, temporal specs, evidence specs
  -> materializer writes task_data/<task_id>/<source-shaped-table>.csv
  -> canonical JSONL enters hybrid_benchmark unchanged
  -> hard_candidates recomputes gold from bounded input
```

## CLI Shape

Existing generation remains valid:

```bash
python3 -m public_mtts_generator.generate_tasks \
  --root /Users/glenxin/Desktop/Nanobot \
  --max-tasks 100 \
  --max-m5-series 5000 \
  --favorita-start-date 2016-01-01 \
  --max-favorita-rows 3000000
```

Recipe-driven generation adds an optional input:

```bash
python3 -m public_mtts_generator.generate_tasks \
  --root /Users/glenxin/Desktop/Nanobot \
  --recipes configs/public_mtts_recipes.jsonl \
  --max-tasks 100 \
  --max-m5-series 5000 \
  --favorita-start-date 2016-01-01 \
  --max-favorita-rows 3000000
```

When `--recipes` is present, generated recipe tasks are appended after existing hand-written miner tasks, then truncated by `--max-tasks`. A later option can support `--recipes-only`, but it is not part of this MVP.

## Output and Provenance

Generated canonical tasks keep the current schema and add recipe provenance:

```json
{
  "provenance": {
    "generator": "public_mtts_generator",
    "source_dataset": "favorita",
    "recipe_id": "favorita_tx_norm_top_spt_delta",
    "recipe_family": "favorita_transaction_normalization"
  },
  "metadata": {
    "source_dataset": "favorita",
    "family": "favorita_transaction_normalization",
    "table_depth": 6,
    "source_shaped_tables": true,
    "recipe_id": "favorita_tx_norm_top_spt_delta"
  }
}
```

The generated `gold_program` remains deterministic JSON and must not contain LLM prose as executable logic.

## Testing Strategy

- Unit tests for `TaskRecipe` parsing and validation.
- Unit tests that invalid recipes are rejected with actionable error messages.
- Generator tests using existing tiny M5 / Favorita fixtures to prove valid recipes produce canonical tasks.
- Regression tests that recipe-generated tasks keep multiple source-shaped CSV files and no `observations.csv`.
- Candidate-builder tests or existing recompute tests to confirm `gold_recomputed_from_bounded_input` remains true.

## Rollout

1. Add recipe schema / validation module and tests.
2. Add recipe compilation path for existing supported families.
3. Add `--recipes` CLI argument and summary counters.
4. Update README with recipe workflow and Codex boundary.
5. Run focused generator tests, hybrid benchmark tests, `build_pool`, and a small recipe smoke generation.

## Open Follow-Up

After the MVP is stable, add a separate Codex proposer command that calls `codex exec --json --output-schema` to create recipe JSONL from a dataset profile. That command must write proposed recipes for review and must not write accepted benchmark tasks directly.
