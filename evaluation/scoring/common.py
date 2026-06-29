from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any


def stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def get_path(value: Any, path: str | None) -> Any:
    if not path:
        return value
    current = value
    for part in path.split("."):
        if current is None:
            return None
        if "[" in part and part.endswith("]"):
            name, _, idx_raw = part[:-1].partition("[")
            if name:
                current = current.get(name) if isinstance(current, dict) else None
            try:
                current = current[int(idx_raw)] if isinstance(current, list) else None
            except (ValueError, IndexError):
                return None
            continue
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def parse_datetime(value: str) -> datetime:
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def contains_phrase(text: str, phrase: str) -> bool:
    return phrase.lower() in text.lower()


def compact_text(text: str, limit: int = 500) -> str:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3] + "..."
