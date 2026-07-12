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
                "validation": {"external_evaluator_pending": True},
                "reporting": {
                    "headline_eligible": False,
                    "exclusion_reason": "controlled_single_series_incomplete_local_assets_auxiliary_only",
                },
            }
        ],
        canonical_paths={"ts_skill": "data/canonical/ts_skill.jsonl"},
        pool_path="data/pool/benchmark_pool.jsonl",
    )
    assert "- external_evaluator_pending: `1`" in markdown
    assert "- headline_eligible_tasks: `0`" in markdown
    assert "## Headline-Eligible Source Counts\n\n| name | count |" in markdown
    assert "## Excluded From Headline" in markdown
    assert "controlled_single_series_incomplete_local_assets_auxiliary_only" in markdown
    assert "| ts_skill | 1 |" in markdown
    assert PRIVATE_TELECOM_WAITING_NOTE in markdown
    assert "| controlled_ts_skill | 1 |" in markdown
    assert "| SK1 | 1 |" in markdown
    assert "| F2_temporal_collapse | 1 |" in markdown
    assert "| numeric | 1 |" in markdown
    assert "- `ts_skill`: `data/canonical/ts_skill.jsonl`" in markdown


def test_summary_marks_empty_skipped_sources_and_canonical_files() -> None:
    markdown = build_summary_markdown(
        source_counts={},
        skipped_sources={},
        tasks=[],
        canonical_paths={},
        pool_path="data/pool/benchmark_pool.jsonl",
    )
    assert "## Skipped Sources\n\n- none\n" in markdown
    assert "## Canonical Files\n\n- none\n" in markdown
    assert "## Excluded From Headline\n\n- none\n" in markdown
