from __future__ import annotations

from pathlib import Path

from hybrid_benchmark.adapters.private_telecom_adapter import PrivateTelecomAdapter
from hybrid_benchmark.io_utils import write_jsonl
from hybrid_benchmark.models import PRIVATE_TELECOM_WAITING_NOTE


def private_task() -> dict:
    return {
        "task_id": "private_telecom:001",
        "source": "private_telecom",
        "source_item_id": "001",
        "split": "custom",
        "track": "private_telecom",
        "question": "Which city has the largest month-over-month change?",
        "input_files": [],
        "input_context": {"source": "upstream_generator"},
        "gold_answer": {"city": "成都"},
        "gold_evidence": [],
        "gold_program": {"ops": ["upstream_generated"]},
        "skill_tags": ["schema_grounding"],
        "failure_modes": ["F18_denominator_error"],
        "metrics": ["exact_match"],
        "answer_contract": "free_form",
        "validation": {},
        "provenance": {
            "source_path": (
                "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
            )
        },
    }


def test_missing_private_file_skips_gracefully(tmp_path: Path) -> None:
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_private_file_is_loaded(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    task = private_task()
    task["input_context"]["task_family"] = "hidden_family"
    write_jsonl(raw_path, [task])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is False
    assert result.tasks[0]["task_id"] == "private_telecom:001"
    assert "task_family" not in result.tasks[0]["input_context"]


def test_existing_noncanonical_private_file_skips_gracefully(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    write_jsonl(raw_path, [{"question": "not canonical yet"}])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_generator_private_file_is_normalized(tmp_path: Path) -> None:
    data_file = tmp_path / "outputs/integration/synthetic_telecom_data/province.csv"
    data_file.parent.mkdir(parents=True)
    data_file.write_text("period,province,revenue\n2025-01,A,1\n", encoding="utf-8")
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    write_jsonl(
        raw_path,
        [
            {
                "id": "private_telecom_0001",
                "source": "private_telecom",
                "track": "private_telecom",
                "task_family": "A_yoy_contribution_decomposition",
                "question": "Return JSON.",
                "data_files": [str(data_file)],
                "required_skills": ["output_contract"],
                "expected_failure_modes": ["missing_output_keys"],
                "difficulty": "hard",
                "gold_answer": {"province": "A"},
                "gold_program": "{}",
                "gold_evidence": {"tables": ["province"]},
                "expected_output_schema": {"type": "object", "required": ["province"]},
                "scoring": {"method": "schema_and_evidence"},
                "metadata": {"num_operations": 1},
            }
        ],
    )
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is False
    task = result.tasks[0]
    assert task["task_id"] == "private_telecom:private_telecom_0001"
    assert task["answer_contract"] == "raw_json"
    assert task["skill_tags"] == ["output_contract"]
    assert task["required_skills"] == ["output_contract"]
    assert task["expected_output_schema"]["required"] == ["province"]
    assert "task_family" not in task["input_context"]


def test_existing_empty_private_file_skips_gracefully(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    write_jsonl(raw_path, [])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_invalid_private_task_skips_gracefully(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    task = private_task()
    task["track"] = "generator_format_not_ready"
    write_jsonl(raw_path, [task])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_malformed_private_jsonl_skips_gracefully(tmp_path: Path) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    raw_path.parent.mkdir(parents=True)
    raw_path.write_text("{not json}\n", encoding="utf-8")
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_private_adapter_rejects_configured_alternate_path(tmp_path: Path) -> None:
    raw_path = tmp_path / "alternate/private_telecom_benchmark.jsonl"
    write_jsonl(raw_path, [private_task()])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "alternate/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []


def test_existing_private_task_with_invalid_field_type_skips_gracefully(
    tmp_path: Path,
) -> None:
    raw_path = tmp_path / "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"
    task = private_task()
    task["question"] = {"text": "not canonical"}
    write_jsonl(raw_path, [task])
    adapter = PrivateTelecomAdapter()
    result = adapter.load(
        root=tmp_path,
        source_name="private_telecom",
        config={"raw_path": "outputs/private_telecom_benchmark/private_telecom_benchmark.jsonl"},
    )
    assert result.skipped is True
    assert result.skip_reason == PRIVATE_TELECOM_WAITING_NOTE
    assert result.tasks == []
