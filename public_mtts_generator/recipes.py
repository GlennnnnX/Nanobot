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
    ("favorita", "favorita_oil_holiday_event_window"): {"largest_event_window_sales_delta"},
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
    if not isinstance(value, list) or not value:
        raise RecipeValidationError(f"missing or invalid {field}")
    if not all(isinstance(item, str) and item.strip() for item in value):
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
        if not isinstance(keys, list) or not keys:
            raise RecipeValidationError("join_keys entries need keys")
        if not all(isinstance(key, str) and key.strip() for key in keys):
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
