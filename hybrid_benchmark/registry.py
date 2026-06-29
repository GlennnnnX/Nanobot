from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_registry(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{path} must use JSON syntax even though the file extension is .yaml"
        ) from exc
    if not isinstance(loaded, dict) or not isinstance(loaded.get("sources"), dict):
        raise ValueError(f"{path} must contain an object with a sources object")
    return loaded
