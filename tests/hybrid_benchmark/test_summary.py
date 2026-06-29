from __future__ import annotations

from hybrid_benchmark.models import PRIVATE_TELECOM_WAITING_NOTE
from hybrid_benchmark.summary import build_summary_markdown


def test_summary_includes_counts_and_private_waiting_note() -> None:
    markdown = build_summary_markdown(
        source_counts={"ts_skill": 1},
        skipped_sources={"private_telecom": PRIVATE_TELECOM_WAITING_NOTE},
        tasks=[
            {
                "task_id": "ts_skill:001",
                "source": "ts_skill",
                "track": "controlled_ts_skill",
                "skill_tags": ["SK1"],
                "failure_modes": ["F2_temporal_collapse"],
                "answer_contract": "numeric",
                "validation": {},
            }
        ],
        canonical_paths={"ts_skill": "data/canonical/ts_skill.jsonl"},
        pool_path="data/pool/benchmark_pool.jsonl",
    )
    assert "| ts_skill | 1 |" in markdown
    assert PRIVATE_TELECOM_WAITING_NOTE in markdown
    assert "| controlled_ts_skill | 1 |" in markdown
    assert "| SK1 | 1 |" in markdown
