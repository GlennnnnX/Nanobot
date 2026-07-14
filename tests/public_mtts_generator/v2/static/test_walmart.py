from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import replace
from datetime import date, timedelta
from decimal import getcontext, localcontext
from pathlib import Path

import pandas as pd
import pytest


WALMART_FAMILY = "walmart_markdown_delayed_rebound_cascade"

WALMART_REAL_COMPONENT_SHA256 = {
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
WALMART_REAL_RAW_SHA256 = {
    "train.csv": ("65834f65a2ddccc85d8f4bf6544f73625be553f8ca5f8fdee976b9d0c900e95d"),
    "features.csv": (
        "56f4892cbfcd018afcb8703f8885bd520ef4bfdc4ee5d2f856cac6a1a3330de6"
    ),
    "stores.csv": ("88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"),
}
WALMART_REAL_CALIBRATED_ROWS = (
    {
        "context": {
            "window_start": "2011-11-04",
            "window_end": "2012-02-24",
            "horizon_start": "2011-10-07",
            "horizon_end": "2012-03-16",
        },
        "visible_answer": {
            "event_date": "2012-02-03",
            "store": 22,
            "dept": 5,
            "delayed_rebound": 6965.855,
        },
        "stage2_complete_department_count": 67,
        "production_relation_sha256": {
            "stage1": (
                "f4bff8272d39297cc1743f6a239f86e0c5d30f67979871722180f5f905112a3e"
            ),
            "stage2_by_stage1": (
                "7ff891a4feb5a16d687527b7805c0ca25d6548b2e668b46e73b55f50d8f5e7dc"
            ),
            "candidate_relation_sha256": (
                "0a167a9316f66bbde23ee5d4345f7ecf70b86737b65448f0bb3b0cfdf657aa0e"
            ),
        },
    },
    {
        "context": {
            "window_start": "2012-02-10",
            "window_end": "2012-06-01",
            "horizon_start": "2012-01-13",
            "horizon_end": "2012-06-22",
        },
        "visible_answer": {
            "event_date": "2012-02-17",
            "store": 35,
            "dept": 38,
            "delayed_rebound": 3398.0,
        },
        "stage2_complete_department_count": 65,
        "production_relation_sha256": {
            "stage1": (
                "0b7fd5ea631efabc91b01eb11485fead9d6d34e0544b5dd69a081dac10ea4f0c"
            ),
            "stage2_by_stage1": (
                "1c4fdfc6c8e60a035e258e7b06bba51a7b289a54977a95d708ca26ca0df846f3"
            ),
            "candidate_relation_sha256": (
                "ac4cec56bddc4dae035bf6a7e41fa4cee6683394ba25fad7279d645df1d77763"
            ),
        },
    },
    {
        "context": {
            "window_start": "2012-02-24",
            "window_end": "2012-06-15",
            "horizon_start": "2012-01-27",
            "horizon_end": "2012-07-06",
        },
        "visible_answer": {
            "event_date": "2012-02-24",
            "store": 40,
            "dept": 38,
            "delayed_rebound": 4508.55,
        },
        "stage2_complete_department_count": 69,
        "production_relation_sha256": {
            "stage1": (
                "a6fcf5430195b8301dca1e289e4a3c3e83dec7eb8d0d0de2eb8e273586615a94"
            ),
            "stage2_by_stage1": (
                "2b1e6d144e610c3703ba5b55045ab22e87938b030f7410b0075e23d73806805e"
            ),
            "candidate_relation_sha256": (
                "9dfeb736a5ded5e5cb52f1407526d39d0c6703e9cb3208b1ccbd8eff2bfcdefb"
            ),
        },
    },
    {
        "context": {
            "window_start": "2012-03-02",
            "window_end": "2012-06-22",
            "horizon_start": "2012-02-03",
            "horizon_end": "2012-07-13",
        },
        "visible_answer": {
            "event_date": "2012-04-20",
            "store": 14,
            "dept": 92,
            "delayed_rebound": 28419.605,
        },
        "stage2_complete_department_count": 70,
        "production_relation_sha256": {
            "stage1": (
                "393728b7b3517b41befc04db2b5e97ef3e810058a3a3b9904ef58b04e9c4fa40"
            ),
            "stage2_by_stage1": (
                "3079807fe520a0f9eac92a336a257dc39ce2babd0bafdc8a40950bddb4864844"
            ),
            "candidate_relation_sha256": (
                "78f5c23a851c789e1f3af2b5d8ce44ea12d3485a02543ffb9231dc0b3dc119c6"
            ),
        },
    },
    {
        "context": {
            "window_start": "2012-06-15",
            "window_end": "2012-10-05",
            "horizon_start": "2012-05-18",
            "horizon_end": "2012-10-26",
        },
        "visible_answer": {
            "event_date": "2012-07-13",
            "store": 7,
            "dept": 72,
            "delayed_rebound": 5493.695,
        },
        "stage2_complete_department_count": 66,
        "production_relation_sha256": {
            "stage1": (
                "9f3d9f0303f3412b0885499ea920678bb645649d6ff57a1608a95694b0cb2ca2"
            ),
            "stage2_by_stage1": (
                "4ea0f344ee0bc87af2f264835622b882781394af864d2411c0292d4ed5e79aa6"
            ),
            "candidate_relation_sha256": (
                "e5bfb77c1b9cde71d9d27931b1fc8cfeb4d17cb378634976bdefae4a83000e79"
            ),
        },
    },
    {
        "context": {
            "window_start": "2012-03-23",
            "window_end": "2012-07-13",
            "horizon_start": "2012-02-24",
            "horizon_end": "2012-08-03",
        },
        "visible_answer": {
            "event_date": "2012-07-06",
            "store": 39,
            "dept": 3,
            "delayed_rebound": 18014.225,
        },
        "stage2_complete_department_count": 67,
        "production_relation_sha256": None,
    },
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _manifest_payload() -> dict[str, object]:
    return {
        "manifest_schema_version": "walmart_source_manifest_v1",
        "dataset": "walmart",
        "provenance_status": "authenticated_kaggle",
        "source_kind": "kaggle_competition_download_all",
        "source_ref": "walmart-recruiting-store-sales-forecasting",
        "authenticated_kaggle_download": True,
        "component_archives": {},
        "raw_files": {},
        "download_attestation": {"method": "fixture"},
        "mirror_equivalence": None,
        "rules_capture": None,
    }


def _write_walmart_fixture(package_root: Path) -> Path:
    raw = package_root / "raw"
    archive = package_root / "archive"
    raw.mkdir(parents=True)
    archive.mkdir()

    stores = pd.DataFrame(
        [
            {"Store": "1", "Type": "A", "Size": "1000"},
            {"Store": "2", "Type": "B", "Size": "2000"},
            {"Store": "3", "Type": "C", "Size": "3000"},
        ]
    )
    stores.to_csv(raw / "stores.csv", index=False)

    feature_keys = [
        ("1", "2011-10-07", "FALSE"),
        ("2", "2011-11-04", "FALSE"),
        ("1", "2012-02-17", "TRUE"),
        ("1", "2012-02-24", "FALSE"),
        ("2", "2012-03-09", "FALSE"),
        ("1", "2012-03-16", "FALSE"),
        ("3", "2012-04-06", "FALSE"),
    ]
    features = pd.DataFrame(
        [
            {
                "Store": store,
                "Date": date,
                "Temperature": "45.0",
                "Fuel_Price": "3.10",
                "MarkDown1": "10.00" if index != 0 else "NA",
                "MarkDown2": "2.5",
                "MarkDown3": "0",
                "MarkDown4": "-1.00",
                "MarkDown5": "3.25",
                "CPI": "220.0",
                "Unemployment": "7.0",
                "IsHoliday": holiday,
            }
            for index, (store, date, holiday) in enumerate(feature_keys)
        ]
    )
    features.to_csv(raw / "features.csv", index=False)

    train_keys = [
        ("1", "1", "2011-10-07", "100.00", "FALSE"),
        ("2", "99", "2011-11-04", "200", "FALSE"),
        ("1", "1", "2012-02-17", "18452.40", "TRUE"),
        ("1", "2", "2012-02-17", "10.5", "TRUE"),
        ("1", "1", "2012-02-24", "18404.38", "FALSE"),
        ("2", "77", "2012-03-09", "-3.25", "FALSE"),
        ("1", "1", "2012-03-16", "29568.25", "FALSE"),
        ("3", "3", "2012-04-06", "21220.24", "FALSE"),
    ]
    pd.DataFrame(
        [
            {
                "Store": store,
                "Dept": dept,
                "Date": date,
                "Weekly_Sales": sales,
                "IsHoliday": holiday,
            }
            for store, dept, date, sales, holiday in train_keys
        ]
    ).to_csv(raw / "train.csv", index=False)

    for name in (
        "features.csv.zip",
        "sampleSubmission.csv.zip",
        "stores.csv",
        "test.csv.zip",
        "train.csv.zip",
    ):
        (archive / name).write_bytes(f"fixture component: {name}\n".encode())
    (package_root / "source_manifest.json").write_text(
        json.dumps(_manifest_payload(), sort_keys=True), encoding="utf-8"
    )
    return raw


def _trust_fixture(monkeypatch: pytest.MonkeyPatch, raw: Path) -> None:
    import public_mtts_generator.v2.static.datasets.walmart as module

    component_hashes = {
        name: _sha256(raw.parent / "archive" / name)
        for name in module.WALMART_OFFICIAL_COMPONENT_SHA256
    }
    raw_hashes = {name: _sha256(raw / name) for name in module.WALMART_RAW_SHA256}
    monkeypatch.setattr(module, "WALMART_OFFICIAL_COMPONENT_SHA256", component_hashes)
    monkeypatch.setattr(module, "WALMART_RAW_SHA256", raw_hashes)

    manifest_path = raw.parent / "source_manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["component_archives"] = component_hashes
    payload["raw_files"] = raw_hashes
    manifest_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")


@pytest.fixture()
def walmart_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    raw = _write_walmart_fixture(tmp_path / "walmart")
    _trust_fixture(monkeypatch, raw)
    return raw


def test_walmart_official_source_hash_constants_and_physical_shape_are_frozen() -> None:
    from public_mtts_generator.v2.static.datasets.walmart import (
        WALMART_OFFICIAL_COMPONENT_SHA256,
        WALMART_RAW_SHA256,
    )

    assert WALMART_OFFICIAL_COMPONENT_SHA256 == {
        "features.csv.zip": (
            "8b54e6b20da0d1217fe731f37ad8b45656865877fb7b8671d5c792ce3e3f9403"
        ),
        "sampleSubmission.csv.zip": (
            "ed74026bec7fc83e4ca3d0dc534f6a4896e3b9b69b0e5763025429d0837ed7a4"
        ),
        "stores.csv": (
            "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"
        ),
        "test.csv.zip": (
            "656b9285044fa1ac89d85d0a1f065377829518c25c5e589a1bd47ed4d43136fb"
        ),
        "train.csv.zip": (
            "21c9589eb7b33277b43a3d08877af599b12f772456dddb62f85acd5c2bfa5d34"
        ),
    }
    assert WALMART_RAW_SHA256 == {
        "train.csv": (
            "65834f65a2ddccc85d8f4bf6544f73625be553f8ca5f8fdee976b9d0c900e95d"
        ),
        "features.csv": (
            "56f4892cbfcd018afcb8703f8885bd520ef4bfdc4ee5d2f856cac6a1a3330de6"
        ),
        "stores.csv": (
            "88d146882923f04c85a24e0e0260a06ec09a173f3fb976a41b77b0d6003044d3"
        ),
    }
    assert set(
        [
            *(f"archive/{name}" for name in WALMART_OFFICIAL_COMPONENT_SHA256),
            *(f"raw/{name}" for name in WALMART_RAW_SHA256),
        ]
    ) == {
        "archive/features.csv.zip",
        "archive/sampleSubmission.csv.zip",
        "archive/stores.csv",
        "archive/test.csv.zip",
        "archive/train.csv.zip",
        "raw/train.csv",
        "raw/features.csv",
        "raw/stores.csv",
    }


def test_walmart_source_manifest_is_required_and_discovered_only_adjacent(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    raw = _write_walmart_fixture(tmp_path / "walmart")
    (raw.parent / "source_manifest.json").unlink()
    adapter = WalmartAdapter(raw)
    assert adapter.source_manifest_path is None
    with pytest.raises(FileNotFoundError, match="source manifest"):
        adapter.source_hashes()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("manifest_schema_version", "wrong", "manifest_schema_version"),
        ("dataset", "not-walmart", "dataset"),
        ("provenance_status", "mirror_only", "provenance_status"),
        ("source_kind", "manual_copy", "source_kind"),
        ("source_ref", "another-competition", "source_ref"),
        ("authenticated_kaggle_download", 1, "authenticated_kaggle_download"),
    ],
)
def test_walmart_source_manifest_requires_exact_identity_fields(
    walmart_source: Path,
    field: str,
    value: object,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    manifest_path = walmart_source.parent / "source_manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload[field] = value
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        WalmartAdapter(walmart_source).source_hashes()


@pytest.mark.parametrize("map_name", ["component_archives", "raw_files"])
def test_walmart_source_manifest_requires_exact_hash_maps(
    walmart_source: Path,
    map_name: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    manifest_path = walmart_source.parent / "source_manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload[map_name]["../untrusted"] = "0" * 64
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match=map_name):
        WalmartAdapter(walmart_source).source_hashes()


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("component", "features.csv.zip"),
        ("raw", "features.csv"),
    ],
)
def test_walmart_source_validation_rejects_missing_physical_file(
    walmart_source: Path,
    kind: str,
    name: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    parent = (
        walmart_source.parent / "archive" if kind == "component" else walmart_source
    )
    (parent / name).unlink()
    with pytest.raises(FileNotFoundError, match=name):
        WalmartAdapter(walmart_source).source_hashes()


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("component", "train.csv.zip"),
        ("raw", "train.csv"),
    ],
)
def test_walmart_source_validation_rejects_hash_mismatch(
    walmart_source: Path,
    kind: str,
    name: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    parent = (
        walmart_source.parent / "archive" if kind == "component" else walmart_source
    )
    path = parent / name
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match=f"hash mismatch: {name}"):
        WalmartAdapter(walmart_source).source_hashes()


def test_walmart_source_hashes_are_path_qualified_and_validation_is_cached(
    walmart_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import (
        WALMART_OFFICIAL_COMPONENT_SHA256,
        WALMART_RAW_SHA256,
        WalmartAdapter,
    )

    adapter = WalmartAdapter(walmart_source)
    assert (
        adapter.source_manifest_path == walmart_source.parent / "source_manifest.json"
    )
    expected = {
        **{
            f"archive/{name}": digest
            for name, digest in WALMART_OFFICIAL_COMPONENT_SHA256.items()
        },
        **{f"raw/{name}": digest for name, digest in WALMART_RAW_SHA256.items()},
    }
    assert adapter.source_hashes() == expected

    manifest_path = walmart_source.parent / "source_manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["dataset"] = "edited-after-validation"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    assert adapter.source_hashes() == expected
    with pytest.raises(ValueError, match="dataset"):
        WalmartAdapter(walmart_source).source_hashes()


def test_walmart_context_inventory_and_reserve_behavior_are_exact(
    walmart_source: Path,
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import (
        WALMART_CONTEXTS,
        WALMART_RESERVE_CONTEXT,
        WalmartAdapter,
    )

    expected = (
        {
            "window_start": "2011-11-04",
            "window_end": "2012-02-24",
            "horizon_start": "2011-10-07",
            "horizon_end": "2012-03-16",
        },
        {
            "window_start": "2012-02-10",
            "window_end": "2012-06-01",
            "horizon_start": "2012-01-13",
            "horizon_end": "2012-06-22",
        },
        {
            "window_start": "2012-02-24",
            "window_end": "2012-06-15",
            "horizon_start": "2012-01-27",
            "horizon_end": "2012-07-06",
        },
        {
            "window_start": "2012-03-02",
            "window_end": "2012-06-22",
            "horizon_start": "2012-02-03",
            "horizon_end": "2012-07-13",
        },
        {
            "window_start": "2012-06-15",
            "window_end": "2012-10-05",
            "horizon_start": "2012-05-18",
            "horizon_end": "2012-10-26",
        },
    )
    reserve = {
        "window_start": "2012-03-23",
        "window_end": "2012-07-13",
        "horizon_start": "2012-02-24",
        "horizon_end": "2012-08-03",
    }
    adapter = WalmartAdapter(walmart_source)
    assert WALMART_CONTEXTS == expected
    assert WALMART_RESERVE_CONTEXT == reserve
    assert adapter.contexts(WALMART_FAMILY) == expected
    assert adapter.scan_contexts(WALMART_FAMILY) == expected

    returned = adapter.contexts(WALMART_FAMILY)
    returned[0]["window_start"] = "mutated"
    assert adapter.contexts(WALMART_FAMILY) == expected

    reserve_bundle = adapter.materialize(
        WALMART_FAMILY,
        reserve,
        tmp_path / "reserve",
    )
    assert reserve_bundle.context == reserve
    undeclared = {**expected[0], "window_start": "2011-11-11"}
    with pytest.raises(ValueError, match="not predeclared"):
        adapter.materialize(
            WALMART_FAMILY,
            undeclared,
            tmp_path / "undeclared",
        )


def test_walmart_adapter_unknown_families_fail_explicitly(
    walmart_source: Path,
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    adapter = WalmartAdapter(walmart_source)
    with pytest.raises(ValueError, match="unknown Walmart operator family"):
        adapter.contexts("unknown")
    with pytest.raises(ValueError, match="unknown Walmart operator family"):
        adapter.scan_contexts("unknown")
    with pytest.raises(ValueError, match="unknown Walmart operator family"):
        adapter.materialize("unknown", {}, tmp_path / "unknown")


def _mutate_csv(raw: Path, role: str, mutate) -> None:
    path = raw / f"{role}.csv"
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    mutated = mutate(frame)
    (frame if mutated is None else mutated).to_csv(path, index=False)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("money", "MarkDown1"),
        ("store", "Store"),
        ("dept", "Dept"),
        ("size", "Size"),
    ],
)
def test_walmart_adapter_rejects_unicode_numeric_text(
    walmart_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    if case == "money":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(frame.index == 0, "١.٢٣")
            ),
        )
    elif case == "store":
        for role in ("stores", "features", "train"):
            _mutate_csv(
                walmart_source,
                role,
                lambda frame: frame.assign(
                    Store=frame["Store"].mask(frame["Store"].eq("1"), "1١")
                ),
            )
    elif case == "dept":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(Dept=frame["Dept"].mask(frame.index == 0, "1١")),
        )
    elif case == "size":
        _mutate_csv(
            walmart_source,
            "stores",
            lambda frame: frame.assign(Size=frame["Size"].mask(frame.index == 0, "1١")),
        )
    else:  # pragma: no cover
        raise AssertionError(case)
    _trust_fixture(monkeypatch, walmart_source)

    adapter = WalmartAdapter(walmart_source)
    with pytest.raises(ValueError, match=message):
        adapter.materialize(
            WALMART_FAMILY,
            adapter.contexts(WALMART_FAMILY)[0],
            tmp_path / f"unicode-{case}",
        )


def test_walmart_adapter_accepts_ascii_numeric_leading_zero_money(
    walmart_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    _mutate_csv(
        walmart_source,
        "features",
        lambda frame: frame.assign(
            MarkDown1=frame["MarkDown1"].mask(
                frame.index == 0, "000000000000000000001.20"
            )
        ),
    )
    _mutate_csv(
        walmart_source,
        "train",
        lambda frame: frame.assign(
            Weekly_Sales=frame["Weekly_Sales"].mask(
                frame.index == 0, "0000000000001.20"
            )
        ),
    )
    _trust_fixture(monkeypatch, walmart_source)

    adapter = WalmartAdapter(walmart_source)
    bundle = adapter.materialize(
        WALMART_FAMILY,
        adapter.contexts(WALMART_FAMILY)[0],
        tmp_path / "ascii-leading-zero",
    )
    features = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["features"],
        dtype=str,
        keep_default_na=False,
    )
    train = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["train"],
        dtype=str,
        keep_default_na=False,
    )
    assert features.loc[features.index == 0, "MarkDown1"].item() == (
        "000000000000000000001.20"
    )
    assert train.loc[train.index == 0, "Weekly_Sales"].item() == ("0000000000001.20")


def test_walmart_adapter_rejects_stores_without_type(
    walmart_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    _mutate_csv(
        walmart_source,
        "stores",
        lambda frame: frame.drop(columns="Type"),
    )
    _trust_fixture(monkeypatch, walmart_source)

    adapter = WalmartAdapter(walmart_source)
    context = adapter.contexts(WALMART_FAMILY)[0]
    with pytest.raises(ValueError, match="stores.csv missing columns: Type"):
        adapter.materialize(
            WALMART_FAMILY,
            context,
            tmp_path / "missing-store-type",
        )


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        ("duplicate_features", "duplicate Store,Date"),
        ("duplicate_stores", "duplicate Store"),
        ("duplicate_train", "duplicate Store,Dept,Date"),
        ("non_friday", "Friday"),
        ("malformed_date", "ISO date-only"),
        ("unknown_feature_store", "unknown Store"),
        ("unknown_train_store", "unknown Store"),
        ("missing_feature_join", "matching feature"),
        ("holiday_mismatch", "IsHoliday"),
        ("non_integer_size", "Size"),
        ("non_positive_size", "Size"),
        ("non_integer_store", "Store"),
        ("non_positive_dept", "Dept"),
        ("missing_required_column", "missing columns"),
        ("invalid_holiday", "IsHoliday"),
        ("malformed_sales", "Weekly_Sales"),
        ("malformed_markdown", "MarkDown1"),
    ],
)
def test_walmart_adapter_rejects_invalid_global_source_shape(
    walmart_source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutator: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    if mutator == "duplicate_features":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif mutator == "duplicate_stores":
        _mutate_csv(
            walmart_source,
            "stores",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif mutator == "duplicate_train":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif mutator == "non_friday":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "2011-10-08")
            ),
        )
    elif mutator == "malformed_date":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "not-a-date")
            ),
        )
    elif mutator == "unknown_feature_store":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "999")
            ),
        )
    elif mutator == "unknown_train_store":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "999")
            ),
        )
    elif mutator == "missing_feature_join":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "2011-10-14")
            ),
        )
    elif mutator == "holiday_mismatch":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(
                IsHoliday=frame["IsHoliday"].mask(frame.index == 0, "TRUE")
            ),
        )
    elif mutator == "non_integer_size":
        _mutate_csv(
            walmart_source,
            "stores",
            lambda frame: frame.assign(
                Size=frame["Size"].mask(frame.index == 0, "10.5")
            ),
        )
    elif mutator == "non_positive_size":
        _mutate_csv(
            walmart_source,
            "stores",
            lambda frame: frame.assign(Size=frame["Size"].mask(frame.index == 0, "0")),
        )
    elif mutator == "non_integer_store":
        _mutate_csv(
            walmart_source,
            "stores",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "1.5")
            ),
        )
    elif mutator == "non_positive_dept":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(Dept=frame["Dept"].mask(frame.index == 0, "0")),
        )
    elif mutator == "missing_required_column":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.drop(columns="MarkDown5"),
        )
    elif mutator == "invalid_holiday":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.assign(
                IsHoliday=frame["IsHoliday"].mask(frame.index == 6, "MAYBE")
            ),
        )
    elif mutator == "malformed_sales":
        _mutate_csv(
            walmart_source,
            "train",
            lambda frame: frame.assign(
                Weekly_Sales=frame["Weekly_Sales"].mask(frame.index == 0, "1.234")
            ),
        )
    elif mutator == "malformed_markdown":
        _mutate_csv(
            walmart_source,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(frame.index == 6, "Infinity")
            ),
        )
    else:  # pragma: no cover
        raise AssertionError(mutator)
    _trust_fixture(monkeypatch, walmart_source)

    adapter = WalmartAdapter(walmart_source)
    context = adapter.contexts(WALMART_FAMILY)[0]
    with pytest.raises(ValueError, match=message):
        adapter.materialize(
            WALMART_FAMILY,
            context,
            tmp_path / f"invalid-{mutator}",
        )


def test_walmart_adapter_materializes_full_fixed_horizon_as_source_text(
    walmart_source: Path,
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter

    adapter = WalmartAdapter(walmart_source)
    context = adapter.contexts(WALMART_FAMILY)[0]
    bundle = adapter.materialize(
        WALMART_FAMILY,
        context,
        tmp_path / "bundle",
    )

    assert tuple(bundle.table_roles) == ("train", "features", "stores")
    assert bundle.context == context
    assert bundle.diagnostics == {
        "window_start": "2011-11-04",
        "window_end": "2012-02-24",
        "horizon_start": "2011-10-07",
        "horizon_end": "2012-03-16",
        "global_row_counts": {"train": 8, "features": 7, "stores": 3},
        "row_counts": {"train": 6, "features": 5, "stores": 3},
        "joined_train_row_count": 6,
    }

    train = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["train"],
        dtype=str,
        keep_default_na=False,
    )
    features = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["features"],
        dtype=str,
        keep_default_na=False,
    )
    stores = pd.read_csv(
        bundle.bundle_dir / bundle.table_roles["stores"],
        dtype=str,
        keep_default_na=False,
    )
    assert set(train["Dept"]) >= {"77", "99"}
    assert set(train["Store"]) == {"1", "2"}
    assert set(stores["Store"]) == {"1", "2", "3"}
    assert "2011-10-07" in set(features["Date"])
    assert "2012-03-16" not in set(features["Date"])
    assert "2012-03-16" not in set(train["Date"])
    assert features.loc[features["Date"].eq("2011-10-07"), "MarkDown1"].item() == "NA"
    assert (
        train.loc[
            train["Date"].eq("2012-02-17") & train["Dept"].eq("1"), "Weekly_Sales"
        ].item()
        == "18452.40"
    )


def test_walmart_operator_metadata_contract() -> None:
    from public_mtts_generator.v2.static.contracts import (
        DifficultyPolicy,
        JoinEdge,
        TemporalAxis,
    )
    from public_mtts_generator.v2.static.operators.walmart import (
        WALMART_MARKDOWN_DELAYED_REBOUND,
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
    )

    metadata = WALMART_MARKDOWN_DELAYED_REBOUND_METADATA
    assert WALMART_MARKDOWN_DELAYED_REBOUND == WALMART_FAMILY
    assert metadata.family == WALMART_FAMILY
    assert metadata.dataset == "walmart"
    assert metadata.version == "2.1.0"
    assert metadata.required_table_roles == ("train", "features", "stores")
    assert metadata.join_edges == (
        JoinEdge("features", "stores", ("Store",)),
        JoinEdge("train", "features", ("Store", "Date")),
    )
    assert metadata.temporal_axes == (
        TemporalAxis("train", "Date", "week", "date_only"),
        TemporalAxis("features", "Date", "week", "date_only"),
    )
    assert metadata.operator_dag == (
        "read_source_shaped_tables_as_exact_text",
        "join_features_to_store_size",
        "self_join_features_at_t_minus_28_days",
        "construct_complete_stage1_candidate_relation",
        "apply_stage1_support_and_margin_gates",
        "freeze_stage1_store_date_winner",
        "join_train_sales_on_store_and_date",
        "construct_four_week_department_relation_for_every_stage1_key",
        "apply_selected_stage1_department_support_gate",
        "rank_delayed_mean_rebound",
        "emit_compact_answer",
    )
    assert metadata.checkpoint_names == (
        "stage1_candidate_count",
        "stage1_store_count",
        "stage1_date_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_winner_inputs",
        "stage1_winner_markdown_intensity_delta",
        "stage1_winner_margin",
        "stage2_complete_department_count",
        "stage2_winner_key",
        "stage2_runner_up_key",
        "stage2_winner_inputs",
        "stage2_winner_margin",
        "stage_relations_sha256",
        "candidate_relation_sha256",
    )
    assert metadata.output_schema == {
        "type": "object",
        "required": ["event_date", "store", "dept", "delayed_rebound"],
        "properties": {
            "event_date": {"type": "string"},
            "store": {"type": "integer"},
            "dept": {"type": "integer"},
            "delayed_rebound": {"type": "number"},
        },
        "additionalProperties": False,
    }
    assert metadata.difficulty_policy == DifficultyPolicy(30, 10.0, 10, 8)
    assert metadata.date_shift_days == 364


def test_walmart_question_freezes_complete_two_stage_temporal_contract() -> None:
    from public_mtts_generator.v2.static.operators.walmart import (
        WALMART_MARKDOWN_DELAYED_REBOUND,
        walmart_question,
    )

    context = {
        "window_start": "2011-11-04",
        "window_end": "2012-02-24",
        "horizon_start": "2011-10-07",
        "horizon_end": "2012-03-16",
    }
    question = walmart_question(WALMART_MARKDOWN_DELAYED_REBOUND, context)
    required_phrases = (
        "three source-shaped CSV tables train.csv, features.csv, and stores.csv",
        "exact source text",
        "internal cents or mills must not change the displayed units",
        "Stage-1 score and its 10.0 margin use the displayed derived-intensity scale",
        "Stage-2 formula, its 500.0 margin, and the returned delayed_rebound use original source currency units",
        "half-open event window [2011-11-04, 2012-02-24)",
        "exact t-28d feature self-join",
        "all ten current/prior MarkDown1..5 cells",
        "finite, non-null, and non-negative",
        "do not zero-fill",
        "markdown_intensity_delta = 1000 * (markdown_total(t) - markdown_total(t-28d)) / Size",
        "complete Stage-1 candidate relation before ranking",
        "at least 30 store-weeks, 10 distinct stores, and 8 distinct dates",
        "markdown_intensity_delta DESC, Date ASC, Store ASC",
        "half-even rounding to 12 decimals",
        "Stage-1 winner must be positive",
        "top-two margin must be at least 10.0",
        "Freeze the Stage-1 Store,Date winner",
        "exactly t, t+7d, t+14d, and t+21d",
        "at least 20 complete departments",
        "delayed_rebound = (sales(t+14d) + sales(t+21d) - sales(t) - sales(t+7d)) / 2",
        "integer mills internally",
        "integer_mills / 1000",
        "delayed_rebound DESC, Dept ASC",
        "Stage-2 winner must be positive",
        "top-two margin must be at least 500.0",
        "Return only one JSON object with exactly these fields: event_date, store, dept, delayed_rebound",
    )
    assert all(phrase in question for phrase in required_phrases)
    assert "represent the exact result in integer mills" not in question
    assert (
        "delayed_rebound = sales(t+14d) + sales(t+21d) - sales(t) - sales(t+7d)"
        not in question
    )
    with pytest.raises(ValueError, match="unknown Walmart operator family"):
        walmart_question("unknown", context)


def test_walmart_registration_is_identity_idempotent_and_collision_safe(
    walmart_source: Path,
) -> None:
    from dataclasses import replace

    from public_mtts_generator.v2.static.datasets.walmart import WalmartAdapter
    from public_mtts_generator.v2.static.operators.walmart import (
        WALMART_MARKDOWN_DELAYED_REBOUND,
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
        register_walmart,
    )
    from public_mtts_generator.v2.static.registry import (
        DATASET_REGISTRY,
        OPERATOR_REGISTRY,
    )

    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    adapter = WalmartAdapter(walmart_source)
    register_walmart(adapter)
    register_walmart(adapter)
    assert DATASET_REGISTRY == {"walmart": adapter}
    assert OPERATOR_REGISTRY == {
        WALMART_MARKDOWN_DELAYED_REBOUND: (WALMART_MARKDOWN_DELAYED_REBOUND_METADATA)
    }

    with pytest.raises(ValueError, match="another adapter"):
        register_walmart(WalmartAdapter(walmart_source))

    OPERATOR_REGISTRY[WALMART_MARKDOWN_DELAYED_REBOUND] = replace(
        WALMART_MARKDOWN_DELAYED_REBOUND_METADATA
    )
    with pytest.raises(ValueError, match="different metadata"):
        register_walmart(adapter)
    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()


def _walmart_oracle_context() -> dict[str, str]:
    return {
        "window_start": "2011-11-04",
        "window_end": "2012-02-24",
        "horizon_start": "2011-10-07",
        "horizon_end": "2012-03-16",
    }


def _write_walmart_oracle_bundle(
    bundle_dir: Path,
    *,
    department_count: int = 20,
):
    from public_mtts_generator.v2.static.contracts import MaterializedBundle

    bundle_dir.mkdir(parents=True)
    store_ids = [*range(1, 10), 22]
    stores = [
        {
            "Store": str(store),
            "Type": "B" if store == 22 else "A",
            "Size": "119557" if store == 22 else "100000",
        }
        for store in store_ids
    ]
    pd.DataFrame(stores).to_csv(bundle_dir / "stores.csv", index=False)

    fridays: list[date] = []
    current = date.fromisoformat("2011-10-07")
    horizon_end = date.fromisoformat("2012-03-16")
    while current < horizon_end:
        fridays.append(current)
        current += timedelta(days=7)
    features = []
    for store in store_ids:
        for feature_date in fridays:
            markdown1 = "0.00"
            if store == 22 and feature_date.isoformat() == "2012-01-06":
                markdown1 = "50296.64"
            elif store == 22 and feature_date.isoformat() == "2012-02-03":
                markdown1 = "160510.61"
            features.append(
                {
                    "Store": str(store),
                    "Date": feature_date.isoformat(),
                    "MarkDown1": markdown1,
                    "MarkDown2": "0.00",
                    "MarkDown3": "0.00",
                    "MarkDown4": "0.00",
                    "MarkDown5": "0.00",
                    "IsHoliday": "FALSE",
                }
            )
    pd.DataFrame(features).to_csv(bundle_dir / "features.csv", index=False)

    winner_sales = {
        "2012-02-03": "18452.40",
        "2012-02-10": "18404.38",
        "2012-02-17": "29568.25",
        "2012-02-24": "21220.24",
    }
    train = []
    for dept in range(1, department_count + 1):
        for sales_date in (
            "2012-02-03",
            "2012-02-10",
            "2012-02-17",
            "2012-02-24",
        ):
            train.append(
                {
                    "Store": "22",
                    "Dept": str(dept),
                    "Date": sales_date,
                    "Weekly_Sales": (
                        winner_sales[sales_date] if dept == 5 else "1000.00"
                    ),
                    "IsHoliday": "FALSE",
                }
            )
    pd.DataFrame(train).to_csv(bundle_dir / "train.csv", index=False)
    return MaterializedBundle(
        context=_walmart_oracle_context(),
        table_roles={
            "train": "train.csv",
            "features": "features.csv",
            "stores": "stores.csv",
        },
        diagnostics={"must_not_be_trusted": True},
        bundle_dir=bundle_dir,
    )


def _rewrite_walmart_oracle_csv(bundle, role: str, mutate):
    path = bundle.bundle_dir / bundle.table_roles[role]
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    mutated = mutate(frame)
    (frame if mutated is None else mutated).to_csv(path, index=False)
    return replace(bundle)


def _run_walmart_dual_oracle(bundle):
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    pandas_run = execute_walmart_pandas(WALMART_FAMILY, bundle)
    duckdb_run = execute_walmart_duckdb(WALMART_FAMILY, bundle)
    assert_oracle_runs_match(pandas_run, duckdb_run)
    assert duckdb_run == pandas_run
    return pandas_run, duckdb_run


def _walmart_relation_fixture():
    stage1_rows = [
        {
            "store": 1,
            "event_date": "2012-01-06",
            "comparison_date": "2011-12-09",
            "store_type": "A",
            "size": 1000,
            "current_markdown": "100.00",
            "prior_markdown": "0.00",
            "markdown_delta": "100.00",
            "markdown_intensity_delta": "100.000000000000",
        },
        {
            "store": 22,
            "event_date": "2012-02-03",
            "comparison_date": "2012-01-06",
            "store_type": "B",
            "size": 119557,
            "current_markdown": "160510.61",
            "prior_markdown": "50296.64",
            "markdown_delta": "110213.97",
            "markdown_intensity_delta": "921.852923710030",
        },
    ]
    stage2_rows = [
        {
            "store": 22,
            "event_date": "2012-02-03",
            "dept": 5,
            "date_t0": "2012-02-03",
            "date_t7": "2012-02-10",
            "date_t14": "2012-02-17",
            "date_t21": "2012-02-24",
            "sales_t0": "18452.40",
            "sales_t7": "18404.38",
            "sales_t14": "29568.25",
            "sales_t21": "21220.24",
            "delayed_rebound": "6965.855",
        }
    ]
    return stage1_rows, stage2_rows


def test_walmart_exact_integer_rounding_formatting_and_json_boundary() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        _format_scaled,
        _json_number_from_scaled,
        _round_ratio_half_even,
    )

    assert _round_ratio_half_even(110_213_970, 119_557, 12) == 921_852_923_710_030
    assert _round_ratio_half_even(1, 8, 2) == 12
    assert _round_ratio_half_even(3, 8, 2) == 38
    assert _round_ratio_half_even(-1, 8, 2) == -12
    assert _round_ratio_half_even(-3, 8, 2) == -38
    with pytest.raises(ValueError, match="denominator"):
        _round_ratio_half_even(1, 0, 2)
    with pytest.raises(ValueError, match="denominator"):
        _round_ratio_half_even(1, -1, 2)
    with pytest.raises(ValueError, match="fractional_digits"):
        _round_ratio_half_even(1, 2, -1)

    assert _format_scaled(921_852_923_710_030, 12) == "921.852923710030"
    assert _format_scaled(6_965_855, 3) == "6965.855"
    assert _format_scaled(-5, 3) == "-0.005"
    assert _format_scaled(0, 2) == "0.00"
    assert _format_scaled(12, 0) == "12"
    with pytest.raises(ValueError, match="fractional_digits"):
        _format_scaled(1, -1)
    assert _json_number_from_scaled(6_965_855, 3) == 6965.855
    assert _json_number_from_scaled(0, 12) == 0.0
    with pytest.raises(ValueError, match="finite"):
        _json_number_from_scaled(10**400, 0)


def test_walmart_exact_cent_parser_accepts_only_the_frozen_money_grammar() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _parse_money_cents

    assert _parse_money_cents("0") == 0
    assert _parse_money_cents("1.2") == 120
    assert _parse_money_cents("1.20") == 120
    assert _parse_money_cents("-3.25") == -325
    assert _parse_money_cents("NA", allow_na=True) is None
    for invalid in (
        "1.234",
        "+1",
        "1e3",
        "NaN",
        "Infinity",
        " 1.00",
        "1.00 ",
        "",
        "na",
    ):
        with pytest.raises(ValueError, match="money"):
            _parse_money_cents(invalid, allow_na=True)
    with pytest.raises(ValueError, match="money"):
        _parse_money_cents("NA")


def test_walmart_exact_cent_parser_preserves_all_digits_in_long_valid_token() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _parse_money_cents

    token = "00000000000000000000000000000000000160510.61"
    assert _parse_money_cents(token) == 16_051_061


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("9999999999999999.99", 999_999_999_999_999_999),
        ("-9999999999999999.99", -999_999_999_999_999_999),
    ],
)
def test_walmart_exact_cent_parser_accepts_decimal18_boundaries(
    token: str,
    expected: int,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _parse_money_cents

    assert _parse_money_cents(token) == expected


@pytest.mark.parametrize(
    "token",
    ["10000000000000000.00", "-10000000000000000.00"],
)
def test_walmart_exact_cent_parser_rejects_outside_decimal18_domain(
    token: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _parse_money_cents

    with pytest.raises(ValueError, match=r"DECIMAL\(18,2\)"):
        _parse_money_cents(token)


def test_walmart_exact_cent_parser_ignores_ambient_decimal_precision() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _parse_money_cents

    original_precision = getcontext().prec
    with localcontext() as context:
        context.prec = 4
        assert _parse_money_cents("160510.61") == 16_051_061
    assert getcontext().prec == original_precision


def test_walmart_relation_hashes_are_exact_order_invariant_and_loser_sensitive() -> (
    None
):
    from public_mtts_generator.v2.static.oracles.walmart import (
        _walmart_relation_hashes,
        _walmart_relation_payload,
    )

    stage1_rows, stage2_rows = _walmart_relation_fixture()
    payload = _walmart_relation_payload(stage1_rows, stage2_rows)
    assert list(payload) == ["stage1", "stage2_by_stage1"]
    assert [group["stage1_key"] for group in payload["stage2_by_stage1"]] == [
        [1, "2012-01-06"],
        [22, "2012-02-03"],
    ]
    assert payload["stage2_by_stage1"][0]["rows"] == []
    assert payload["stage1"][0]["stage"] == "stage1"
    assert payload["stage2_by_stage1"][1]["rows"][0]["stage"] == "stage2"

    combined, stage_hashes = _walmart_relation_hashes(stage1_rows, stage2_rows)
    assert stage_hashes == {
        "stage1": "dd4c798d0112c8ad385a0ba387ef7dfb84ae14ef636626415ecee7e52d620e22",
        "stage2_by_stage1": (
            "13b78f1446354585638a447c6263657a7e14c579e2cb4c7b0dcc14fce27b6562"
        ),
    }
    assert combined == (
        "d3f8f9d4041a69cc862f50500d8149475aea57fe9deb40a6186a20cb385a3284"
    )
    assert _walmart_relation_hashes(
        list(reversed(stage1_rows)), list(reversed(stage2_rows))
    ) == (combined, stage_hashes)

    changed_stage1 = [dict(row) for row in stage1_rows]
    changed_stage1[0]["current_markdown"] = "100.01"
    changed_combined, changed_hashes = _walmart_relation_hashes(
        changed_stage1, stage2_rows
    )
    assert changed_hashes["stage1"] != stage_hashes["stage1"]
    assert changed_hashes["stage2_by_stage1"] == stage_hashes["stage2_by_stage1"]
    assert changed_combined != combined

    changed_stage2 = [dict(row) for row in stage2_rows]
    changed_stage2[0]["sales_t0"] = "18452.41"
    changed_combined, changed_hashes = _walmart_relation_hashes(
        stage1_rows, changed_stage2
    )
    assert changed_hashes["stage1"] == stage_hashes["stage1"]
    assert changed_hashes["stage2_by_stage1"] != stage_hashes["stage2_by_stage1"]
    assert changed_combined != combined


def test_walmart_relation_payload_rejects_duplicate_and_orphan_identities() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        _walmart_relation_payload,
    )

    stage1_rows, stage2_rows = _walmart_relation_fixture()
    with pytest.raises(ValueError, match="duplicate Stage-1"):
        _walmart_relation_payload([*stage1_rows, dict(stage1_rows[0])], stage2_rows)
    with pytest.raises(ValueError, match="duplicate Stage-2"):
        _walmart_relation_payload(stage1_rows, [*stage2_rows, dict(stage2_rows[0])])
    orphan = dict(stage2_rows[0], store=9)
    with pytest.raises(ValueError, match="orphan Stage-2"):
        _walmart_relation_payload(stage1_rows, [orphan])


def test_walmart_relation_payload_keeps_all_160_stage1_groups() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        _walmart_relation_payload,
    )

    event_dates = [
        (date.fromisoformat("2011-11-04") + timedelta(days=7 * index)).isoformat()
        for index in range(16)
    ]
    stage1_rows = []
    for store in [*range(1, 10), 22]:
        for event_date in event_dates:
            stage1_rows.append(
                {
                    "store": store,
                    "event_date": event_date,
                    "comparison_date": (
                        date.fromisoformat(event_date) - timedelta(days=28)
                    ).isoformat(),
                    "store_type": "B" if store == 22 else "A",
                    "size": 119557 if store == 22 else 100000,
                    "current_markdown": "0.00",
                    "prior_markdown": "0.00",
                    "markdown_delta": "0.00",
                    "markdown_intensity_delta": "0.000000000000",
                }
            )
    _, fixture_stage2 = _walmart_relation_fixture()
    stage2_rows = [dict(fixture_stage2[0], dept=dept) for dept in range(1, 21)]
    payload = _walmart_relation_payload(stage1_rows, stage2_rows)
    groups = payload["stage2_by_stage1"]
    assert len(groups) == 160
    assert sum(bool(group["rows"]) for group in groups) == 1
    selected = next(group for group in groups if group["rows"])
    assert selected["stage1_key"] == [22, "2012-02-03"]
    assert [row["dept"] for row in selected["rows"]] == list(range(1, 21))


def test_walmart_pandas_store22_full_relation_regression(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / "oracle")
    run = execute_walmart_pandas(WALMART_FAMILY, bundle)

    assert run.full_answer["event_date"] == "2012-02-03"
    assert run.full_answer["store"] == 22
    assert run.full_answer["dept"] == 5
    assert run.full_answer["delayed_rebound"] == 6965.855
    assert run.candidate_count == 160
    assert run.winner_key == (22, "2012-02-03")
    assert run.runner_up_key == (22, "2012-01-06")
    assert run.winner_margin == 501.16120344271

    answer = run.full_answer
    assert answer["window_start"] == "2011-11-04"
    assert answer["window_end"] == "2012-02-24"
    assert answer["horizon_start"] == "2011-10-07"
    assert answer["horizon_end"] == "2012-03-16"
    assert answer["stage1_candidate_count"] == 160
    assert answer["stage1_store_count"] == 10
    assert answer["stage1_date_count"] == 16
    assert answer["stage1_winner_key"] == [22, "2012-02-03"]
    assert answer["stage1_runner_up_key"] == [22, "2012-01-06"]
    assert answer["stage1_winner_inputs"] == {
        "store": 22,
        "event_date": "2012-02-03",
        "comparison_date": "2012-01-06",
        "size": 119557,
        "current_markdown": "160510.61",
        "prior_markdown": "50296.64",
    }
    assert answer["stage1_winner_markdown_intensity_delta"] == 921.85292371003
    assert answer["stage1_winner_margin"] == 501.16120344271
    assert answer["stage2_complete_department_count"] == 20
    assert answer["stage2_winner_key"] == [22, "2012-02-03", 5]
    assert answer["stage2_runner_up_key"] == [22, "2012-02-03", 1]
    assert answer["stage2_winner_inputs"] == {
        "store": 22,
        "dept": 5,
        "date_t0": "2012-02-03",
        "date_t7": "2012-02-10",
        "date_t14": "2012-02-17",
        "date_t21": "2012-02-24",
        "sales_t0": "18452.40",
        "sales_t7": "18404.38",
        "sales_t14": "29568.25",
        "sales_t21": "21220.24",
    }
    assert answer["stage2_winner_margin"] == 6965.855
    assert set(answer) == {
        "event_date",
        "store",
        "dept",
        "delayed_rebound",
        "window_start",
        "window_end",
        "horizon_start",
        "horizon_end",
        "stage1_candidate_count",
        "stage1_store_count",
        "stage1_date_count",
        "stage1_winner_key",
        "stage1_runner_up_key",
        "stage1_winner_inputs",
        "stage1_winner_markdown_intensity_delta",
        "stage1_winner_margin",
        "stage2_complete_department_count",
        "stage2_winner_key",
        "stage2_runner_up_key",
        "stage2_winner_inputs",
        "stage2_winner_margin",
        "stage_relations_sha256",
        "candidate_relation_sha256",
    }
    for digest in [
        *answer["stage_relations_sha256"].values(),
        answer["candidate_relation_sha256"],
    ]:
        assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert answer["candidate_relation_sha256"] == run.candidate_relation_sha256


def _stage1_selector_fixture():
    event_dates = [
        (date.fromisoformat("2012-01-06") + timedelta(days=7 * index)).isoformat()
        for index in range(8)
    ]
    rows = [
        {"store": store, "event_date": event_date}
        for store in range(1, 11)
        for event_date in event_dates
    ]
    ranks = {
        (row["store"], row["event_date"]): -index for index, row in enumerate(rows)
    }
    return rows, ranks


def _stage2_selector_fixture():
    rows = [
        {"store": 22, "event_date": "2012-02-03", "dept": dept} for dept in range(1, 21)
    ]
    ranks = {
        (row["store"], row["event_date"], row["dept"]): -row["dept"] for row in rows
    }
    return rows, ranks


def test_walmart_pandas_stage1_ranking_uses_date_then_store_tie_breaks() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _rank_stage1

    rows, ranks = _stage1_selector_fixture()
    early = "2012-01-06"
    later = "2012-01-13"
    ranks[(9, early)] = 10**15
    ranks[(1, early)] = 10**15
    ranks[(1, later)] = 10**15
    ranked = _rank_stage1(rows, ranks)
    assert [(row["store"], row["event_date"]) for row in ranked[:3]] == [
        (1, early),
        (9, early),
        (1, later),
    ]


def test_walmart_pandas_stage1_rejects_margin_below_ten() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _select_stage1

    rows, ranks = _stage1_selector_fixture()
    ranks[(1, "2012-01-06")] = 20 * 10**12
    ranks[(2, "2012-01-06")] = 11 * 10**12 + 1
    with pytest.raises(ValueError, match="Stage-1 winner margin"):
        _select_stage1(rows, ranks)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("candidate_count", "candidate support"),
        ("store_count", "store support"),
        ("date_count", "date support"),
        ("non_positive", "winner must be positive"),
        ("missing_runner", "winner and runner"),
    ],
)
def test_walmart_pandas_stage1_support_positivity_and_runner_fail_closed(
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _select_stage1

    rows, ranks = _stage1_selector_fixture()
    if case == "candidate_count":
        rows = rows[:29]
    elif case == "store_count":
        rows = [row for row in rows if row["store"] <= 9]
    elif case == "date_count":
        last_date = max(row["event_date"] for row in rows)
        rows = [row for row in rows if row["event_date"] != last_date]
    elif case == "non_positive":
        ranks = {key: 0 for key in ranks}
    elif case == "missing_runner":
        rows = rows[:1]
    else:  # pragma: no cover
        raise AssertionError(case)
    with pytest.raises(ValueError, match=message):
        _select_stage1(rows, ranks)


def test_walmart_pandas_stage2_ranking_uses_department_tie_break() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _rank_stage2

    rows, ranks = _stage2_selector_fixture()
    ranks[(22, "2012-02-03", 2)] = 10**6
    ranks[(22, "2012-02-03", 1)] = 10**6
    ranked = _rank_stage2((22, "2012-02-03"), rows, ranks)
    assert [row["dept"] for row in ranked[:2]] == [1, 2]


def test_walmart_pandas_stage2_rejects_margin_below_five_hundred() -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _select_stage2

    rows, ranks = _stage2_selector_fixture()
    ranks[(22, "2012-02-03", 1)] = 1_000_000
    ranks[(22, "2012-02-03", 2)] = 500_001
    with pytest.raises(ValueError, match="Stage-2 winner margin"):
        _select_stage2((22, "2012-02-03"), rows, ranks)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("department_count", "department support"),
        ("non_positive", "winner must be positive"),
        ("missing_runner", "winner and runner"),
    ],
)
def test_walmart_pandas_stage2_support_positivity_and_runner_fail_closed(
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import _select_stage2

    rows, ranks = _stage2_selector_fixture()
    if case == "department_count":
        rows = rows[:19]
    elif case == "non_positive":
        ranks = {key: 0 for key in ranks}
    elif case == "missing_runner":
        rows = rows[:1]
    else:  # pragma: no cover
        raise AssertionError(case)
    with pytest.raises(ValueError, match=message):
        _select_stage2((22, "2012-02-03"), rows, ranks)


def test_walmart_dual_oracle_negative_sales_participate_in_stage2_arithmetic(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "negative-sales")
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "train",
        lambda frame: frame.assign(
            Weekly_Sales=frame["Weekly_Sales"].mask(
                frame["Dept"].eq("5") & frame["Date"].eq("2012-02-03"),
                "-18452.40",
            )
        ),
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.full_answer["delayed_rebound"] == 25418.255
    assert run.full_answer["stage2_winner_inputs"]["sales_t0"] == "-18452.40"


@pytest.mark.parametrize("markdown", ["NA", "-0.01"])
def test_walmart_dual_oracle_missing_or_negative_markdown_excludes_only_affected_keys(
    tmp_path: Path,
    markdown: str,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / f"markdown-{markdown}")
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "features",
        lambda frame: frame.assign(
            MarkDown1=frame["MarkDown1"].mask(
                frame["Store"].eq("1") & frame["Date"].eq("2011-11-04"),
                markdown,
            )
        ),
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.candidate_count == 158
    assert run.winner_key == (22, "2012-02-03")


def test_walmart_dual_oracle_missing_t21_excludes_only_that_department(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "missing-t21", department_count=21)
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "train",
        lambda frame: frame.loc[
            ~(frame["Dept"].eq("21") & frame["Date"].eq("2012-02-24"))
        ].copy(),
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.full_answer["stage2_complete_department_count"] == 20
    assert run.full_answer["dept"] == 5


def test_walmart_dual_oracle_is_invariant_to_all_source_row_orders(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "shuffle")
    original, _ = _run_walmart_dual_oracle(bundle)
    for seed, role in enumerate(("train", "features", "stores"), start=11):
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            role,
            lambda frame, seed=seed: frame.sample(
                frac=1, random_state=seed
            ).reset_index(drop=True),
        )
    shuffled, _ = _run_walmart_dual_oracle(replace(bundle))
    assert shuffled == original


def test_walmart_dual_oracle_unknown_family_fails_explicitly(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / "unknown-family")
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match="unknown Walmart operator family"):
            execute("unknown", bundle)


@pytest.mark.parametrize(
    "case",
    ["missing_train", "missing_features", "missing_stores", "extra_role"],
)
def test_walmart_dual_oracle_requires_exact_table_roles(
    tmp_path: Path,
    case: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / case)
    roles = dict(bundle.table_roles)
    if case.startswith("missing_"):
        roles.pop(case.removeprefix("missing_"))
    else:
        roles["unexpected"] = "stores.csv"
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match="table roles"):
            execute(WALMART_FAMILY, replace(bundle, table_roles=roles))


@pytest.mark.parametrize("role", ["train", "features", "stores"])
def test_walmart_dual_oracle_rejects_missing_role_file(
    tmp_path: Path,
    role: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"missing-file-{role}")
    path = bundle.bundle_dir / bundle.table_roles[role]
    path.unlink()
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(FileNotFoundError, match=path.name):
            execute(WALMART_FAMILY, bundle)


@pytest.mark.parametrize(
    ("role", "column"),
    [
        ("train", "Weekly_Sales"),
        ("features", "MarkDown5"),
        ("stores", "Type"),
    ],
)
def test_walmart_dual_oracle_rejects_missing_required_columns(
    tmp_path: Path,
    role: str,
    column: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"missing-{role}-{column}")
    bundle = _rewrite_walmart_oracle_csv(
        bundle, role, lambda frame: frame.drop(columns=column)
    )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match=f"{role}.*missing columns"):
            execute(WALMART_FAMILY, bundle)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("missing_key", "context keys"),
        ("extra_key", "context keys"),
        ("malformed_date", "ISO date-only"),
        ("non_friday", "Friday"),
        ("window_order", "window_start.*window_end"),
        ("horizon_start", "horizon_start"),
        ("horizon_end", "horizon_end"),
    ],
)
def test_walmart_dual_oracle_rejects_invalid_context_and_horizon(
    tmp_path: Path,
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"context-{case}")
    context = dict(bundle.context)
    if case == "missing_key":
        context.pop("horizon_end")
    elif case == "extra_key":
        context["extra"] = "2012-01-06"
    elif case == "malformed_date":
        context["window_start"] = "not-a-date"
    elif case == "non_friday":
        context["window_start"] = "2011-11-05"
    elif case == "window_order":
        context["window_start"] = context["window_end"]
    elif case == "horizon_start":
        context["horizon_start"] = "2011-10-14"
    elif case == "horizon_end":
        context["horizon_end"] = "2012-03-09"
    else:  # pragma: no cover
        raise AssertionError(case)
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(WALMART_FAMILY, replace(bundle, context=context))


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("duplicate_features", "duplicate Store,Date"),
        ("duplicate_stores", "duplicate Store"),
        ("duplicate_train", "duplicate Store,Dept,Date"),
        ("malformed_feature_date", "ISO date-only"),
        ("non_friday_train_date", "Friday"),
        ("invalid_feature_store", "positive integer"),
        ("invalid_train_dept", "positive integer"),
        ("invalid_store_size", "positive integer"),
        ("empty_store_type", "stores.Type"),
        ("unicode_whitespace_store_type", "stores.Type"),
        ("invalid_feature_holiday", "IsHoliday"),
        ("holiday_mismatch", "IsHoliday"),
        ("unknown_feature_store", "unknown Store"),
        ("unknown_train_store", "unknown Store"),
        ("missing_train_feature", "matching feature"),
        ("malformed_losing_markdown", "money"),
        ("malformed_losing_sales", "money"),
        ("out_of_domain_losing_markdown", r"DECIMAL\(18,2\)"),
        ("out_of_domain_losing_sales", r"DECIMAL\(18,2\)"),
        ("out_of_horizon_feature", "outside horizon"),
        ("out_of_horizon_train", "outside horizon"),
    ],
)
def test_walmart_dual_oracle_independently_rejects_invalid_bundle_rows(
    tmp_path: Path,
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"invalid-{case}")
    if case == "duplicate_features":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif case == "duplicate_stores":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "stores",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif case == "duplicate_train":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: pd.concat([frame, frame.iloc[[0]]], ignore_index=True),
        )
    elif case == "malformed_feature_date":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "not-a-date")
            ),
        )
    elif case == "non_friday_train_date":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "2012-02-04")
            ),
        )
    elif case == "invalid_feature_store":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "1.5")
            ),
        )
    elif case == "invalid_train_dept":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(Dept=frame["Dept"].mask(frame.index == 0, "0")),
        )
    elif case == "invalid_store_size":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "stores",
            lambda frame: frame.assign(Size=frame["Size"].mask(frame.index == 0, "0")),
        )
    elif case == "empty_store_type":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "stores",
            lambda frame: frame.assign(
                Type=frame["Type"].mask(frame.index == 0, "   ")
            ),
        )
    elif case == "unicode_whitespace_store_type":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "stores",
            lambda frame: pd.concat(
                [
                    frame,
                    pd.DataFrame([{"Store": "99", "Type": "\u00a0", "Size": "100000"}]),
                ],
                ignore_index=True,
            ),
        )
    elif case == "invalid_feature_holiday":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                IsHoliday=frame["IsHoliday"].mask(frame.index == 0, "MAYBE")
            ),
        )
    elif case == "holiday_mismatch":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                IsHoliday=frame["IsHoliday"].mask(frame.index == 0, "TRUE")
            ),
        )
    elif case == "unknown_feature_store":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "999")
            ),
        )
    elif case == "unknown_train_store":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame.index == 0, "999")
            ),
        )
    elif case == "missing_train_feature":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.loc[
                ~(frame["Store"].eq("22") & frame["Date"].eq("2012-02-24"))
            ].copy(),
        )
    elif case == "malformed_losing_markdown":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown3=frame["MarkDown3"].mask(frame.index == 0, "1.234")
            ),
        )
    elif case == "malformed_losing_sales":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Weekly_Sales=frame["Weekly_Sales"].mask(
                    frame["Dept"].eq("1") & frame["Date"].eq("2012-02-03"),
                    "NaN",
                )
            ),
        )
    elif case == "out_of_domain_losing_markdown":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown3=frame["MarkDown3"].mask(
                    frame.index == 0, "10000000000000000.00"
                )
            ),
        )
    elif case == "out_of_domain_losing_sales":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Weekly_Sales=frame["Weekly_Sales"].mask(
                    frame["Dept"].eq("1") & frame["Date"].eq("2012-02-03"),
                    "10000000000000000.00",
                )
            ),
        )
    elif case == "out_of_horizon_feature":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "2012-03-16")
            ),
        )
    elif case == "out_of_horizon_train":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Date=frame["Date"].mask(frame.index == 0, "2012-03-16")
            ),
        )
    else:  # pragma: no cover
        raise AssertionError(case)

    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises((ValueError, FileNotFoundError), match=message):
            execute(WALMART_FAMILY, bundle)


def test_walmart_dual_oracle_bounds_store_ids_to_signed_hugeint(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    maximum = str(2**127 - 1)
    accepted = _write_walmart_oracle_bundle(tmp_path / "store-maximum")
    for role in ("stores", "features", "train"):
        accepted = _rewrite_walmart_oracle_csv(
            accepted,
            role,
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame["Store"].eq("22"), maximum)
            ),
        )
    accepted_run, _ = _run_walmart_dual_oracle(accepted)
    assert accepted_run.winner_key[0] == int(maximum)

    outside = str(2**127)
    rejected = _write_walmart_oracle_bundle(tmp_path / "store-outside")
    for role in ("stores", "features", "train"):
        rejected = _rewrite_walmart_oracle_csv(
            rejected,
            role,
            lambda frame: frame.assign(
                Store=frame["Store"].mask(frame["Store"].eq("22"), outside)
            ),
        )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match="HUGEINT"):
            execute(WALMART_FAMILY, rejected)


def test_walmart_dual_oracle_bounds_department_ids_to_signed_hugeint(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    maximum = str(2**127 - 1)
    accepted = _write_walmart_oracle_bundle(tmp_path / "dept-maximum")
    accepted = _rewrite_walmart_oracle_csv(
        accepted,
        "train",
        lambda frame: frame.assign(
            Dept=frame["Dept"].mask(frame["Dept"].eq("20"), maximum)
        ),
    )
    accepted_run, _ = _run_walmart_dual_oracle(accepted)
    assert accepted_run.full_answer["stage2_complete_department_count"] == 20

    outside = str(2**127)
    rejected = _write_walmart_oracle_bundle(tmp_path / "dept-outside")
    rejected = _rewrite_walmart_oracle_csv(
        rejected,
        "train",
        lambda frame: frame.assign(
            Dept=frame["Dept"].mask(frame["Dept"].eq("20"), outside)
        ),
    )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match="HUGEINT"):
            execute(WALMART_FAMILY, rejected)


def test_walmart_dual_oracle_bounds_store_sizes_to_signed_hugeint(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    maximum = str(2**127 - 1)
    accepted = _write_walmart_oracle_bundle(tmp_path / "size-maximum")
    accepted = _rewrite_walmart_oracle_csv(
        accepted,
        "stores",
        lambda frame: frame.assign(
            Size=frame["Size"].mask(frame["Store"].eq("1"), maximum)
        ),
    )
    accepted_run, _ = _run_walmart_dual_oracle(accepted)
    assert accepted_run.winner_key == (
        22,
        "2012-02-03",
    )

    outside = str(2**127)
    rejected = _write_walmart_oracle_bundle(tmp_path / "size-outside")
    rejected = _rewrite_walmart_oracle_csv(
        rejected,
        "stores",
        lambda frame: frame.assign(
            Size=frame["Size"].mask(frame["Store"].eq("1"), outside)
        ),
    )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match="HUGEINT"):
            execute(WALMART_FAMILY, rejected)


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("money", "money"),
        ("store", "positive integer"),
        ("dept", "positive integer"),
        ("size", "positive integer"),
    ],
)
def test_walmart_dual_oracle_rejects_unicode_numeric_text(
    tmp_path: Path,
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"unicode-{case}")
    if case == "money":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown3=frame["MarkDown3"].mask(frame.index == 0, "١.٢٣")
            ),
        )
    elif case == "store":
        for role in ("stores", "features", "train"):
            bundle = _rewrite_walmart_oracle_csv(
                bundle,
                role,
                lambda frame: frame.assign(
                    Store=frame["Store"].mask(frame["Store"].eq("22"), "1١")
                ),
            )
    elif case == "dept":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Dept=frame["Dept"].mask(frame["Dept"].eq("20"), "9١")
            ),
        )
    elif case == "size":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "stores",
            lambda frame: frame.assign(
                Size=frame["Size"].mask(frame["Store"].eq("1"), "1١")
            ),
        )
    else:  # pragma: no cover
        raise AssertionError(case)

    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(WALMART_FAMILY, bundle)


def _append_walmart_stage2_group(
    bundle,
    *,
    store: int,
    event_date: str,
    departments: tuple[int, ...],
    late_sales: dict[int, str] | None = None,
):
    path = bundle.bundle_dir / bundle.table_roles["train"]
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    t0 = date.fromisoformat(event_date)
    rows = []
    late_sales = late_sales or {}
    for dept in departments:
        for offset in (0, 7, 14, 21):
            rows.append(
                {
                    "Store": str(store),
                    "Dept": str(dept),
                    "Date": (t0 + timedelta(days=offset)).isoformat(),
                    "Weekly_Sales": (
                        late_sales.get(dept, "0.00") if offset == 14 else "0.00"
                    ),
                    "IsHoliday": "FALSE",
                }
            )
    pd.concat([frame, pd.DataFrame(rows)], ignore_index=True).to_csv(path, index=False)
    return replace(bundle)


def test_walmart_duckdb_sql_exact_money_and_half_even_contract() -> None:
    import duckdb

    from public_mtts_generator.v2.static.oracles.walmart import (
        _install_walmart_duckdb_contract,
    )

    connection = duckdb.connect()
    try:
        _install_walmart_duckdb_contract(connection)
        half_even_cases = (
            (110_213_970, 119_557, 921_852_923_710_030),
            (10, 16_384, 610_351_562),
            (30, 16_384, 1_831_054_688),
            (-10, 16_384, -610_351_562),
            (-30, 16_384, -1_831_054_688),
        )
        for numerator, denominator, expected in half_even_cases:
            value, value_type = connection.execute(
                """
                SELECT
                    walmart_half_even_scaled12(?, ?),
                    typeof(walmart_half_even_scaled12(?, ?))
                """,
                [numerator, denominator, numerator, denominator],
            ).fetchone()
            assert value == expected
            assert value_type == "HUGEINT"

        accepted = {
            "9999999999999999.99": 999_999_999_999_999_999,
            "-9999999999999999.99": -999_999_999_999_999_999,
            "0000000000000001.20": 120,
            "1.2": 120,
            "-3.25": -325,
        }
        for token, expected in accepted.items():
            grammar, cents = connection.execute(
                "SELECT walmart_money_grammar(?), walmart_exact_cents(?)",
                [token, token],
            ).fetchone()
            assert grammar is True
            assert cents == expected

        for token in (
            "1.234",
            "+1",
            "1e3",
            " 1.00",
            "1.00 ",
            "",
            "NA",
            "na",
            "١.٢٣",
            None,
        ):
            assert (
                connection.execute(
                    "SELECT walmart_money_grammar(?)", [token]
                ).fetchone()[0]
                is False
            )
        for token in (
            "10000000000000000.00",
            "-10000000000000000.00",
        ):
            grammar, in_domain = connection.execute(
                """
                SELECT
                    walmart_money_grammar(?),
                    TRY_CAST(? AS DECIMAL(18,2)) IS NOT NULL
                """,
                [token, token],
            ).fetchone()
            assert grammar is True
            assert in_domain is False
    finally:
        connection.close()


def test_walmart_dual_oracle_store22_full_relation_and_hashes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.oracles.walmart as module

    bundle = _write_walmart_oracle_bundle(tmp_path / "dual-store22")
    captured: dict[str, list[dict[str, object]]] = {}
    original_hashes = module._walmart_relation_hashes

    def capture_hash_inputs(stage1_rows, stage2_rows):
        captured["stage1"] = list(stage1_rows)
        captured["stage2"] = list(stage2_rows)
        return original_hashes(captured["stage1"], captured["stage2"])

    monkeypatch.setattr(module, "_walmart_relation_hashes", capture_hash_inputs)
    pandas_run = module.execute_walmart_pandas(WALMART_FAMILY, bundle)
    duckdb_run = module.execute_walmart_duckdb(WALMART_FAMILY, bundle)
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    assert_oracle_runs_match(pandas_run, duckdb_run)
    assert duckdb_run == pandas_run
    assert duckdb_run.full_answer["delayed_rebound"] == 6965.855
    assert duckdb_run.full_answer["stage1_winner_markdown_intensity_delta"] == (
        921.85292371003
    )
    assert duckdb_run.candidate_count == 160
    assert duckdb_run.winner_key == (22, "2012-02-03")
    assert duckdb_run.runner_up_key == (22, "2012-01-06")
    assert duckdb_run.full_answer["candidate_relation_sha256"] == (
        duckdb_run.candidate_relation_sha256
    )

    payload = module._walmart_relation_payload(captured["stage1"], captured["stage2"])
    groups = payload["stage2_by_stage1"]
    assert len(groups) == 160
    assert sum(bool(group["rows"]) for group in groups) == 1
    assert sum(not group["rows"] for group in groups) == 159
    selected = next(group for group in groups if group["rows"])
    assert selected["stage1_key"] == [22, "2012-02-03"]
    assert len(selected["rows"]) == 20


def test_walmart_dual_oracle_canonicalizes_one_decimal_money(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "one-decimal")
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "features",
        lambda frame: frame.assign(
            MarkDown2=frame["MarkDown2"].mask(
                frame["Store"].eq("22") & frame["Date"].eq("2012-02-03"),
                "1.2",
            )
        ),
    )
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "train",
        lambda frame: frame.assign(
            Weekly_Sales=frame["Weekly_Sales"].mask(
                frame["Dept"].eq("5") & frame["Date"].eq("2012-02-03"),
                "-18452.4",
            )
        ),
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.full_answer["stage1_winner_inputs"]["current_markdown"] == ("160511.81")
    assert run.full_answer["stage2_winner_inputs"]["sales_t0"] == "-18452.40"
    assert run.full_answer["delayed_rebound"] == 25418.255


def test_walmart_dual_oracle_accepts_decimal18_boundary_on_losing_rows(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "decimal18-boundary")
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "features",
        lambda frame: frame.assign(
            MarkDown3=frame["MarkDown3"].mask(
                frame["Store"].eq("1") & frame["Date"].eq("2011-10-07"),
                "9999999999999999.99",
            )
        ),
    )
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "train",
        lambda frame: frame.assign(
            Weekly_Sales=frame["Weekly_Sales"].mask(
                frame["Dept"].eq("20") & frame["Date"].eq("2012-02-03"),
                "9999999999999999.99",
            )
        ),
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.winner_key == (22, "2012-02-03")
    assert run.full_answer["dept"] == 5


def test_walmart_duckdb_hashes_stage2_for_losing_stage1_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.oracles.walmart as module

    bundle = _write_walmart_oracle_bundle(tmp_path / "losing-stage1-group")
    bundle = _append_walmart_stage2_group(
        bundle,
        store=1,
        event_date="2012-01-06",
        departments=(99,),
        late_sales={99: "10.00"},
    )
    captured: dict[str, list[dict[str, object]]] = {}
    original_hashes = module._walmart_relation_hashes

    def capture_hash_inputs(stage1_rows, stage2_rows):
        captured["stage1"] = list(stage1_rows)
        captured["stage2"] = list(stage2_rows)
        return original_hashes(captured["stage1"], captured["stage2"])

    monkeypatch.setattr(module, "_walmart_relation_hashes", capture_hash_inputs)
    run = module.execute_walmart_duckdb(WALMART_FAMILY, bundle)
    payload = module._walmart_relation_payload(captured["stage1"], captured["stage2"])
    losing = next(
        group
        for group in payload["stage2_by_stage1"]
        if group["stage1_key"] == [1, "2012-01-06"]
    )
    assert [row["dept"] for row in losing["rows"]] == [99]
    assert losing["rows"][0]["delayed_rebound"] == "5.000"
    assert run.winner_key == (22, "2012-02-03")


def test_walmart_dual_oracle_losing_stage1_cent_changes_only_stage1_hash(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "losing-stage1-cent")
    original, _ = _run_walmart_dual_oracle(bundle)
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "features",
        lambda frame: frame.assign(
            MarkDown1=frame["MarkDown1"].mask(
                frame["Store"].eq("1") & frame["Date"].eq("2011-11-04"),
                "0.01",
            )
        ),
    )
    changed, _ = _run_walmart_dual_oracle(bundle)
    assert changed.winner_key == original.winner_key
    assert changed.runner_up_key == original.runner_up_key
    assert {
        field: changed.full_answer[field]
        for field in ("event_date", "store", "dept", "delayed_rebound")
    } == {
        field: original.full_answer[field]
        for field in ("event_date", "store", "dept", "delayed_rebound")
    }
    assert (
        changed.full_answer["stage_relations_sha256"]["stage1"]
        != original.full_answer["stage_relations_sha256"]["stage1"]
    )
    assert (
        changed.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
        == original.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
    )
    assert changed.candidate_relation_sha256 != original.candidate_relation_sha256


def test_walmart_dual_oracle_losing_nonselected_stage2_cent_changes_only_stage2_hash(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "losing-stage2-cent")
    bundle = _append_walmart_stage2_group(
        bundle,
        store=1,
        event_date="2012-01-06",
        departments=(99,),
        late_sales={99: "10.00"},
    )
    original, _ = _run_walmart_dual_oracle(bundle)
    bundle = _rewrite_walmart_oracle_csv(
        bundle,
        "train",
        lambda frame: frame.assign(
            Weekly_Sales=frame["Weekly_Sales"].mask(
                frame["Store"].eq("1")
                & frame["Dept"].eq("99")
                & frame["Date"].eq("2012-01-06"),
                "0.01",
            )
        ),
    )
    changed, _ = _run_walmart_dual_oracle(bundle)
    assert changed.winner_key == original.winner_key
    assert changed.runner_up_key == original.runner_up_key
    assert {
        field: changed.full_answer[field]
        for field in ("event_date", "store", "dept", "delayed_rebound")
    } == {
        field: original.full_answer[field]
        for field in ("event_date", "store", "dept", "delayed_rebound")
    }
    assert (
        changed.full_answer["stage_relations_sha256"]["stage1"]
        == original.full_answer["stage_relations_sha256"]["stage1"]
    )
    assert (
        changed.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
        != original.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
    )
    assert changed.candidate_relation_sha256 != original.candidate_relation_sha256


def test_walmart_dual_oracle_stage1_date_then_store_tie_ordering(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "stage1-tie-order")

    def mutate(frame: pd.DataFrame) -> pd.DataFrame:
        values = frame["MarkDown1"].copy()
        replacements = {
            ("1", "2011-11-04"): "300000.00",
            ("2", "2011-11-04"): "150000.00",
            ("3", "2011-11-04"): "150000.00",
            ("1", "2011-11-11"): "150000.00",
        }
        for (store, event_date), value in replacements.items():
            values = values.mask(
                frame["Store"].eq(store) & frame["Date"].eq(event_date), value
            )
        return frame.assign(MarkDown1=values)

    bundle = _rewrite_walmart_oracle_csv(bundle, "features", mutate)
    bundle = _append_walmart_stage2_group(
        bundle,
        store=1,
        event_date="2011-11-04",
        departments=tuple(range(1, 21)),
        late_sales={1: "20000.00", 2: "12000.00"},
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.winner_key == (1, "2011-11-04")
    assert run.runner_up_key == (2, "2011-11-04")


def test_walmart_dual_oracle_stage2_department_tie_ordering(
    tmp_path: Path,
) -> None:
    bundle = _write_walmart_oracle_bundle(tmp_path / "stage2-tie-order")

    def mutate(frame: pd.DataFrame) -> pd.DataFrame:
        sales = pd.Series("0.00", index=frame.index)
        late = frame["Date"].eq("2012-02-17")
        for dept, value in {
            "1": "20000.00",
            "2": "12000.00",
            "3": "12000.00",
            "5": "10000.00",
        }.items():
            sales = sales.mask(late & frame["Dept"].eq(dept), value)
        return frame.assign(Weekly_Sales=sales)

    bundle = _rewrite_walmart_oracle_csv(bundle, "train", mutate)
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.full_answer["stage2_winner_key"] == [22, "2012-02-03", 1]
    assert run.full_answer["stage2_runner_up_key"] == [22, "2012-02-03", 2]


@pytest.mark.parametrize(
    ("stage", "message"),
    [("stage1", "Stage-1 winner margin"), ("stage2", "Stage-2 winner margin")],
)
def test_walmart_dual_oracle_exact_top_ties_fail_margin_gate(
    tmp_path: Path,
    stage: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"{stage}-exact-tie")
    if stage == "stage1":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(
                    frame["Store"].isin(("1", "2")) & frame["Date"].eq("2011-11-04"),
                    "300000.00",
                )
            ),
        )
    else:
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(
                Weekly_Sales=pd.Series("0.00", index=frame.index).mask(
                    frame["Dept"].isin(("1", "2")) & frame["Date"].eq("2012-02-17"),
                    "20000.00",
                )
            ),
        )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(WALMART_FAMILY, bundle)


@pytest.mark.parametrize(
    ("runner_markdown", "accepted"),
    [("199000.01", False), ("199000.00", True)],
)
def test_walmart_dual_oracle_stage1_exact_margin_threshold(
    tmp_path: Path,
    runner_markdown: str,
    accepted: bool,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"stage1-margin-{runner_markdown}")

    def mutate(frame: pd.DataFrame) -> pd.DataFrame:
        values = frame["MarkDown1"].copy()
        values = values.mask(
            frame["Store"].eq("1") & frame["Date"].eq("2011-11-04"),
            "200000.00",
        )
        values = values.mask(
            frame["Store"].eq("2") & frame["Date"].eq("2011-11-04"),
            runner_markdown,
        )
        return frame.assign(MarkDown1=values)

    bundle = _rewrite_walmart_oracle_csv(bundle, "features", mutate)
    if not accepted:
        for execute in (execute_walmart_pandas, execute_walmart_duckdb):
            with pytest.raises(ValueError, match="Stage-1 winner margin"):
                execute(WALMART_FAMILY, bundle)
        return

    bundle = _append_walmart_stage2_group(
        bundle,
        store=1,
        event_date="2011-11-04",
        departments=tuple(range(1, 21)),
        late_sales={1: "20000.00", 2: "12000.00"},
    )
    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.winner_key == (1, "2011-11-04")
    assert run.winner_margin == 10.0


@pytest.mark.parametrize(
    ("runner_sales", "accepted"),
    [("19000.01", False), ("19000.00", True)],
)
def test_walmart_dual_oracle_stage2_exact_margin_threshold(
    tmp_path: Path,
    runner_sales: str,
    accepted: bool,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    bundle = _write_walmart_oracle_bundle(tmp_path / f"stage2-margin-{runner_sales}")

    def mutate(frame: pd.DataFrame) -> pd.DataFrame:
        sales = pd.Series("0.00", index=frame.index)
        sales = sales.mask(
            frame["Dept"].eq("1") & frame["Date"].eq("2012-02-17"),
            "20000.00",
        )
        sales = sales.mask(
            frame["Dept"].eq("2") & frame["Date"].eq("2012-02-17"),
            runner_sales,
        )
        return frame.assign(Weekly_Sales=sales)

    bundle = _rewrite_walmart_oracle_csv(bundle, "train", mutate)
    if not accepted:
        for execute in (execute_walmart_pandas, execute_walmart_duckdb):
            with pytest.raises(ValueError, match="Stage-2 winner margin"):
                execute(WALMART_FAMILY, bundle)
        return

    run, _ = _run_walmart_dual_oracle(bundle)
    assert run.full_answer["stage2_winner_margin"] == 500.0


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("stage1_candidates", "candidate support"),
        ("stage1_stores", "store support"),
        ("stage1_dates", "date support"),
        ("stage1_positive", "Stage-1 winner must be positive"),
        ("stage2_departments", "department support"),
        ("stage2_positive", "Stage-2 winner must be positive"),
    ],
)
def test_walmart_dual_oracle_support_and_positivity_gates(
    tmp_path: Path,
    case: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )

    department_count = 19 if case == "stage2_departments" else 20
    bundle = _write_walmart_oracle_bundle(
        tmp_path / case, department_count=department_count
    )
    if case == "stage1_candidates":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(~frame["Store"].eq("22"), "NA")
            ),
        )
    elif case == "stage1_stores":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(frame["Store"].eq("1"), "NA")
            ),
        )
    elif case == "stage1_dates":
        allowed = {
            (date.fromisoformat("2011-10-07") + timedelta(days=7 * index)).isoformat()
            for index in range(11)
        }
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                MarkDown1=frame["MarkDown1"].mask(~frame["Date"].isin(allowed), "NA")
            ),
        )
    elif case == "stage1_positive":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "features",
            lambda frame: frame.assign(
                **{f"MarkDown{index}": "0.00" for index in range(1, 6)}
            ),
        )
    elif case == "stage2_positive":
        bundle = _rewrite_walmart_oracle_csv(
            bundle,
            "train",
            lambda frame: frame.assign(Weekly_Sales="1000.00"),
        )
    for execute in (execute_walmart_pandas, execute_walmart_duckdb):
        with pytest.raises(ValueError, match=message):
            execute(WALMART_FAMILY, bundle)


def test_walmart_duckdb_does_not_use_pandas_or_python_selection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.oracles.walmart as module

    bundle = _write_walmart_oracle_bundle(tmp_path / "duckdb-independent")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("DuckDB oracle used a forbidden Pandas path")

    for name in (
        "execute_walmart_pandas",
        "_parse_money_cents",
        "_parse_positive_integer_text",
        "_parse_friday",
        "_validate_context",
        "_bundle_paths",
        "_read_bundle_frames",
        "_validate_bundle",
        "_build_stage1_relation",
        "_rank_stage1",
        "_select_stage1",
        "_build_stage2_relation",
        "_rank_stage2",
        "_select_stage2",
        "_round_ratio_half_even",
    ):
        monkeypatch.setattr(module, name, forbidden)
    monkeypatch.setattr(module.pd, "read_csv", forbidden)

    run = module.execute_walmart_duckdb(WALMART_FAMILY, bundle)
    assert run.full_answer["delayed_rebound"] == 6965.855
    assert run.winner_key == (22, "2012-02-03")


@pytest.mark.skipif(
    not os.environ.get("WALMART_REAL_DATA_ROOT"),
    reason="WALMART_REAL_DATA_ROOT is required for frozen Walmart gold",
)
def test_walmart_real_calibrated_contexts() -> None:
    import stat
    from tempfile import TemporaryDirectory
    from zipfile import ZipFile

    from public_mtts_generator.v2.static.datasets.walmart import (
        WALMART_CONTEXTS,
        WALMART_RESERVE_CONTEXT,
        WalmartAdapter,
    )
    from public_mtts_generator.v2.static.operators.walmart import (
        WALMART_MARKDOWN_DELAYED_REBOUND,
    )
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    raw_root = Path(os.environ["WALMART_REAL_DATA_ROOT"])
    package_root = raw_root.parent
    manifest_path = package_root / "source_manifest.json"
    adapter = WalmartAdapter(raw_root)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert adapter.source_manifest_path == manifest_path
    assert manifest["manifest_schema_version"] == "walmart_source_manifest_v1"
    assert manifest["dataset"] == "walmart"
    assert manifest["provenance_status"] == "authenticated_kaggle"
    assert manifest["source_kind"] == "kaggle_competition_download_all"
    assert manifest["source_ref"] == "walmart-recruiting-store-sales-forecasting"
    assert manifest["authenticated_kaggle_download"] is True
    assert manifest["component_archives"] == WALMART_REAL_COMPONENT_SHA256
    assert manifest["raw_files"] == WALMART_REAL_RAW_SHA256
    assert manifest["rules_capture"] is None
    assert (
        manifest["redistribution_status"]
        == "internal_only_do_not_commit_raw_or_materialized_rows"
    )
    assert adapter.source_hashes() == {
        **{
            f"archive/{name}": digest
            for name, digest in WALMART_REAL_COMPONENT_SHA256.items()
        },
        **{f"raw/{name}": digest for name, digest in WALMART_REAL_RAW_SHA256.items()},
    }

    for archive_name, raw_name in (
        ("features.csv.zip", "features.csv"),
        ("train.csv.zip", "train.csv"),
    ):
        with ZipFile(package_root / "archive" / archive_name) as archive:
            regular_members = [
                member
                for member in archive.infolist()
                if stat.S_ISREG(member.external_attr >> 16)
            ]
            assert len(regular_members) == 1
            member = regular_members[0]
            assert Path(member.filename).name == raw_name
            assert archive.read(member) == (raw_root / raw_name).read_bytes()

    archive_stores = (package_root / "archive" / "stores.csv").read_bytes()
    raw_stores = (raw_root / "stores.csv").read_bytes()
    assert archive_stores == raw_stores
    assert (
        hashlib.sha256(archive_stores).hexdigest()
        == (WALMART_REAL_COMPONENT_SHA256["stores.csv"])
    )
    assert (
        hashlib.sha256(raw_stores).hexdigest() == WALMART_REAL_RAW_SHA256["stores.csv"]
    )

    expected_contexts = tuple(
        row["context"] for row in WALMART_REAL_CALIBRATED_ROWS[:5]
    )
    expected_reserve = WALMART_REAL_CALIBRATED_ROWS[5]["context"]
    assert WALMART_CONTEXTS == expected_contexts
    assert WALMART_RESERVE_CONTEXT == expected_reserve
    assert adapter.contexts(WALMART_MARKDOWN_DELAYED_REBOUND) == expected_contexts
    contexts = [
        *adapter.contexts(WALMART_MARKDOWN_DELAYED_REBOUND),
        WALMART_RESERVE_CONTEXT,
    ]
    assert contexts == [*expected_contexts, expected_reserve]
    assert len(contexts) == 6
    assert len({tuple(sorted(context.items())) for context in contexts}) == 6

    visible_fields = ("event_date", "store", "dept", "delayed_rebound")
    digest_pattern = re.compile(r"[0-9a-f]{64}\Z")
    with TemporaryDirectory(
        prefix="walmart-real-calibrated-", dir="/private/tmp"
    ) as temp_dir:
        for index, (context, expected) in enumerate(
            zip(contexts, WALMART_REAL_CALIBRATED_ROWS, strict=True)
        ):
            bundle = adapter.materialize(
                WALMART_MARKDOWN_DELAYED_REBOUND,
                context,
                Path(temp_dir) / f"context-{index}",
            )
            assert tuple(bundle.table_roles) == ("train", "features", "stores")
            pandas_run = execute_walmart_pandas(
                WALMART_MARKDOWN_DELAYED_REBOUND, bundle
            )
            duckdb_run = execute_walmart_duckdb(
                WALMART_MARKDOWN_DELAYED_REBOUND, bundle
            )

            assert_oracle_runs_match(pandas_run, duckdb_run)
            assert pandas_run == duckdb_run
            assert pandas_run.full_answer == duckdb_run.full_answer
            full = pandas_run.full_answer
            assert (
                full["stage_relations_sha256"]
                == duckdb_run.full_answer["stage_relations_sha256"]
            )
            assert pandas_run.candidate_relation_sha256 == (
                duckdb_run.candidate_relation_sha256
            )
            assert pandas_run.candidate_count == full["stage1_candidate_count"]
            assert pandas_run.winner_key == tuple(full["stage1_winner_key"])
            assert pandas_run.runner_up_key == tuple(full["stage1_runner_up_key"])
            assert pandas_run.winner_margin == full["stage1_winner_margin"]

            stage_hashes = full["stage_relations_sha256"]
            assert set(stage_hashes) == {"stage1", "stage2_by_stage1"}
            assert (
                pandas_run.candidate_relation_sha256
                == full["candidate_relation_sha256"]
            )
            assert all(
                digest_pattern.fullmatch(digest)
                for digest in (
                    stage_hashes["stage1"],
                    stage_hashes["stage2_by_stage1"],
                    full["candidate_relation_sha256"],
                )
            )

            assert full["stage1_candidate_count"] >= 30
            assert full["stage1_store_count"] >= 10
            assert full["stage1_date_count"] >= 8
            assert full["stage1_winner_markdown_intensity_delta"] > 0
            assert full["stage1_winner_margin"] >= 10.0
            assert full["stage2_complete_department_count"] >= 20
            assert full["delayed_rebound"] > 0
            assert full["stage2_winner_margin"] >= 500.0
            assert {field: full[field] for field in visible_fields} == expected[
                "visible_answer"
            ]
            assert (
                full["stage2_complete_department_count"]
                == expected["stage2_complete_department_count"]
            )

            expected_hashes = expected["production_relation_sha256"]
            if index < 5:
                assert expected_hashes is not None
                assert {
                    "stage1": stage_hashes["stage1"],
                    "stage2_by_stage1": stage_hashes["stage2_by_stage1"],
                    "candidate_relation_sha256": full["candidate_relation_sha256"],
                } == expected_hashes
            else:
                assert expected_hashes is None
