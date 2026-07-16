from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from public_mtts_generator.v3 import profiles
from public_mtts_generator.v3.llm.prompts import (
    HARDNESS_MECHANISMS,
    critic_messages,
    proposer_messages,
    repair_messages,
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(path, index=False)


def _write_source_fixture(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    raw = root / "raw"
    raw.mkdir(parents=True)

    _write_csv(
        raw / "air_visit_data.csv",
        [
            {"air_store_id": "air_a", "visit_date": "2016-04-10", "visitors": 10},
            {"air_store_id": "air_b", "visit_date": "2016-06-10", "visitors": 20},
            {"air_store_id": "air_c", "visit_date": "2016-08-10", "visitors": 30},
            {"air_store_id": "air_d", "visit_date": "2016-10-10", "visitors": 40},
            # Outside the frozen half-open profile partition.
            {"air_store_id": "outside", "visit_date": "2017-04-01", "visitors": 99},
        ],
    )
    _write_csv(
        raw / "air_reserve.csv",
        [
            {
                "air_store_id": "air_a",
                "visit_datetime": "2016-04-10 18:00:00",
                "reserve_datetime": "2016-04-01 12:00:00",
                "reserve_visitors": 2,
            },
            {
                "air_store_id": "air_b",
                "visit_datetime": "2016-06-10 18:00:00",
                "reserve_datetime": "2016-06-02 12:00:00",
                "reserve_visitors": 3,
            },
            {
                "air_store_id": "outside",
                "visit_datetime": "2017-04-01 18:00:00",
                "reserve_datetime": "2017-03-20 12:00:00",
                "reserve_visitors": 7,
            },
        ],
    )
    _write_csv(
        raw / "hpg_reserve.csv",
        [
            {
                "hpg_store_id": "hpg_a",
                "visit_datetime": "2016-04-10 18:00:00",
                "reserve_datetime": "2016-04-03 12:00:00",
                "reserve_visitors": 4,
            },
            {
                "hpg_store_id": "hpg_b",
                "visit_datetime": "2016-06-10 18:00:00",
                "reserve_datetime": "2016-06-03 12:00:00",
                "reserve_visitors": 5,
            },
            {
                "hpg_store_id": "hpg_unmapped",
                "visit_datetime": "2016-08-10 18:00:00",
                "reserve_datetime": "2016-08-03 12:00:00",
                "reserve_visitors": 6,
            },
            {
                "hpg_store_id": "outside",
                "visit_datetime": "2017-04-01 18:00:00",
                "reserve_datetime": "2017-03-20 12:00:00",
                "reserve_visitors": 7,
            },
        ],
    )
    _write_csv(
        raw / "air_store_info.csv",
        [
            {
                "air_store_id": "air_a",
                "air_genre_name": "Dining bar",
                "air_area_name": "Tokyo",
                "latitude": 35.0,
                "longitude": 139.0,
            },
            {
                "air_store_id": "air_b",
                "air_genre_name": "Italian/French",
                "air_area_name": "Tokyo",
                "latitude": 35.1,
                "longitude": 139.1,
            },
            {
                "air_store_id": "air_c",
                "air_genre_name": "Izakaya",
                "air_area_name": None,
                "latitude": 35.2,
                "longitude": 139.2,
            },
            {
                "air_store_id": "air_d",
                "air_genre_name": "Western food",
                "air_area_name": "Osaka",
                "latitude": 34.7,
                "longitude": 135.5,
            },
        ],
    )
    _write_csv(
        raw / "hpg_store_info.csv",
        [
            {
                "hpg_store_id": "hpg_a",
                "hpg_genre_name": "Dining bar",
                "hpg_area_name": "Tokyo",
                "latitude": 35.0,
                "longitude": 139.0,
            },
            {
                "hpg_store_id": "hpg_b",
                "hpg_genre_name": "Italian/French",
                "hpg_area_name": "Tokyo",
                "latitude": 35.1,
                "longitude": 139.1,
            },
            {
                "hpg_store_id": "hpg_unmapped",
                "hpg_genre_name": "Cafe",
                "hpg_area_name": "Kyoto",
                "latitude": 35.2,
                "longitude": 135.7,
            },
        ],
    )
    _write_csv(
        raw / "store_id_relation.csv",
        [
            {"air_store_id": "air_a", "hpg_store_id": "hpg_a"},
            {"air_store_id": "air_b", "hpg_store_id": "hpg_b"},
        ],
    )
    _write_csv(
        raw / "date_info.csv",
        [
            {"calendar_date": "2016-04-10", "day_of_week": "Sunday", "holiday_flg": 0},
            {"calendar_date": "2016-06-10", "day_of_week": "Friday", "holiday_flg": 0},
            {
                "calendar_date": "2016-08-10",
                "day_of_week": "Wednesday",
                "holiday_flg": 0,
            },
            {"calendar_date": "2016-10-10", "day_of_week": "Monday", "holiday_flg": 1},
            {
                "calendar_date": "2017-04-01",
                "day_of_week": "Saturday",
                "holiday_flg": 0,
            },
        ],
    )

    outer_archive = root / "recruit-restaurant-visitor-forecasting.zip"
    outer_archive.write_bytes(b"frozen recruit outer archive fixture")

    raw_hashes = {
        filename: _sha256(raw / filename)
        for filename in profiles.RECRUIT_REQUIRED_RAW_FILES
    }
    manifest = {
        "source_ref": "recruit-restaurant-visitor-forecasting",
        "outer_archive": {
            "path": outer_archive.name,
            "bytes": outer_archive.stat().st_size,
            "sha256": _sha256(outer_archive),
        },
        "raw_files": raw_hashes,
        "task_table_policy": "exclude_sample_submission",
    }
    manifest_path = root / "source_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        profiles,
        "RECRUIT_SOURCE_MANIFEST_SHA256",
        _sha256(manifest_path),
    )
    monkeypatch.setattr(
        profiles,
        "RECRUIT_OUTER_ARCHIVE_SHA256",
        _sha256(outer_archive),
    )
    return root


def _write_logical_view_fixture(
    root: Path,
    *,
    raw_sha256: dict[str, str],
) -> tuple[dict[str, Path], dict[str, object]]:
    root.mkdir()
    rows_by_role = {
        "visits": [
            {"air_store_id": "air_REAL_A", "event_date": "2016-04-10", "visitors": 10},
            {"air_store_id": "air_REAL_B", "event_date": "2016-06-10", "visitors": 20},
            {"air_store_id": "outside", "event_date": "2017-04-01", "visitors": 99},
        ],
        "stores": [
            {
                "air_store_id": "air_REAL_A",
                "genre": "Dining bar",
                "area_name": "Tokyo",
                "latitude": 35.0,
                "longitude": 139.0,
            },
            {
                "air_store_id": "air_REAL_B",
                "genre": "Italian/French",
                "area_name": "Osaka",
                "latitude": 34.7,
                "longitude": 135.5,
            },
        ],
        "calendar": [
            {"event_date": "2016-04-10", "day_of_week": "Sunday", "holiday_flg": 0},
            {"event_date": "2016-06-10", "day_of_week": "Friday", "holiday_flg": 0},
            {"event_date": "2017-04-01", "day_of_week": "Saturday", "holiday_flg": 0},
        ],
        "air_reservations": [
            {
                "air_store_id": "air_REAL_A",
                "event_date": "2016-04-10",
                "air_reserved_visitors": 4.0,
                "air_reservation_count": 2,
                "air_mean_lead_days": 3.5,
            },
            {
                "air_store_id": "air_REAL_B",
                "event_date": "2016-06-10",
                "air_reserved_visitors": 8.0,
                "air_reservation_count": 3,
                "air_mean_lead_days": 5.0,
            },
        ],
        "hpg_reservations": [
            {
                "hpg_store_id": "hpg_REAL_A",
                "event_date": "2016-04-10",
                "hpg_reserved_visitors": 6.0,
                "hpg_reservation_count": 2,
                "hpg_mean_lead_days": 4.5,
            },
            {
                "hpg_store_id": "hpg_UNMAPPED",
                "event_date": "2016-06-10",
                "hpg_reserved_visitors": 9.0,
                "hpg_reservation_count": 2,
                "hpg_mean_lead_days": 6.0,
            },
        ],
        "id_map": [
            {"air_store_id": "air_REAL_A", "hpg_store_id": "hpg_REAL_A"},
            {"air_store_id": "air_REAL_B", "hpg_store_id": "hpg_REAL_B"},
        ],
    }
    paths: dict[str, Path] = {}
    for role, rows in rows_by_role.items():
        path = root / f"{role}.csv"
        _write_csv(path, rows)
        paths[role] = path
    manifest: dict[str, object] = {
        "view_version": "recruit_agent_views_v1",
        "raw_sha256": {
            filename: raw_sha256[filename]
            for filename in (
                "air_visit_data.csv",
                "air_store_info.csv",
                "date_info.csv",
                "air_reserve.csv",
                "hpg_reserve.csv",
                "store_id_relation.csv",
            )
        },
        "view_files": {role: path.name for role, path in paths.items()},
        "view_sha256": {role: _sha256(path) for role, path in paths.items()},
    }
    return paths, manifest


def test_recruit_smoke_contexts_are_the_exact_frozen_cartesian_product() -> None:
    contexts = profiles.recruit_smoke_contexts()

    assert len(contexts) == 24
    assert len({context["context_id"] for context in contexts}) == 24
    assert contexts == sorted(
        contexts,
        key=lambda context: (context["window_start"], context["air_genre_name"]),
    )
    assert contexts[0]["window_start"] == "2016-04-01"
    assert contexts[0]["window_end"] == "2016-06-01"
    assert contexts[0]["air_genre_name"] == "Dining bar"
    assert contexts[0]["context_id"] == "recruit_ctx_8ad5464efc9193c68b88230c"
    assert contexts[-1]["window_start"] == "2017-02-01"
    assert contexts[-1]["window_end"] == "2017-04-01"
    assert contexts[-1]["air_genre_name"] == "Western food"
    assert contexts[-1]["context_id"] == "recruit_ctx_8e679922a4ebe1093cae82f3"
    assert all(context["window_semantics"] == "half_open" for context in contexts)
    assert all(
        context["context_id"] == f"recruit_ctx_{context['context_sha256'][:24]}"
        for context in contexts
    )


def test_build_recruit_profile_is_bound_partitioned_and_synthetic_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)

    first = profiles.build_recruit_dataset_profile(source_root)
    second = profiles.build_recruit_dataset_profile(source_root)

    assert first == second
    assert first["profile_sha256"] == second["profile_sha256"]
    assert first["source_binding"]["source_manifest_sha256"] == (
        profiles.RECRUIT_SOURCE_MANIFEST_SHA256
    )
    assert first["source_binding"]["outer_archive_sha256"] == (
        profiles.RECRUIT_OUTER_ARCHIVE_SHA256
    )
    assert set(first["source_binding"]["raw_file_sha256"]) == set(
        profiles.RECRUIT_REQUIRED_RAW_FILES
    )
    assert "sample_submission.csv" not in first["tables"]
    assert first["profile_partition"] == {
        "event_date_start": "2016-04-01",
        "event_date_end": "2017-04-01",
        "semantics": "half_open",
    }
    assert len(first["contexts"]) == 24

    visits = first["tables"]["air_visit_data.csv"]
    assert visits["row_count"] == 4
    assert visits["date_ranges"]["visit_date"] == {
        "min": "2016-04-10",
        "max": "2016-10-10",
    }
    assert visits["candidate_keys"][0]["columns"] == [
        "air_store_id",
        "visit_date",
    ]
    assert visits["candidate_keys"][0]["is_unique"] is True
    stores = first["tables"]["air_store_info.csv"]
    assert stores["columns"]["air_area_name"]["null_count"] == 1
    assert stores["columns"]["air_genre_name"]["distinct_count"] == 4

    joins = {summary["join_id"]: summary for summary in first["join_graph"]}
    assert joins["hpg_reserve_to_store_relation"]["relationship"] == "many_to_one"
    assert joins["hpg_reserve_to_store_relation"]["matched_left_rows"] == 2
    assert joins["hpg_reserve_to_store_relation"]["left_rows"] == 3

    assert first["example_policy"] == "synthetic_schema_examples_v1"
    serialized_examples = json.dumps(first["synthetic_examples"], sort_keys=True)
    for source_id in (
        "air_a",
        "air_b",
        "air_c",
        "air_d",
        "hpg_a",
        "hpg_b",
        "hpg_unmapped",
    ):
        assert f'"{source_id}"' not in serialized_examples
    assert "air_SYNTHETIC_V3_0001" in serialized_examples
    assert "2099-01-01" in serialized_examples


def test_recruit_profile_rejects_changed_raw_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    with (source_root / "raw" / "air_visit_data.csv").open(
        "a", encoding="utf-8"
    ) as handle:
        handle.write("air_tampered,2016-05-01,1\n")

    with pytest.raises(ValueError, match="Recruit raw file hash mismatch"):
        profiles.build_recruit_dataset_profile(source_root)


def test_recruit_profile_rejects_changed_outer_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    with (source_root / "recruit-restaurant-visitor-forecasting.zip").open(
        "ab"
    ) as handle:
        handle.write(b"tampered")

    with pytest.raises(ValueError, match="Recruit outer archive"):
        profiles.build_recruit_dataset_profile(source_root)


def test_recruit_profile_rejects_changed_source_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    manifest_path = source_root / "source_manifest.json"
    manifest_path.write_text(
        manifest_path.read_text(encoding="utf-8") + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Recruit source manifest SHA256 mismatch"):
        profiles.build_recruit_dataset_profile(source_root)


def test_build_recruit_llm_profile_exposes_only_logical_views(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    dataset_profile = profiles.build_recruit_dataset_profile(source_root)
    # If the builder accidentally serializes the private/raw profile wholesale,
    # these sentinels make the boundary test fail loudly.
    dataset_profile["private_test_sentinel"] = "RAW_PRIVATE_SENTINEL"
    paths, view_manifest = _write_logical_view_fixture(
        tmp_path / "logical_views",
        raw_sha256=dataset_profile["source_binding"]["raw_file_sha256"],
    )

    llm_profile = profiles.build_recruit_llm_profile(
        dataset_profile,
        paths,
        view_manifest=view_manifest,
    )
    profiles.validate_recruit_llm_profile(llm_profile)

    assert set(llm_profile["logical_sources"]) == {
        "visits",
        "stores",
        "calendar",
        "air_reservations",
        "hpg_reservations",
        "id_map",
    }
    assert llm_profile["logical_sources"]["visits"]["row_count"] == 2
    assert llm_profile["logical_sources"]["visits"]["schema"] == {
        "air_store_id": "string",
        "event_date": "date",
        "visitors": "integer",
    }
    joins = {item["join_id"]: item for item in llm_profile["logical_join_graph"]}
    assert joins["hpg_reservations_to_id_map"]["left_match_rate"] == 0.5
    assert llm_profile["raw_to_logical_provenance"]["hpg_reservations"][
        "upstream_raw_files"
    ] == ["hpg_reserve.csv", "store_id_relation.csv"]
    assert len(llm_profile["contexts"]) == 24

    serialized = json.dumps(llm_profile, ensure_ascii=False, sort_keys=True)
    for forbidden in (
        "RAW_PRIVATE_SENTINEL",
        "air_REAL_A",
        "hpg_REAL_A",
        "visit_datetime",
        "reserve_datetime",
        "reserve_visitors",
        "air_genre_name",
        "calendar_date",
    ):
        assert forbidden not in serialized
    assert "air_SYNTHETIC_LOGICAL_0001" in serialized


def test_all_llm_roles_receive_the_same_approved_logical_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    dataset_profile = profiles.build_recruit_dataset_profile(source_root)
    dataset_profile["private_test_sentinel"] = "RAW_PRIVATE_SENTINEL"
    paths, view_manifest = _write_logical_view_fixture(
        tmp_path / "logical_views",
        raw_sha256=dataset_profile["source_binding"]["raw_file_sha256"],
    )
    llm_profile = profiles.build_recruit_llm_profile(
        dataset_profile,
        paths,
        view_manifest=view_manifest,
    )
    program = {"program_id": "proposal_0", "rationale": "typed test proposal"}
    critic = {
        "proposal_id": "proposal_0",
        "decision": "repair",
        "findings": [],
    }

    message_sets = [
        proposer_messages(llm_profile, 0),
        critic_messages(program, llm_profile=llm_profile, local_errors=[]),
        repair_messages(
            program,
            llm_profile=llm_profile,
            slot=0,
            local_errors=["candidate_node_must_feed_final_select_top"],
            critic=critic,
        ),
    ]
    user_payloads = [json.loads(messages[1]["content"]) for messages in message_sets]
    assert user_payloads[0]["approved_dataset_profile"] == llm_profile
    assert user_payloads[1]["approved_dataset_profile"] == llm_profile
    assert user_payloads[2]["approved_dataset_profile"] == llm_profile

    proposer_constraints = user_payloads[0]["requirements"][
        "strict_execution_constraints"
    ]
    assert user_payloads[1]["strict_execution_constraints"] == proposer_constraints
    assert user_payloads[2]["strict_execution_constraints"] == proposer_constraints
    combined = " ".join(proposer_constraints)
    for required_phrase in (
        "must feed its own WINDOW_SELECT",
        "genre exactly through a predicate FILTER",
        "input index 1",
        "form a real cascade",
        "must directly feed the single final SELECT_TOP",
        "must exactly equal the corresponding ranking arrays",
        "max_contexts=24",
    ):
        assert required_phrase in combined

    provider_payload = json.dumps(message_sets, ensure_ascii=False, sort_keys=True)
    for forbidden in (
        "RAW_PRIVATE_SENTINEL",
        "air_REAL_A",
        "hpg_REAL_A",
        "visit_datetime",
        "reserve_datetime",
        "reserve_visitors",
        "air_genre_name",
        "calendar_date",
    ):
        assert forbidden not in provider_payload

    with pytest.raises(ValueError, match="Recruit LLM profile"):
        proposer_messages(dataset_profile, 0)


def test_proposer_and_critic_share_data_dependent_hardness_mechanism(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_root = _write_source_fixture(tmp_path / "recruit", monkeypatch)
    dataset_profile = profiles.build_recruit_dataset_profile(source_root)
    paths, view_manifest = _write_logical_view_fixture(
        tmp_path / "logical_views",
        raw_sha256=dataset_profile["source_binding"]["raw_file_sha256"],
    )
    llm_profile = profiles.build_recruit_llm_profile(
        dataset_profile,
        paths,
        view_manifest=view_manifest,
    )
    slot = 7
    expected = HARDNESS_MECHANISMS[slot % len(HARDNESS_MECHANISMS)]

    proposer = json.loads(proposer_messages(llm_profile, slot)[1]["content"])
    critic = json.loads(
        critic_messages(
            {"program_id": "proposal_7"},
            llm_profile=llm_profile,
            local_errors=[],
            slot=slot,
        )[1]["content"]
    )
    repair = json.loads(
        repair_messages(
            {"program_id": "proposal_7"},
            llm_profile=llm_profile,
            slot=slot,
            local_errors=[],
            critic={"proposal_id": "proposal_7", "decision": "accept", "findings": []},
        )[1]["content"]
    )

    assert proposer["requirements"]["hardness_mechanism"] == expected
    assert critic["hardness_mechanism"] == expected
    assert repair["hardness_mechanism"] == expected
    assert "merely long DAG" in critic["instruction"]
