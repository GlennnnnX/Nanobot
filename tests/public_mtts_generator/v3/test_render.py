from __future__ import annotations

import pandas as pd

from public_mtts_generator.v3.backends.common import ExecutionResult
from public_mtts_generator.v3.fixtures import manual_recruit_holiday_cascade_program
from public_mtts_generator.v3.models import FieldBinding
from public_mtts_generator.v3.render import (
    _render_node_semantics,
    answer_output_schema,
    materialize_episode_rows,
    render_question,
)
from public_mtts_generator.v3.validate import ValidatedEpisode


def test_materialized_task_is_gold_free_and_answer_is_simple() -> None:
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
            "visitor_change": 12345,
        },
        checkpoints={"selected_store": "secret_winner"},
        candidate_count=1,
    )
    episode = ValidatedEpisode(
        context=context,
        result=result,
        metamorphic_variants=({"variant": "reverse_rows", "status": "pass"},),
        necessity_checks=({"source_role": "visits", "status": "pass"},),
    )
    relative = {
        "visits": "inputs/recruit/visits.csv",
        "stores": "inputs/recruit/stores.csv",
        "calendar": "inputs/recruit/calendar.csv",
    }
    view_manifest = {
        "view_version": "test",
        "view_sha256": {role: role * 8 for role in relative},
    }
    agent, gold = materialize_episode_rows(
        program,
        episode,
        relative_source_paths=relative,
        view_manifest=view_manifest,
        arm="test",
        proposal_slot=0,
    )

    assert "secret_winner" not in agent["question"]
    assert set(agent["expected_output_schema"]["required"]) == {
        "store_id",
        "peak_holiday_date",
        "first_observation_date",
        "visitor_change",
    }
    assert gold["gold_answer"]["store_id"] == "secret_winner"
    assert gold["gold_program"]["node_relation_hashes"]


def test_question_spells_out_operator_and_binding_contracts() -> None:
    program = manual_recruit_holiday_cascade_program()
    question = render_question(
        program,
        {
            "window_start": "2099-01-01",
            "window_end": "2099-02-01",
            "genre": "Synthetic category",
        },
    )

    assert "NULL keys never match" in question
    assert "all many-to-many multiplicities are preserved" in question
    assert "`count_rows` counts rows" in question
    assert "semi-filter input 1" in question
    assert "every input-2 row as an independent anchor" in question
    assert "place NULL last for every key" in question
    assert "`store_id` (`string`) = `final_answer`.`air_store_id`" in question
    assert "Evaluator checkpoint bindings" in question
    assert "do not return" in question

    segment = _render_node_semantics(
        "SEGMENT_CONTIGUOUS",
        {
            "group_by": ["store_id"],
            "date_column": "event_date",
            "condition_column": "open",
            "condition_value": True,
            "output_prefix": "run",
        },
    )
    assert "remove duplicate dates" in segment
    assert "day gap is not exactly 1" in segment
    assert "inclusive `run_start`/`run_end`" in segment
    assert "`run_length`" in segment


def test_answer_schema_covers_only_the_closed_output_types() -> None:
    bindings = tuple(
        FieldBinding(name=name, node_id="winner", column=name, value_type=value_type)
        for name, value_type in (
            ("label", "string"),
            ("entity", "identifier"),
            ("count", "integer"),
            ("score", "number"),
            ("flag", "boolean"),
            ("date", "date"),
            ("time", "timestamp"),
        )
    )
    schema = answer_output_schema(bindings)

    assert schema["properties"]["entity"] == {"type": "string", "minLength": 1}
    assert schema["properties"]["date"]["pattern"] == r"^\d{4}-\d{2}-\d{2}$"
    assert schema["properties"]["time"] == {"type": "string", "format": "date-time"}
