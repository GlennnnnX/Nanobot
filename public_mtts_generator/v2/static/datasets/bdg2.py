from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Any

import pandas as pd

from hybrid_benchmark.experiment_manifest import sha256_file
from public_mtts_generator.v2.static.contracts import MaterializedBundle


SOURCE_FILES = {
    "electricity": "electricity.csv",
    "metadata": "metadata.csv",
    "weather": "weather.csv",
}
TABLE_ROLES = tuple(SOURCE_FILES)
BDG2_ARCHIVE_NAME = "building-data-genome-project-2.zip"
BDG2_OFFICIAL_METER_COUNT = 1578
BDG2_ARCHIVE_SHA256 = (
    "f7609f5d3589b8275c6dc335747777f31511fdc5f647038fabe8a6676d9347c6"
)
BDG2_RAW_SHA256 = {
    "electricity.csv": (
        "039d909d8981e2d69eaeb366144e6ab7e84fa5e7e216aee42bddd95384a66418"
    ),
    "metadata.csv": (
        "992d0b29f24f96ad4332bc4dbb534b7bdd7dd2689aad093f94e93068ecddca02"
    ),
    "weather.csv": (
        "a8189f1c6acdf3b9933a9e6354b8e7c1278cd56a7075929623a17565d44f04bd"
    ),
}


def _context(site_id: str, start: str) -> dict[str, str]:
    start_at = pd.Timestamp(start)
    return {
        "site_id": site_id,
        "start": start,
        "end": (start_at + pd.Timedelta(days=84)).date().isoformat(),
        "timestamp_interpretation": "nominal_local",
    }


BDG2_POST_SHOCK_CONTEXTS = (
    _context("Panther", "2016-11-14"),
    _context("Panther", "2017-06-26"),
    _context("Wolf", "2017-03-06"),
    _context("Wolf", "2017-06-26"),
    _context("Robin", "2016-11-14"),
    _context("Fox", "2017-09-11"),
    _context("Robin", "2017-05-08"),
)
BDG2_POST_SHOCK_RESERVE_CONTEXT = _context("Fox", "2017-04-24")
BDG2_LOAD_SHAPE_CONTEXTS = (
    _context("Fox", "2017-06-26"),
    _context("Peacock", "2017-10-02"),
    _context("Robin", "2017-02-13"),
    _context("Robin", "2017-07-10"),
    _context("Panther", "2017-08-07"),
)
BDG2_RECOVERY_CONTEXTS = (
    _context("Panther", "2016-11-14"),
    _context("Panther", "2017-08-07"),
    _context("Fox", "2017-09-11"),
    _context("Peacock", "2017-10-02"),
    _context("Fox", "2017-04-24"),
)
BDG2_RECOVERY_RESERVE_CONTEXT = _context("Panther", "2017-06-26")

_METADATA_COLUMNS = {
    "building_id",
    "site_id",
    "primaryspaceusage",
    "sqm",
    "timezone",
    "electricity",
}
_WEATHER_COLUMNS = {"timestamp", "site_id", "airTemperature"}


class BDG2Adapter:
    dataset = "bdg2"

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
        result: dict[str, str] = {}
        for filename, expected in BDG2_RAW_SHA256.items():
            path = self.source_root / filename
            if not path.is_file():
                raise FileNotFoundError(f"BDG2 source missing {filename}")
            actual = sha256_file(path)
            if actual != expected:
                raise ValueError(f"BDG2 source hash mismatch: {filename}")
            result[filename] = actual
        archive_path = self.source_root.parent / BDG2_ARCHIVE_NAME
        if not archive_path.is_file():
            raise FileNotFoundError(f"BDG2 source missing {BDG2_ARCHIVE_NAME}")
        archive_hash = sha256_file(archive_path)
        if archive_hash != BDG2_ARCHIVE_SHA256:
            raise ValueError(f"BDG2 source hash mismatch: {BDG2_ARCHIVE_NAME}")
        result[BDG2_ARCHIVE_NAME] = archive_hash

        # The adjacent manifest is retained as diagnostic provenance only. Its
        # mutable digest fields are deliberately not a trust root.
        if self.source_manifest_path is not None:
            manifest = json.loads(
                self.source_manifest_path.read_text(encoding="utf-8")
            )
            version = manifest.get("dataset_version")
            if version is not None and version != 3:
                raise ValueError("BDG2 source manifest dataset_version must be 3")
        self._validated_source_hashes = result
        return dict(result)

    def contexts(self, operator_family: str) -> list[dict[str, str]]:
        from public_mtts_generator.v2.static.operators.bdg2 import (
            BDG2_LOAD_SHAPE_DIVERGENCE,
            BDG2_POST_SHOCK_DEVIATION,
            BDG2_WEATHER_SHOCK_RECOVERY,
        )

        if operator_family == BDG2_POST_SHOCK_DEVIATION:
            return deepcopy(list(BDG2_POST_SHOCK_CONTEXTS))
        if operator_family == BDG2_LOAD_SHAPE_DIVERGENCE:
            return deepcopy(list(BDG2_LOAD_SHAPE_CONTEXTS))
        if operator_family == BDG2_WEATHER_SHOCK_RECOVERY:
            return deepcopy(list(BDG2_RECOVERY_CONTEXTS))
        raise ValueError(f"unknown BDG2 operator family: {operator_family}")

    def scan_contexts(self, operator_family: str) -> list[dict[str, str]]:
        from public_mtts_generator.v2.static.operators.bdg2 import (
            BDG2_POST_SHOCK_DEVIATION,
            BDG2_WEATHER_SHOCK_RECOVERY,
        )

        declared = self.contexts(operator_family)
        if operator_family == BDG2_POST_SHOCK_DEVIATION:
            return [*declared, deepcopy(BDG2_POST_SHOCK_RESERVE_CONTEXT)]
        if operator_family == BDG2_WEATHER_SHOCK_RECOVERY:
            return [*declared, deepcopy(BDG2_RECOVERY_RESERVE_CONTEXT)]
        return declared

    def _read_metadata_and_header(
        self,
    ) -> tuple[pd.DataFrame, list[str], dict[str, str]]:
        metadata_path = self.source_root / SOURCE_FILES["metadata"]
        electricity_path = self.source_root / SOURCE_FILES["electricity"]
        metadata = pd.read_csv(metadata_path)
        missing = sorted(_METADATA_COLUMNS - set(metadata.columns))
        if missing:
            raise ValueError(
                "BDG2 metadata missing columns: " + ", ".join(missing)
            )
        if metadata["building_id"].isna().any() or metadata["building_id"].duplicated().any():
            raise ValueError("BDG2 metadata building_id must be unique and non-null")
        header = list(pd.read_csv(electricity_path, nrows=0).columns)
        if not header or header[0] != "timestamp" or len(set(header)) != len(header):
            raise ValueError("BDG2 electricity header must start with unique timestamp")
        raw_meters = header[1:]
        electric_metadata = metadata.loc[metadata["electricity"].eq("Yes")].copy()
        metadata_meters = electric_metadata["building_id"].astype(str).tolist()
        if set(raw_meters) != set(metadata_meters) or len(raw_meters) != len(metadata_meters):
            raise ValueError(
                "BDG2 electricity header and electricity metadata require exact bijection"
            )
        sqm = pd.to_numeric(electric_metadata["sqm"], errors="coerce")
        if sqm.isna().any() or not sqm.map(math.isfinite).all() or sqm.le(0).any():
            raise ValueError("BDG2 raw electricity meters require positive finite sqm")
        site_by_meter = dict(
            zip(
                electric_metadata["building_id"].astype(str),
                electric_metadata["site_id"].astype(str),
                strict=True,
            )
        )
        return metadata, raw_meters, site_by_meter

    def materialize(
        self,
        operator_family: str,
        context: dict[str, Any],
        output_dir: Path,
    ) -> MaterializedBundle:
        if context.get("interpolation") not in (None, "none"):
            raise ValueError("BDG2 interpolation is forbidden")
        declared = self.scan_contexts(operator_family)
        if context not in declared:
            raise ValueError("BDG2 context is not predeclared")
        context = deepcopy(context)
        self.source_hashes()
        metadata, raw_meters, site_by_meter = self._read_metadata_and_header()
        site_id = str(context["site_id"])
        site_metadata = metadata.loc[metadata["site_id"].astype(str).eq(site_id)].copy()
        if site_metadata.empty:
            raise ValueError(f"BDG2 site has no metadata: {site_id}")
        timezones = {
            value.strip()
            for value in site_metadata["timezone"].dropna().astype(str)
            if value.strip()
        }
        if len(timezones) != 1:
            raise ValueError("BDG2 site context requires a single timezone")
        site_meters = [
            meter for meter in raw_meters if site_by_meter[meter] == site_id
        ]
        if not site_meters:
            raise ValueError(f"BDG2 site has no electricity meters: {site_id}")

        start = pd.Timestamp(context["start"])
        end = pd.Timestamp(context["end"])
        if (
            start != start.normalize()
            or start.day_name() != "Monday"
            or end - start != pd.Timedelta(days=84)
        ):
            raise ValueError("BDG2 context must be a Monday-anchored half-open 84-day horizon")

        electricity = pd.read_csv(
            self.source_root / SOURCE_FILES["electricity"],
            usecols=["timestamp", *site_meters],
        )
        electricity = electricity[["timestamp", *site_meters]]
        electricity_timestamps = pd.to_datetime(
            electricity["timestamp"], errors="coerce", format="mixed"
        )
        if electricity_timestamps.isna().any():
            raise ValueError("BDG2 electricity contains invalid timestamps")
        electricity = electricity.loc[
            electricity_timestamps.ge(start) & electricity_timestamps.lt(end)
        ].copy()
        scoped_timestamps = pd.to_datetime(
            electricity["timestamp"], errors="raise", format="mixed"
        )
        expected = pd.date_range(start, end, inclusive="left", freq="h")
        if (
            len(scoped_timestamps) != 2016
            or scoped_timestamps.duplicated().any()
            or not pd.DatetimeIndex(scoped_timestamps.sort_values()).equals(expected)
        ):
            raise ValueError("BDG2 context requires exactly 2016 hourly timestamps")

        weather = pd.read_csv(self.source_root / SOURCE_FILES["weather"])
        missing_weather = sorted(_WEATHER_COLUMNS - set(weather.columns))
        if missing_weather:
            raise ValueError(
                "BDG2 weather missing columns: " + ", ".join(missing_weather)
            )
        weather_timestamps = pd.to_datetime(
            weather["timestamp"], errors="coerce", format="mixed"
        )
        if weather_timestamps.isna().any():
            raise ValueError("BDG2 weather contains invalid timestamps")
        weather = weather.loc[
            weather["site_id"].astype(str).eq(site_id)
            & weather_timestamps.ge(start)
            & weather_timestamps.lt(end)
        ].copy()

        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=False)
        frames = {
            "electricity": electricity,
            "metadata": site_metadata,
            "weather": weather,
        }
        table_roles: dict[str, str] = {}
        for role, frame in frames.items():
            filename = SOURCE_FILES[role]
            frame.to_csv(output_dir / filename, index=False)
            table_roles[role] = filename
        diagnostics = {
            "site_id": site_id,
            "horizon_start": context["start"],
            "horizon_end_exclusive": context["end"],
            "timestamp_interpretation": "nominal_local",
            "source_timezone": next(iter(timezones)),
            "raw_meter_count": len(site_meters),
            "global_raw_meter_count": len(raw_meters),
            "cohort_prefiltered": False,
            "row_counts": {role: int(len(frame)) for role, frame in frames.items()},
        }
        return MaterializedBundle(
            context=context,
            table_roles=table_roles,
            diagnostics=diagnostics,
            bundle_dir=output_dir,
        )
