import hashlib
import json
from pathlib import Path

from hybrid_benchmark.io_utils import write_jsonl
from public_mtts_generator.v3.p2_share_bundle import (
    _catalog_row,
    create_deterministic_archive,
    export_bundle,
)


def _task(task_id: str) -> dict:
    return {
        "task_id": task_id,
        "question": (
            f"Analyze public task {task_id}.\n\n"
            "Business intent: For Western food stores, identify the strongest "
            "relative-strength booking and realized-demand signal."
        ),
        "input_files": ["inputs/recruit/visits.csv"],
        "input_context": {
            "context": {
                "genre": "Western food",
                "window_start": "2017-01-01",
                "window_end": "2017-02-01",
            }
        },
        "answer_contract": "raw_json",
        "expected_output_schema": {"type": "object"},
        "source_item_id": "must-not-be-exported",
        "reporting": {"headline_eligible": False},
    }


def _source(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    tasks = [_task("task-1"), _task("task-2")]
    agent_path = tmp_path / "agent_tasks.jsonl"
    write_jsonl(agent_path, tasks)
    input_root = tmp_path / "source"
    data = input_root / "inputs/recruit/visits.csv"
    data.parent.mkdir(parents=True)
    data.write_text("air_store_id,event_date,visitors\na,2017-01-01,3\n")
    cohort = tmp_path / "cohort_manifest.json"
    cohort.write_text(
        json.dumps({"identity_sha256": "cohort-id", "task_count": 2}) + "\n"
    )
    p2 = tmp_path / "p2_manifest.json"
    p2.write_text(
        json.dumps({"selected_task_ids": ["task-1", "task-2"], "task_count": 2})
        + "\n"
    )
    return agent_path, input_root, cohort, p2


def _export(tmp_path: Path, parent: str) -> Path:
    agent, inputs, cohort, p2 = _source(tmp_path)
    out = tmp_path / parent / "p2-share"
    export_bundle(
        agent_tasks_path=agent,
        input_root=inputs,
        cohort_manifest_path=cohort,
        p2_manifest_path=p2,
        out_dir=out,
        expected_count=2,
    )
    return out


def test_export_bundle_contains_only_public_task_fields_and_shared_data(
    tmp_path: Path,
) -> None:
    out = _export(tmp_path, "first")

    exported = [json.loads(line) for line in (out / "tasks.jsonl").read_text().splitlines()]
    manifest = json.loads((out / "bundle_manifest.json").read_text())

    assert len(exported) == 2
    assert "source_item_id" not in exported[0]
    assert "reporting" not in exported[0]
    assert (out / "inputs/recruit/visits.csv").is_file()
    assert json.loads((out / "dataset_summary.json").read_text())[
        "inputs/recruit/visits.csv"
    ]["row_count"] == 1
    assert len((out / "task_catalog.jsonl").read_text().splitlines()) == 2
    assert manifest["task_count"] == 2
    assert manifest["excluded"][0] == "hidden gold and gold program"
    all_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in out.rglob("*")
        if path.is_file() and path.suffix != ".csv"
    )
    assert str(tmp_path) not in all_text


def test_export_archive_is_byte_identical(tmp_path: Path) -> None:
    first = _export(tmp_path / "one", "root")
    second = _export(tmp_path / "two", "root")
    archive_a = tmp_path / "a.tar.gz"
    archive_b = tmp_path / "b.tar.gz"

    create_deterministic_archive(first, archive_a)
    create_deterministic_archive(second, archive_b)

    assert hashlib.sha256(archive_a.read_bytes()).digest() == hashlib.sha256(
        archive_b.read_bytes()
    ).digest()


def test_catalog_supports_multi_dataset_fixed_context() -> None:
    task = _task("task-energy")
    task["input_context"] = {
        "source_dataset": "bdg2",
        "fixed_context": {"site_id": "Fox", "start": "2017-01-01"},
    }

    row = _catalog_row(task)

    assert row["source_dataset"] == "bdg2"
    assert row["analysis_context"]["site_id"] == "Fox"
    assert row["signal_scope"] == "building electricity and weather"
