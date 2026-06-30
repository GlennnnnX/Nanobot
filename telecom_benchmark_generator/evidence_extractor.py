from __future__ import annotations

from typing import Any


def build_evidence(
    *,
    tables: list[str],
    columns: list[str],
    rows: list[dict[str, Any]],
    time_windows: list[dict[str, str] | str],
    intermediate_values: dict[str, Any],
    assumptions: list[str] | None = None,
    abstention_reason: str | None = None,
) -> dict[str, Any]:
    bounded_rows = rows[:20]
    return {
        "tables": sorted(set(tables)),
        "columns": sorted(set(columns)),
        "rows": bounded_rows,
        "time_windows": time_windows,
        "intermediate_values": intermediate_values,
        "assumptions": assumptions or [],
        "abstention_reason": abstention_reason,
    }
