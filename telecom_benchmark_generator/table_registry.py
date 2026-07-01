from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import json

import pandas as pd


SEMANTIC_FALLBACKS = {
    "period": ["period", "月份", "统计月", "账期", "month", "date"],
    "province": ["province", "省份", "省公司"],
    "city": ["city", "地市", "城市"],
    "district": ["district", "区县"],
    "business_line": ["business_line", "业务线", "business"],
    "product": ["product", "产品"],
    "channel": ["channel", "渠道"],
    "coverage": ["coverage", "覆盖率", "完整率", "coverage_rate"],
}


@dataclass(frozen=True)
class TableProfile:
    table_id: str
    file_path: str
    file_type: str
    sheet_name: str | None
    columns: list[dict[str, Any]]
    time_columns: list[str]
    dimension_columns: list[str]
    metric_columns: list[str]
    flag_columns: list[str]
    geo_grain: str

    def semantic_column(self, key: str) -> str | None:
        for column in self.columns:
            if column.get("semantic_key") == key:
                return column["name"]
        normalized = {column["name"].lower(): column["name"] for column in self.columns}
        for candidate in SEMANTIC_FALLBACKS.get(key, []):
            if candidate in normalized:
                return normalized[candidate]
            for name in normalized.values():
                if candidate.lower() == str(name).lower():
                    return name
        return None

    def column_named(self, names: list[str]) -> str | None:
        normalized = {column["name"].lower(): column["name"] for column in self.columns}
        for name in names:
            if name.lower() in normalized:
                return normalized[name.lower()]
        for wanted in names:
            wanted_lower = wanted.lower()
            for column in self.columns:
                if wanted_lower in column["name"].lower():
                    return column["name"]
        return None

    def metric_column(self, hints: list[str]) -> str | None:
        candidates = self.metric_columns + self.flag_columns
        for hint in hints:
            hint_lower = hint.lower()
            for column in candidates:
                if hint_lower in column.lower():
                    return column
        return candidates[0] if candidates else None


class TableRegistry:
    def __init__(self, profile_dir: str | Path, data_root: str | Path):
        self.profile_dir = Path(profile_dir)
        self.data_root = Path(data_root)
        self.profiles = _load_metadata_catalog(self.profile_dir / "metadata_catalog.jsonl")
        self.metric_index = _read_json(self.profile_dir / "metric_index.json", default={})
        self.join_graph = _read_json(self.profile_dir / "join_graph.json", default={"edges": [], "nodes": []})
        self._frames: dict[str, pd.DataFrame] = {}

    def load_table(self, table_id: str) -> pd.DataFrame:
        if table_id not in self._frames:
            profile = self.profile(table_id)
            self._frames[table_id] = self._read_profile_table(profile)
        return self._frames[table_id].copy()

    def profile(self, table_id: str) -> TableProfile:
        for profile in self.profiles:
            if profile.table_id == table_id:
                return profile
        raise KeyError(f"unknown table id: {table_id}")

    def find_by_stem(self, stem: str) -> TableProfile | None:
        for profile in self.profiles:
            path = Path(profile.file_path)
            if stem in path.stem or stem in profile.table_id:
                return profile
        return None

    def find_table(
        self,
        *,
        required_semantics: list[str] | None = None,
        required_metrics: list[str] | None = None,
        geo_grain: str | None = None,
        file_hint: str | None = None,
    ) -> TableProfile | None:
        required_semantics = required_semantics or []
        required_metrics = required_metrics or []
        for profile in self.profiles:
            if file_hint and file_hint not in Path(profile.file_path).stem and file_hint not in profile.table_id:
                continue
            if geo_grain and profile.geo_grain != geo_grain:
                continue
            if any(profile.semantic_column(key) is None for key in required_semantics):
                continue
            if any(profile.metric_column([hint]) is None for hint in required_metrics):
                continue
            return profile
        return None

    def table_and_columns(
        self,
        *,
        file_hint: str,
        required_semantics: list[str],
        metric_hints: list[str],
    ) -> tuple[TableProfile, pd.DataFrame, dict[str, str]]:
        profile = self.find_table(
            file_hint=file_hint,
            required_semantics=required_semantics,
            required_metrics=metric_hints[:1],
        )
        if profile is None:
            profile = self.find_table(
                required_semantics=required_semantics,
                required_metrics=metric_hints[:1],
            )
        if profile is None:
            raise ValueError(f"no table found for {file_hint}")
        columns = {
            key: profile.semantic_column(key)
            for key in required_semantics
            if profile.semantic_column(key) is not None
        }
        metric = profile.metric_column(metric_hints)
        if metric is not None:
            columns["metric"] = metric
        frame = self.load_table(profile.table_id)
        return profile, normalize_period_columns(frame, profile), columns

    def _read_profile_table(self, profile: TableProfile) -> pd.DataFrame:
        path = self._resolve_path(profile.file_path)
        suffix = path.suffix.lower()
        if suffix in {".csv", ".tsv"}:
            frame = pd.read_csv(path, sep="\t" if suffix == ".tsv" else ",", low_memory=False)
        elif suffix in {".jsonl", ".ndjson"}:
            frame = pd.read_json(path, lines=True)
        elif suffix == ".json":
            frame = pd.read_json(path)
        elif suffix in {".xlsx", ".xlsm"}:
            frame = pd.read_excel(path, sheet_name=profile.sheet_name or 0)
        elif suffix == ".parquet":
            frame = pd.read_parquet(path)
        else:
            raise ValueError(f"unsupported table type: {path}")
        return normalize_period_columns(frame, profile)

    def _resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        if path.exists():
            return path
        candidates = [
            self.data_root / raw_path,
            self.data_root / Path(raw_path).name,
            Path.cwd() / raw_path,
        ]
        for candidate in candidates:
            if candidate.exists():
                return candidate
        raise FileNotFoundError(raw_path)


def normalize_period_columns(frame: pd.DataFrame, profile: TableProfile) -> pd.DataFrame:
    result = frame.copy()
    for column in profile.time_columns:
        if column in result.columns:
            result[column] = pd.to_datetime(result[column], errors="coerce").dt.strftime("%Y-%m")
            result[column] = result[column].fillna(frame[column].astype(str).str[:7])
    return result


def _load_metadata_catalog(path: Path) -> list[TableProfile]:
    profiles: list[TableProfile] = []
    if not path.exists():
        return profiles
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        profiles.append(
            TableProfile(
                table_id=item["table_id"],
                file_path=item["file_path"],
                file_type=item["file_type"],
                sheet_name=item.get("sheet_name"),
                columns=item.get("columns", []),
                time_columns=item.get("time_columns", []),
                dimension_columns=item.get("dimension_columns", []),
                metric_columns=item.get("metric_columns", []),
                flag_columns=item.get("flag_columns", []),
                geo_grain=item.get("geo_grain", "unknown"),
            )
        )
    return profiles


def _read_json(path: Path, *, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))
