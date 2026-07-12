from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest


WALMART_FAMILY = "walmart_markdown_delayed_rebound_cascade"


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
        "exact source text and convert valid values to integer cents",
        "half-open event window [2011-11-04, 2012-02-24)",
        "exact t-28d feature self-join",
        "all ten current/prior MarkDown1..5 cells",
        "finite, non-null, and non-negative",
        "do not zero-fill",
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
        "represent the exact result in integer mills",
        "delayed_rebound DESC, Dept ASC",
        "Stage-2 winner must be positive",
        "top-two margin must be at least 500.0",
        "Return only one JSON object with exactly these fields: event_date, store, dept, delayed_rebound",
    )
    assert all(phrase in question for phrase in required_phrases)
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
