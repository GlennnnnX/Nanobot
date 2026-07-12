from __future__ import annotations

import json
import math
from copy import deepcopy
from pathlib import Path
from typing import Any

import pandas as pd

from hybrid_benchmark.experiment_manifest import sha256_file
from public_mtts_generator.v2.static.contracts import MaterializedBundle


TABLE_ROLES = (
    "visits",
    "air_reserve",
    "hpg_reserve",
    "air_store",
    "store_relation",
    "calendar",
)
CROSS_TABLE_ROLES = TABLE_ROLES[:-1]

SOURCE_FILES = {
    "visits": "air_visit_data.csv",
    "air_reserve": "air_reserve.csv",
    "hpg_reserve": "hpg_reserve.csv",
    "air_store": "air_store_info.csv",
    "store_relation": "store_id_relation.csv",
    "calendar": "date_info.csv",
}

_REQUIRED_COLUMNS = {
    "visits": ("air_store_id", "visit_date", "visitors"),
    "air_reserve": (
        "air_store_id",
        "visit_datetime",
        "reserve_datetime",
        "reserve_visitors",
    ),
    "hpg_reserve": (
        "hpg_store_id",
        "visit_datetime",
        "reserve_datetime",
        "reserve_visitors",
    ),
    "air_store": (
        "air_store_id",
        "air_genre_name",
        "air_area_name",
        "latitude",
        "longitude",
    ),
    "store_relation": ("air_store_id", "hpg_store_id"),
    "calendar": ("calendar_date", "day_of_week", "holiday_flg"),
}

def _strict_dates(values: pd.Series, *, label: str) -> pd.Series:
    parsed = pd.to_datetime(values, errors="coerce", format="mixed")
    if parsed.isna().any():
        raise ValueError(f"{label}: invalid timestamp")
    return parsed


def _positive_numbers(values: pd.Series, *, label: str) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    if (
        numeric.isna().any()
        or not numeric.map(math.isfinite).all()
        or numeric.le(0).any()
    ):
        raise ValueError(f"{label} must be positive finite numbers")
    return numeric


class RecruitAdapter:
    dataset = "recruit"

    def __init__(
        self,
        source_root: Path,
        *,
        source_manifest_path: Path | None = None,
    ) -> None:
        self.source_root = Path(source_root)
        if source_manifest_path is not None:
            self.source_manifest_path = Path(source_manifest_path)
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
        if self.source_manifest_path is None:
            result = {
                filename: sha256_file(self.source_root / filename)
                for filename in SOURCE_FILES.values()
            }
        else:
            payload = json.loads(
                self.source_manifest_path.read_text(encoding="utf-8")
            )
            raw_files = payload.get("raw_files")
            if not isinstance(raw_files, dict):
                raise ValueError("Recruit source manifest missing raw_files")
            result = {}
            for filename in SOURCE_FILES.values():
                expected = raw_files.get(filename)
                if not isinstance(expected, str):
                    raise ValueError(
                        f"Recruit source manifest missing hash: {filename}"
                    )
                actual = sha256_file(self.source_root / filename)
                if actual != expected:
                    raise ValueError(f"Recruit source hash mismatch: {filename}")
                result[filename] = actual
        self._validated_source_hashes = result
        return dict(result)

    def contexts(self, operator_family: str) -> list[dict[str, Any]]:
        from public_mtts_generator.v2.static.operators.recruit import (
            RECRUIT_CROSS_PLATFORM,
            RECRUIT_HOLIDAY_LEADTIME,
        )

        if operator_family == RECRUIT_CROSS_PLATFORM:
            stores = pd.read_csv(
                self.source_root / SOURCE_FILES["air_store"],
                usecols=["air_genre_name"],
            )
            genres = sorted(
                stores["air_genre_name"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )
            return [
                {
                    "air_genre_name": genre,
                    "window_start": "2016-11-01",
                    "window_end": "2017-04-22",
                    "horizon_start": "2016-10-04",
                    "horizon_end": "2017-04-22",
                }
                for genre in genres
            ]
        if operator_family == RECRUIT_HOLIDAY_LEADTIME:
            calendar = pd.read_csv(
                self.source_root / SOURCE_FILES["calendar"],
                usecols=["calendar_date"],
            )
            visits = pd.read_csv(
                self.source_root / SOURCE_FILES["visits"],
                usecols=["visit_date"],
            )
            calendar_dates = _strict_dates(
                calendar["calendar_date"],
                label="Recruit calendar.calendar_date",
            ).dt.normalize()
            visit_dates = _strict_dates(
                visits["visit_date"], label="Recruit visits.visit_date"
            ).dt.normalize()
            if calendar_dates.duplicated().any():
                raise ValueError("Recruit calendar has duplicate calendar_date")
            first_period = calendar_dates.min().to_period("M")
            while (
                first_period.start_time.normalize() - pd.Timedelta(days=28)
                < calendar_dates.min()
            ):
                first_period += 1
            last_period = visit_dates.max().to_period("M")
            windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
            for period in pd.period_range(first_period, last_period, freq="M"):
                start = period.start_time.normalize()
                end = (start + pd.DateOffset(months=2) - pd.Timedelta(days=1)).normalize()
                if end > visit_dates.max():
                    continue
                windows.append((start, end))
            return [
                {
                    "window_start": start.date().isoformat(),
                    "window_end": end.date().isoformat(),
                    "horizon_start": (start - pd.Timedelta(days=28)).date().isoformat(),
                    "horizon_end": end.date().isoformat(),
                }
                for start, end in windows
            ]
        raise ValueError(f"unknown Recruit operator family: {operator_family}")

    def _read_sources(self, roles: tuple[str, ...]) -> dict[str, pd.DataFrame]:
        frames: dict[str, pd.DataFrame] = {}
        for role in roles:
            filename = SOURCE_FILES[role]
            path = self.source_root / filename
            if not path.is_file():
                raise FileNotFoundError(f"Recruit source missing {filename}")
            frame = pd.read_csv(path)
            missing = [
                column for column in _REQUIRED_COLUMNS[role] if column not in frame
            ]
            if missing:
                raise ValueError(
                    f"Recruit {filename} missing columns: {', '.join(missing)}"
                )
            frames[role] = frame
        return frames

    def _validate_sources(self, frames: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
        parsed: dict[str, pd.Series] = {}
        visits = frames["visits"]
        parsed["visits"] = _strict_dates(
            visits["visit_date"], label="Recruit visits.visit_date"
        )
        _positive_numbers(visits["visitors"], label="Recruit visitors")
        if visits.duplicated(["air_store_id", "visit_date"]).any():
            raise ValueError("Recruit visits has duplicate air_store_id,visit_date")

        for role in ("air_reserve", "hpg_reserve"):
            frame = frames[role]
            visit = _strict_dates(
                frame["visit_datetime"],
                label=f"Recruit {role}.visit_datetime",
            )
            reserve = _strict_dates(
                frame["reserve_datetime"],
                label=f"Recruit {role}.reserve_datetime",
            )
            if reserve.gt(visit).any():
                raise ValueError(f"Recruit {role}: reserve timestamp follows visit")
            _positive_numbers(
                frame["reserve_visitors"],
                label="Recruit reserve_visitors",
            )
            parsed[role] = visit

        air_store = frames["air_store"]
        relation = frames["store_relation"]
        if air_store["air_store_id"].isna().any() or air_store.duplicated(
            ["air_store_id"]
        ).any():
            raise ValueError("Recruit air_store_id must be unique and non-null")
        if (
            relation[["air_store_id", "hpg_store_id"]].isna().any().any()
            or relation.duplicated(["air_store_id"]).any()
            or relation.duplicated(["hpg_store_id"]).any()
        ):
            raise ValueError("Recruit store relation must be one-to-one")
        unknown_air = set(relation["air_store_id"]) - set(air_store["air_store_id"])
        if unknown_air:
            raise ValueError("Recruit store relation references unknown air_store_id")

        if "calendar" in frames:
            calendar = frames["calendar"]
            parsed["calendar"] = _strict_dates(
                calendar["calendar_date"], label="Recruit calendar.calendar_date"
            )
            if calendar.duplicated(["calendar_date"]).any():
                raise ValueError("Recruit calendar has duplicate calendar_date")
            holiday = pd.to_numeric(calendar["holiday_flg"], errors="coerce")
            if holiday.isna().any() or not holiday.isin([0, 1]).all():
                raise ValueError("Recruit holiday_flg must be 0 or 1")
        return parsed

    def materialize(
        self,
        operator_family: str,
        context: dict[str, Any],
        output_dir: Path,
    ) -> MaterializedBundle:
        declared = self.contexts(operator_family)
        if context not in declared:
            raise ValueError("Recruit context is not predeclared")
        context = deepcopy(context)
        from public_mtts_generator.v2.static.operators.recruit import (
            RECRUIT_CROSS_PLATFORM,
        )

        materialized_roles = (
            CROSS_TABLE_ROLES
            if operator_family == RECRUIT_CROSS_PLATFORM
            else TABLE_ROLES
        )
        frames = self._read_sources(materialized_roles)
        parsed = self._validate_sources(frames)

        horizon_start = pd.Timestamp(context["horizon_start"])
        horizon_end = pd.Timestamp(context["horizon_end"])
        scopes = {
            "visits": frames["visits"].loc[
                parsed["visits"].between(horizon_start, horizon_end)
            ].copy(),
            "air_reserve": frames["air_reserve"].loc[
                parsed["air_reserve"].dt.normalize().between(
                    horizon_start, horizon_end
                )
            ].copy(),
            "hpg_reserve": frames["hpg_reserve"].loc[
                parsed["hpg_reserve"].dt.normalize().between(
                    horizon_start, horizon_end
                )
            ].copy(),
            "air_store": frames["air_store"].copy(),
            "store_relation": frames["store_relation"].copy(),
        }
        if "air_genre_name" in context:
            genre_stores = set(
                scopes["air_store"].loc[
                    scopes["air_store"]["air_genre_name"].eq(
                        context["air_genre_name"]
                    ),
                    "air_store_id",
                ]
            )
            mapped_stores = set(scopes["store_relation"]["air_store_id"])
            if not genre_stores.intersection(mapped_stores):
                raise ValueError("Recruit context has no store_relation mapping")
        if "calendar" in frames:
            calendar_mask = parsed["calendar"].between(horizon_start, horizon_end)
            scoped_calendar = frames["calendar"].loc[calendar_mask].copy()
            expected_dates = pd.date_range(horizon_start, horizon_end, freq="D")
            actual_dates = pd.DatetimeIndex(
                parsed["calendar"].loc[calendar_mask]
            ).sort_values()
            if not actual_dates.equals(expected_dates):
                raise ValueError("Recruit calendar coverage is incomplete")
            scopes["calendar"] = scoped_calendar

        mapped_hpg = scopes["hpg_reserve"].merge(
            scopes["store_relation"], on="hpg_store_id", how="inner"
        ).merge(
            scopes["air_store"][["air_store_id", "air_genre_name"]],
            on="air_store_id",
            how="inner",
        )
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=False)
        table_roles: dict[str, str] = {}
        for role in materialized_roles:
            filename = SOURCE_FILES[role]
            scopes[role].to_csv(output_dir / filename, index=False)
            table_roles[role] = filename
        diagnostics = {
            "horizon_start": context["horizon_start"],
            "horizon_end": context["horizon_end"],
            "row_counts": {
                role: int(len(scopes[role])) for role in materialized_roles
            },
            "mapped_hpg_rows": int(len(mapped_hpg)),
        }
        return MaterializedBundle(
            context=context,
            table_roles=table_roles,
            diagnostics=diagnostics,
            bundle_dir=output_dir,
        )
