from __future__ import annotations

from copy import deepcopy
import os
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq
import pytest

import public_mtts_generator.v2.static.metamorphic as metamorphic
from public_mtts_generator.v2.static.contracts import MaterializedBundle, OracleRun
from public_mtts_generator.v2.static.metamorphic import (
    normalize_shifted_oracle_run,
    shift_bundle_dates,
    shuffle_bundle_rows,
)
from public_mtts_generator.v2.static.operators.bdg2 import (
    BDG2_LOAD_SHAPE_DIVERGENCE,
    BDG2_POST_SHOCK_DEVIATION,
    BDG2_WEATHER_SHOCK_RECOVERY,
)
from public_mtts_generator.v2.static.operators.recruit import (
    RECRUIT_CROSS_PLATFORM,
    RECRUIT_HOLIDAY_LEADTIME,
)
from public_mtts_generator.v2.static.operators.rel_stack import (
    REL_STACK_COMPETING_OUTCOME,
    REL_STACK_ORDERED_LIFECYCLE,
)
from public_mtts_generator.v2.static.operators.walmart import (
    WALMART_MARKDOWN_DELAYED_REBOUND,
    WALMART_MARKDOWN_DELAYED_REBOUND_METADATA,
)
from public_mtts_generator.v2.static.pipeline import oracle_run_to_payload
from tests.public_mtts_generator.v2.static.test_bdg2 import (
    _materialize_recovery_fixture,
    _trust_fixture,
    _write_bdg2_fixture,
)
from tests.public_mtts_generator.v2.static.test_walmart import (
    _write_walmart_oracle_bundle,
)


def _bundle(
    root: Path,
    *,
    context: dict[str, object],
    diagnostics: dict[str, object],
    frames: dict[str, pd.DataFrame],
    parquet_roles: set[str] | None = None,
) -> MaterializedBundle:
    root.mkdir()
    parquet_roles = parquet_roles or set()
    table_roles: dict[str, str] = {}
    for role, frame in frames.items():
        if role in parquet_roles:
            filename = f"{role}.parquet"
            frame.to_parquet(root / filename, index=False)
        else:
            filename = f"{role}.csv"
            frame.to_csv(root / filename, index=False)
        table_roles[role] = filename
    return MaterializedBundle(
        context=context,
        table_roles=table_roles,
        diagnostics=diagnostics,
        bundle_dir=root,
    )


def _parquet_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Id": pd.Series([1, 2, 3, 4], dtype="int64"),
            "PostId": pd.Series([10, 11, 12, 13], dtype="int64"),
            "CreationDate": pd.to_datetime(
                [
                    "2020-01-01 00:00:00.000",
                    "2020-01-02 01:02:03.004",
                    "2020-01-03 02:03:04.005",
                    "2020-01-04 03:04:05.006",
                ]
            ),
        }
    )


def test_row_shuffle_is_deterministic_and_preserves_csv_and_parquet_schema(
    tmp_path: Path,
) -> None:
    csv_frame = pd.DataFrame(
        {
            "entity": ["a", "b", "c", "d"],
            "value": [1.25, 2.5, 3.75, 5.0],
        }
    )
    bundle = _bundle(
        tmp_path / "base",
        context={"start": "2020-01-01"},
        diagnostics={"row_counts": {"csv_data": 4, "parquet_data": 4}},
        frames={"csv_data": csv_frame, "parquet_data": _parquet_frame()},
        parquet_roles={"parquet_data"},
    )
    original_schema = pq.read_schema(bundle.bundle_dir / "parquet_data.parquet")

    first = shuffle_bundle_rows(bundle, tmp_path / "shuffle-a", seed=917)
    second = shuffle_bundle_rows(bundle, tmp_path / "shuffle-b", seed=917)

    assert first.context == bundle.context
    assert first.diagnostics == bundle.diagnostics
    assert first.table_roles == bundle.table_roles
    for role, filename in first.table_roles.items():
        first_path = first.bundle_dir / filename
        second_path = second.bundle_dir / filename
        assert first_path.read_bytes() == second_path.read_bytes()
        if filename.endswith(".csv"):
            shuffled = pd.read_csv(first_path)
            original = pd.read_csv(bundle.bundle_dir / filename)
            assert list(shuffled.columns) == list(original.columns)
            assert sorted(shuffled.to_records(index=False).tolist()) == sorted(
                original.to_records(index=False).tolist()
            )
            assert shuffled["entity"].tolist() != original["entity"].tolist()
        else:
            shuffled = pd.read_parquet(first_path)
            original = pd.read_parquet(bundle.bundle_dir / filename)
            assert pq.read_schema(first_path) == original_schema
            assert sorted(shuffled["Id"].tolist()) == sorted(original["Id"].tolist())
            assert shuffled["Id"].tolist() != original["Id"].tolist()


def test_row_shuffle_hardlinks_single_row_files_that_cannot_change(
    tmp_path: Path,
) -> None:
    bundle = _bundle(
        tmp_path / "base",
        context={},
        diagnostics={},
        frames={"metadata": pd.DataFrame({"id": [1], "name": ["only"]})},
    )

    shuffled = shuffle_bundle_rows(bundle, tmp_path / "shuffled", seed=3)

    source = bundle.bundle_dir / bundle.table_roles["metadata"]
    target = shuffled.bundle_dir / shuffled.table_roles["metadata"]
    assert os.stat(source).st_ino == os.stat(target).st_ino


def _exact_csv_text_bundle(root: Path) -> MaterializedBundle:
    root.mkdir()
    contents = {
        "train.csv": (
            "Store,Dept,Date,Weekly_Sales,IsHoliday\n"
            "22,5,2012-02-03,18452.40,FALSE\n"
            "22,6,2012-02-10,0.00,FALSE\n"
        ),
        "features.csv": (
            "Store,Date,MarkDown1,MarkDown2\n"
            "22,2012-02-03,NA,0.00\n"
            "22,2012-02-10,18452.40,0.00\n"
        ),
        "stores.csv": ("Store,Type,Size\n22,B,119557\n23,NA,100000\n"),
    }
    for filename, text in contents.items():
        (root / filename).write_text(text, encoding="utf-8")
    return MaterializedBundle(
        context={
            "window_start": "2012-02-03",
            "window_end": "2012-02-10",
            "horizon_start": "2012-02-03",
            "horizon_end": "2012-02-17",
        },
        table_roles={
            "train": "train.csv",
            "features": "features.csv",
            "stores": "stores.csv",
        },
        diagnostics={
            "horizon_start": "2012-02-03",
            "horizon_end": "2012-02-17",
        },
        bundle_dir=root,
    )


def test_exact_csv_text_survives_shuffle_and_walmart_date_shift(
    tmp_path: Path,
) -> None:
    bundle = _exact_csv_text_bundle(tmp_path / "exact-text-base")

    shuffled = shuffle_bundle_rows(
        bundle,
        tmp_path / "exact-text-shuffled",
        seed=917,
    )
    for filename in bundle.table_roles.values():
        source_lines = (
            (bundle.bundle_dir / filename).read_text(encoding="utf-8").splitlines()
        )
        shuffled_lines = (
            (shuffled.bundle_dir / filename).read_text(encoding="utf-8").splitlines()
        )
        assert shuffled_lines[0] == source_lines[0]
        assert sorted(shuffled_lines[1:]) == sorted(source_lines[1:])
        assert shuffled_lines[1:] != source_lines[1:]
    shuffled_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(shuffled.bundle_dir.glob("*.csv"))
    )
    assert "18452.40" in shuffled_text
    assert "0.00" in shuffled_text
    assert ",NA," in shuffled_text

    shifted = shift_bundle_dates(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        bundle,
        tmp_path / "exact-text-shifted",
    )
    for role in ("train", "features"):
        filename = bundle.table_roles[role]
        source = pd.read_csv(
            bundle.bundle_dir / filename,
            dtype=str,
            keep_default_na=False,
        )
        shifted_frame = pd.read_csv(
            shifted.bundle_dir / filename,
            dtype=str,
            keep_default_na=False,
        )
        assert list(shifted_frame.columns) == list(source.columns)
        assert shifted_frame.drop(columns="Date").equals(source.drop(columns="Date"))
        assert pd.to_datetime(shifted_frame["Date"]).equals(
            pd.to_datetime(source["Date"]) + pd.Timedelta(days=364)
        )
    shifted_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted(shifted.bundle_dir.glob("*.csv"))
    )
    assert "18452.40" in shifted_text
    assert "0.00" in shifted_text
    assert ",NA," in shifted_text
    assert (shifted.bundle_dir / "stores.csv").read_bytes() == (
        bundle.bundle_dir / "stores.csv"
    ).read_bytes()


def test_walmart_metamorphic_maps_are_closed_and_exact() -> None:
    assert (
        metamorphic.SHIFT_DAYS_BY_FAMILY[WALMART_MARKDOWN_DELAYED_REBOUND]
        == WALMART_MARKDOWN_DELAYED_REBOUND_METADATA.date_shift_days
    )
    assert metamorphic._TEMPORAL_COLUMNS[WALMART_MARKDOWN_DELAYED_REBOUND] == {
        "train": ("Date",),
        "features": ("Date",),
    }
    assert metamorphic._CONTEXT_DATE_FIELDS[WALMART_MARKDOWN_DELAYED_REBOUND] == (
        "window_start",
        "window_end",
        "horizon_start",
        "horizon_end",
    )
    assert metamorphic._DIAGNOSTIC_DATE_FIELDS[WALMART_MARKDOWN_DELAYED_REBOUND] == (
        "horizon_start",
        "horizon_end",
    )


def _recruit_bundle(tmp_path: Path, *, holiday: bool) -> MaterializedBundle:
    frames = {
        "visits": pd.DataFrame({"visit_date": ["2017-01-02"], "visitors": [4]}),
        "air_reserve": pd.DataFrame(
            {
                "visit_datetime": ["2017-01-02 12:30:00"],
                "reserve_datetime": ["2016-12-30 08:15:00"],
            }
        ),
        "hpg_reserve": pd.DataFrame(
            {
                "visit_datetime": ["2017-01-02 18:00:00"],
                "reserve_datetime": ["2016-12-29 09:00:00"],
            }
        ),
        "air_store": pd.DataFrame({"air_store_id": ["air_a"]}),
        "store_relation": pd.DataFrame(
            {"air_store_id": ["air_a"], "hpg_store_id": ["hpg_a"]}
        ),
    }
    if holiday:
        frames["calendar"] = pd.DataFrame(
            {"calendar_date": ["2017-01-02"], "holiday_flg": [1]}
        )
    return _bundle(
        tmp_path / "base",
        context={
            "window_start": "2017-01-01",
            "window_end": "2017-01-31",
            "horizon_start": "2016-12-04",
            "horizon_end": "2017-01-31",
        },
        diagnostics={
            "horizon_start": "2016-12-04",
            "horizon_end": "2017-01-31",
            "row_counts": {role: 1 for role in frames},
        },
        frames=frames,
    )


@pytest.mark.parametrize(
    ("family", "holiday"),
    [
        (RECRUIT_CROSS_PLATFORM, False),
        (RECRUIT_HOLIDAY_LEADTIME, True),
    ],
)
def test_recruit_time_shift_moves_explicit_dates_and_hardlinks_dimensions(
    tmp_path: Path,
    family: str,
    holiday: bool,
) -> None:
    bundle = _recruit_bundle(tmp_path, holiday=holiday)

    shifted = shift_bundle_dates(family, bundle, tmp_path / "shifted")

    assert shifted.context == {
        "window_start": "2017-12-31",
        "window_end": "2018-01-30",
        "horizon_start": "2017-12-03",
        "horizon_end": "2018-01-30",
    }
    assert shifted.diagnostics["horizon_start"] == "2017-12-03"
    assert shifted.diagnostics["horizon_end"] == "2018-01-30"
    assert pd.read_csv(shifted.bundle_dir / "visits.csv")["visit_date"].tolist() == [
        "2018-01-01"
    ]
    air = pd.read_csv(shifted.bundle_dir / "air_reserve.csv")
    assert air["visit_datetime"].tolist() == ["2018-01-01 12:30:00"]
    assert air["reserve_datetime"].tolist() == ["2017-12-29 08:15:00"]
    if holiday:
        assert pd.read_csv(shifted.bundle_dir / "calendar.csv")[
            "calendar_date"
        ].tolist() == ["2018-01-01"]
    source_dimension = bundle.bundle_dir / "air_store.csv"
    shifted_dimension = shifted.bundle_dir / "air_store.csv"
    assert os.stat(source_dimension).st_ino == os.stat(shifted_dimension).st_ino


def test_shift_csv_vectorizes_production_formats_and_roundtrips_exact_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.csv"
    shifted = tmp_path / "shifted.csv"
    roundtrip = tmp_path / "roundtrip.csv"
    source.write_text(
        "date,stamp,value\n"
        "2017-01-02,2017-01-02 12:30:00,001\n"
        "2017-01-03,2017-01-03 00:00:00,002\n",
        encoding="utf-8",
    )

    def fail_scalar_path(*_args: object) -> object:
        raise AssertionError("production formats must use the vectorized path")

    monkeypatch.setattr(
        metamorphic,
        "_format_shifted_csv_value",
        fail_scalar_path,
    )

    metamorphic._shift_csv(
        source,
        shifted,
        columns=("date", "stamp"),
        days=364,
    )
    assert shifted.read_bytes() == (
        b"date,stamp,value\n"
        b"2018-01-01,2018-01-01 12:30:00,001\n"
        b"2018-01-02,2018-01-02 00:00:00,002\n"
    )

    metamorphic._shift_csv(
        shifted,
        roundtrip,
        columns=("date", "stamp"),
        days=-364,
    )
    assert roundtrip.read_bytes() == source.read_bytes()


def test_shift_csv_preserves_scalar_fallback_formats(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.csv"
    shifted = tmp_path / "shifted.csv"
    source.write_text(
        "timestamp_t,timestamp_fraction,timestamp_z\n"
        "2017-01-02T12:30:00,2017-01-02 12:30:00.123,2017-01-02T12:30:00Z\n",
        encoding="utf-8",
    )
    scalar = metamorphic._format_shifted_csv_value
    observed: list[str] = []

    def track_scalar_path(raw: object, timestamp: pd.Timestamp) -> object:
        observed.append(str(raw))
        return scalar(raw, timestamp)

    monkeypatch.setattr(
        metamorphic,
        "_format_shifted_csv_value",
        track_scalar_path,
    )

    metamorphic._shift_csv(
        source,
        shifted,
        columns=("timestamp_t", "timestamp_fraction", "timestamp_z"),
        days=1,
    )

    assert observed == [
        "2017-01-02T12:30:00",
        "2017-01-02 12:30:00.123",
        "2017-01-02T12:30:00Z",
    ]
    assert shifted.read_bytes() == (
        b"timestamp_t,timestamp_fraction,timestamp_z\n"
        b"2017-01-03T12:30:00,2017-01-03 12:30:00.123,2017-01-03T12:30:00Z\n"
    )


def test_shift_csv_mixed_naive_column_uses_scalar_path_for_every_row(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.csv"
    shifted = tmp_path / "shifted.csv"
    source.write_text(
        "timestamp\n"
        "2017-01-02\n"
        "2017-01-02 12:30:00\n"
        "2017-01-02T12:30:00.123\n",
        encoding="utf-8",
    )
    scalar = metamorphic._format_shifted_csv_value
    observed: list[str] = []

    def track_scalar_path(raw: object, timestamp: pd.Timestamp) -> object:
        observed.append(str(raw))
        return scalar(raw, timestamp)

    monkeypatch.setattr(
        metamorphic,
        "_format_shifted_csv_value",
        track_scalar_path,
    )

    metamorphic._shift_csv(source, shifted, columns=("timestamp",), days=1)

    assert observed == [
        "2017-01-02",
        "2017-01-02 12:30:00",
        "2017-01-02T12:30:00.123",
    ]
    assert shifted.read_bytes() == (
        b"timestamp\n"
        b"2017-01-03\n"
        b"2017-01-03 12:30:00\n"
        b"2017-01-03T12:30:00.123\n"
    )


@pytest.mark.parametrize(
    ("raw", "error"),
    [
        ("", "blank timestamp"),
        ("2017-01-02 12:30:00+08:00", "numeric timezone offset"),
        ("2017-01-02 12:30:00+0800", "numeric timezone offset"),
        ("2017-01-02T12:30:00+08", "numeric timezone offset"),
    ],
)
def test_shift_csv_rejects_unsupported_temporal_text(
    tmp_path: Path,
    raw: str,
    error: str,
) -> None:
    source = tmp_path / "source.csv"
    source.write_text(f"timestamp,value\n{raw},1\n", encoding="utf-8")

    with pytest.raises(ValueError, match=error):
        metamorphic._shift_csv(
            source,
            tmp_path / "shifted.csv",
            columns=("timestamp",),
            days=1,
        )


@pytest.mark.parametrize(
    "family",
    [
        BDG2_POST_SHOCK_DEVIATION,
        BDG2_LOAD_SHAPE_DIVERGENCE,
        BDG2_WEATHER_SHOCK_RECOVERY,
    ],
)
def test_bdg2_time_shift_moves_hourly_facts_and_context_only(
    tmp_path: Path,
    family: str,
) -> None:
    bundle = _bundle(
        tmp_path / "base",
        context={
            "site_id": "Fox",
            "start": "2017-01-02",
            "end": "2017-03-27",
            "timestamp_interpretation": "nominal_local",
        },
        diagnostics={
            "horizon_start": "2017-01-02",
            "horizon_end_exclusive": "2017-03-27",
            "source_timezone": "America/New_York",
        },
        frames={
            "electricity": pd.DataFrame(
                {"timestamp": ["2017-01-02 00:00:00"], "Fox_meter_00": [2.0]}
            ),
            "weather": pd.DataFrame(
                {
                    "timestamp": ["2017-01-02 00:00:00"],
                    "site_id": ["Fox"],
                    "airTemperature": [4.0],
                }
            ),
            "metadata": pd.DataFrame(
                {"building_id": ["Fox_meter_00"], "site_id": ["Fox"]}
            ),
        },
    )

    shifted = shift_bundle_dates(family, bundle, tmp_path / "shifted")

    assert shifted.context["start"] == "2018-01-01"
    assert shifted.context["end"] == "2018-03-26"
    assert shifted.context["site_id"] == "Fox"
    assert shifted.diagnostics["horizon_start"] == "2018-01-01"
    assert shifted.diagnostics["horizon_end_exclusive"] == "2018-03-26"
    assert pd.read_csv(shifted.bundle_dir / "electricity.csv")[
        "timestamp"
    ].tolist() == ["2018-01-01 00:00:00"]
    assert (
        os.stat(bundle.bundle_dir / "metadata.csv").st_ino
        == os.stat(shifted.bundle_dir / "metadata.csv").st_ino
    )


def _rel_bundle(tmp_path: Path, *, competing: bool) -> MaterializedBundle:
    roles = ["posts", "postHistory", "comments"]
    if competing:
        roles.append("votes")
    frames = {role: _parquet_frame() for role in roles}
    context: dict[str, object] = {
        "start": "2017-01-01",
        "end": "2018-01-01",
    }
    if competing:
        context["year"] = 2017
    return _bundle(
        tmp_path / "base",
        context=context,
        diagnostics={
            "source_snapshot_date": "2023-09-12",
            "source_retrieved_at_utc": "2026-07-11T09:21:08Z",
            "question_context_start": "2017-01-01",
            "question_context_end_exclusive": "2018-01-01",
            "event_observation_end_exclusive": "2018-01-31",
        },
        frames=frames,
        parquet_roles=set(roles),
    )


@pytest.mark.parametrize(
    ("family", "competing", "expected_start", "expected_end"),
    [
        (REL_STACK_ORDERED_LIFECYCLE, False, "2017-12-31", "2018-12-31"),
        (REL_STACK_COMPETING_OUTCOME, True, "2021-01-01", "2022-01-01"),
    ],
)
def test_rel_stack_time_shift_preserves_parquet_schema_and_shifts_contract_fields(
    tmp_path: Path,
    family: str,
    competing: bool,
    expected_start: str,
    expected_end: str,
) -> None:
    bundle = _rel_bundle(tmp_path, competing=competing)
    source_schema = pq.read_schema(bundle.bundle_dir / "posts.parquet")

    shifted = shift_bundle_dates(family, bundle, tmp_path / "shifted")

    assert shifted.context["start"] == expected_start
    assert shifted.context["end"] == expected_end
    assert shifted.diagnostics["question_context_start"] == expected_start
    assert shifted.diagnostics["question_context_end_exclusive"] == expected_end
    assert shifted.diagnostics["source_retrieved_at_utc"] == "2026-07-11T09:21:08Z"
    assert pq.read_schema(shifted.bundle_dir / "posts.parquet") == source_schema
    source_dates = pd.read_parquet(bundle.bundle_dir / "posts.parquet")["CreationDate"]
    shifted_dates = pd.read_parquet(shifted.bundle_dir / "posts.parquet")[
        "CreationDate"
    ]
    expected_days = 1461 if competing else 364
    assert (shifted_dates - source_dates).eq(pd.Timedelta(days=expected_days)).all()
    if competing:
        assert shifted.context["year"] == 2021
        assert shifted.diagnostics["event_observation_end_exclusive"] == "2022-01-31"
        assert shifted.diagnostics["source_snapshot_date"] == "2027-09-12"
    else:
        assert shifted.diagnostics["source_snapshot_date"] == "2023-09-12"


def _run(
    full_answer: dict[str, object],
    winner_key: tuple[object, ...],
    runner_up_key: tuple[object, ...] | None,
) -> OracleRun:
    return OracleRun(
        full_answer=full_answer,
        candidate_count=11,
        winner_key=winner_key,
        runner_up_key=runner_up_key,
        winner_margin=2.5,
        candidate_relation_sha256="shifted-relation-hash",
    )


def _shifted_walmart_run() -> OracleRun:
    return _run(
        {
            "event_date": "2013-02-01",
            "window_start": "2012-11-02",
            "window_end": "2013-02-22",
            "horizon_start": "2012-10-05",
            "horizon_end": "2013-03-15",
            "stage1_winner_key": [22, "2013-02-01"],
            "stage1_runner_up_key": [22, "2013-01-04"],
            "stage1_winner_inputs": {
                "store": 22,
                "event_date": "2013-02-01",
                "comparison_date": "2013-01-04",
            },
            "stage2_winner_key": [22, "2013-02-01", 5],
            "stage2_runner_up_key": [22, "2013-02-01", 1],
            "stage2_winner_inputs": {
                "date_t0": "2013-02-01",
                "date_t7": "2013-02-08",
                "date_t14": "2013-02-15",
                "date_t21": "2013-02-22",
            },
            "stage_relations_sha256": {
                "stage1": "shifted-stage1",
                "stage2_by_stage1": "shifted-stage2",
            },
            "candidate_relation_sha256": "shifted-combined",
            "unrelated_date": "2013-04-01",
        },
        (22, "2013-02-01"),
        (22, "2013-01-04"),
    )


def test_walmart_inverse_normalization_covers_every_semantic_date_path() -> None:
    shifted = _shifted_walmart_run()

    normalized = normalize_shifted_oracle_run(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shifted,
    )

    assert {
        field: normalized.full_answer[field]
        for field in (
            "event_date",
            "window_start",
            "window_end",
            "horizon_start",
            "horizon_end",
        )
    } == {
        "event_date": "2012-02-03",
        "window_start": "2011-11-04",
        "window_end": "2012-02-24",
        "horizon_start": "2011-10-07",
        "horizon_end": "2012-03-16",
    }
    assert normalized.full_answer["stage1_winner_key"] == [22, "2012-02-03"]
    assert normalized.full_answer["stage1_runner_up_key"] == [22, "2012-01-06"]
    assert normalized.full_answer["stage1_winner_inputs"] == {
        "store": 22,
        "event_date": "2012-02-03",
        "comparison_date": "2012-01-06",
    }
    assert normalized.full_answer["stage2_winner_key"] == [22, "2012-02-03", 5]
    assert normalized.full_answer["stage2_runner_up_key"] == [22, "2012-02-03", 1]
    assert normalized.full_answer["stage2_winner_inputs"] == {
        "date_t0": "2012-02-03",
        "date_t7": "2012-02-10",
        "date_t14": "2012-02-17",
        "date_t21": "2012-02-24",
    }
    assert normalized.winner_key == (22, "2012-02-03")
    assert normalized.runner_up_key == (22, "2012-01-06")
    assert normalized.full_answer["unrelated_date"] == "2013-04-01"
    assert (
        normalized.full_answer["stage_relations_sha256"]
        == (shifted.full_answer["stage_relations_sha256"])
    )
    assert (
        normalized.full_answer["candidate_relation_sha256"]
        == (shifted.full_answer["candidate_relation_sha256"])
    )
    assert normalized.candidate_relation_sha256 == shifted.candidate_relation_sha256


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("invalid_stage1_inputs", "stage1_winner_inputs"),
        ("missing_stage2_date", "date_t21"),
    ],
)
def test_walmart_inverse_normalization_fails_closed_on_nested_contract_gaps(
    mutation: str,
    message: str,
) -> None:
    shifted = _shifted_walmart_run()
    if mutation == "invalid_stage1_inputs":
        shifted.full_answer["stage1_winner_inputs"] = []
    else:
        inputs = shifted.full_answer["stage2_winner_inputs"]
        assert isinstance(inputs, dict)
        inputs.pop("date_t21")

    with pytest.raises(ValueError, match=message):
        normalize_shifted_oracle_run(
            WALMART_MARKDOWN_DELAYED_REBOUND,
            shifted,
        )


@pytest.mark.parametrize(
    ("family", "shifted", "expected"),
    [
        (
            RECRUIT_CROSS_PLATFORM,
            _run(
                {
                    "event_date": "2018-01-01",
                    "window_start": "2017-12-31",
                    "window_end": "2018-01-30",
                    "winner_key": ["air_a", "2018-01-01"],
                    "runner_up_key": ["air_b", "2018-01-02"],
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("air_a", "2018-01-01"),
                ("air_b", "2018-01-02"),
            ),
            {
                "event_date": "2017-01-02",
                "window_start": "2017-01-01",
                "window_end": "2017-01-31",
                "winner_key": ["air_a", "2017-01-02"],
                "runner_up_key": ["air_b", "2017-01-03"],
            },
        ),
        (
            RECRUIT_HOLIDAY_LEADTIME,
            _run(
                {
                    "holiday_date": "2018-01-01",
                    "window_start": "2017-12-31",
                    "window_end": "2018-01-30",
                    "stage1_winner_key": ["Izakaya", "2018-01-01"],
                    "stage1_runner_up_key": ["Cafe", "2018-01-02"],
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("Izakaya", "2018-01-01"),
                ("Cafe", "2018-01-02"),
            ),
            {
                "holiday_date": "2017-01-02",
                "window_start": "2017-01-01",
                "window_end": "2017-01-31",
                "stage1_winner_key": ["Izakaya", "2017-01-02"],
                "stage1_runner_up_key": ["Cafe", "2017-01-03"],
            },
        ),
        (
            BDG2_POST_SHOCK_DEVIATION,
            _run(
                {
                    "shock_date": "2018-01-01",
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("Fox_meter_00", 24),
                ("Fox_meter_01", 0),
            ),
            {"shock_date": "2017-01-02"},
        ),
        (
            BDG2_LOAD_SHAPE_DIVERGENCE,
            _run(
                {
                    "week_a_start": "2018-01-01",
                    "week_b_start": "2018-02-26",
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("2018-01-01", "2018-02-26", "Education"),
                ("2018-01-08", "2018-03-05", "Office"),
            ),
            {
                "week_a_start": "2017-01-02",
                "week_b_start": "2017-02-27",
            },
        ),
        (
            BDG2_WEATHER_SHOCK_RECOVERY,
            _run(
                {
                    "shock_date": "2018-01-01",
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("Office", "Fox_meter_05"),
                ("Office", "Fox_meter_06"),
            ),
            {"shock_date": "2017-01-02"},
        ),
        (
            REL_STACK_ORDERED_LIFECYCLE,
            _run(
                {
                    "first_answer_at": "2018-01-02T03:04:05.006",
                    "reopened_at": "2018-01-04T05:06:07.008",
                    "winner_checkpoints": {
                        "question": {
                            "id": 1,
                            "timestamp": "2018-01-01T00:00:00.000",
                        },
                        "answer": {
                            "id": 2,
                            "timestamp": "2018-01-02T03:04:05.006",
                        },
                    },
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                (1,),
                (2,),
            ),
            {
                "first_answer_at": "2017-01-03T03:04:05.006",
                "reopened_at": "2017-01-05T05:06:07.008",
                "winner_checkpoints": {
                    "question": {
                        "id": 1,
                        "timestamp": "2017-01-02T00:00:00.000",
                    },
                    "answer": {
                        "id": 2,
                        "timestamp": "2017-01-03T03:04:05.006",
                    },
                },
            },
        ),
        (
            REL_STACK_COMPETING_OUTCOME,
            _run(
                {
                    "selected_month": "2021-04",
                    "resolved_month_support": {"2021-03": 210, "2021-04": 220},
                    "stage2_candidate_counts": {"2021-03": 0, "2021-04": 275},
                    "stage1_winner_key": ["2021-03", "2021-04"],
                    "stage1_runner_up_key": ["2021-02", "2021-03"],
                    "stage2_winner_key": ["2021-04", 401],
                    "stage2_runner_up_key": ["2021-04", 402],
                    "stage1_relation_sha256": "shifted-stage1",
                    "stage2_relation_sha256": "shifted-stage2",
                    "candidate_relation_sha256": "shifted-relation-hash",
                },
                ("2021-03", "2021-04"),
                ("2021-02", "2021-03"),
            ),
            {
                "selected_month": "2017-04",
                "resolved_month_support": {"2017-03": 210, "2017-04": 220},
                "stage2_candidate_counts": {"2017-03": 0, "2017-04": 275},
                "stage1_winner_key": ["2017-03", "2017-04"],
                "stage1_runner_up_key": ["2017-02", "2017-03"],
                "stage2_winner_key": ["2017-04", 401],
                "stage2_runner_up_key": ["2017-04", 402],
            },
        ),
    ],
)
def test_inverse_oracle_normalization_is_explicit_per_family(
    family: str,
    shifted: OracleRun,
    expected: dict[str, object],
) -> None:
    normalized = normalize_shifted_oracle_run(family, shifted)

    for key, value in expected.items():
        assert normalized.full_answer[key] == value
    assert (
        normalized.full_answer["candidate_relation_sha256"]
        == (shifted.full_answer["candidate_relation_sha256"])
    )
    assert normalized.candidate_relation_sha256 == shifted.candidate_relation_sha256

    if family == RECRUIT_CROSS_PLATFORM:
        assert normalized.winner_key == ("air_a", "2017-01-02")
        assert normalized.runner_up_key == ("air_b", "2017-01-03")
    elif family == RECRUIT_HOLIDAY_LEADTIME:
        assert normalized.winner_key == ("Izakaya", "2017-01-02")
        assert normalized.runner_up_key == ("Cafe", "2017-01-03")
    elif family == BDG2_LOAD_SHAPE_DIVERGENCE:
        assert normalized.winner_key == (
            "2017-01-02",
            "2017-02-27",
            "Education",
        )
        assert normalized.runner_up_key == (
            "2017-01-09",
            "2017-03-06",
            "Office",
        )
    elif family == REL_STACK_COMPETING_OUTCOME:
        assert normalized.winner_key == ("2017-03", "2017-04")
        assert normalized.runner_up_key == ("2017-02", "2017-03")
    else:
        assert normalized.winner_key == shifted.winner_key
        assert normalized.runner_up_key == shifted.runner_up_key


def _without_hash_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_hash_fields(item)
            for key, item in value.items()
            if "sha256" not in str(key)
        }
    if isinstance(value, (list, tuple)):
        return [_without_hash_fields(item) for item in value]
    return value


def _relation_hashes(
    value: Any,
    *,
    path: tuple[str, ...] = (),
    within_hash: bool = False,
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if isinstance(value, dict):
        for raw_key, child in value.items():
            key = str(raw_key)
            child_path = (*path, key)
            child_within_hash = within_hash or "sha256" in key
            if child_within_hash and isinstance(child, str):
                hashes[".".join(child_path)] = child
            hashes.update(
                _relation_hashes(
                    child,
                    path=child_path,
                    within_hash=child_within_hash,
                )
            )
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            hashes.update(
                _relation_hashes(
                    child,
                    path=(*path, str(index)),
                    within_hash=within_hash,
                )
            )
    return hashes


def test_walmart_store22_full_metamorphic_regression(tmp_path: Path) -> None:
    from public_mtts_generator.v2.static.oracles.walmart import (
        execute_walmart_duckdb,
        execute_walmart_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    base_bundle = _write_walmart_oracle_bundle(tmp_path / "walmart-base")
    base_bundle = MaterializedBundle(
        context=deepcopy(base_bundle.context),
        table_roles=dict(base_bundle.table_roles),
        diagnostics={
            **base_bundle.diagnostics,
            "horizon_start": base_bundle.context["horizon_start"],
            "horizon_end": base_bundle.context["horizon_end"],
        },
        bundle_dir=base_bundle.bundle_dir,
    )
    base_primary = execute_walmart_pandas(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        base_bundle,
    )
    base_oracle = execute_walmart_duckdb(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        base_bundle,
    )
    assert_oracle_runs_match(base_primary, base_oracle)
    assert base_primary == base_oracle

    shuffled_bundle = shuffle_bundle_rows(
        base_bundle,
        tmp_path / "walmart-shuffled",
        seed=917,
    )
    shuffled_primary = execute_walmart_pandas(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shuffled_bundle,
    )
    shuffled_oracle = execute_walmart_duckdb(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shuffled_bundle,
    )
    assert_oracle_runs_match(shuffled_primary, shuffled_oracle)
    assert shuffled_primary == base_primary
    assert shuffled_oracle == base_oracle

    shifted_bundle = shift_bundle_dates(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        base_bundle,
        tmp_path / "walmart-shifted",
    )
    shift = pd.Timedelta(days=364)
    for role in ("train", "features"):
        filename = base_bundle.table_roles[role]
        base_dates = pd.to_datetime(
            pd.read_csv(
                base_bundle.bundle_dir / filename,
                dtype=str,
                keep_default_na=False,
            )["Date"]
        )
        shifted_dates = pd.to_datetime(
            pd.read_csv(
                shifted_bundle.bundle_dir / filename,
                dtype=str,
                keep_default_na=False,
            )["Date"]
        )
        assert (shifted_dates - base_dates).eq(shift).all()
        assert shifted_dates.dt.day_name().eq("Friday").all()
    for field in ("window_start", "window_end", "horizon_start", "horizon_end"):
        assert pd.Timestamp(shifted_bundle.context[field]) == (
            pd.Timestamp(base_bundle.context[field]) + shift
        )
    for field in ("horizon_start", "horizon_end"):
        assert pd.Timestamp(shifted_bundle.diagnostics[field]) == (
            pd.Timestamp(base_bundle.diagnostics[field]) + shift
        )
    shifted_fact_dates = {
        value
        for role in ("train", "features")
        for value in pd.read_csv(
            shifted_bundle.bundle_dir / shifted_bundle.table_roles[role],
            dtype=str,
            keep_default_na=False,
        )["Date"]
    }
    assert {
        "2013-02-01",
        "2013-01-04",
        "2013-02-08",
        "2013-02-15",
        "2013-02-22",
    } <= shifted_fact_dates
    assert (shifted_bundle.bundle_dir / "stores.csv").read_bytes() == (
        base_bundle.bundle_dir / "stores.csv"
    ).read_bytes()

    shifted_primary = execute_walmart_pandas(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shifted_bundle,
    )
    shifted_oracle = execute_walmart_duckdb(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shifted_bundle,
    )
    assert_oracle_runs_match(shifted_primary, shifted_oracle)
    assert shifted_primary == shifted_oracle
    assert shifted_primary.candidate_relation_sha256 != (
        base_primary.candidate_relation_sha256
    )
    base_hashes = _relation_hashes(oracle_run_to_payload(base_primary))
    shifted_hashes = _relation_hashes(oracle_run_to_payload(shifted_primary))
    assert set(shifted_hashes) == set(base_hashes)
    assert all(shifted_hashes[path] != base_hashes[path] for path in base_hashes)

    normalized = normalize_shifted_oracle_run(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shifted_primary,
    )
    assert _without_hash_fields(oracle_run_to_payload(normalized)) == (
        _without_hash_fields(oracle_run_to_payload(base_primary))
    )
    assert _relation_hashes(oracle_run_to_payload(normalized)) == shifted_hashes

    roundtrip_bundle = shift_bundle_dates(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        shifted_bundle,
        tmp_path / "walmart-roundtrip",
        days=-364,
    )
    roundtrip_primary = execute_walmart_pandas(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        roundtrip_bundle,
    )
    roundtrip_oracle = execute_walmart_duckdb(
        WALMART_MARKDOWN_DELAYED_REBOUND,
        roundtrip_bundle,
    )
    assert_oracle_runs_match(roundtrip_primary, roundtrip_oracle)
    assert roundtrip_primary == base_primary
    assert roundtrip_oracle == base_oracle


def test_bdg2_recovery_shuffle_and_date_shift_preserve_semantics(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import public_mtts_generator.v2.static.oracles.bdg2_recovery as recovery_oracle
    from public_mtts_generator.v2.static.oracles.bdg2 import (
        execute_bdg2_duckdb,
        execute_bdg2_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    source = _write_bdg2_fixture(tmp_path / "bdg2")
    _trust_fixture(monkeypatch, source)
    bundle = _materialize_recovery_fixture(
        source,
        tmp_path / "recovery-base",
    )
    captured_relations: list[list[dict[str, Any]]] = []
    serializer = recovery_oracle.recovery_relation_ndjson_fixed12_v1

    def capture_relation(rows: Any) -> tuple[bytes, str]:
        materialized = [dict(row) for row in rows]
        captured_relations.append(materialized)
        return serializer(materialized)

    with monkeypatch.context() as capture_patch:
        capture_patch.setattr(
            recovery_oracle,
            "recovery_relation_ndjson_fixed12_v1",
            capture_relation,
        )
        base = execute_bdg2_pandas(BDG2_WEATHER_SHOCK_RECOVERY, bundle)
    base_relation = captured_relations.pop()
    assert_oracle_runs_match(
        base,
        execute_bdg2_duckdb(BDG2_WEATHER_SHOCK_RECOVERY, bundle),
    )

    shuffled_bundle = shuffle_bundle_rows(
        bundle,
        tmp_path / "recovery-shuffled",
        seed=917,
    )
    shuffled = execute_bdg2_pandas(
        BDG2_WEATHER_SHOCK_RECOVERY,
        shuffled_bundle,
    )
    assert_oracle_runs_match(
        shuffled,
        execute_bdg2_duckdb(
            BDG2_WEATHER_SHOCK_RECOVERY,
            shuffled_bundle,
        ),
    )
    assert shuffled.full_answer == base.full_answer
    assert shuffled.candidate_relation_sha256 == base.candidate_relation_sha256

    shifted_bundle = shift_bundle_dates(
        BDG2_WEATHER_SHOCK_RECOVERY,
        bundle,
        tmp_path / "recovery-shifted",
    )
    shift = pd.Timedelta(days=364)
    for field in ("start", "end"):
        assert pd.Timestamp(shifted_bundle.context[field]) == (
            pd.Timestamp(bundle.context[field]) + shift
        )
    for field in ("horizon_start", "horizon_end_exclusive"):
        assert pd.Timestamp(shifted_bundle.diagnostics[field]) == (
            pd.Timestamp(bundle.diagnostics[field]) + shift
        )
    for role in ("electricity", "weather"):
        original_timestamps = pd.to_datetime(
            pd.read_csv(bundle.bundle_dir / bundle.table_roles[role])["timestamp"]
        )
        shifted_timestamps = pd.to_datetime(
            pd.read_csv(shifted_bundle.bundle_dir / shifted_bundle.table_roles[role])[
                "timestamp"
            ]
        )
        assert (shifted_timestamps - original_timestamps).eq(shift).all()

    with monkeypatch.context() as capture_patch:
        capture_patch.setattr(
            recovery_oracle,
            "recovery_relation_ndjson_fixed12_v1",
            capture_relation,
        )
        shifted = execute_bdg2_pandas(
            BDG2_WEATHER_SHOCK_RECOVERY,
            shifted_bundle,
        )
    shifted_relation = captured_relations.pop()
    assert_oracle_runs_match(
        shifted,
        execute_bdg2_duckdb(
            BDG2_WEATHER_SHOCK_RECOVERY,
            shifted_bundle,
        ),
    )

    assert pd.Timestamp(shifted.full_answer["shock_date"]) == (
        pd.Timestamp(base.full_answer["shock_date"]) + shift
    )
    for field in (
        "primaryspaceusage",
        "building_id",
        "recovery_lag_days",
        "recovery_burden",
        "winner_residuals",
    ):
        assert shifted.full_answer[field] == base.full_answer[field]

    base_by_entity = {
        (row["primaryspaceusage"], row["building_id"]): row for row in base_relation
    }
    shifted_by_entity = {
        (row["primaryspaceusage"], row["building_id"]): row for row in shifted_relation
    }
    assert set(shifted_by_entity) == set(base_by_entity)
    for entity, base_row in base_by_entity.items():
        shifted_row = shifted_by_entity[entity]
        assert pd.Timestamp(shifted_row["shock_date"]) == (
            pd.Timestamp(base_row["shock_date"]) + shift
        )
        assert {
            key: value for key, value in shifted_row.items() if key != "shock_date"
        } == {key: value for key, value in base_row.items() if key != "shock_date"}

    assert shifted.candidate_relation_sha256 != base.candidate_relation_sha256
    assert (
        shifted.full_answer["candidate_relation_sha256"]
        != (base.full_answer["candidate_relation_sha256"])
    )
    normalized = normalize_shifted_oracle_run(
        BDG2_WEATHER_SHOCK_RECOVERY,
        shifted,
    )
    assert normalized.candidate_relation_sha256 == (shifted.candidate_relation_sha256)
    assert (
        normalized.full_answer["candidate_relation_sha256"]
        == (shifted.full_answer["candidate_relation_sha256"])
    )
    assert _without_hash_fields(oracle_run_to_payload(normalized)) == (
        _without_hash_fields(oracle_run_to_payload(base))
    )


def test_metamorphic_helpers_reject_unknown_family_and_existing_output(
    tmp_path: Path,
) -> None:
    bundle = _bundle(
        tmp_path / "base",
        context={},
        diagnostics={},
        frames={"data": pd.DataFrame({"x": [1, 2]})},
    )

    with pytest.raises(ValueError, match="unknown static operator family"):
        shift_bundle_dates("not-a-family", bundle, tmp_path / "unknown")

    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        shuffle_bundle_rows(bundle, existing, seed=1)


@pytest.mark.skipif(
    not os.environ.get("REL_STACK_REAL_DATA_ROOT"),
    reason="set REL_STACK_REAL_DATA_ROOT for real competing shift regression",
)
def test_real_rel_stack_competing_shift_is_dual_verified_and_round_trips(
    tmp_path: Path,
) -> None:
    from public_mtts_generator.v2.static.datasets.rel_stack import RelStackAdapter
    from public_mtts_generator.v2.static.oracles.rel_stack import (
        execute_rel_stack_duckdb,
        execute_rel_stack_pandas,
    )
    from public_mtts_generator.v2.static.validation import assert_oracle_runs_match

    adapter = RelStackAdapter(Path(os.environ["REL_STACK_REAL_DATA_ROOT"]))
    context = next(
        row
        for row in adapter.contexts(REL_STACK_COMPETING_OUTCOME)
        if row["year"] == 2017
    )
    base_bundle = adapter.materialize(
        REL_STACK_COMPETING_OUTCOME,
        context,
        tmp_path / "base-real",
    )
    base = execute_rel_stack_pandas(REL_STACK_COMPETING_OUTCOME, base_bundle)
    assert_oracle_runs_match(
        base,
        execute_rel_stack_duckdb(REL_STACK_COMPETING_OUTCOME, base_bundle),
    )

    shuffled_bundle = shuffle_bundle_rows(
        base_bundle,
        tmp_path / "shuffled-real",
        seed=917,
    )
    shuffled = execute_rel_stack_pandas(REL_STACK_COMPETING_OUTCOME, shuffled_bundle)
    assert_oracle_runs_match(
        shuffled,
        execute_rel_stack_duckdb(REL_STACK_COMPETING_OUTCOME, shuffled_bundle),
    )
    assert shuffled == base

    shifted_bundle = shift_bundle_dates(
        REL_STACK_COMPETING_OUTCOME,
        base_bundle,
        tmp_path / "shifted-real",
    )
    shifted = execute_rel_stack_pandas(REL_STACK_COMPETING_OUTCOME, shifted_bundle)
    assert_oracle_runs_match(
        shifted,
        execute_rel_stack_duckdb(REL_STACK_COMPETING_OUTCOME, shifted_bundle),
    )
    assert shifted_bundle.diagnostics["source_snapshot_date"] == "2027-09-12"
    assert (
        shifted_bundle.diagnostics["source_retrieved_at_utc"]
        == (base_bundle.diagnostics["source_retrieved_at_utc"])
    )
    assert shifted.candidate_relation_sha256 != base.candidate_relation_sha256

    normalized = normalize_shifted_oracle_run(REL_STACK_COMPETING_OUTCOME, shifted)
    relation_hash_fields = {
        "stage1_relation_sha256",
        "stage2_relation_sha256",
        "candidate_relation_sha256",
    }
    assert {
        key: value
        for key, value in normalized.full_answer.items()
        if key not in relation_hash_fields
    } == {
        key: value
        for key, value in base.full_answer.items()
        if key not in relation_hash_fields
    }
    assert normalized.winner_key == base.winner_key
    assert normalized.runner_up_key == base.runner_up_key
    assert normalized.candidate_count == base.candidate_count
    assert normalized.winner_margin == base.winner_margin

    restored_bundle = shift_bundle_dates(
        REL_STACK_COMPETING_OUTCOME,
        shifted_bundle,
        tmp_path / "restored-real",
        days=-1461,
    )
    restored = execute_rel_stack_pandas(REL_STACK_COMPETING_OUTCOME, restored_bundle)
    assert_oracle_runs_match(
        restored,
        execute_rel_stack_duckdb(REL_STACK_COMPETING_OUTCOME, restored_bundle),
    )
    assert restored == base
