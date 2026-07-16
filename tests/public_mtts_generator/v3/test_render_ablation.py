from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest

from hybrid_benchmark.reporting_policy import normalize_effective_policy
from hybrid_benchmark.runner import build_prompt
import public_mtts_generator.v3.render_ablation as render_ablation_module
from public_mtts_generator.v3.backends.common import ExecutionResult
from public_mtts_generator.v3.business_contract import _business_output_description
from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.render import materialize_episode_rows
from public_mtts_generator.v3.render_ablation import (
    materialize_render_ablation,
    rerender_task_pair,
    write_render_ablation,
)
from public_mtts_generator.v3.semantic_render import CompactRenderError
from public_mtts_generator.v3.validate import ValidatedEpisode


def _source_pair(*, visitor_change: int = 12345) -> tuple[dict, dict]:
    program = manual_recruit_holiday_cascade_program()
    context = {
        "window_start": "2099-01-01",
        "window_end": "2099-02-01",
        "genre": "Synthetic category",
    }
    result = ExecutionResult(
        backend="pandas",
        relations={node.node_id: pd.DataFrame() for node in program.nodes},
        relation_hashes={node.node_id: "a" * 64 for node in program.nodes},
        answer={
            "store_id": "secret_winner",
            "peak_holiday_date": "2099-01-03",
            "first_observation_date": "2099-01-04",
            "visitor_change": visitor_change,
        },
        checkpoints={"selected_store": "secret_winner"},
        candidate_count=2,
    )
    episode = ValidatedEpisode(
        context=context,
        result=result,
        metamorphic_variants=({"variant": "reverse_rows", "status": "pass"},),
        necessity_checks=({"source_role": "visits", "status": "pass"},),
    )
    return materialize_episode_rows(
        program,
        episode,
        relative_source_paths={
            "visits": "inputs/recruit/visits.csv",
            "stores": "inputs/recruit/stores.csv",
            "calendar": "inputs/recruit/calendar.csv",
        },
        view_manifest={
            "view_version": "test",
            "view_sha256": {
                "visits": "1" * 64,
                "stores": "2" * 64,
                "calendar": "3" * 64,
            },
        },
        arm="test",
        proposal_slot=0,
    )


def _write_source_files(tmp_path: Path, agent: dict, gold: dict) -> tuple[Path, Path]:
    source_agent_path = tmp_path / "source_agent.jsonl"
    source_gold_path = tmp_path / "source_gold.jsonl"
    source_agent_path.write_text(
        json.dumps(agent, allow_nan=False) + "\n", encoding="utf-8"
    )
    source_gold_path.write_text(
        json.dumps(gold, allow_nan=False) + "\n", encoding="utf-8"
    )
    return source_agent_path, source_gold_path


def test_paired_renderings_change_only_surface_identity() -> None:
    source_agent, source_gold = _source_pair()

    result = materialize_render_ablation(
        [source_agent],
        [source_gold],
        render_arms=["T_expanded", "T_compact"],
    )

    expanded_agent = result["T_expanded"][0]
    compact_agent = result["T_compact"][0]
    expanded_gold = result["T_expanded:gold"][0]
    compact_gold = result["T_compact:gold"][0]

    assert expanded_agent["task_id"] == compact_agent["task_id"]
    assert expanded_agent["question"] == source_agent["question"]
    assert len(compact_agent["question"]) < len(expanded_agent["question"])
    assert {
        key: value for key, value in expanded_agent.items() if key != "question"
    } == {key: value for key, value in compact_agent.items() if key != "question"}
    input_paths = [Path(path) for path in expanded_agent["input_files"]]
    expanded_prompt = build_prompt(expanded_agent, input_paths)
    compact_prompt = build_prompt(compact_agent, input_paths)
    assert expanded_prompt.replace(expanded_agent["question"], "<QUESTION>") == (
        compact_prompt.replace(compact_agent["question"], "<QUESTION>")
    )
    assert expanded_agent["input_context"] == compact_agent["input_context"]
    assert expanded_agent["reporting"] == compact_agent["reporting"]
    assert (
        expanded_gold["provenance"]["paired_episode_id"]
        == compact_gold["provenance"]["paired_episode_id"]
    )
    assert expanded_gold["gold_answer"] == compact_gold["gold_answer"]
    assert expanded_gold["gold_program"] == compact_gold["gold_program"]
    assert expanded_gold["scoring"] == compact_gold["scoring"]
    assert (
        expanded_gold["provenance"]["paired_gold_sha256"]
        == compact_gold["provenance"]["paired_gold_sha256"]
    )
    assert expanded_gold["provenance"]["source_task_id"] == source_agent["task_id"]
    assert compact_gold["provenance"]["source_task_id"] == source_agent["task_id"]
    assert "secret_winner" not in compact_agent["question"]
    assert (
        normalize_effective_policy(compact_agent["reporting"], owner="compact task")
        == compact_agent["reporting"]
    )


def test_rerender_fails_closed_on_question_drift() -> None:
    source_agent, source_gold = _source_pair()
    drifted = deepcopy(source_agent)
    drifted["question"] += "\nInjected instruction."

    with pytest.raises(ValueError, match="not the canonical T_expanded"):
        rerender_task_pair(drifted, source_gold, render_arm="T_compact")


def test_render_ablation_rejects_unknown_or_duplicate_arms() -> None:
    source_agent, source_gold = _source_pair()

    with pytest.raises(ValueError, match="must be unique"):
        materialize_render_ablation(
            [source_agent],
            [source_gold],
            render_arms=["T_compact", "T_compact"],
        )
    with pytest.raises(ValueError, match="unsupported render arm"):
        materialize_render_ablation(
            [source_agent],
            [source_gold],
            render_arms=["not_a_render_arm"],
        )


def test_experiment_one_control_aliases_reuse_existing_renderers() -> None:
    source_agent, source_gold = _source_pair()
    assert render_ablation_module._RENDERERS["P0_full_plan"] is (
        render_ablation_module._RENDERERS["T_semantic_explicit"]
    )
    assert render_ablation_module._RENDERERS["P0_5_constraints"] is (
        render_ablation_module._RENDERERS["S_semantic_compact"]
    )
    with pytest.raises(
        CompactRenderError, match="business_contract_unsupported_program"
    ):
        rerender_task_pair(
            source_agent, source_gold, render_arm="P1_business_contract"
        )


def test_business_contract_output_descriptions_hide_successor_pipeline() -> None:
    description = (
        "realized visitor count at temporal successor 2 minus "
        "realized visitor count at temporal successor 1"
    )

    rendered = _business_output_description(description)

    assert "temporal successor" not in rendered
    assert rendered == (
        "realized visitor count on the second response date minus "
        "realized visitor count on the first response date"
    )


def test_materialization_can_freeze_an_exact_task_id_slice() -> None:
    source_agent, source_gold = _source_pair()
    task_id = source_agent["task_id"]

    result = materialize_render_ablation(
        [source_agent],
        [source_gold],
        render_arms=["T_expanded", "T_compact"],
        source_task_ids=[task_id],
    )

    assert [row["task_id"] for row in result["T_expanded"]] == [task_id]
    with pytest.raises(ValueError, match="must be unique"):
        materialize_render_ablation(
            [source_agent],
            [source_gold],
            render_arms=["T_expanded"],
            source_task_ids=[task_id, task_id],
        )
    with pytest.raises(ValueError, match="unknown source_task_ids"):
        materialize_render_ablation(
            [source_agent],
            [source_gold],
            render_arms=["T_expanded"],
            source_task_ids=["public_mtts:v3exp:missing"],
        )


def test_rerender_validates_source_integrity_and_rejects_repairing_twice() -> None:
    source_agent, source_gold = _source_pair()

    tampered_answer = deepcopy(source_gold)
    tampered_answer["gold_answer"]["visitor_change"] = 54321
    with pytest.raises(ValueError, match="episode_sha256 payload mismatch"):
        rerender_task_pair(source_agent, tampered_answer, render_arm="T_compact")

    stale_context = deepcopy(source_agent)
    stale_context["input_context"]["context"]["genre"] = "Stale category"
    with pytest.raises(ValueError, match="input context does not match"):
        rerender_task_pair(stale_context, source_gold, render_arm="T_compact")

    stale_schema = deepcopy(source_agent)
    stale_schema["expected_output_schema"]["required"].pop()
    with pytest.raises(ValueError, match="output schema does not match"):
        rerender_task_pair(stale_schema, source_gold, render_arm="T_compact")

    _, paired_gold = rerender_task_pair(
        source_agent, source_gold, render_arm="T_compact"
    )
    with pytest.raises(ValueError, match="already a paired rendering"):
        rerender_task_pair(source_agent, paired_gold, render_arm="T_compact")


def test_render_ablation_rejects_empty_source_pool() -> None:
    with pytest.raises(ValueError, match="at least one task"):
        materialize_render_ablation([], [], render_arms=["T_compact"])


def test_legacy_episode_lineage_is_accepted_but_new_contract_is_verified() -> None:
    source_agent, source_gold = _source_pair()
    legacy_episode_sha256 = "b" * 64
    legacy_task_id = f"public_mtts:v3exp:{legacy_episode_sha256[:24]}"
    source_agent["task_id"] = legacy_task_id
    source_gold["task_id"] = legacy_task_id
    source_gold["provenance"]["episode_sha256"] = legacy_episode_sha256
    source_gold["provenance"].pop("episode_hash_contract")

    agent, gold = rerender_task_pair(source_agent, source_gold, render_arm="T_compact")

    assert agent["task_id"] == legacy_task_id
    assert gold["provenance"]["source_task_id"] == legacy_task_id


def test_writer_binds_and_writes_complete_source_partition(tmp_path: Path) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )

    manifest = write_render_ablation(
        result,
        render_arms=["T_compact"],
        output_dir=tmp_path / "output",
        source_agent_path=source_agent_path,
        source_gold_path=source_gold_path,
        source_task_ids=[source_agent["task_id"]],
    )

    assert manifest["source_task_count"] == 1
    assert manifest["paired_task_count"] == 1
    assert manifest["rejected_source_task_count"] == 0
    assert manifest["selected_task_ids"] == [source_agent["task_id"]]
    assert len(manifest["source"]["selected_agent_tasks_sha256"]) == 64


def test_writer_rejects_a_nonempty_output_directory(tmp_path: Path) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / "stale.txt").write_text("stale", encoding="utf-8")

    with pytest.raises(ValueError, match="absent or empty"):
        write_render_ablation(
            result,
            render_arms=["T_compact"],
            output_dir=output_dir,
            source_agent_path=source_agent_path,
            source_gold_path=source_gold_path,
        )


@pytest.mark.parametrize(
    ("tamper", "message"),
    [
        ("question", "question is not canonical"),
        ("gold", "paired_gold_sha256 mismatch"),
        ("arm", "render_arm metadata mismatch"),
        ("version", "rendering_version mismatch"),
        ("question_hash", "question_sha256 mismatch"),
        ("variant_hash", "task_variant_sha256 mismatch"),
    ],
)
def test_writer_recomputes_render_and_gold_integrity(
    tmp_path: Path, tamper: str, message: str
) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    if tamper == "question":
        result["T_compact"][0]["question"] += " tampered"
    elif tamper == "gold":
        result["T_compact:gold"][0]["gold_answer"]["visitor_change"] += 1
    elif tamper == "arm":
        result["T_compact:gold"][0]["provenance"]["render_arm"] = "T_expanded"
    elif tamper == "version":
        result["T_compact:gold"][0]["provenance"]["rendering_version"] = "stale"
    elif tamper == "question_hash":
        result["T_compact:gold"][0]["provenance"]["question_sha256"] = "0" * 64
    else:
        result["T_compact:gold"][0]["provenance"]["task_variant_sha256"] = "0" * 64

    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )
    with pytest.raises(AssertionError, match=message):
        write_render_ablation(
            result,
            render_arms=["T_compact"],
            output_dir=tmp_path / "output",
            source_agent_path=source_agent_path,
            source_gold_path=source_gold_path,
        )


def test_writer_rejects_rejection_that_was_also_emitted(tmp_path: Path) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    result["rejections"] = [
        {
            "source_task_id": source_agent["task_id"],
            "render_arm": "T_compact",
            "code": "synthetic",
            "detail": "must not overlap",
        }
    ]
    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )

    with pytest.raises(AssertionError, match="rejected source task was emitted"):
        write_render_ablation(
            result,
            render_arms=["T_compact"],
            output_dir=tmp_path / "output",
            source_agent_path=source_agent_path,
            source_gold_path=source_gold_path,
        )


def test_writer_binds_emitted_payload_to_source_files(tmp_path: Path) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    result["T_compact"][0]["source_item_id"] = "tampered-in-both-memory-arms"
    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )

    with pytest.raises(AssertionError, match="agent payload differs from source"):
        write_render_ablation(
            result,
            render_arms=["T_compact"],
            output_dir=tmp_path / "output",
            source_agent_path=source_agent_path,
            source_gold_path=source_gold_path,
        )


def test_writer_requires_exact_source_partition(tmp_path: Path) -> None:
    source_agent, source_gold = _source_pair()
    result = materialize_render_ablation(
        [source_agent], [source_gold], render_arms=["T_compact"]
    )
    result["rejections"] = [
        {
            "source_task_id": "public_mtts:v3exp:phantom",
            "render_arm": "T_compact",
            "code": "synthetic",
            "detail": "not in source files",
        }
    ]
    source_agent_path, source_gold_path = _write_source_files(
        tmp_path, source_agent, source_gold
    )

    with pytest.raises(AssertionError, match="do not partition source tasks"):
        write_render_ablation(
            result,
            render_arms=["T_compact"],
            output_dir=tmp_path / "output",
            source_agent_path=source_agent_path,
            source_gold_path=source_gold_path,
        )


def test_one_arm_rejection_excludes_the_episode_from_every_arm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_agent, first_gold = _source_pair(visitor_change=12345)
    second_agent, second_gold = _source_pair(visitor_change=54321)
    calls = 0

    def selective_renderer(program, context):
        del program, context
        nonlocal calls
        calls += 1
        if calls == 1:
            raise render_ablation_module.CompactRenderError(
                "compact_unmatched_graph_shape", "synthetic rejection"
            )
        return "A deterministic semantic question."

    monkeypatch.setitem(
        render_ablation_module._RENDERERS,
        "T_semantic_explicit",
        selective_renderer,
    )
    result = materialize_render_ablation(
        [first_agent, second_agent],
        [first_gold, second_gold],
        render_arms=["T_expanded", "T_semantic_explicit"],
    )

    assert len(result["T_expanded"]) == 1
    assert len(result["T_semantic_explicit"]) == 1
    assert len(result["rejections"]) == 1
    assert result["rejections"][0]["code"] == "compact_unmatched_graph_shape"
