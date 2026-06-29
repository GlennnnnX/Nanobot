from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from hybrid_benchmark.models import AdapterResult


class BenchmarkAdapter(Protocol):
    def load(self, *, root: Path, source_name: str, config: dict[str, Any]) -> AdapterResult:
        ...
