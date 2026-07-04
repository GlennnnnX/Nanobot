# Recipe-Driven Public MTTS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a safe recipe import / compile path for `public_mtts_generator` so Codex or humans can propose structured task recipes while deterministic Python still computes gold answers.

**Architecture:** Add a small `public_mtts_generator.recipes` module for schema validation and JSONL loading, then wire `generate_tasks.py` to compile accepted recipes through existing deterministic family miners. Recipe tasks get a stable recipe-specific `task_id` namespace to avoid colliding with existing hand-written tasks.

**Tech Stack:** Python stdlib, pandas, pytest, existing `hybrid_benchmark.io_utils`.

---

## File Structure

- Create `public_mtts_generator/recipes.py`: `TaskRecipe`, validation errors, allowed families/strategies, JSONL loader.
- Modify `public_mtts_generator/generate_tasks.py`: optional `recipes_path`, recipe compilation, recipe provenance, CLI `--recipes`.
- Modify `tests/test_public_mtts_generator.py`: recipe validator tests and generator integration tests using existing tiny fixtures.
- Modify `README.md`: document recipe workflow and Codex boundary.

## Task 1: Add TaskRecipe Validation

**Files:**
- Create: `public_mtts_generator/recipes.py`
- Modify: `tests/test_public_mtts_generator.py`

- [ ] **Step 1: Write failing tests for valid and invalid recipes**

Append these tests to `tests/test_public_mtts_generator.py`:

```python
def test_public_mtts_recipe_validation_accepts_supported_recipe() -> None:
    from public_mtts_generator.recipes import TaskRecipe, validate_recipe

    recipe = validate_recipe(
        {
            "recipe_id": "favorita_tx_norm_top_spt_delta",
            "source_dataset": "favorita",
            "family": "favorita_transaction_normalization",
            "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
            "join_keys": [
                {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
            ],
            "grain": ["store_nbr", "family"],
            "time_column": "date",
            "selection_strategy": "largest_sales_per_transaction_delta",
            "question_style": "diagnostic_decomposition",
            "limit": 3,
        }
    )

    assert isinstance(recipe, TaskRecipe)
    assert recipe.recipe_id == "favorita_tx_norm_top_spt_delta"
    assert recipe.limit == 3
    assert recipe.min_table_depth == 2
```

```python
def test_public_mtts_recipe_validation_rejects_unknown_strategy() -> None:
    import pytest

    from public_mtts_generator.recipes import RecipeValidationError, validate_recipe

    with pytest.raises(RecipeValidationError, match="unsupported selection_strategy"):
        validate_recipe(
            {
                "recipe_id": "bad",
                "source_dataset": "favorita",
                "family": "favorita_transaction_normalization",
                "tables": ["train.csv", "items.csv", "transactions.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "made_up_strategy",
            }
        )
```

```python
def test_public_mtts_recipe_validation_rejects_join_keys_outside_tables() -> None:
    import pytest

    from public_mtts_generator.recipes import RecipeValidationError, validate_recipe

    with pytest.raises(RecipeValidationError, match="join_keys references missing table"):
        validate_recipe(
            {
                "recipe_id": "bad_join",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "transactions.csv", "keys": ["date"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
            }
        )
```

- [ ] **Step 2: Run tests to verify RED**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'recipe_validation' -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'public_mtts_generator.recipes'`.

- [ ] **Step 3: Implement minimal recipe module**

Create `public_mtts_generator/recipes.py`:

```python
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class RecipeValidationError(ValueError):
    pass


SUPPORTED_STRATEGIES: dict[tuple[str, str], set[str]] = {
    ("m5", "m5_rolling_window_extrema"): {"largest_rolling_sales_drop"},
    ("m5", "m5_hierarchy_reversal"): {"parent_up_child_down"},
    ("m5", "m5_price_lag_control"): {"first_price_change_with_controls"},
    ("favorita", "favorita_promotion_uplift_control"): {"largest_abs_promotion_uplift"},
    ("favorita", "favorita_transaction_normalization"): {"largest_sales_per_transaction_delta"},
}


@dataclass(frozen=True)
class TaskRecipe:
    recipe_id: str
    source_dataset: str
    family: str
    tables: list[str]
    join_keys: list[dict[str, Any]]
    grain: list[str]
    time_column: str
    selection_strategy: str
    question_style: str | None = None
    limit: int = 1
    min_table_depth: int = 2
    required_columns: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def _require_str(row: dict[str, Any], field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RecipeValidationError(f"missing or invalid {field}")
    return value.strip()


def _require_str_list(row: dict[str, Any], field: str) -> list[str]:
    value = row.get(field)
    if not isinstance(value, list) or not value or not all(isinstance(item, str) and item.strip() for item in value):
        raise RecipeValidationError(f"missing or invalid {field}")
    return [item.strip() for item in value]


def _require_join_keys(row: dict[str, Any], tables: list[str]) -> list[dict[str, Any]]:
    value = row.get("join_keys")
    if not isinstance(value, list) or not value:
        raise RecipeValidationError("missing or invalid join_keys")
    table_set = set(tables)
    normalized: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise RecipeValidationError("join_keys entries must be objects")
        left = item.get("left")
        right = item.get("right")
        keys = item.get("keys")
        if not isinstance(left, str) or not isinstance(right, str):
            raise RecipeValidationError("join_keys entries need left and right")
        if left not in table_set or right not in table_set:
            raise RecipeValidationError("join_keys references missing table")
        if not isinstance(keys, list) or not keys or not all(isinstance(key, str) and key.strip() for key in keys):
            raise RecipeValidationError("join_keys entries need keys")
        normalized.append({"left": left, "right": right, "keys": [key.strip() for key in keys]})
    return normalized


def validate_recipe(row: dict[str, Any]) -> TaskRecipe:
    recipe_id = _require_str(row, "recipe_id")
    source_dataset = _require_str(row, "source_dataset")
    family = _require_str(row, "family")
    tables = _require_str_list(row, "tables")
    min_table_depth = int(row.get("min_table_depth", 2))
    if len(tables) < min_table_depth:
        raise RecipeValidationError("tables has fewer entries than min_table_depth")
    join_keys = _require_join_keys(row, tables)
    grain = _require_str_list(row, "grain")
    time_column = _require_str(row, "time_column")
    selection_strategy = _require_str(row, "selection_strategy")
    supported = SUPPORTED_STRATEGIES.get((source_dataset, family))
    if supported is None:
        raise RecipeValidationError("unsupported source_dataset/family")
    if selection_strategy not in supported:
        raise RecipeValidationError("unsupported selection_strategy")
    limit = int(row.get("limit", 1))
    if limit < 1:
        raise RecipeValidationError("limit must be positive")
    question_style = row.get("question_style")
    if question_style is not None and not isinstance(question_style, str):
        raise RecipeValidationError("question_style must be a string")
    required_columns = row.get("required_columns", [])
    if not isinstance(required_columns, list) or not all(isinstance(item, str) for item in required_columns):
        raise RecipeValidationError("required_columns must be a list of strings")
    metadata = row.get("metadata", {})
    if not isinstance(metadata, dict):
        raise RecipeValidationError("metadata must be an object")
    return TaskRecipe(
        recipe_id=recipe_id,
        source_dataset=source_dataset,
        family=family,
        tables=tables,
        join_keys=join_keys,
        grain=grain,
        time_column=time_column,
        selection_strategy=selection_strategy,
        question_style=question_style,
        limit=limit,
        min_table_depth=min_table_depth,
        required_columns=[item for item in required_columns if item],
        metadata=metadata,
    )


def load_recipes(path: Path) -> list[TaskRecipe]:
    recipes: list[TaskRecipe] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise RecipeValidationError(f"{path}:{line_number}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise RecipeValidationError(f"{path}:{line_number}: recipe must be an object")
            try:
                recipes.append(validate_recipe(row))
            except RecipeValidationError as exc:
                raise RecipeValidationError(f"{path}:{line_number}: {exc}") from exc
    return recipes
```

- [ ] **Step 4: Run tests to verify GREEN**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'recipe_validation' -q
```

Expected: `3 passed`.

- [ ] **Step 5: Commit**

```bash
git add public_mtts_generator/recipes.py tests/test_public_mtts_generator.py
git commit -m "Add public MTTS recipe validation"
```

## Task 2: Compile Recipes Through Existing Deterministic Miners

**Files:**
- Modify: `public_mtts_generator/generate_tasks.py`
- Modify: `tests/test_public_mtts_generator.py`

- [ ] **Step 1: Write failing generator integration test**

Append:

```python
def test_public_mtts_generator_compiles_recipe_tasks_without_id_collisions(tmp_path: Path) -> None:
    from public_mtts_generator.generate_tasks import generate_public_mtts_tasks
    from public_mtts_generator.hard_candidates import gold_recomputed_from_bounded_input

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "tx_norm_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_transaction_normalization",
                "tables": ["train.csv", "items.csv", "stores.csv", "transactions.csv"],
                "join_keys": [
                    {"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]},
                    {"left": "train.csv", "right": "transactions.csv", "keys": ["date", "store_nbr"]},
                ],
                "grain": ["store_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_sales_per_transaction_delta",
                "limit": 2,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    summary = generate_public_mtts_tasks(
        repo_root=tmp_path,
        m5_root=tmp_path / "data/raw/m5",
        favorita_root=tmp_path / "data/raw/favorita",
        output_path=output_path,
        max_tasks=20,
        max_favorita_rows=100,
        favorita_start_date="2020-01-05",
        recipes_path=recipes_path,
    )

    rows = read_jsonl(output_path)
    recipe_rows = [row for row in rows if row["metadata"].get("recipe_id") == "tx_norm_codex_001"]
    assert summary["recipe_tasks"] == len(recipe_rows)
    assert recipe_rows
    assert len({row["task_id"] for row in rows}) == len(rows)
    assert all(row["task_id"].startswith("public_mtts:favorita_recipe_tx_norm_codex_001_") for row in recipe_rows)
    assert all(Path(path).name != "observations.csv" for row in recipe_rows for path in row["input_files"])
    assert all(gold_recomputed_from_bounded_input(row) is True for row in recipe_rows)
```

- [ ] **Step 2: Run test to verify RED**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'compiles_recipe_tasks' -q
```

Expected: FAIL with `TypeError: generate_public_mtts_tasks() got an unexpected keyword argument 'recipes_path'`.

- [ ] **Step 3: Implement recipe compilation and stable recipe IDs**

Modify `public_mtts_generator/generate_tasks.py`:

```python
from public_mtts_generator.recipes import TaskRecipe, load_recipes
```

Add helpers near `_safe_id`:

```python
def _recipe_source_item_id(recipe: TaskRecipe, ordinal: int) -> str:
    return f"{recipe.source_dataset}_recipe_{_safe_id(recipe.recipe_id)}_{ordinal:04d}"


def _retag_recipe_task(task: dict[str, Any], recipe: TaskRecipe, ordinal: int) -> dict[str, Any]:
    source_item_id = _recipe_source_item_id(recipe, ordinal)
    task["id"] = source_item_id
    task["source_item_id"] = source_item_id
    task["task_id"] = f"public_mtts:{source_item_id}"
    task.setdefault("metadata", {})["recipe_id"] = recipe.recipe_id
    task.setdefault("metadata", {})["recipe_family"] = recipe.family
    task.setdefault("metadata", {})["selection_strategy"] = recipe.selection_strategy
    task.setdefault("metadata", {})["recipe_metadata"] = recipe.metadata
    provenance = task.setdefault("provenance", {})
    provenance["recipe_id"] = recipe.recipe_id
    provenance["recipe_family"] = recipe.family
    provenance["selection_strategy"] = recipe.selection_strategy
    gold_program = json.loads(str(task.get("gold_program") or "{}"))
    gold_program["recipe_id"] = recipe.recipe_id
    gold_program["selection_strategy"] = recipe.selection_strategy
    task["gold_program"] = json.dumps(gold_program, ensure_ascii=False, sort_keys=True)
    return task


def _compile_recipe_tasks(
    recipes: list[TaskRecipe],
    *,
    repo_root: Path,
    m5: DatasetTables | None,
    favorita: DatasetTables | None,
) -> list[dict[str, Any]]:
    compiled: list[dict[str, Any]] = []
    for recipe in recipes:
        if recipe.source_dataset == "m5":
            tables = m5
        elif recipe.source_dataset == "favorita":
            tables = favorita
        else:
            tables = None
        if tables is None:
            continue
        if recipe.family == "m5_rolling_window_extrema":
            tasks = _m5_rolling_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "m5_hierarchy_reversal":
            task = _m5_hierarchy(tables, repo_root, 1)
            tasks = [task] if task is not None else []
        elif recipe.family == "m5_price_lag_control":
            task = _m5_price_lag(tables, repo_root, 1)
            tasks = [task] if task is not None else []
        elif recipe.family == "favorita_promotion_uplift_control":
            tasks = _favorita_promotion_many(tables, repo_root, start_index=1, limit=recipe.limit)
        elif recipe.family == "favorita_transaction_normalization":
            tasks = _favorita_transaction_many(tables, repo_root, start_index=1, limit=recipe.limit)
        else:
            tasks = []
        for task in tasks[: recipe.limit]:
            compiled.append(_retag_recipe_task(task, recipe, len(compiled) + 1))
    return compiled
```

Update `generate_public_mtts_tasks` signature and body:

```python
    recipes_path: Path | None = None,
```

After loading M5 and Favorita, before truncation:

```python
    recipe_tasks: list[dict[str, Any]] = []
    if recipes_path is not None:
        recipes = load_recipes(recipes_path)
        recipe_tasks = _compile_recipe_tasks(recipes, repo_root=repo_root, m5=m5, favorita=favorita)
        tasks.extend(recipe_tasks)
```

Update summary:

```python
        "recipe_tasks": len(recipe_tasks),
```

- [ ] **Step 4: Run test to verify GREEN**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'recipe_validation or compiles_recipe_tasks' -q
```

Expected: `4 passed`.

- [ ] **Step 5: Commit**

```bash
git add public_mtts_generator/generate_tasks.py tests/test_public_mtts_generator.py
git commit -m "Compile public MTTS recipes into canonical tasks"
```

## Task 3: Add CLI Flag and README Workflow

**Files:**
- Modify: `public_mtts_generator/generate_tasks.py`
- Modify: `README.md`
- Modify: `tests/test_public_mtts_generator.py`

- [ ] **Step 1: Write failing CLI smoke test**

Append:

```python
def test_public_mtts_generator_cli_accepts_recipes_path(tmp_path: Path) -> None:
    import subprocess
    import sys

    _write_m5_fixture(tmp_path / "data/raw/m5")
    _write_favorita_fixture(tmp_path / "data/raw/favorita")
    recipes_path = tmp_path / "recipes.jsonl"
    recipes_path.write_text(
        json.dumps(
            {
                "recipe_id": "promo_codex_001",
                "source_dataset": "favorita",
                "family": "favorita_promotion_uplift_control",
                "tables": ["train.csv", "items.csv", "stores.csv"],
                "join_keys": [{"left": "train.csv", "right": "items.csv", "keys": ["item_nbr"]}],
                "grain": ["store_nbr", "item_nbr", "family"],
                "time_column": "date",
                "selection_strategy": "largest_abs_promotion_uplift",
                "limit": 1,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    output_path = tmp_path / "outputs/public_mtts/public_mtts_tasks.jsonl"

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "public_mtts_generator.generate_tasks",
            "--root",
            str(tmp_path),
            "--out",
            str(output_path),
            "--recipes",
            str(recipes_path),
            "--favorita-start-date",
            "2020-01-05",
            "--max-favorita-rows",
            "100",
            "--max-tasks",
            "20",
        ],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        capture_output=True,
        check=True,
    )

    rows = read_jsonl(output_path)
    assert "recipe_tasks" in completed.stdout
    assert any(row["metadata"].get("recipe_id") == "promo_codex_001" for row in rows)
```

- [ ] **Step 2: Run test to verify RED**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'cli_accepts_recipes_path' -q
```

Expected: FAIL because `--recipes` is not recognized.

- [ ] **Step 3: Implement CLI flag**

Modify parser setup:

```python
    parser.add_argument("--recipes", type=Path)
```

Pass the resolved path into `generate_public_mtts_tasks`:

```python
        recipes_path=(repo_root / args.recipes).resolve()
        if args.recipes is not None and not args.recipes.is_absolute()
        else args.recipes,
```

- [ ] **Step 4: Update README**

In the `public_mtts` generation section, add:

````markdown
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
````

- [ ] **Step 5: Run test to verify GREEN**

Run:

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py \
  -k 'recipe_validation or compiles_recipe_tasks or cli_accepts_recipes_path' -q
```

Expected: all selected tests pass.

- [ ] **Step 6: Commit**

```bash
git add public_mtts_generator/generate_tasks.py tests/test_public_mtts_generator.py README.md
git commit -m "Document public MTTS recipe workflow"
```

## Task 4: Final Verification

**Files:**
- No production files unless verification exposes a bug.

- [ ] **Step 1: Run focused tests**

```bash
env PYTHONPATH=. pytest tests/test_public_mtts_generator.py tests/test_public_mtts_hard_candidates.py -q
```

Expected: all tests pass.

- [ ] **Step 2: Run broader benchmark tests**

```bash
env PYTHONPATH=. pytest tests/hybrid_benchmark tests/test_public_benchmark_bootstrap.py -q
```

Expected: all tests pass.

- [ ] **Step 3: Run pool build**

```bash
env PYTHONPATH=. python3 -m hybrid_benchmark.scripts.build_pool --root /private/tmp/nanobot-recipe-driven-public-mtts
```

Expected: JSON output includes `"validation_status": "ok"`.

- [ ] **Step 4: Run diff hygiene**

```bash
git diff --check
git status --short
```

Expected: no whitespace errors; only intended committed changes remain.

- [ ] **Step 5: Push and open PR**

```bash
git push origin codex/recipe-driven-public-mtts
gh pr create \
  --base main \
  --head codex/recipe-driven-public-mtts \
  --title "[codex] Add recipe-driven public MTTS generation" \
  --body "Summary:
- add TaskRecipe validation for public_mtts
- compile recipe proposals through deterministic existing miners
- document recipe workflow and Codex/gold-answer boundary

Tests:
- env PYTHONPATH=. pytest tests/test_public_mtts_generator.py tests/test_public_mtts_hard_candidates.py -q
- env PYTHONPATH=. pytest tests/hybrid_benchmark tests/test_public_benchmark_bootstrap.py -q
- env PYTHONPATH=. python3 -m hybrid_benchmark.scripts.build_pool --root /private/tmp/nanobot-recipe-driven-public-mtts"
```

Expected: PR URL is printed.
