from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest


def _write_bdg2_fixture(root: Path) -> Path:
    raw = root / "raw"
    raw.mkdir(parents=True)
    timestamps = pd.date_range("2017-06-26", periods=2016, freq="h")
    meter_ids = [f"Fox_meter_{index:02d}" for index in range(30)]
    electricity = pd.DataFrame({"timestamp": timestamps})
    for index, meter_id in enumerate(meter_ids):
        electricity[meter_id] = 100.0 + index + timestamps.hour / 100.0
    electricity.to_csv(raw / "electricity.csv", index=False)

    metadata = pd.DataFrame(
        [
            {
                "building_id": meter_id,
                "site_id": "Fox",
                "primaryspaceusage": "Office" if index < 15 else "Education",
                "sqm": 100.0 + index,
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
                "building_id": "Wolf_non_electric_distractor",
                "site_id": "Wolf",
                "primaryspaceusage": "Parking",
                "sqm": 50.0,
                "timezone": "Europe/Dublin",
                "electricity": "No",
            },
        ]
    )
    metadata.to_csv(raw / "metadata.csv", index=False)

    weather = pd.DataFrame(
        {
            "timestamp": timestamps,
            "site_id": "Fox",
            "airTemperature": 10.0,
            "cloudCoverage": 1.0,
        }
    )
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
    }
    assert len(scoped_metadata) == 31

    scoped_weather = pd.read_csv(bundle.bundle_dir / bundle.table_roles["weather"])
    assert len(scoped_weather) == 2017
    assert scoped_weather["airTemperature"].isna().sum() == 1
    assert scoped_weather["cloudCoverage"].isna().sum() == 2
    assert set(scoped_weather["site_id"]) == {"Fox"}
    assert bundle.diagnostics["timestamp_interpretation"] == "nominal_local"
    assert bundle.diagnostics["raw_meter_count"] == 30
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
    assert all(pd.Timestamp(row["start"]).day_name() == "Monday" for row in lag + shape)
    assert all(
        pd.Timestamp(row["end"]) - pd.Timestamp(row["start"])
        == pd.Timedelta(days=84)
        for row in lag + shape
    )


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
        frame = frame.iloc[:-1]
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
