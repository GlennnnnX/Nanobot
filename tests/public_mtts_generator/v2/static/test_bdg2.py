from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import pytest


def _write_bdg2_fixture(root: Path) -> Path:
    raw = root / "raw"
    raw.mkdir(parents=True)
    timestamps = pd.date_range(
        "2017-06-26", "2017-12-04", inclusive="left", freq="h"
    )
    meter_ids = [f"Fox_meter_{index:02d}" for index in range(33)]
    electricity = pd.DataFrame({"timestamp": timestamps})
    for index, meter_id in enumerate(meter_ids):
        values = pd.Series(
            100.0 + index + timestamps.hour.to_numpy() / 100.0,
            index=electricity.index,
        )
        electricity[meter_id] = values

    lag_positions = electricity.index[
        (timestamps >= "2017-09-11") & (timestamps < "2017-12-04")
    ].tolist()
    # Valid anti-sentinel edge: two equal runs that would total 168 are split
    # by one non-finite value, which must break rather than bridge the run.
    split_run_start = len(lag_positions) - 168
    electricity.loc[
        lag_positions[split_run_start : split_run_start + 80], "Fox_meter_29"
    ] = 777.0
    electricity.loc[
        lag_positions[split_run_start + 80], "Fox_meter_29"
    ] = float("nan")
    electricity.loc[
        lag_positions[split_run_start + 81 :], "Fox_meter_29"
    ] = 777.0
    # Three quality-cohort rejects: insufficient finite values + empty usage,
    # exact-zero share over the finite denominator, and a 168-hour sentinel.
    electricity.loc[lag_positions[168:188], "Fox_meter_30"] = float("nan")
    electricity.loc[lag_positions[188], "Fox_meter_30"] = float("inf")
    electricity.loc[lag_positions[:21], "Fox_meter_31"] = 0.0
    electricity.loc[lag_positions[:168], "Fox_meter_32"] = 888.0

    # Shape fixture: weeks 2..10 have complementary Office/Education
    # half-week profiles. Their site profile cancels, while the two supported
    # groups diverge by different amounts. Retail remains an unsupported
    # two-meter distractor. A single missing cohort value invalidates week 1.
    shape_start = pd.Timestamp("2017-06-26")
    coefficients = (-0.32, -0.20, -0.10, -0.02, 0.06, 0.14, 0.22, 0.30, 0.38)
    for week_offset, coefficient in enumerate(coefficients, start=2):
        week_start = shape_start + pd.Timedelta(days=7 * week_offset)
        for hour_offset in range(168):
            timestamp = week_start + pd.Timedelta(hours=hour_offset)
            row = electricity.index[timestamps == timestamp][0]
            sign = 1.0 if hour_offset < 84 else -1.0
            for meter_index in range(15):
                electricity.loc[row, f"Fox_meter_{meter_index:02d}"] = (
                    100.0 * (1.0 + coefficient * sign)
                )
            for meter_index in range(15, 28):
                electricity.loc[row, f"Fox_meter_{meter_index:02d}"] = (
                    100.0 * (1.0 - (15.0 / 13.0) * coefficient * sign)
                )
            for meter_index in range(28, 30):
                electricity.loc[row, f"Fox_meter_{meter_index:02d}"] = 100.0 + (
                    0.01 if hour_offset % 2 else 0.0
                )
    # Common site-wide half-week effects exercise the site-TV and excess-TV
    # gates without changing the two extreme group-divergence winners.
    for week_start, amplitude in (
        (pd.Timestamp("2017-07-31"), 0.40),
        (pd.Timestamp("2017-08-07"), 0.08),
    ):
        for hour_offset in range(168):
            timestamp = week_start + pd.Timedelta(hours=hour_offset)
            row = electricity.index[timestamps == timestamp][0]
            factor = 1.0 + amplitude if hour_offset < 84 else 1.0 - amplitude
            for meter_index in range(30):
                electricity.loc[row, f"Fox_meter_{meter_index:02d}"] *= factor
    missing_shape_hour = timestamps == pd.Timestamp("2017-07-04 00:00:00")
    electricity.loc[missing_shape_hour, "Fox_meter_00"] = float("nan")

    def scale_day(meter_id: str, date: str, factor: float) -> None:
        mask = timestamps.normalize() == pd.Timestamp(date)
        electricity.loc[mask, meter_id] *= factor

    def scale_response_days(meter_id: str, factors: tuple[float, ...]) -> None:
        assert len(factors) == 8
        for day_offset, factor in enumerate(factors, start=1):
            scale_day(
                meter_id,
                (pd.Timestamp("2017-10-21") + pd.Timedelta(days=day_offset))
                .date()
                .isoformat(),
                factor,
            )

    # Signed absolute-score winner and same-building runner at another lag.
    scale_day("Fox_meter_00", "2017-10-22", 0.05)
    scale_day("Fox_meter_00", "2017-10-23", 1.90)
    scale_day("Fox_meter_01", "2017-10-24", 1.85)
    # One baseline-CV reject, one reference-median-floor reject, and one
    # post-day completeness reject. Other lags for these meters remain valid.
    scale_day("Fox_meter_02", "2017-09-24", 2.0)
    scale_day("Fox_meter_03", "2017-09-25", 0.4)
    missing_post = timestamps == pd.Timestamp("2017-10-24 00:00:00")
    electricity.loc[missing_post, "Fox_meter_04"] = float("nan")

    # Recovery fixture: Office has five impacted meters including meter 00's
    # existing post-shock episode, and Education has four. Office wins Stage 1.
    # The first three custom Office trajectories recover at lags 7, 6, and 5;
    # meter 08 never sustains two days below its half-acute threshold.
    scale_response_days(
        "Fox_meter_05", (1.60, 1.55, 1.50, 1.45, 1.40, 1.35, 1.20, 1.20)
    )
    scale_response_days(
        "Fox_meter_06", (0.45, 0.50, 0.80, 0.65, 0.70, 0.80, 0.80, 0.90)
    )
    scale_response_days(
        "Fox_meter_07", (1.50, 1.45, 1.40, 1.30, 1.20, 1.20, 1.10, 1.10)
    )
    scale_response_days(
        "Fox_meter_08", (0.55, 0.60, 0.65, 0.70, 0.72, 0.73, 0.74, 0.75)
    )
    scale_response_days(
        "Fox_meter_15", (1.40, 1.35, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00)
    )
    scale_response_days(
        "Fox_meter_16", (0.62, 0.66, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00)
    )
    scale_response_days(
        "Fox_meter_17", (1.36, 1.32, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00)
    )
    scale_response_days(
        "Fox_meter_18", (0.66, 0.70, 1.00, 1.00, 1.00, 1.00, 1.00, 1.00)
    )
    electricity.to_csv(raw / "electricity.csv", index=False)

    metadata = pd.DataFrame(
        [
            {
                "building_id": meter_id,
                "site_id": "Fox",
                "primaryspaceusage": (
                    "Office"
                    if index < 15
                    else "Education"
                    if index < 28
                    else "Retail"
                    if index < 30
                    else "Storage"
                    if index == 31
                    else "Parking"
                ),
                "sqm": 100.0,
                "timezone": "US/Mountain",
                "electricity": "Yes",
            }
            for index, meter_id in enumerate(meter_ids)
        ]
        + [
            {
                "building_id": "Fox_non_electric_distractor",
                "site_id": "Fox",
                "primaryspaceusage": "Parking",
                "sqm": 50.0,
                "timezone": "US/Mountain",
                "electricity": "No",
            },
            {
                "building_id": "Fox_truthy_distractor",
                "site_id": "Fox",
                "primaryspaceusage": "Parking",
                "sqm": 50.0,
                "timezone": "US/Mountain",
                "electricity": "true",
            },
            {
                "building_id": "Wolf_non_electric_distractor",
                "site_id": "Wolf",
                "primaryspaceusage": "Parking",
                "sqm": 50.0,
                "timezone": "Europe/Dublin",
                "electricity": "No",
            },
        ]
    )
    metadata.loc[
        metadata["building_id"].eq("Fox_meter_30"), "primaryspaceusage"
    ] = ""
    metadata.to_csv(raw / "metadata.csv", index=False)

    weather = pd.DataFrame(
        {
            "timestamp": timestamps,
            "site_id": "Fox",
            "airTemperature": 10.0,
            "cloudCoverage": 1.0,
        }
    )
    weather.loc[
        pd.to_datetime(weather["timestamp"]).dt.normalize().eq("2017-10-21"),
        "airTemperature",
    ] = 30.0
    weather.loc[
        pd.to_datetime(weather["timestamp"]).dt.normalize().eq("2017-10-22"),
        "airTemperature",
    ] = -50.0 / 7.0
    boundary_week = (weather["timestamp"] >= pd.Timestamp("2017-08-28")) & (
        weather["timestamp"] < pd.Timestamp("2017-09-04")
    )
    unmatched_week = (weather["timestamp"] >= pd.Timestamp("2017-09-11")) & (
        weather["timestamp"] < pd.Timestamp("2017-09-18")
    )
    weather.loc[boundary_week, "airTemperature"] = 11.0000000000004
    weather.loc[unmatched_week, "airTemperature"] = 12.1
    weather.loc[17, "cloudCoverage"] = None
    # A duplicate timestamp with a null temperature is source evidence that the
    # adapter must preserve rather than interpolate or silently aggregate.
    weather = pd.concat(
        [
            weather,
            pd.DataFrame(
                [
                    {
                        "timestamp": timestamps[100],
                        "site_id": "Fox",
                        "airTemperature": None,
                        "cloudCoverage": None,
                    },
                    {
                        "timestamp": timestamps[100],
                        "site_id": "Wolf",
                        "airTemperature": 999.0,
                        "cloudCoverage": 9.0,
                    },
                ]
            ),
        ],
        ignore_index=True,
    )
    weather.to_csv(raw / "weather.csv", index=False)
    (root / "building-data-genome-project-2.zip").write_bytes(b"fixture archive")
    (root / "source_manifest.json").write_text(
        json.dumps(
            {
                "dataset_version": 3,
                "selected_raw_files": {
                    name: {"sha256": "manifest-is-not-the-trust-root"}
                    for name in ("electricity.csv", "metadata.csv", "weather.csv")
                },
            }
        ),
        encoding="utf-8",
    )
    return raw


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _trust_fixture(monkeypatch: pytest.MonkeyPatch, raw: Path) -> None:
    import public_mtts_generator.v2.static.datasets.bdg2 as module

    monkeypatch.setattr(
        module,
        "BDG2_RAW_SHA256",
        {name: _sha256(raw / name) for name in module.SOURCE_FILES.values()},
    )
    monkeypatch.setattr(
        module,
        "BDG2_ARCHIVE_SHA256",
        _sha256(raw.parent / "building-data-genome-project-2.zip"),
    )


@pytest.fixture()
def bdg2_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    raw = _write_bdg2_fixture(tmp_path / "bdg2")
    _trust_fixture(monkeypatch, raw)
    return raw


def test_bdg2_adapter_materializes_full_wide_site_context(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )

    adapter = BDG2Adapter(bdg2_source)
    context = next(
        item
        for item in adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)
        if item["site_id"] == "Fox" and item["start"] == "2017-06-26"
    )
    bundle = adapter.materialize(
        BDG2_LOAD_SHAPE_DIVERGENCE, context, tmp_path / "bundle"
    )

    assert tuple(bundle.table_roles) == ("electricity", "metadata", "weather")
    scoped_electricity = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["electricity"]
    )
    raw_header = pd.read_csv(bdg2_source / "electricity.csv", nrows=0).columns
    assert list(scoped_electricity.columns) == list(raw_header)
    assert len(scoped_electricity) == 2016
    timestamps = pd.to_datetime(scoped_electricity["timestamp"])
    assert timestamps.min() == pd.Timestamp("2017-06-26 00:00:00")
    assert timestamps.max() == pd.Timestamp("2017-09-17 23:00:00")

    scoped_metadata = pd.read_csv(bundle.bundle_dir / bundle.table_roles["metadata"])
    assert set(scoped_metadata["building_id"]) == {
        *raw_header[1:],
        "Fox_non_electric_distractor",
        "Fox_truthy_distractor",
    }
    assert len(scoped_metadata) == 35

    scoped_weather = pd.read_csv(bundle.bundle_dir / bundle.table_roles["weather"])
    assert len(scoped_weather) == 2017
    assert scoped_weather["airTemperature"].isna().sum() == 1
    assert scoped_weather["cloudCoverage"].isna().sum() == 2
    assert set(scoped_weather["site_id"]) == {"Fox"}
    assert bundle.diagnostics["timestamp_interpretation"] == "nominal_local"
    assert bundle.diagnostics["raw_meter_count"] == 33
    assert bundle.diagnostics["cohort_prefiltered"] is False


def test_bdg2_adapter_enumerates_frozen_contexts_and_reserve(
    bdg2_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import (
        BDG2_ARCHIVE_SHA256,
        BDG2_OFFICIAL_METER_COUNT,
        BDG2_POST_SHOCK_RESERVE_CONTEXT,
        BDG2_RAW_SHA256,
        BDG2Adapter,
    )
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_POST_SHOCK_DEVIATION,
    )

    adapter = BDG2Adapter(bdg2_source)
    assert adapter.source_manifest_path == bdg2_source.parent / "source_manifest.json"
    assert BDG2_OFFICIAL_METER_COUNT == 1578
    assert len(BDG2_ARCHIVE_SHA256) == 64
    assert set(BDG2_RAW_SHA256) == {
        "electricity.csv",
        "metadata.csv",
        "weather.csv",
    }
    lag = adapter.contexts(BDG2_POST_SHOCK_DEVIATION)
    shape = adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)
    assert [(row["site_id"], row["start"]) for row in lag] == [
        ("Panther", "2016-11-14"),
        ("Panther", "2017-06-26"),
        ("Wolf", "2017-03-06"),
        ("Wolf", "2017-06-26"),
        ("Robin", "2016-11-14"),
        ("Fox", "2017-09-11"),
        ("Robin", "2017-05-08"),
    ]
    assert [(row["site_id"], row["start"]) for row in shape] == [
        ("Fox", "2017-06-26"),
        ("Peacock", "2017-10-02"),
        ("Robin", "2017-02-13"),
        ("Robin", "2017-07-10"),
        ("Panther", "2017-08-07"),
    ]
    assert BDG2_POST_SHOCK_RESERVE_CONTEXT == {
        "site_id": "Fox",
        "start": "2017-04-24",
        "end": "2017-07-17",
        "timestamp_interpretation": "nominal_local",
    }
    assert adapter.scan_contexts(BDG2_POST_SHOCK_DEVIATION) == [
        *lag,
        BDG2_POST_SHOCK_RESERVE_CONTEXT,
    ]
    assert adapter.scan_contexts(BDG2_LOAD_SHAPE_DIVERGENCE) == shape
    assert adapter.contexts(BDG2_POST_SHOCK_DEVIATION) == lag
    assert all(pd.Timestamp(row["start"]).day_name() == "Monday" for row in lag + shape)
    assert all(
        pd.Timestamp(row["end"]) - pd.Timestamp(row["start"])
        == pd.Timedelta(days=84)
        for row in lag + shape
    )


def test_bdg2_recovery_contexts_and_reserve_are_frozen(
    bdg2_source: Path,
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import (
        BDG2_RECOVERY_CONTEXTS,
        BDG2_RECOVERY_RESERVE_CONTEXT,
        BDG2Adapter,
    )
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )

    adapter = BDG2Adapter(bdg2_source)
    contexts = adapter.contexts(BDG2_WEATHER_SHOCK_RECOVERY)
    assert [(row["site_id"], row["start"]) for row in contexts] == [
        ("Panther", "2016-11-14"),
        ("Panther", "2017-08-07"),
        ("Fox", "2017-09-11"),
        ("Peacock", "2017-10-02"),
        ("Fox", "2017-04-24"),
    ]
    assert contexts == list(BDG2_RECOVERY_CONTEXTS)
    assert BDG2_RECOVERY_RESERVE_CONTEXT == {
        "site_id": "Panther",
        "start": "2017-06-26",
        "end": "2017-09-18",
        "timestamp_interpretation": "nominal_local",
    }
    scanned = adapter.scan_contexts(BDG2_WEATHER_SHOCK_RECOVERY)
    assert scanned == [*contexts, BDG2_RECOVERY_RESERVE_CONTEXT]
    assert all(
        pd.Timestamp(row["start"]).day_name() == "Monday" for row in scanned
    )
    assert all(
        pd.Timestamp(row["end"]) - pd.Timestamp(row["start"])
        == pd.Timedelta(days=84)
        for row in scanned
    )

    fox_context = next(
        row
        for row in contexts
        if row["site_id"] == "Fox" and row["start"] == "2017-09-11"
    )
    bundle = adapter.materialize(
        BDG2_WEATHER_SHOCK_RECOVERY,
        fox_context,
        tmp_path / "recovery-bundle",
    )
    assert bundle.context == fox_context
    assert tuple(bundle.table_roles) == ("electricity", "metadata", "weather")


def test_bdg2_official_source_hash_constants_are_frozen() -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import (
        BDG2_ARCHIVE_SHA256,
        BDG2_RAW_SHA256,
    )

    assert BDG2_ARCHIVE_SHA256 == (
        "f7609f5d3589b8275c6dc335747777f31511fdc5f647038fabe8a6676d9347c6"
    )
    assert BDG2_RAW_SHA256 == {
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


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        ("missing_electric_metadata", "exact bijection"),
        ("duplicate_metadata", "unique"),
        ("bad_sqm", "positive finite sqm"),
        ("mixed_timezone", "single timezone"),
        ("missing_electric_hour", "exactly 2016 hourly timestamps"),
    ],
)
def test_bdg2_adapter_rejects_invalid_source_shape(
    bdg2_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutator: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )

    metadata_path = bdg2_source / "metadata.csv"
    electricity_path = bdg2_source / "electricity.csv"
    if mutator == "missing_electric_metadata":
        frame = pd.read_csv(metadata_path)
        frame = frame[frame["building_id"].ne("Fox_meter_00")]
        frame.to_csv(metadata_path, index=False)
    elif mutator == "duplicate_metadata":
        frame = pd.read_csv(metadata_path)
        frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)
        frame.to_csv(metadata_path, index=False)
    elif mutator == "bad_sqm":
        frame = pd.read_csv(metadata_path)
        frame.loc[frame["building_id"].eq("Fox_meter_00"), "sqm"] = 0
        frame.to_csv(metadata_path, index=False)
    elif mutator == "mixed_timezone":
        frame = pd.read_csv(metadata_path)
        frame.loc[frame["building_id"].eq("Fox_meter_00"), "timezone"] = "UTC"
        frame.to_csv(metadata_path, index=False)
    elif mutator == "missing_electric_hour":
        frame = pd.read_csv(electricity_path)
        frame = frame.loc[frame["timestamp"].ne("2017-06-26 00:00:00")]
        frame.to_csv(electricity_path, index=False)
    else:  # pragma: no cover
        raise AssertionError(mutator)
    _trust_fixture(monkeypatch, bdg2_source)

    adapter = BDG2Adapter(bdg2_source)
    context = adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)[0]
    with pytest.raises(ValueError, match=message):
        adapter.materialize(
            BDG2_LOAD_SHAPE_DIVERGENCE,
            context,
            tmp_path / f"bundle-{mutator}",
        )


def test_bdg2_hash_trust_is_frozen_and_cached(
    bdg2_source: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter

    adapter = BDG2Adapter(bdg2_source)
    first = adapter.source_hashes()
    assert first == adapter.source_hashes()
    path = bdg2_source / "weather.csv"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    # This instance has completed its one-time validation.
    assert adapter.source_hashes() == first
    # Updating the mutable manifest cannot make a new instance trust tampered bytes.
    manifest_path = bdg2_source.parent / "source_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["selected_raw_files"]["weather.csv"]["sha256"] = _sha256(path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="source hash mismatch: weather.csv"):
        BDG2Adapter(bdg2_source).source_hashes()


def test_bdg2_adapter_rejects_interpolation_request(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )

    adapter = BDG2Adapter(bdg2_source)
    context = {
        **adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)[0],
        "interpolation": "linear",
    }
    with pytest.raises(ValueError, match="interpolation is forbidden"):
        adapter.materialize(BDG2_LOAD_SHAPE_DIVERGENCE, context, tmp_path / "bundle")


def test_ndjson_fixed12_v1_bytes_and_digest_are_frozen() -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import ndjson_fixed12_v1

    rows = [
        {
            "week_a_start": "2017-07-31",
            "week_b_start": "2017-09-04",
            "primaryspaceusage": "Public services",
            "temperature_diff": 0.5,
            "site_tv": 0.010000000001,
            "group_tv": 0.046745100697,
            "group_sqm_share": 0.125,
            "group_meter_count": 3,
        },
        {
            "week_a_start": "2017-06-26",
            "week_b_start": "2017-07-03",
            "primaryspaceusage": "Office",
            "temperature_diff": 1.0,
            "site_tv": 0.02,
            "group_tv": 0.035,
            "group_sqm_share": 0.25,
            "group_meter_count": 7,
        },
    ]
    payload, digest = ndjson_fixed12_v1(rows)
    expected = (
        b'{"excess_tv":"0.015000000000","group_meter_count":7,'
        b'"group_sqm_share":"0.250000000000","group_tv":"0.035000000000",'
        b'"primaryspaceusage":"Office","site_tv":"0.020000000000",'
        b'"temperature_diff":"1.000000000000","week_a_start":"2017-06-26",'
        b'"week_b_start":"2017-07-03"}\n'
        b'{"excess_tv":"0.036745100696","group_meter_count":3,'
        b'"group_sqm_share":"0.125000000000","group_tv":"0.046745100697",'
        b'"primaryspaceusage":"Public services","site_tv":"0.010000000001",'
        b'"temperature_diff":"0.500000000000","week_a_start":"2017-07-31",'
        b'"week_b_start":"2017-09-04"}'
    )
    assert payload == expected
    assert digest == "f41925292c7170d8a3cae455f341b307d9b277432ac138a7a04a79e26a5c41b0"
    assert not payload.endswith(b"\n")


def test_ndjson_fixed12_v1_rejects_extra_missing_and_nonfinite_fields() -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import ndjson_fixed12_v1

    valid = {
        "week_a_start": "2017-01-02",
        "week_b_start": "2017-01-09",
        "primaryspaceusage": "Office",
        "temperature_diff": 0.5,
        "site_tv": 0.02,
        "group_tv": 0.04,
        "group_sqm_share": 0.25,
        "group_meter_count": 3,
    }
    with pytest.raises(ValueError, match="exact input fields"):
        ndjson_fixed12_v1([{**valid, "unexpected": 1}])
    missing = dict(valid)
    missing.pop("site_tv")
    with pytest.raises(ValueError, match="exact input fields"):
        ndjson_fixed12_v1([missing])
    with pytest.raises(ValueError, match="finite"):
        ndjson_fixed12_v1([{**valid, "group_tv": float("nan")}])


def test_bdg2_post_shock_metadata_and_question_contract(
    bdg2_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_POST_SHOCK_METADATA,
        bdg2_question,
        register_bdg2,
    )
    from public_mtts_generator.v2.static.registry import (
        DATASET_REGISTRY,
        OPERATOR_REGISTRY,
    )

    assert BDG2_POST_SHOCK_METADATA.required_table_roles == (
        "electricity",
        "metadata",
        "weather",
    )
    assert BDG2_POST_SHOCK_METADATA.output_schema == {
        "type": "object",
        "required": [
            "building_id",
            "shock_date",
            "lag_hours",
            "load_deviation_ratio",
        ],
        "properties": {
            "building_id": {"type": "string"},
            "shock_date": {"type": "string"},
            "lag_hours": {"type": "integer"},
            "load_deviation_ratio": {"type": "number"},
        },
        "additionalProperties": False,
    }
    assert BDG2_POST_SHOCK_METADATA.difficulty_policy.minimum_candidate_count == 54
    context = BDG2Adapter(bdg2_source).contexts(BDG2_POST_SHOCK_DEVIATION)[0]
    question = bdg2_question(BDG2_POST_SHOCK_DEVIATION, context)
    assert "nominal-local" in question
    assert "t-7, t-14, t-21, and t-28" in question
    assert "lag_hours in {0,24,48}" in question
    assert "at least 1996/2016 finite values" in question
    assert "exact_zero_count / finite_count <= 0.01" in question
    assert "identical finite run shorter than 168 hours" in question
    assert "at least 90%" in question
    assert "24/24 non-null and at least 23/24 positive" in question
    assert "96/96 non-null and at least 92/96 positive" in question
    assert "at least 50% of the 84-day reference median" in question
    assert "stddev_pop / mean <= 0.25" in question
    assert "max(10, ceil(0.5 * cohort_size))" in question
    assert "ceil(0.6 * 3 * cohort_size)" in question
    assert "winner margin of at least 0.01" in question
    assert (
        "previous_seven_mean = round(mean(the previous seven daily means), 12)"
        in question
    )
    assert (
        "shock_score = round(abs(shock_day_daily_mean - previous_seven_mean), 12)"
        in question
    )
    assert "Rank shock_score DESC, shock_date ASC" in question
    assert "to 12 decimals before gates and ranking" in question
    assert "absolute load_deviation_ratio DESC" in question
    assert "does not establish a causal response" in question
    assert "Return only one JSON object" in question

    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    adapter = BDG2Adapter(bdg2_source)
    register_bdg2(adapter)
    assert DATASET_REGISTRY == {"bdg2": adapter}
    assert OPERATOR_REGISTRY[BDG2_POST_SHOCK_DEVIATION] is BDG2_POST_SHOCK_METADATA


def test_bdg2_recovery_metadata_question_and_registration(
    bdg2_source: Path,
) -> None:
    from public_mtts_generator.v2.static.contracts import DifficultyPolicy
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_LOAD_SHAPE_METADATA,
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_POST_SHOCK_METADATA,
        BDG2_RECOVERY_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY,
        bdg2_question,
        register_bdg2,
    )
    from public_mtts_generator.v2.static.registry import (
        DATASET_REGISTRY,
        OPERATOR_REGISTRY,
    )

    assert BDG2_WEATHER_SHOCK_RECOVERY == (
        "bdg2_weather_shock_recovery_cascade"
    )
    assert BDG2_RECOVERY_METADATA.family == BDG2_WEATHER_SHOCK_RECOVERY
    assert BDG2_RECOVERY_METADATA.required_table_roles == (
        "electricity",
        "metadata",
        "weather",
    )
    assert BDG2_RECOVERY_METADATA.join_edges == BDG2_POST_SHOCK_METADATA.join_edges
    assert BDG2_RECOVERY_METADATA.temporal_axes == BDG2_POST_SHOCK_METADATA.temporal_axes
    assert BDG2_RECOVERY_METADATA.operator_dag == (
        "read_source_shaped_tables",
        "derive_fixed_quality_cohort",
        "construct_complete_daily_weather",
        "select_robust_weather_shock",
        "construct_eight_day_building_trajectories",
        "join_four_pre_shock_same_weekday_baselines",
        "apply_daily_quality_reference_and_cv_gates",
        "derive_acute_impact_groups",
        "rank_stage1_impact_group",
        "detect_sustained_half_recovery_in_selected_group",
        "rank_stage2_recovery_burden",
        "emit_compact_answer",
    )
    assert BDG2_RECOVERY_METADATA.checkpoint_names == (
        "raw_meter_count",
        "cohort_size",
        "meter_retention",
        "sqm_retention",
        "cohort_exclusion_counts",
        "weather_candidate_count",
        "shock_score",
        "shock_tie_count",
        "valid_trajectory_count",
        "trajectory_exclusion_counts",
        "supported_group_count",
        "impact_group_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_margin",
        "selected_group_recovery_count",
        "recovery_exclusion_counts",
        "candidate_count",
        "winner_margin",
        "candidate_relation_sha256",
    )
    assert BDG2_RECOVERY_METADATA.output_schema == {
        "type": "object",
        "required": [
            "shock_date",
            "primaryspaceusage",
            "building_id",
            "recovery_lag_days",
            "recovery_burden",
        ],
        "properties": {
            "shock_date": {"type": "string"},
            "primaryspaceusage": {"type": "string"},
            "building_id": {"type": "string"},
            "recovery_lag_days": {"type": "integer"},
            "recovery_burden": {"type": "number"},
        },
        "additionalProperties": False,
    }
    assert BDG2_RECOVERY_METADATA.difficulty_policy == DifficultyPolicy(
        20, 0.02, 30, 8
    )
    assert BDG2_RECOVERY_METADATA.date_shift_days == 364

    context = BDG2Adapter(bdg2_source).contexts(BDG2_WEATHER_SHOCK_RECOVERY)[0]
    question = bdg2_question(BDG2_WEATHER_SHOCK_RECOVERY, context)
    assert "shock_date in [start+35 days, end-9 days]" in question
    assert "previous-seven-day weather median" in question
    assert "response days 1..8" in question
    assert "t-14, t-21, t-28, and t-35" in question
    assert "pass all eight response days" in question
    assert "No interpolation or partial trajectory" in question
    assert (
        "group_impact_score DESC, impacted_count DESC, primaryspaceusage ASC"
        in question
    )
    assert (
        "Among impacted buildings in the frozen Stage-1 winning group, use "
        "the building-specific recovery_threshold = 0.5 * acute_ratio"
        in question
    )
    assert "earliest k in {3,4,5,6,7}" in question
    assert "both day k and day k+1" in question
    assert (
        "Retain impacted buildings without such a sustained recovery in the "
        "full relation, but exclude them from final ranking" in question
    )
    assert (
        "recovery_lag_days DESC, recovery_burden DESC, acute_ratio DESC, "
        "building_id ASC" in question
    )
    assert "Return only one JSON object" in question

    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    adapter = BDG2Adapter(bdg2_source)
    register_bdg2(adapter)
    assert DATASET_REGISTRY == {"bdg2": adapter}
    assert OPERATOR_REGISTRY == {
        BDG2_POST_SHOCK_DEVIATION: BDG2_POST_SHOCK_METADATA,
        BDG2_LOAD_SHAPE_DIVERGENCE: BDG2_LOAD_SHAPE_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY: BDG2_RECOVERY_METADATA,
    }


def _materialize_lag_fixture(
    source: Path, output_dir: Path,
):
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
    )

    adapter = BDG2Adapter(source)
    context = next(
        row
        for row in adapter.contexts(BDG2_POST_SHOCK_DEVIATION)
        if row["site_id"] == "Fox" and row["start"] == "2017-09-11"
    )
    return adapter.materialize(BDG2_POST_SHOCK_DEVIATION, context, output_dir)


def _materialize_recovery_fixture(source: Path, output_dir: Path):
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )

    adapter = BDG2Adapter(source)
    context = next(
        row
        for row in adapter.contexts(BDG2_WEATHER_SHOCK_RECOVERY)
        if row["site_id"] == "Fox" and row["start"] == "2017-09-11"
    )
    return adapter.materialize(BDG2_WEATHER_SHOCK_RECOVERY, context, output_dir)


def test_bdg2_recovery_pandas_covers_full_relation_and_two_stage_rank(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_RECOVERY_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import execute_bdg2_pandas
    from public_mtts_generator.v2.static.oracles.bdg2_recovery import (
        execute_bdg2_recovery_pandas,
    )

    assert callable(execute_bdg2_recovery_pandas)
    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-pandas-bundle"
    )
    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    visible_fields = tuple(BDG2_RECOVERY_METADATA.output_schema["required"])
    assert {field: primary.full_answer[field] for field in visible_fields} == {
        "shock_date": "2017-10-21",
        "primaryspaceusage": "Office",
        "building_id": "Fox_meter_05",
        "recovery_lag_days": 7,
        "recovery_burden": 3.05,
    }
    assert primary.full_answer["stage1_winner_key"] == "Office"
    assert primary.full_answer["stage1_runner_up_key"] == "Education"
    assert primary.full_answer["selected_group_recovery_count"] == 4
    assert primary.full_answer["winner_residuals"] == {
        "residual_1": 0.6,
        "residual_2": 0.55,
        "residual_3": 0.5,
        "residual_4": 0.45,
        "residual_5": 0.4,
        "residual_6": 0.35,
        "residual_7": 0.2,
        "residual_8": 0.2,
    }
    assert primary.candidate_count == 25
    assert primary.winner_key == ("Office", "Fox_meter_05")
    assert primary.runner_up_key == ("Office", "Fox_meter_06")
    assert primary.winner_margin == 1.0
    assert primary.candidate_relation_sha256 == (
        "3087855ef7b2174ab2f335dfc7ba5655c0f321f72935f4e63cff94654a6b9cf0"
    )
    assert all(
        checkpoint in primary.full_answer
        for checkpoint in BDG2_RECOVERY_METADATA.checkpoint_names
    )


def test_bdg2_recovery_dual_oracles_agree(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.oracles.bdg2_recovery import (
        execute_bdg2_recovery_duckdb,
    )

    assert callable(execute_bdg2_recovery_duckdb)
    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-dual-bundle"
    )
    pandas_run = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    duckdb_run = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert pandas_run.full_answer == duckdb_run.full_answer
    assert pandas_run.candidate_count == duckdb_run.candidate_count
    assert pandas_run.winner_key == duckdb_run.winner_key
    assert pandas_run.runner_up_key == duckdb_run.runner_up_key
    assert pandas_run.winner_margin == duckdb_run.winner_margin
    assert (
        pandas_run.candidate_relation_sha256
        == duckdb_run.candidate_relation_sha256
    )
    assert duckdb_run.candidate_count == 25
    assert duckdb_run.full_answer["selected_group_recovery_count"] == 4


def test_bdg2_recovery_duckdb_numeric_contract_matches_python_fixed12() -> None:
    import duckdb

    from public_mtts_generator.v2.static.oracles.bdg2_recovery import (
        _install_duckdb_numeric_contract,
    )

    connection = duckdb.connect()
    try:
        _install_duckdb_numeric_contract(connection)
        values = [
            0.0932830157295,
            0.1132031434815,
            -0.1736544636095,
            7.4378291666665,
        ]
        rounded = connection.execute(
            """
            SELECT recovery_fixed12(value)
            FROM UNNEST(?) AS source(value)
            """,
            [values],
        ).fetchall()
        aggregate = connection.execute(
            """
            SELECT recovery_fixed12(FAVG(value))
            FROM UNNEST(?) AS source(value)
            """,
            [[5.998675, 8.506020833333, 10.3654875, 7.294833333333]],
        ).fetchone()[0]
    finally:
        connection.close()

    assert [row[0] for row in rounded] == [
        0.093283015729,
        0.113203143481,
        -0.173654463609,
        7.437829166666,
    ]
    assert aggregate == 8.041254166666


def test_bdg2_recovery_dual_oracles_handle_context_all_null_meter_column(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-all-null-meter-bundle"
    )
    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    electricity["Fox_meter_30"] = float("nan")
    electricity.to_csv(electricity_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.winner_key == ("Office", "Fox_meter_05")


def test_bdg2_recovery_missing_positive_reference_rejects_only_building(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-no-positive-reference-bundle"
    )
    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    electricity["Fox_meter_09"] = -electricity["Fox_meter_09"].abs()
    electricity.to_csv(electricity_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.winner_key == ("Office", "Fox_meter_05")
    assert primary.candidate_count == 24
    assert primary.full_answer["cohort_size"] == 30
    assert primary.full_answer["valid_trajectory_count"] == 26
    assert primary.full_answer["trajectory_exclusion_counts"] == {
        "response_completeness": 1,
        "response_positivity": 0,
        "baseline_completeness": 0,
        "baseline_positivity": 0,
        "baseline_median_floor": 2,
        "baseline_cv": 1,
    }
    assert primary.full_answer["selected_group_recovery_count"] == 4


def test_bdg2_recovery_dual_oracles_preserve_zero_cohort_exclusion_keys(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-zero-cohort-exclusion-bundle"
    )
    metadata_path = bundle.bundle_dir / bundle.table_roles["metadata"]
    metadata = pd.read_csv(metadata_path)
    metadata.loc[
        metadata["building_id"].eq("Fox_meter_30"), "primaryspaceusage"
    ] = "Parking"
    metadata.to_csv(metadata_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.full_answer["cohort_exclusion_counts"] == {
        "finite_count": 1,
        "zero_share": 1,
        "identical_run": 1,
        "primaryspaceusage": 0,
    }


def test_bdg2_recovery_dual_oracles_require_exact_electricity_hour_grid(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-electricity-hour-grid-bundle"
    )
    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    electricity.loc[
        electricity["timestamp"].eq("2017-09-12 00:00:00"), "timestamp"
    ] = "2017-09-11 23:00:00"
    electricity.to_csv(electricity_path, index=False)

    for execute in (execute_bdg2_pandas, execute_bdg2_duckdb):
        with pytest.raises(ValueError, match="2016|unique"):
            execute(BDG2_WEATHER_SHOCK_RECOVERY, bundle)


def test_bdg2_recovery_dual_oracles_require_exact_weather_daily_hour_grid(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-weather-hour-grid-bundle"
    )
    weather_path = bundle.bundle_dir / bundle.table_roles["weather"]
    weather = pd.read_csv(weather_path)
    weather.loc[
        weather["timestamp"].eq("2017-11-25 00:00:00"), "timestamp"
    ] = "2017-11-25 00:30:00"
    weather.to_csv(weather_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.full_answer["weather_candidate_count"] == 40


@pytest.mark.parametrize("padded_usage", ["  Office  ", "\tOffice\t"])
def test_bdg2_recovery_dual_oracles_normalize_primaryspaceusage_whitespace(
    bdg2_source: Path, tmp_path: Path, padded_usage: str
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-trimmed-usage-bundle"
    )
    metadata_path = bundle.bundle_dir / bundle.table_roles["metadata"]
    metadata = pd.read_csv(metadata_path)
    metadata.loc[
        metadata["primaryspaceusage"].eq("Office"), "primaryspaceusage"
    ] = padded_usage
    metadata.to_csv(metadata_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.full_answer["primaryspaceusage"] == "Office"


def test_bdg2_recovery_dual_oracles_reject_invalid_raw_sqm(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-invalid-sqm-bundle"
    )
    metadata_path = bundle.bundle_dir / bundle.table_roles["metadata"]
    metadata = pd.read_csv(metadata_path)
    metadata.loc[metadata["building_id"].eq("Fox_meter_09"), "sqm"] = 0.0
    metadata.to_csv(metadata_path, index=False)

    for execute in (execute_bdg2_pandas, execute_bdg2_duckdb):
        with pytest.raises(ValueError, match="sqm"):
            execute(BDG2_WEATHER_SHOCK_RECOVERY, bundle)


def test_bdg2_recovery_dual_oracles_use_first_failing_day_gate(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-first-failing-day-bundle"
    )
    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    timestamps = pd.to_datetime(electricity["timestamp"])
    electricity.loc[
        timestamps.dt.normalize().eq(pd.Timestamp("2017-10-08")),
        "Fox_meter_09",
    ] *= 2.0
    electricity.loc[
        timestamps.eq(pd.Timestamp("2017-10-23 00:00:00")),
        "Fox_meter_09",
    ] = float("nan")
    electricity.to_csv(electricity_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.full_answer["trajectory_exclusion_counts"] == {
        "response_completeness": 1,
        "response_positivity": 0,
        "baseline_completeness": 0,
        "baseline_positivity": 0,
        "baseline_median_floor": 1,
        "baseline_cv": 2,
    }


def test_bdg2_recovery_dual_oracles_use_rounded_baseline_mean_for_cv(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-rounded-baseline-mean-bundle"
    )
    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    timestamps = pd.to_datetime(electricity["timestamp"])
    electricity["Fox_meter_09"] /= 100.0
    for date in ("2017-09-17", "2017-09-24", "2017-10-01"):
        electricity.loc[
            timestamps.dt.normalize().eq(pd.Timestamp(date)),
            "Fox_meter_09",
        ] = 1.000000000005
    electricity.loc[
        timestamps.dt.normalize().eq(pd.Timestamp("2017-10-08")),
        "Fox_meter_09",
    ] = 1.674740700459
    electricity.to_csv(electricity_path, index=False)

    primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.candidate_count == 25
    assert primary.full_answer["trajectory_exclusion_counts"]["baseline_cv"] == 1


def test_bdg2_recovery_relation_hash_is_shuffle_invariant_and_loser_sensitive(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_recovery_fixture(
        bdg2_source, tmp_path / "recovery-relation-bundle"
    )
    original = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    assert_oracle_runs_match(
        original,
        execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle),
    )

    for random_state, role in enumerate(
        ("electricity", "metadata", "weather"), start=41
    ):
        path = bundle.bundle_dir / bundle.table_roles[role]
        table = pd.read_csv(path)
        table.sample(frac=1, random_state=random_state).reset_index(drop=True).to_csv(
            path, index=False
        )

    shuffled_primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    shuffled_oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    assert_oracle_runs_match(shuffled_primary, shuffled_oracle)
    assert shuffled_primary == original

    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(electricity_path)
    loser_day = pd.to_datetime(electricity["timestamp"]).dt.normalize().eq(
        pd.Timestamp("2017-10-22")
    )
    electricity.loc[loser_day, "Fox_meter_19"] *= 1.01
    electricity.to_csv(electricity_path, index=False)

    changed_primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    changed_oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    assert_oracle_runs_match(changed_primary, changed_oracle)
    assert changed_primary.winner_key == original.winner_key
    assert changed_primary.runner_up_key == original.runner_up_key
    assert changed_primary.candidate_count == original.candidate_count
    assert (
        changed_primary.candidate_relation_sha256
        != original.candidate_relation_sha256
    )


def test_bdg2_recovery_serializer_canonicalizes_signed_zero() -> None:
    from public_mtts_generator.v2.static.oracles.bdg2_recovery import (
        recovery_relation_ndjson_fixed12_v1,
    )

    row = {
        "shock_date": "2017-10-21",
        "primaryspaceusage": "Office",
        "building_id": "Fox_meter_09",
        "group_meter_count": 15,
        "group_sqm_share": 0.5,
        "impacted_count": 5,
        "group_impact_score": 0.55,
        "residual_1": 0.0,
        "residual_2": 0.0,
        "residual_3": 0.0,
        "residual_4": 0.0,
        "residual_5": 0.0,
        "residual_6": 0.0,
        "residual_7": 0.0,
        "residual_8": 0.0,
        "acute_ratio": 0.0,
        "recovery_threshold": 0.0,
        "recovery_lag_days": None,
        "recovery_burden": None,
    }
    expected = recovery_relation_ndjson_fixed12_v1([row])

    assert b'"residual_1":"0.000000000000"' in expected[0]
    for signed_zero in (-0.0, -1e-14):
        assert recovery_relation_ndjson_fixed12_v1(
            [{**row, "residual_1": signed_zero}]
        ) == expected


def test_bdg2_post_shock_pandas_covers_quality_and_temporal_gates(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_POST_SHOCK_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import execute_bdg2_pandas

    bundle = _materialize_lag_fixture(bdg2_source, tmp_path / "lag-bundle")
    primary = execute_bdg2_pandas(BDG2_POST_SHOCK_DEVIATION, bundle)

    assert primary.candidate_count == 87
    assert primary.winner_key == ("Fox_meter_00", 0)
    assert primary.runner_up_key == ("Fox_meter_00", 24)
    assert primary.winner_margin == 0.05
    assert primary.full_answer["building_id"] == "Fox_meter_00"
    assert primary.full_answer["shock_date"] == "2017-10-21"
    assert primary.full_answer["lag_hours"] == 0
    assert primary.full_answer["load_deviation_ratio"] == -0.95
    assert primary.full_answer["raw_meter_count"] == 33
    assert primary.full_answer["cohort_size"] == 30
    assert primary.full_answer["meter_retention"] == 0.909090909091
    assert primary.full_answer["sqm_retention"] == 0.909090909091
    assert primary.full_answer["shock_score"] == 20.0
    assert primary.full_answer["shock_tie_count"] == 2
    assert primary.full_answer["lag_support"] == {"0": 29, "24": 29, "48": 29}
    assert primary.full_answer["cohort_exclusion_counts"] == {
        "finite_count": 1,
        "zero_share": 1,
        "identical_run": 1,
        "primaryspaceusage": 1,
    }
    assert primary.full_answer["candidate_exclusion_counts"] == {
        "post_completeness": 1,
        "baseline_completeness": 0,
        "baseline_median_floor": 1,
        "baseline_cv": 1,
    }
    assert len(primary.candidate_relation_sha256) == 64
    assert all(
        checkpoint in primary.full_answer
        for checkpoint in BDG2_POST_SHOCK_METADATA.checkpoint_names
    )


def test_bdg2_post_shock_dual_oracles_agree(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_lag_fixture(bdg2_source, tmp_path / "dual-bundle")
    primary = execute_bdg2_pandas(BDG2_POST_SHOCK_DEVIATION, bundle)
    oracle = execute_bdg2_duckdb(BDG2_POST_SHOCK_DEVIATION, bundle)
    assert_oracle_runs_match(primary, oracle)


def test_bdg2_post_shock_rejects_retention_below_ninety_percent(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )

    bundle = _materialize_lag_fixture(bdg2_source, tmp_path / "retention-bundle")
    path = bundle.bundle_dir / bundle.table_roles["electricity"]
    electricity = pd.read_csv(path)
    electricity["Fox_meter_05"] = float("nan")
    electricity.to_csv(path, index=False)
    for execute in (execute_bdg2_pandas, execute_bdg2_duckdb):
        with pytest.raises(ValueError, match="retention below 0.9"):
            execute(BDG2_POST_SHOCK_DEVIATION, bundle)


def test_bdg2_post_shock_relation_hash_is_shuffle_invariant_and_loser_sensitive(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_POST_SHOCK_DEVIATION,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_lag_fixture(bdg2_source, tmp_path / "hash-bundle")
    original = execute_bdg2_pandas(BDG2_POST_SHOCK_DEVIATION, bundle)

    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    weather_path = bundle.bundle_dir / bundle.table_roles["weather"]
    electricity = pd.read_csv(electricity_path).sample(frac=1, random_state=7)
    weather = pd.read_csv(weather_path).sample(frac=1, random_state=11)
    electricity.to_csv(electricity_path, index=False)
    weather.to_csv(weather_path, index=False)
    shuffled_primary = execute_bdg2_pandas(BDG2_POST_SHOCK_DEVIATION, bundle)
    shuffled_oracle = execute_bdg2_duckdb(BDG2_POST_SHOCK_DEVIATION, bundle)
    assert_oracle_runs_match(shuffled_primary, shuffled_oracle)
    assert shuffled_primary == original

    electricity = pd.read_csv(electricity_path)
    timestamps = pd.to_datetime(electricity["timestamp"])
    loser_day = timestamps.dt.normalize().eq("2017-10-24")
    electricity.loc[loser_day, "Fox_meter_05"] *= 1.01
    electricity.to_csv(electricity_path, index=False)
    changed_primary = execute_bdg2_pandas(BDG2_POST_SHOCK_DEVIATION, bundle)
    changed_oracle = execute_bdg2_duckdb(BDG2_POST_SHOCK_DEVIATION, bundle)
    assert_oracle_runs_match(changed_primary, changed_oracle)
    assert changed_primary.winner_key == original.winner_key
    assert changed_primary.candidate_relation_sha256 != original.candidate_relation_sha256


def test_bdg2_lag_hash_guard_grid_covers_observed_noise_not_real_change() -> None:
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        _answer_numeric,
        _lag_relation_sha256,
    )

    row = {
        "building_id": "Fox_meter_01",
        "lag_hours": 24,
        "post_shock_date": "2017-10-23",
        "post_shock_mean": 123.456789012345,
        "post_positive_count": 24,
        "baseline_mean": 100.123456789012,
        "baseline_positive_count": 96,
        "baseline_cv": 0.123456789012,
        "reference_median": 99.123456789012,
        "load_deviation_ratio": 0.123456789012,
    }
    sub_guard_noise = {
        **row,
        "baseline_mean": row["baseline_mean"] + 4e-12,
        "load_deviation_ratio": row["load_deviation_ratio"] + 4e-12,
    }
    meaningful_change = {
        **row,
        "load_deviation_ratio": row["load_deviation_ratio"] + 2e-9,
    }

    assert _lag_relation_sha256([row]) == _lag_relation_sha256([sub_guard_noise])
    assert _lag_relation_sha256([row]) != _lag_relation_sha256([meaningful_change])
    assert _answer_numeric(0.537302709342) == _answer_numeric(0.537302709343)


def _materialize_shape_fixture(source: Path, output_dir: Path):
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )

    adapter = BDG2Adapter(source)
    context = next(
        row
        for row in adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)
        if row["site_id"] == "Fox" and row["start"] == "2017-06-26"
    )
    return adapter.materialize(BDG2_LOAD_SHAPE_DIVERGENCE, context, output_dir)


def test_bdg2_load_shape_pandas_covers_week_pair_group_and_rank_gates(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_LOAD_SHAPE_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import execute_bdg2_pandas

    bundle = _materialize_shape_fixture(bdg2_source, tmp_path / "shape-bundle")
    primary = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)

    assert primary.winner_key == (
        "2017-07-10",
        "2017-09-04",
        "Education",
    )
    assert primary.runner_up_key == (
        "2017-07-10",
        "2017-08-28",
        "Education",
    )
    assert primary.winner_margin == 0.046153846154
    assert primary.candidate_count == 53
    assert primary.full_answer["site_id"] == "Fox"
    assert primary.full_answer["week_a_start"] == "2017-07-10"
    assert primary.full_answer["week_b_start"] == "2017-09-04"
    assert primary.full_answer["primaryspaceusage"] == "Education"
    assert primary.full_answer["excess_tv"] == 0.403846153846
    assert primary.full_answer["raw_meter_count"] == 33
    assert primary.full_answer["cohort_size"] == 30
    assert primary.full_answer["valid_week_count"] == 10
    assert primary.full_answer["week_exclusion_counts"] == {
        "meter_completeness": 1,
        "nonpositive_weekly_total": 0,
        "weather_completeness": 1,
    }
    assert primary.full_answer["supported_group_count"] == 2
    assert primary.full_answer["temperature_matched_pair_count"] == 36
    assert primary.full_answer["shape_exclusion_counts"] == {
        "site_tv": 16,
        "group_tv": 1,
        "excess_tv": 2,
    }
    assert primary.candidate_relation_sha256 == (
        "e19a10315f12e50dbf92cf24211efbdfcfc4b4fd86c40ce542f4eb1c8add38cc"
    )
    assert all(
        checkpoint in primary.full_answer
        for checkpoint in BDG2_LOAD_SHAPE_METADATA.checkpoint_names
    )


def test_bdg2_load_shape_dual_oracles_agree(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_shape_fixture(bdg2_source, tmp_path / "shape-dual-bundle")
    primary = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    oracle = execute_bdg2_duckdb(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    assert_oracle_runs_match(primary, oracle)


def test_bdg2_load_shape_hash_is_shuffle_invariant_and_loser_sensitive(
    bdg2_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    bundle = _materialize_shape_fixture(bdg2_source, tmp_path / "shape-hash-bundle")
    original = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    assert_oracle_runs_match(
        original,
        execute_bdg2_duckdb(BDG2_LOAD_SHAPE_DIVERGENCE, bundle),
    )

    electricity_path = bundle.bundle_dir / bundle.table_roles["electricity"]
    weather_path = bundle.bundle_dir / bundle.table_roles["weather"]
    electricity = pd.read_csv(electricity_path).sample(frac=1, random_state=19)
    weather = pd.read_csv(weather_path).sample(frac=1, random_state=23)
    electricity.to_csv(electricity_path, index=False)
    weather.to_csv(weather_path, index=False)
    shuffled = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    shuffled_duckdb = execute_bdg2_duckdb(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    assert_oracle_runs_match(shuffled, shuffled_duckdb)
    assert shuffled == original

    electricity = pd.read_csv(electricity_path)
    timestamps = pd.to_datetime(electricity["timestamp"])
    losing_hour = timestamps.eq(pd.Timestamp("2017-07-17 00:00:00"))
    electricity.loc[losing_hour, "Fox_meter_00"] += 1.0
    electricity.to_csv(electricity_path, index=False)
    changed = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    changed_duckdb = execute_bdg2_duckdb(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    assert_oracle_runs_match(changed, changed_duckdb)
    assert changed.winner_key == original.winner_key
    assert changed.candidate_relation_sha256 != original.candidate_relation_sha256


def test_bdg2_load_shape_metadata_question_and_registration(
    bdg2_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_LOAD_SHAPE_METADATA,
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_POST_SHOCK_METADATA,
        BDG2_RECOVERY_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY,
        bdg2_question,
        register_bdg2,
    )
    from public_mtts_generator.v2.static.registry import (
        DATASET_REGISTRY,
        OPERATOR_REGISTRY,
    )

    assert BDG2_LOAD_SHAPE_DIVERGENCE == (
        "bdg2_temperature_matched_load_shape_divergence"
    )
    assert BDG2_LOAD_SHAPE_METADATA.family == BDG2_LOAD_SHAPE_DIVERGENCE
    assert BDG2_LOAD_SHAPE_METADATA.required_table_roles == (
        "electricity",
        "metadata",
        "weather",
    )
    assert BDG2_LOAD_SHAPE_METADATA.output_schema == {
        "type": "object",
        "required": [
            "site_id",
            "week_a_start",
            "week_b_start",
            "primaryspaceusage",
            "excess_tv",
        ],
        "properties": {
            "site_id": {"type": "string"},
            "week_a_start": {"type": "string"},
            "week_b_start": {"type": "string"},
            "primaryspaceusage": {"type": "string"},
            "excess_tv": {"type": "number"},
        },
        "additionalProperties": False,
    }
    assert BDG2_LOAD_SHAPE_METADATA.difficulty_policy.minimum_candidate_count == 10
    assert BDG2_LOAD_SHAPE_METADATA.difficulty_policy.minimum_winner_margin == 0.001
    context = BDG2Adapter(bdg2_source).contexts(BDG2_LOAD_SHAPE_DIVERGENCE)[0]
    question = bdg2_question(BDG2_LOAD_SHAPE_DIVERGENCE, context)
    assert "twelve non-overlapping seven-day weeks" in question
    assert "168/168 finite" in question
    assert "at least three meters and 5%" in question
    assert "temperature_diff <= 1" in question
    assert (
        "temperature_diff = round(abs(raw week_a temperature mean - raw week_b "
        "temperature mean), 12)" in question
    )
    assert "site_tv <= 0.15" in question
    assert "group_tv >= 0.03" in question
    assert "excess_tv >= 0.015" in question
    assert "excess_tv DESC, group_tv DESC" in question
    assert "Return only one JSON object" in question

    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    adapter = BDG2Adapter(bdg2_source)
    register_bdg2(adapter)
    assert DATASET_REGISTRY == {"bdg2": adapter}
    assert OPERATOR_REGISTRY == {
        BDG2_POST_SHOCK_DEVIATION: BDG2_POST_SHOCK_METADATA,
        BDG2_LOAD_SHAPE_DIVERGENCE: BDG2_LOAD_SHAPE_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY: BDG2_RECOVERY_METADATA,
    }


@pytest.mark.skipif(
    not os.environ.get("BDG2_REAL_DATA_ROOT"),
    reason="set BDG2_REAL_DATA_ROOT for the frozen real-data golden regression",
)
def test_bdg2_real_fox_load_shape_golden_hash(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_LOAD_SHAPE_DIVERGENCE,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    adapter = BDG2Adapter(Path(os.environ["BDG2_REAL_DATA_ROOT"]))
    context = next(
        row
        for row in adapter.contexts(BDG2_LOAD_SHAPE_DIVERGENCE)
        if row["site_id"] == "Fox" and row["start"] == "2017-06-26"
    )
    bundle = adapter.materialize(
        BDG2_LOAD_SHAPE_DIVERGENCE,
        context,
        tmp_path / "real-fox-shape",
    )
    primary = execute_bdg2_pandas(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)
    oracle = execute_bdg2_duckdb(BDG2_LOAD_SHAPE_DIVERGENCE, bundle)

    assert_oracle_runs_match(primary, oracle)
    assert primary.candidate_count == 15
    assert primary.winner_key == (
        "2017-07-31",
        "2017-09-04",
        "Public services",
    )
    assert primary.candidate_relation_sha256 == (
        "3dc056c607faf02e944dc5aa9237f52357bb4eb5687f09c2cb3c42952921f0b2"
    )


@pytest.mark.skipif(
    not os.environ.get("BDG2_REAL_DATA_ROOT"),
    reason="set BDG2_REAL_DATA_ROOT for the frozen real-data golden regression",
)
def test_bdg2_real_recovery_calibrated_contexts(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.datasets.bdg2 import BDG2Adapter
    from public_mtts_generator.v2.static.operators.bdg2 import (
        BDG2_RECOVERY_METADATA,
        BDG2_WEATHER_SHOCK_RECOVERY,
    )
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    expected = [
        {
            "context": ("Panther", "2016-11-14"),
            "visible_answer": {
                "shock_date": "2017-01-08",
                "primaryspaceusage": "Lodging/residential",
                "building_id": "Panther_lodging_Awilda",
                "recovery_lag_days": 5,
                "recovery_burden": 2.297628451582,
            },
            "candidate_count": 60,
            "impact_group_count": 3,
            "selected_group_recovery_count": 13,
            "stage1_winner_key": "Lodging/residential",
            "stage1_runner_up_key": "Education",
            "stage1_margin": 0.091251676563,
            "winner_key": (
                "Lodging/residential",
                "Panther_lodging_Awilda",
            ),
            "runner_up_key": (
                "Lodging/residential",
                "Panther_lodging_Fausto",
            ),
            "winner_margin": 1.0,
            "candidate_relation_sha256": (
                "2ee998dab9e2aa91759e68b095ea192457d8cb71a6a026756de75a88995f5fc5"
            ),
        },
        {
            "context": ("Panther", "2017-08-07"),
            "visible_answer": {
                "shock_date": "2017-10-18",
                "primaryspaceusage": "Entertainment/public assembly",
                "building_id": "Panther_assembly_Pamella",
                "recovery_lag_days": 5,
                "recovery_burden": 0.452787817126,
            },
            "candidate_count": 77,
            "impact_group_count": 4,
            "selected_group_recovery_count": 2,
            "stage1_winner_key": "Entertainment/public assembly",
            "stage1_runner_up_key": "Education",
            "stage1_margin": 0.018891602331,
            "winner_key": (
                "Entertainment/public assembly",
                "Panther_assembly_Pamella",
            ),
            "runner_up_key": (
                "Entertainment/public assembly",
                "Panther_assembly_Gwyneth",
            ),
            "winner_margin": 1.0,
            "candidate_relation_sha256": (
                "7a358b43b72a67938e8500f3b583e4fdf9e03572307bf348d26f17f02f760643"
            ),
        },
        {
            "context": ("Fox", "2017-09-11"),
            "visible_answer": {
                "shock_date": "2017-10-21",
                "primaryspaceusage": "Entertainment/public assembly",
                "building_id": "Fox_assembly_Cindy",
                "recovery_lag_days": 7,
                "recovery_burden": 1.150095902552,
            },
            "candidate_count": 93,
            "impact_group_count": 3,
            "selected_group_recovery_count": 9,
            "stage1_winner_key": "Entertainment/public assembly",
            "stage1_runner_up_key": "Education",
            "stage1_margin": 0.059563787812,
            "winner_key": (
                "Entertainment/public assembly",
                "Fox_assembly_Cindy",
            ),
            "runner_up_key": (
                "Entertainment/public assembly",
                "Fox_assembly_Audrey",
            ),
            "winner_margin": 2.0,
            "candidate_relation_sha256": (
                "1871c33ae1f65872643e98867fff75b1485dc86fbd7e34a1061196462d86a5f2"
            ),
        },
        {
            "context": ("Peacock", "2017-10-02"),
            "visible_answer": {
                "shock_date": "2017-11-11",
                "primaryspaceusage": "Office",
                "building_id": "Peacock_office_Burl",
                "recovery_lag_days": 5,
                "recovery_burden": 0.884106052841,
            },
            "candidate_count": 38,
            "impact_group_count": 4,
            "selected_group_recovery_count": 5,
            "stage1_winner_key": "Office",
            "stage1_runner_up_key": "Lodging/residential",
            "stage1_margin": 0.047630324342,
            "winner_key": ("Office", "Peacock_office_Burl"),
            "runner_up_key": ("Office", "Peacock_office_Effie"),
            "winner_margin": 2.0,
            "candidate_relation_sha256": (
                "1faa624d27430d24f7886802a8e92df35a384dd00a13aa00338d9ea14bfd7b28"
            ),
        },
        {
            "context": ("Fox", "2017-04-24"),
            "visible_answer": {
                "shock_date": "2017-06-20",
                "primaryspaceusage": "Entertainment/public assembly",
                "building_id": "Fox_assembly_Johnnie",
                "recovery_lag_days": 7,
                "recovery_burden": 0.564116862163,
            },
            "candidate_count": 100,
            "impact_group_count": 5,
            "selected_group_recovery_count": 2,
            "stage1_winner_key": "Entertainment/public assembly",
            "stage1_runner_up_key": "Office",
            "stage1_margin": 0.063117883314,
            "winner_key": (
                "Entertainment/public assembly",
                "Fox_assembly_Johnnie",
            ),
            "runner_up_key": (
                "Entertainment/public assembly",
                "Fox_assembly_Sheldon",
            ),
            "winner_margin": 2.0,
            "candidate_relation_sha256": (
                "b29ae32a717f401a1c1884f22c63dad8d6e12c2d836d12c3d92044877c9fe538"
            ),
        },
    ]

    adapter = BDG2Adapter(Path(os.environ["BDG2_REAL_DATA_ROOT"]))
    contexts = adapter.contexts(BDG2_WEATHER_SHOCK_RECOVERY)
    assert [
        (context["site_id"], context["start"]) for context in contexts
    ] == [row["context"] for row in expected]
    visible_fields = tuple(BDG2_RECOVERY_METADATA.output_schema["required"])
    for index, (context, expected_row) in enumerate(
        zip(contexts, expected, strict=True)
    ):
        bundle = adapter.materialize(
            BDG2_WEATHER_SHOCK_RECOVERY,
            context,
            tmp_path / f"real-recovery-{index}",
        )
        primary = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
        oracle = execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle)

        assert_oracle_runs_match(primary, oracle)
        assert {
            "context": (context["site_id"], context["start"]),
            "visible_answer": {
                field: primary.full_answer[field] for field in visible_fields
            },
            "candidate_count": primary.candidate_count,
            "impact_group_count": primary.full_answer["impact_group_count"],
            "selected_group_recovery_count": primary.full_answer[
                "selected_group_recovery_count"
            ],
            "stage1_winner_key": primary.full_answer["stage1_winner_key"],
            "stage1_runner_up_key": primary.full_answer["stage1_runner_up_key"],
            "stage1_margin": primary.full_answer["stage1_margin"],
            "winner_key": primary.winner_key,
            "runner_up_key": primary.runner_up_key,
            "winner_margin": primary.winner_margin,
            "candidate_relation_sha256": primary.candidate_relation_sha256,
        } == expected_row
