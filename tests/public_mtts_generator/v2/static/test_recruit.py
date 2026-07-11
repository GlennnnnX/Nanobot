from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v2.static.registry import (
    DATASET_REGISTRY,
    OPERATOR_REGISTRY,
)


def _booking_rows(
    *,
    platform: str,
    store_id: str,
    visit_date: str,
    total: int,
    rows: int,
    lead_days: int,
) -> list[dict[str, object]]:
    visit = pd.Timestamp(visit_date) + pd.Timedelta(hours=19)
    if total % rows:
        raise AssertionError("fixture booking total must divide evenly")
    identifier = "air_store_id" if platform == "air" else "hpg_store_id"
    return [
        {
            identifier: store_id,
            "visit_datetime": visit.strftime("%Y-%m-%d %H:%M:%S"),
            "reserve_datetime": (visit - pd.Timedelta(days=lead_days)).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
            "reserve_visitors": total // rows,
        }
        for _ in range(rows)
    ]


def _write_source_fixture(root: Path) -> None:
    root.mkdir()
    stores = [
        ("air_a", "hpg_a", "Dining bar"),
        ("air_b", "hpg_b", "Dining bar"),
        ("air_c", "hpg_c", "Dining bar"),
        ("air_d", "hpg_d", "Dining bar"),
        ("air_e", "hpg_e", "Italian/French"),
        ("air_f", "hpg_f", "Italian/French"),
        ("air_g", "hpg_g", "Italian/French"),
        ("air_h", "hpg_h", "Italian/French"),
        ("air_i", "hpg_i", "Izakaya"),
        ("air_j", "hpg_j", "Izakaya"),
        ("air_k", "hpg_k", "Izakaya"),
        ("air_l", "hpg_l", "Izakaya"),
        ("air_m", "hpg_m", "Sushi"),
        ("air_n", "hpg_n", "Sushi"),
        ("air_noise", "hpg_noise", "Cafe/Sweets"),
    ]
    pd.DataFrame(
        [
            {
                "air_store_id": air_id,
                "air_genre_name": genre,
                "air_area_name": "Tokyo",
                "latitude": 35.0,
                "longitude": 139.0,
            }
            for air_id, _, genre in stores
        ]
    ).to_csv(root / "air_store_info.csv", index=False)
    pd.DataFrame(
        [
            {"air_store_id": air_id, "hpg_store_id": hpg_id}
            for air_id, hpg_id, _ in stores
        ]
    ).to_csv(root / "store_id_relation.csv", index=False)

    cross_specs = [
        ("air_a", "hpg_a", "2017-02-11", 30, 10, 30),
        ("air_b", "hpg_b", "2017-02-18", 20, 10, 25),
        ("air_c", "hpg_c", "2017-02-25", 4, 10, 20),
    ]
    air_rows: list[dict[str, object]] = []
    hpg_rows: list[dict[str, object]] = []
    visit_rows: list[dict[str, object]] = []
    for air_id, hpg_id, event_date, air_current, hpg_current, visit_current in cross_specs:
        event = pd.Timestamp(event_date)
        air_rows.extend(
            _booking_rows(
                platform="air",
                store_id=air_id,
                visit_date=event_date,
                total=air_current,
                rows=2,
                lead_days=2,
            )
        )
        hpg_rows.extend(
            _booking_rows(
                platform="hpg",
                store_id=hpg_id,
                visit_date=event_date,
                total=hpg_current,
                rows=2,
                lead_days=2,
            )
        )
        visit_rows.append(
            {"air_store_id": air_id, "visit_date": event_date, "visitors": visit_current}
        )
        lags = (7, 14, 21) if air_id == "air_c" else (7, 14, 21, 28)
        for lag_index, lag in enumerate(lags):
            baseline_date = (event - pd.Timedelta(days=lag)).date().isoformat()
            air_baseline_total = (4, 3, 3)[lag_index] if air_id == "air_c" else 10
            air_rows.extend(
                _booking_rows(
                    platform="air",
                    store_id=air_id,
                    visit_date=baseline_date,
                    total=air_baseline_total,
                    rows=1,
                    lead_days=2,
                )
            )
            hpg_rows.extend(
                _booking_rows(
                    platform="hpg",
                    store_id=hpg_id,
                    visit_date=baseline_date,
                    total=20,
                    rows=1,
                    lead_days=2,
                )
            )
            visit_rows.append(
                {"air_store_id": air_id, "visit_date": baseline_date, "visitors": 20}
            )
        if air_id == "air_c":
            visit_rows.append(
                {
                    "air_store_id": air_id,
                    "visit_date": (event - pd.Timedelta(days=28)).date().isoformat(),
                    "visitors": 20,
                }
            )

    # A tempting fourth cross-platform row has only 2/4 lag dates per
    # platform and must therefore be rejected despite otherwise large changes.
    event = pd.Timestamp("2017-03-04")
    air_rows.extend(
        _booking_rows(
            platform="air", store_id="air_d", visit_date="2017-03-04",
            total=30, rows=2, lead_days=2,
        )
    )
    hpg_rows.extend(
        _booking_rows(
            platform="hpg", store_id="hpg_d", visit_date="2017-03-04",
            total=10, rows=2, lead_days=2,
        )
    )
    visit_rows.append(
        {"air_store_id": "air_d", "visit_date": "2017-03-04", "visitors": 30}
    )
    for lag in (7, 14):
        baseline_date = (event - pd.Timedelta(days=lag)).date().isoformat()
        air_rows.extend(
            _booking_rows(
                platform="air", store_id="air_d", visit_date=baseline_date,
                total=10, rows=1, lead_days=2,
            )
        )
        hpg_rows.extend(
            _booking_rows(
                platform="hpg", store_id="hpg_d", visit_date=baseline_date,
                total=20, rows=1, lead_days=2,
            )
        )
    for lag in (7, 14, 21, 28):
        visit_rows.append(
            {
                "air_store_id": "air_d",
                "visit_date": (event - pd.Timedelta(days=lag)).date().isoformat(),
                "visitors": 20,
            }
        )

    # An unmapped platform row must survive materialization but never enter gold.
    hpg_rows.extend(
        _booking_rows(
            platform="hpg",
            store_id="hpg_unmapped",
            visit_date="2017-02-11",
            total=99,
            rows=1,
            lead_days=1,
        )
    )
    air_rows.extend(
        [
            {
                "air_store_id": "air_noise",
                "visit_datetime": "2016-04-01 19:00:00",
                "reserve_datetime": "2016-04-01 19:00:00",
                "reserve_visitors": 1,
            },
            {
                "air_store_id": "air_noise",
                "visit_datetime": "2016-04-02 19:00:00",
                "reserve_datetime": "2016-04-01 07:00:00",
                "reserve_visitors": 1,
            },
        ]
    )

    holiday_specs = [
        ("Dining bar", "2016-05-03", 10),
        ("Italian/French", "2016-05-10", 6),
        ("Izakaya", "2016-05-17", 3),
        # Higher Stage-1 score, but only two Stage-2 stores: it must be
        # filtered before ranking rather than becoming the winner.
        ("Sushi", "2016-05-24", 20),
    ]
    genre_stores: dict[str, list[tuple[str, str]]] = {}
    for air_id, hpg_id, genre in stores:
        genre_stores.setdefault(genre, []).append((air_id, hpg_id))
    for genre, holiday_date, current_lead in holiday_specs:
        event = pd.Timestamp(holiday_date)
        for store_index, (air_id, hpg_id) in enumerate(genre_stores[genre]):
            current_rows = 5 if genre == "Sushi" else 3
            current_total = 10 if genre == "Sushi" else 6
            air_rows.extend(
                _booking_rows(
                    platform="air",
                    store_id=air_id,
                    visit_date=holiday_date,
                    total=current_total,
                    rows=current_rows,
                    lead_days=current_lead,
                )
            )
            hpg_rows.extend(
                _booking_rows(
                    platform="hpg",
                    store_id=hpg_id,
                    visit_date=holiday_date,
                    total=current_total,
                    rows=current_rows,
                    lead_days=current_lead,
                )
            )
            baseline_visitors = 10
            current_visitors = [30, 20, 15, 12][store_index]
            visit_rows.append(
                {
                    "air_store_id": air_id,
                    "visit_date": holiday_date,
                    "visitors": current_visitors,
                }
            )
            for lag in (7, 14, 21, 28):
                baseline_date = (event - pd.Timedelta(days=lag)).date().isoformat()
                baseline_rows = 2 if genre == "Sushi" else 1
                air_rows.extend(
                    _booking_rows(
                        platform="air",
                        store_id=air_id,
                        visit_date=baseline_date,
                        total=2,
                        rows=baseline_rows,
                        lead_days=2,
                    )
                )
                hpg_rows.extend(
                    _booking_rows(
                        platform="hpg",
                        store_id=hpg_id,
                        visit_date=baseline_date,
                        total=2,
                        rows=baseline_rows,
                        lead_days=2,
                    )
                )
                visit_rows.append(
                    {
                        "air_store_id": air_id,
                        "visit_date": baseline_date,
                        "visitors": baseline_visitors,
                    }
                )

    pd.DataFrame(air_rows).to_csv(root / "air_reserve.csv", index=False)
    pd.DataFrame(hpg_rows).to_csv(root / "hpg_reserve.csv", index=False)
    pd.DataFrame(visit_rows).drop_duplicates(
        ["air_store_id", "visit_date"], keep="last"
    ).to_csv(root / "air_visit_data.csv", index=False)

    dates = pd.DatetimeIndex([])
    for start, end in (
        ("2016-03-04", "2016-05-31"),
        ("2016-10-04", "2017-04-22"),
    ):
        dates = dates.append(pd.date_range(start, end, freq="D"))
    holiday_dates = {value for _, value, _ in holiday_specs}
    pd.DataFrame(
        {
            "calendar_date": dates.strftime("%Y-%m-%d"),
            "day_of_week": dates.day_name(),
            "holiday_flg": [
                int(value.date().isoformat() in holiday_dates) for value in dates
            ],
        }
    ).to_csv(root / "date_info.csv", index=False)
    (root / "hpg_store_info.csv").write_text("do_not_read\n", encoding="utf-8")

    raw_files = {}
    from hybrid_benchmark.experiment_manifest import sha256_file

    for name in (
        "air_reserve.csv",
        "air_store_info.csv",
        "air_visit_data.csv",
        "date_info.csv",
        "hpg_reserve.csv",
        "store_id_relation.csv",
    ):
        raw_files[name] = sha256_file(root / name)
    (root / "source_manifest.json").write_text(
        json.dumps({"raw_files": raw_files}, sort_keys=True), encoding="utf-8"
    )


@pytest.fixture()
def recruit_source(tmp_path: Path) -> Path:
    root = tmp_path / "raw"
    _write_source_fixture(root)
    return root


def test_recruit_adapter_materializes_source_shaped_fixed_horizon(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_CROSS_PLATFORM,
    )

    adapter = RecruitAdapter(
        recruit_source,
        source_manifest_path=recruit_source / "source_manifest.json",
    )
    context = next(
        context
        for context in adapter.contexts(RECRUIT_CROSS_PLATFORM)
        if context["air_genre_name"] == "Dining bar"
    )
    bundle = adapter.materialize(
        RECRUIT_CROSS_PLATFORM, context, tmp_path / "bundle"
    )

    assert tuple(bundle.table_roles) == (
        "visits",
        "air_reserve",
        "hpg_reserve",
        "air_store",
        "store_relation",
    )
    assert "hpg_store_info.csv" not in bundle.table_roles.values()
    assert bundle.diagnostics["horizon_start"] == "2016-10-04"
    assert bundle.diagnostics["horizon_end"] == "2017-04-22"
    air = pd.read_csv(bundle.bundle_dir / bundle.table_roles["air_reserve"])
    raw_air = pd.read_csv(recruit_source / "air_reserve.csv")
    raw_visit_dates = pd.to_datetime(raw_air["visit_datetime"]).dt.normalize()
    assert len(air) == int(
        raw_visit_dates.between("2016-10-04", "2017-04-22").sum()
    )
    duplicate = air[
        air["air_store_id"].eq("air_a")
        & air["visit_datetime"].eq("2017-02-11 19:00:00")
    ]
    assert len(duplicate) == 2
    hpg = pd.read_csv(bundle.bundle_dir / bundle.table_roles["hpg_reserve"])
    assert "hpg_unmapped" in set(hpg["hpg_store_id"])
    relation = pd.read_csv(bundle.bundle_dir / bundle.table_roles["store_relation"])
    stores = pd.read_csv(bundle.bundle_dir / bundle.table_roles["air_store"])
    assert set(stores["air_genre_name"]) >= {"Dining bar", "Cafe/Sweets"}
    mapped = hpg.merge(relation, on="hpg_store_id", how="inner")
    visits = pd.read_csv(bundle.bundle_dir / bundle.table_roles["visits"])
    assert not mapped.merge(visits, on="air_store_id", how="inner").empty


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        ("invalid_timestamp", "invalid timestamp"),
        ("non_positive_reservation", "reserve_visitors must be positive"),
        ("missing_calendar_date", "calendar coverage is incomplete"),
        ("missing_context_mapping", "no store_relation mapping"),
        ("many_to_one_mapping", "one-to-one"),
        ("negative_lead", "reserve timestamp follows visit"),
    ],
)
def test_recruit_adapter_rejects_invalid_source(
    recruit_source: Path,
    tmp_path: Path,
    mutator: str,
    message: str,
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_HOLIDAY_LEADTIME,
    )

    if mutator == "invalid_timestamp":
        frame = pd.read_csv(recruit_source / "air_reserve.csv")
        frame.loc[0, "visit_datetime"] = "not-a-timestamp"
        frame.to_csv(recruit_source / "air_reserve.csv", index=False)
    elif mutator == "non_positive_reservation":
        frame = pd.read_csv(recruit_source / "hpg_reserve.csv")
        frame.loc[0, "reserve_visitors"] = 0
        frame.to_csv(recruit_source / "hpg_reserve.csv", index=False)
    elif mutator == "missing_calendar_date":
        frame = pd.read_csv(recruit_source / "date_info.csv")
        frame = frame[frame["calendar_date"].ne("2016-04-15")]
        frame.to_csv(recruit_source / "date_info.csv", index=False)
    elif mutator == "missing_context_mapping":
        stores = pd.read_csv(recruit_source / "air_store_info.csv")
        dining = set(
            stores.loc[stores["air_genre_name"].eq("Dining bar"), "air_store_id"]
        )
        relation = pd.read_csv(recruit_source / "store_id_relation.csv")
        relation = relation[~relation["air_store_id"].isin(dining)]
        relation.to_csv(recruit_source / "store_id_relation.csv", index=False)
    elif mutator == "many_to_one_mapping":
        relation = pd.read_csv(recruit_source / "store_id_relation.csv")
        relation.loc[1, "hpg_store_id"] = relation.loc[0, "hpg_store_id"]
        relation.to_csv(recruit_source / "store_id_relation.csv", index=False)
    elif mutator == "negative_lead":
        frame = pd.read_csv(recruit_source / "air_reserve.csv")
        frame.loc[0, "reserve_datetime"] = "2017-12-31 00:00:00"
        frame.to_csv(recruit_source / "air_reserve.csv", index=False)
    else:  # pragma: no cover
        raise AssertionError(mutator)

    adapter = RecruitAdapter(recruit_source)
    family = (
        RECRUIT_HOLIDAY_LEADTIME
        if mutator == "missing_calendar_date"
        else RECRUIT_CROSS_PLATFORM
    )
    context = next(
        context
        for context in adapter.contexts(family)
        if family == RECRUIT_HOLIDAY_LEADTIME
        or context["air_genre_name"] == "Dining bar"
    )
    with pytest.raises(ValueError, match=message):
        adapter.materialize(
            family, context, tmp_path / f"bundle-{mutator}"
        )


def test_cross_adapter_does_not_require_decorative_calendar(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import RECRUIT_CROSS_PLATFORM

    (recruit_source / "date_info.csv").unlink()
    adapter = RecruitAdapter(recruit_source)
    context = adapter.contexts(RECRUIT_CROSS_PLATFORM)[0]
    bundle = adapter.materialize(
        RECRUIT_CROSS_PLATFORM, context, tmp_path / "without-calendar"
    )
    assert "calendar" not in bundle.table_roles


def test_recruit_adapter_discovers_and_verifies_source_manifest(
    recruit_source: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.datasets.recruit as module

    real_sha256_file = module.sha256_file
    hashed_paths: list[Path] = []

    def counted_sha256_file(path: Path) -> str:
        hashed_paths.append(Path(path))
        return real_sha256_file(path)

    monkeypatch.setattr(module, "sha256_file", counted_sha256_file)

    adapter = module.RecruitAdapter(recruit_source)
    assert adapter.source_manifest_path == recruit_source / "source_manifest.json"
    first = adapter.source_hashes()
    assert set(first) == {
        "air_visit_data.csv",
        "air_reserve.csv",
        "hpg_reserve.csv",
        "air_store_info.csv",
        "store_id_relation.csv",
        "date_info.csv",
    }
    assert len(hashed_paths) == 6
    assert adapter.source_hashes() == first
    assert len(hashed_paths) == 6

    path = recruit_source / "air_store_info.csv"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert adapter.source_hashes() == first
    assert len(hashed_paths) == 6
    with pytest.raises(ValueError, match="source hash mismatch: air_store_info.csv"):
        module.RecruitAdapter(recruit_source).source_hashes()


def test_cross_platform_dual_oracle_hashes_all_candidates(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_CROSS_PLATFORM_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.recruit import (
        execute_recruit_duckdb,
        execute_recruit_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    adapter = RecruitAdapter(recruit_source)
    context = next(
        context
        for context in adapter.contexts(RECRUIT_CROSS_PLATFORM)
        if context["air_genre_name"] == "Dining bar"
    )
    bundle = adapter.materialize(
        RECRUIT_CROSS_PLATFORM, context, tmp_path / "cross"
    )

    primary = execute_recruit_pandas(RECRUIT_CROSS_PLATFORM, bundle)
    oracle = execute_recruit_duckdb(RECRUIT_CROSS_PLATFORM, bundle)
    assert_oracle_runs_match(primary, oracle)

    assert primary.candidate_count == 3
    assert primary.winner_key == ("air_a", "2017-02-11")
    assert primary.runner_up_key == ("air_b", "2017-02-18")
    assert primary.winner_margin == pytest.approx(1.0)
    assert primary.full_answer["air_store_id"] == "air_a"
    assert primary.full_answer["event_date"] == "2017-02-11"
    assert primary.full_answer["platform_gap"] == pytest.approx(2.5)
    assert primary.full_answer["aligned_source"] == "air"
    assert primary.full_answer["candidate_store_count"] == 3
    assert primary.full_answer["candidate_date_count"] == 3
    assert primary.full_answer["winner_support"]["air_current_rows"] == 2
    assert primary.full_answer["winner_support"]["hpg_baseline_lag_count"] == 4
    assert len(primary.candidate_relation_sha256) == 64
    assert all(
        name in primary.full_answer and name in oracle.full_answer
        for name in RECRUIT_CROSS_PLATFORM_METADATA.checkpoint_names
    )


def test_holiday_cascade_dual_oracle_carries_both_stage_checkpoints(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_HOLIDAY_LEADTIME,
        RECRUIT_HOLIDAY_LEADTIME_METADATA,
    )
    from public_mtts_generator.v2.static.oracles.recruit import (
        execute_recruit_duckdb,
        execute_recruit_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    adapter = RecruitAdapter(recruit_source)
    context = next(
        context
        for context in adapter.contexts(RECRUIT_HOLIDAY_LEADTIME)
        if context["window_start"] == "2016-04-01"
    )
    bundle = adapter.materialize(
        RECRUIT_HOLIDAY_LEADTIME, context, tmp_path / "holiday"
    )
    assert "calendar" in bundle.table_roles
    holiday_air = pd.read_csv(bundle.bundle_dir / bundle.table_roles["air_reserve"])
    noise = holiday_air[holiday_air["air_store_id"].eq("air_noise")].copy()
    lead = (
        pd.to_datetime(noise["visit_datetime"])
        - pd.to_datetime(noise["reserve_datetime"])
    ).dt.total_seconds() / 86400.0
    assert set(lead) == {0.0, 1.5}

    primary = execute_recruit_pandas(RECRUIT_HOLIDAY_LEADTIME, bundle)
    oracle = execute_recruit_duckdb(RECRUIT_HOLIDAY_LEADTIME, bundle)
    assert_oracle_runs_match(primary, oracle)

    assert primary.candidate_count == 3
    assert primary.winner_key == ("Dining bar", "2016-05-03")
    assert primary.runner_up_key == ("Italian/French", "2016-05-10")
    assert primary.winner_margin == pytest.approx(4.0)
    assert primary.full_answer["air_genre_name"] == "Dining bar"
    assert primary.full_answer["holiday_date"] == "2016-05-03"
    assert primary.full_answer["air_store_id"] == "air_a"
    assert primary.full_answer["lead_time_increase_days"] == pytest.approx(8.0)
    assert primary.full_answer["visit_uplift"] == pytest.approx(2.0)
    assert primary.full_answer["stage1_candidate_count"] == 3
    assert primary.full_answer["stage1_winner_margin_days"] == pytest.approx(4.0)
    assert primary.full_answer["stage2_eligible_store_count"] == 4
    assert primary.full_answer["stage2_winner_margin"] == pytest.approx(1.0)
    assert primary.full_answer["stage1_winner_support"]["current_rows"] == 24
    assert primary.full_answer["stage1_winner_support"]["air_baseline_lag_count"] == 4
    assert primary.full_answer["stage_relations_sha256"].keys() == {
        "stage1",
        "stage2_by_stage1",
    }
    assert all(
        name in primary.full_answer and name in oracle.full_answer
        for name in RECRUIT_HOLIDAY_LEADTIME_METADATA.checkpoint_names
    )


def test_recruit_operator_metadata_registration_and_question_contract(
    recruit_source: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_HOLIDAY_LEADTIME,
        register_recruit,
        recruit_question,
    )

    DATASET_REGISTRY.clear()
    OPERATOR_REGISTRY.clear()
    adapter = RecruitAdapter(recruit_source)
    register_recruit(adapter)

    assert DATASET_REGISTRY["recruit"] is adapter
    assert set(OPERATOR_REGISTRY) == {
        RECRUIT_CROSS_PLATFORM,
        RECRUIT_HOLIDAY_LEADTIME,
    }
    for metadata in OPERATOR_REGISTRY.values():
        assert metadata.required_table_roles == (
            "visits",
            "air_reserve",
            "hpg_reserve",
            "air_store",
            "store_relation",
            *(("calendar",) if metadata.family == RECRUIT_HOLIDAY_LEADTIME else ()),
        )
        assert 3 <= len(metadata.output_schema["required"]) <= 5
        assert "hpg_store_info" not in metadata.required_table_roles
        if metadata.family == RECRUIT_CROSS_PLATFORM:
            assert metadata.output_schema["properties"]["aligned_source"]["enum"] == [
                "air",
                "hpg",
                "neither",
            ]
        question = recruit_question(metadata.family, adapter.contexts(metadata.family)[0])
        assert "Return only one JSON object" in question
        assert all(field in question for field in metadata.output_schema["required"])
        if metadata.family == RECRUIT_CROSS_PLATFORM:
            assert "R_p(s,t) = SUM(reserve_visitors)" in question
            assert "g_p = R_p(s,t) / (SUM(four lag totals) / 4) - 1" in question
            assert (
                "actual_visit_change = current_visitors / "
                "(SUM(four lag visitors) / 4) - 1"
            ) in question
            assert (
                "platform_gap DESC, air_store_id ASC, event_date ASC" in question
            )
            assert "platform_gap = abs(g_air - g_hpg)" in question
        else:
            assert (
                "lead_time_increase_days = median(current lead_days) - "
                "median(pooled four-lag lead_days)"
            ) in question
            assert (
                "lead_time_increase_days DESC, air_genre_name ASC, "
                "holiday_date ASC"
            ) in question
            assert "visit_uplift DESC, air_store_id ASC" in question
            axes = {(axis.role, axis.column) for axis in metadata.temporal_axes}
            assert ("air_reserve", "visit_datetime") in axes
            assert ("hpg_reserve", "visit_datetime") in axes
            calendar_edges = {
                (edge.left_role, edge.right_role, edge.keys, edge.substantive)
                for edge in metadata.join_edges
                if "calendar" in {edge.left_role, edge.right_role}
            }
            assert calendar_edges == {
                (
                    "air_reserve",
                    "calendar",
                    ("visit_datetime::date=calendar_date",),
                    True,
                ),
                (
                    "hpg_reserve",
                    "calendar",
                    ("visit_datetime::date=calendar_date",),
                    True,
                ),
            }

    assert not hasattr(adapter, "semantic_group_id")

    cross_genres = [
        context["air_genre_name"]
        for context in adapter.contexts(RECRUIT_CROSS_PLATFORM)
    ]
    assert cross_genres == [
        "Cafe/Sweets",
        "Dining bar",
        "Italian/French",
        "Izakaya",
        "Sushi",
    ]
    holiday_starts = [
        context["window_start"]
        for context in adapter.contexts(RECRUIT_HOLIDAY_LEADTIME)
    ]
    assert holiday_starts == [
        "2016-04-01",
        "2016-05-01",
        "2016-06-01",
        "2016-07-01",
        "2016-08-01",
        "2016-09-01",
        "2016-10-01",
        "2016-11-01",
        "2016-12-01",
        "2017-01-01",
    ]
    # These recipes are present even though the fixture makes them reject at
    # oracle admission; context enumeration must not encode gold outcomes.
    assert "Cafe/Sweets" in cross_genres
    assert "2016-11-01" in holiday_starts


def test_holiday_relation_payload_is_nested_by_every_stage1_key() -> None:
    from public_mtts_generator.v2.static.oracles.recruit import (
        _holiday_relation_payload,
    )

    stage1 = [
        {
            "air_genre_name": "A",
            "holiday_date": "2017-01-01",
            "lead_time_increase_days": 2.0,
        },
        {
            "air_genre_name": "B",
            "holiday_date": "2017-01-02",
            "lead_time_increase_days": 1.0,
        },
    ]
    stage2 = [
        {
            "air_genre_name": "A",
            "holiday_date": "2017-01-01",
            "air_store_id": "air_2",
            "visit_uplift": 0.5,
        },
        {
            "air_genre_name": "A",
            "holiday_date": "2017-01-01",
            "air_store_id": "air_1",
            "visit_uplift": 1.0,
        },
    ]

    payload = _holiday_relation_payload(stage1, stage2)

    assert list(payload) == ["stage1", "stage2_by_stage1"]
    assert [group["stage1_key"] for group in payload["stage2_by_stage1"]] == [
        ["A", "2017-01-01"],
        ["B", "2017-01-02"],
    ]
    assert [
        row["air_store_id"] for row in payload["stage2_by_stage1"][0]["rows"]
    ] == ["air_1", "air_2"]
    assert payload["stage2_by_stage1"][1]["rows"] == []


def test_cross_oracles_round_before_ranking_and_tie_break_losing_candidates(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import RECRUIT_CROSS_PLATFORM
    from public_mtts_generator.v2.static.oracles.recruit import (
        execute_recruit_duckdb,
        execute_recruit_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    frame = pd.read_csv(recruit_source / "air_reserve.csv")
    frame["reserve_visitors"] = frame["reserve_visitors"].astype(float)
    current_c = frame[
        frame["air_store_id"].eq("air_c")
        & frame["visit_datetime"].eq("2017-02-25 19:00:00")
    ].index
    frame.loc[current_c, "reserve_visitors"] = 2.5
    frame.to_csv(recruit_source / "air_reserve.csv", index=False)
    hpg = pd.read_csv(recruit_source / "hpg_reserve.csv")
    hpg["reserve_visitors"] = hpg["reserve_visitors"].astype(float)
    hpg.loc[
        hpg["hpg_store_id"].eq("hpg_c")
        & hpg["visit_datetime"].eq("2017-02-25 19:00:00"),
        "reserve_visitors",
    ] = 3.75
    hpg.to_csv(recruit_source / "hpg_reserve.csv", index=False)
    adapter = RecruitAdapter(recruit_source)
    context = next(
        context
        for context in adapter.contexts(RECRUIT_CROSS_PLATFORM)
        if context["air_genre_name"] == "Dining bar"
    )
    bundle = adapter.materialize(RECRUIT_CROSS_PLATFORM, context, tmp_path / "tie")

    primary = execute_recruit_pandas(RECRUIT_CROSS_PLATFORM, bundle)
    oracle = execute_recruit_duckdb(RECRUIT_CROSS_PLATFORM, bundle)
    assert_oracle_runs_match(primary, oracle)
    assert primary.winner_key == ("air_a", "2017-02-11")
    assert primary.runner_up_key == ("air_b", "2017-02-18")
    assert primary.winner_margin == 1.0


def test_cross_zero_actual_change_aligns_to_neither(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import RECRUIT_CROSS_PLATFORM
    from public_mtts_generator.v2.static.oracles.recruit import (
        execute_recruit_duckdb,
        execute_recruit_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    visits = pd.read_csv(recruit_source / "air_visit_data.csv")
    visits.loc[
        visits["air_store_id"].eq("air_a")
        & visits["visit_date"].eq("2017-02-11"),
        "visitors",
    ] = 20
    visits.to_csv(recruit_source / "air_visit_data.csv", index=False)
    adapter = RecruitAdapter(recruit_source)
    context = next(
        context
        for context in adapter.contexts(RECRUIT_CROSS_PLATFORM)
        if context["air_genre_name"] == "Dining bar"
    )
    bundle = adapter.materialize(RECRUIT_CROSS_PLATFORM, context, tmp_path / "zero")
    primary = execute_recruit_pandas(RECRUIT_CROSS_PLATFORM, bundle)
    oracle = execute_recruit_duckdb(RECRUIT_CROSS_PLATFORM, bundle)
    assert_oracle_runs_match(primary, oracle)
    assert primary.full_answer["aligned_source"] == "neither"


def test_recruit_relation_hash_is_shuffle_invariant_and_loser_sensitive(
    recruit_source: Path, tmp_path: Path
) -> None:
    from public_mtts_generator.v2.static.datasets.recruit import RecruitAdapter
    from public_mtts_generator.v2.static.operators.recruit import (
        RECRUIT_HOLIDAY_LEADTIME,
    )
    from public_mtts_generator.v2.static.oracles.recruit import execute_recruit_pandas

    adapter = RecruitAdapter(recruit_source)
    context = next(
        context
        for context in adapter.contexts(RECRUIT_HOLIDAY_LEADTIME)
        if context["window_start"] == "2016-04-01"
    )
    original_bundle = adapter.materialize(
        RECRUIT_HOLIDAY_LEADTIME, context, tmp_path / "original"
    )
    original = execute_recruit_pandas(RECRUIT_HOLIDAY_LEADTIME, original_bundle)

    for filename in (
        "air_reserve.csv",
        "hpg_reserve.csv",
        "air_visit_data.csv",
        "air_store_info.csv",
        "store_id_relation.csv",
        "date_info.csv",
    ):
        frame = pd.read_csv(recruit_source / filename)
        frame.sample(frac=1, random_state=17).to_csv(
            recruit_source / filename, index=False
        )
    shuffled_bundle = RecruitAdapter(recruit_source).materialize(
        RECRUIT_HOLIDAY_LEADTIME, context, tmp_path / "shuffled"
    )
    shuffled = execute_recruit_pandas(RECRUIT_HOLIDAY_LEADTIME, shuffled_bundle)
    assert shuffled.candidate_relation_sha256 == original.candidate_relation_sha256

    visits_path = shuffled_bundle.bundle_dir / shuffled_bundle.table_roles["visits"]
    visits = pd.read_csv(visits_path)
    visits.loc[
        visits["air_store_id"].eq("air_d")
        & visits["visit_date"].eq("2016-05-03"),
        "visitors",
    ] = 11
    visits.to_csv(visits_path, index=False)
    changed = execute_recruit_pandas(RECRUIT_HOLIDAY_LEADTIME, shuffled_bundle)
    assert changed.winner_key == original.winner_key
    assert changed.candidate_relation_sha256 != original.candidate_relation_sha256
    assert (
        changed.full_answer["stage_relations_sha256"]["stage1"]
        == original.full_answer["stage_relations_sha256"]["stage1"]
    )
    assert (
        changed.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
        != original.full_answer["stage_relations_sha256"]["stage2_by_stage1"]
    )
