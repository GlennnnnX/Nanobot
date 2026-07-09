from __future__ import annotations

import json
import math
from typing import Any


def assert_finite_json(value: Any, path: str = "$") -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"non-finite number at {path}")
    if isinstance(value, dict):
        for key, child in value.items():
            assert_finite_json(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            assert_finite_json(child, f"{path}[{index}]")


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON constant: {token}")


def strict_json_loads(text: str) -> Any:
    value = json.loads(text, parse_constant=_reject_constant)
    assert_finite_json(value)
    return value


def strict_json_dumps(value: Any, **kwargs: Any) -> str:
    assert_finite_json(value)
    kwargs["allow_nan"] = False
    return json.dumps(value, **kwargs)
