from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from hybrid_benchmark.experiment_manifest import sha256_file
from public_mtts_generator.v2.static.contracts import MaterializedBundle


SOURCE_FILES = {
    "train": "train.csv",
    "features": "features.csv",
    "stores": "stores.csv",
}
TABLE_ROLES = tuple(SOURCE_FILES)

WALMART_OFFICIAL_COMPONENT_SHA256 = {
    "features.csv.zip": (
        "8b54e6b20da0d1217fe731f37ad8b45656865877fb7b8671d5c792ce3e3f9403"
    ),
    "sampleSubmission.csv.zip": (
        "ed74026bec7fc83e4ca3d0dc534f6a4896e3b9b69b0e5763025429d0837ed7a4"
    ),
    "stores.csv": ("88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"),
    "test.csv.zip": (
        "656b9285044fa1ac89d85d0a1f065377829518c25c5e589a1bd47ed4d43136fb"
    ),
    "train.csv.zip": (
        "21c9589eb7b33277b43a3d08877af599b12f772456dddb62f85acd5c2bfa5d34"
    ),
}
WALMART_RAW_SHA256 = {
    "train.csv": ("65834f65a2ddccc85d8f4bf6544f73625be553f8ca5f8fdee976b9d0c900e95d"),
    "features.csv": (
        "56f4892cbfcd018afcb8703f8885bd520ef4bfdc4ee5d2f856cac6a1a3330de6"
    ),
    "stores.csv": ("88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"),
}

_SUPPORTED_FAMILY = "walmart_markdown_delayed_rebound_cascade"
_REQUIRED_COLUMNS = {
    "train": ("Store", "Dept", "Date", "Weekly_Sales", "IsHoliday"),
    "features": (
        "Store",
        "Date",
        "MarkDown1",
        "MarkDown2",
        "MarkDown3",
        "MarkDown4",
        "MarkDown5",
        "IsHoliday",
    ),
    "stores": ("Store", "Type", "Size"),
}
_POSITIVE_INTEGER = re.compile(r"[1-9][0-9]*\Z")
_MONEY = re.compile(r"-?[0-9]+(?:\.[0-9]{1,2})?\Z")
_MARKDOWN_COLUMNS = tuple(f"MarkDown{index}" for index in range(1, 6))


def _context(window_start: str, window_end: str) -> dict[str, str]:
    start = date.fromisoformat(window_start)
    end = date.fromisoformat(window_end)
    return {
        "window_start": window_start,
        "window_end": window_end,
        "horizon_start": (start - timedelta(days=28)).isoformat(),
        "horizon_end": (end + timedelta(days=21)).isoformat(),
    }


WALMART_CONTEXTS = (
    _context("2011-11-04", "2012-02-24"),
    _context("2012-02-10", "2012-06-01"),
    _context("2012-02-24", "2012-06-15"),
    _context("2012-03-02", "2012-06-22"),
    _context("2012-06-15", "2012-10-05"),
)
WALMART_RESERVE_CONTEXT = _context("2012-03-23", "2012-07-13")


def _require_family(operator_family: str) -> None:
    if operator_family != _SUPPORTED_FAMILY:
        raise ValueError(f"unknown Walmart operator family: {operator_family}")


def _validate_positive_integers(values: pd.Series, *, label: str) -> None:
    if not values.map(lambda value: bool(_POSITIVE_INTEGER.fullmatch(value))).all():
        raise ValueError(f"Walmart {label} must be positive integer text")


def _validate_weekly_dates(values: pd.Series, *, label: str) -> pd.Series:
    exact_shape = values.str.fullmatch(r"\d{4}-\d{2}-\d{2}")
    parsed = pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")
    if not exact_shape.all() or parsed.isna().any():
        raise ValueError(f"Walmart {label} must be ISO date-only")
    if not parsed.dt.dayofweek.eq(4).all():
        raise ValueError(f"Walmart {label} must contain Friday dates")
    return parsed


def _validate_money(
    values: pd.Series,
    *,
    label: str,
    allow_markdown_na: bool = False,
) -> None:
    valid = values.map(
        lambda value: (
            (allow_markdown_na and value == "NA") or bool(_MONEY.fullmatch(value))
        )
    )
    if not valid.all():
        raise ValueError(f"Walmart {label} must be exact-cent money text")


class WalmartAdapter:
    dataset = "walmart"

    def __init__(
        self,
        source_root: Path,
        *,
        source_manifest_path: Path | None = None,
    ) -> None:
        self.source_root = Path(source_root)
        if source_manifest_path is not None:
            self.source_manifest_path: Path | None = Path(source_manifest_path)
        else:
            candidates = (
                self.source_root / "source_manifest.json",
                self.source_root.parent / "source_manifest.json",
            )
            self.source_manifest_path = next(
                (path for path in candidates if path.is_file()), None
            )
        self._validated_source_hashes: dict[str, str] | None = None

    def source_hashes(self) -> dict[str, str]:
        if self._validated_source_hashes is not None:
            return dict(self._validated_source_hashes)
        if self.source_manifest_path is None or not self.source_manifest_path.is_file():
            raise FileNotFoundError("Walmart source manifest is required")

        payload = json.loads(self.source_manifest_path.read_text(encoding="utf-8"))
        expected_fields = {
            "manifest_schema_version": "walmart_source_manifest_v1",
            "dataset": "walmart",
            "provenance_status": "authenticated_kaggle",
            "source_kind": "kaggle_competition_download_all",
            "source_ref": "walmart-recruiting-store-sales-forecasting",
        }
        for field, expected in expected_fields.items():
            if payload.get(field) != expected:
                raise ValueError(f"Walmart source manifest invalid {field}")
        if payload.get("authenticated_kaggle_download") is not True:
            raise ValueError(
                "Walmart source manifest invalid authenticated_kaggle_download"
            )
        if payload.get("component_archives") != WALMART_OFFICIAL_COMPONENT_SHA256:
            raise ValueError("Walmart source manifest invalid component_archives")
        if payload.get("raw_files") != WALMART_RAW_SHA256:
            raise ValueError("Walmart source manifest invalid raw_files")

        result: dict[str, str] = {}
        archive_root = self.source_root.parent / "archive"
        for name, expected in WALMART_OFFICIAL_COMPONENT_SHA256.items():
            path = archive_root / name
            if not path.is_file():
                raise FileNotFoundError(f"Walmart source missing {name}")
            actual = sha256_file(path)
            if actual != expected:
                raise ValueError(f"Walmart source hash mismatch: {name}")
            result[f"archive/{name}"] = actual
        for name, expected in WALMART_RAW_SHA256.items():
            path = self.source_root / name
            if not path.is_file():
                raise FileNotFoundError(f"Walmart source missing {name}")
            actual = sha256_file(path)
            if actual != expected:
                raise ValueError(f"Walmart source hash mismatch: {name}")
            result[f"raw/{name}"] = actual
        self._validated_source_hashes = result
        return dict(result)

    def contexts(self, operator_family: str) -> tuple[dict[str, Any], ...]:
        _require_family(operator_family)
        return deepcopy(WALMART_CONTEXTS)

    def scan_contexts(self, operator_family: str) -> tuple[dict[str, Any], ...]:
        _require_family(operator_family)
        return deepcopy(WALMART_CONTEXTS)

    def _read_sources(self) -> dict[str, pd.DataFrame]:
        frames: dict[str, pd.DataFrame] = {}
        for role, filename in SOURCE_FILES.items():
            path = self.source_root / filename
            if not path.is_file():
                raise FileNotFoundError(f"Walmart source missing {filename}")
            frame = pd.read_csv(path, dtype=str, keep_default_na=False)
            missing = [
                column for column in _REQUIRED_COLUMNS[role] if column not in frame
            ]
            if missing:
                raise ValueError(
                    f"Walmart {filename} missing columns: {', '.join(missing)}"
                )
            frames[role] = frame
        return frames

    def _validate_sources(
        self, frames: Mapping[str, pd.DataFrame]
    ) -> dict[str, pd.Series]:
        train = frames["train"]
        features = frames["features"]
        stores = frames["stores"]

        _validate_positive_integers(stores["Store"], label="stores.Store")
        _validate_positive_integers(stores["Size"], label="stores.Size")
        _validate_positive_integers(features["Store"], label="features.Store")
        _validate_positive_integers(train["Store"], label="train.Store")
        _validate_positive_integers(train["Dept"], label="train.Dept")

        if features.duplicated(["Store", "Date"]).any():
            raise ValueError("Walmart features has duplicate Store,Date")
        if stores.duplicated(["Store"]).any():
            raise ValueError("Walmart stores has duplicate Store")
        if train.duplicated(["Store", "Dept", "Date"]).any():
            raise ValueError("Walmart train has duplicate Store,Dept,Date")

        parsed = {
            "train": _validate_weekly_dates(train["Date"], label="train.Date"),
            "features": _validate_weekly_dates(features["Date"], label="features.Date"),
        }
        store_ids = set(stores["Store"])
        if set(features["Store"]) - store_ids:
            raise ValueError("Walmart features references unknown Store")
        if set(train["Store"]) - store_ids:
            raise ValueError("Walmart train references unknown Store")

        for role, frame in (("train", train), ("features", features)):
            if not frame["IsHoliday"].isin(("TRUE", "FALSE")).all():
                raise ValueError(f"Walmart {role}.IsHoliday must be TRUE or FALSE")
        _validate_money(train["Weekly_Sales"], label="train.Weekly_Sales")
        for column in _MARKDOWN_COLUMNS:
            _validate_money(
                features[column],
                label=f"features.{column}",
                allow_markdown_na=True,
            )

        joined = train.merge(
            features[["Store", "Date", "IsHoliday"]],
            on=["Store", "Date"],
            how="left",
            suffixes=("_train", "_features"),
            indicator=True,
            validate="many_to_one",
        )
        if not joined["_merge"].eq("both").all():
            raise ValueError("Walmart train row has no matching feature row")
        if not joined["IsHoliday_train"].eq(joined["IsHoliday_features"]).all():
            raise ValueError("Walmart joined IsHoliday values disagree")
        return parsed

    def materialize(
        self,
        operator_family: str,
        context: Mapping[str, Any],
        output_dir: Path,
    ) -> MaterializedBundle:
        _require_family(operator_family)
        declared = (*WALMART_CONTEXTS, WALMART_RESERVE_CONTEXT)
        context_dict = dict(context)
        if context_dict not in declared:
            raise ValueError("Walmart context is not predeclared")

        self.source_hashes()
        frames = self._read_sources()
        parsed = self._validate_sources(frames)
        horizon_start = pd.Timestamp(context_dict["horizon_start"])
        horizon_end = pd.Timestamp(context_dict["horizon_end"])
        scopes = {
            "train": frames["train"]
            .loc[parsed["train"].ge(horizon_start) & parsed["train"].lt(horizon_end)]
            .copy(),
            "features": frames["features"]
            .loc[
                parsed["features"].ge(horizon_start)
                & parsed["features"].lt(horizon_end)
            ]
            .copy(),
            "stores": frames["stores"].copy(),
        }
        joined_train = scopes["train"].merge(
            scopes["features"][["Store", "Date"]],
            on=["Store", "Date"],
            how="inner",
            validate="many_to_one",
        )

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=False)
        table_roles: dict[str, str] = {}
        for role in TABLE_ROLES:
            filename = SOURCE_FILES[role]
            scopes[role].to_csv(output_dir / filename, index=False)
            table_roles[role] = filename

        diagnostics = {
            "window_start": context_dict["window_start"],
            "window_end": context_dict["window_end"],
            "horizon_start": context_dict["horizon_start"],
            "horizon_end": context_dict["horizon_end"],
            "global_row_counts": {role: int(len(frames[role])) for role in TABLE_ROLES},
            "row_counts": {role: int(len(scopes[role])) for role in TABLE_ROLES},
            "joined_train_row_count": int(len(joined_train)),
        }
        return MaterializedBundle(
            context=deepcopy(context_dict),
            table_roles=table_roles,
            diagnostics=diagnostics,
            bundle_dir=output_dir,
        )
