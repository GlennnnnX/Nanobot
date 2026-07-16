from __future__ import annotations

import json
from typing import Any

from public_mtts_generator.v3.models import PROTOCOL_VERSION
from public_mtts_generator.v3.profiles import validate_recruit_llm_profile
from public_mtts_generator.v3.semantics import (
    ALLOWED_SOURCE_COLUMNS,
    FROZEN_CONTEXT_DOMAINS,
    operator_prompt_contract,
)


SLOT_BRIEFS = (
    "align Air and HPG activity at the same store and date, then follow the matched Air date into later visits",
    "derive a cross-platform disagreement row whose provenance determines the first temporal anchor",
    "start from many independent booking rows and preserve one successor chain per original anchor",
    "make the scope-row date and matched-row date both plausible but semantically non-interchangeable",
    "let a data-derived intermediate eligibility decision change which later temporal anchor exists",
    "align cross-platform reservation support before locating two strictly later observed visits",
    "use a provenance-sensitive calendar or segment match whose matched date controls the aftermath",
    "create multiple independent temporal anchors, each with its own two-stage successor chain",
    "make a shifted or segmented scope date distinct from the matched event date used downstream",
    "use a support gate, ratio, or segment result to change the downstream temporal search relation",
)


HARDNESS_MECHANISMS = (
    {
        "name": "cross_platform_temporal_alignment",
        "requirements": [
            "Use both Air and HPG reservation roles plus id_map.",
            "Alignment must constrain entity and date, not entity alone.",
            "A downstream temporal anchor must come from the aligned row rather than a pre-join proxy.",
        ],
    },
    {
        "name": "provenance_sensitive_join",
        "requirements": [
            "Join two temporal relations whose date columns require explicit suffixes or lineage.",
            "Use a derived quantity from both sides before the successor search.",
            "The intended downstream anchor must name the correct joined-side date lineage.",
        ],
    },
    {
        "name": "independent_anchor_successor_chain",
        "requirements": [
            "Preserve multiple scope rows per entity as independent anchors.",
            "The first successor is selected separately for every scope row.",
            "The second successor must use the first selected successor date, never the original anchor date.",
        ],
    },
    {
        "name": "scope_matched_date_disambiguation",
        "requirements": [
            "Keep both the scope-row date and matched-row date semantically visible after a temporal match.",
            "Use one of those dates for a later operation where substituting the other remains superficially plausible but wrong.",
            "Expose enough business semantics to disambiguate the dates without stating a procedural plan.",
        ],
    },
    {
        "name": "data_dependent_anchor_transition",
        "requirements": [
            "Use data values to filter, gate, segment, or score an intermediate relation before the next temporal search.",
            "That intermediate result must change the eligible downstream anchors or search relation.",
            "Do not simulate difficulty by appending operations that cannot affect the winner.",
        ],
    },
)


OP_SEMANTICS = {
    "FILTER": {
        "predicate_mode": "one data input; mode=predicate; column, predicate, value. predicates eq/ne/lt/lte/gt/gte/not_null/is_null",
        "scope_mode": "data input then scope input; mode=scope_match; scope_pairs=[{data_column,scope_column}]; scope input dependency=scope",
    },
    "KEY_JOIN": "two relation inputs; left_on/right_on arrays; how inner|left; optional suffixes=[left,right]",
    "GROUP_AGG": "one relation; group_by nonempty; aggregations maps output name to {column,function}, where function=count_rows|count|count_distinct|sum|mean|min|max",
    "CALENDAR_SHIFT": "one relation; copy date_column plus integer days into output_column",
    "WINDOW_SELECT": "one relation; keep start <= date_column < end; boundary must be half_open; start/end normally context parameters",
    "SEGMENT_CONTIGUOUS": "one relation; group_by/date_column, optional condition_column/value; emit <prefix>_id/start/end/length for maximal consecutive observed dates",
    "FIRST_AFTER": "data then scope relation; join group_by and choose earliest data date after scope anchor_column per scope row; scope dependency required",
    "MEAN": "one relation; group_by, value_column, output_column",
    "DIFFERENCE": "one relation; output_column = left_column - right_column",
    "RATIO": "one relation; output_column = numerator_column / denominator_column; zero_policy=reject",
    "SUPPORT_GATE": "one relation; keep support_column >= minimum and <= optional maximum",
    "SELECT_TOP": "one relation; score_fields/directions then ascending tie_break_fields; limit must be 1",
}


STRICT_EXECUTION_CONSTRAINTS = [
    "Use only the six approved logical roles and exact logical columns in approved_dataset_profile; raw Kaggle tables and raw column names do not exist in the IR.",
    "Every direct source input from visits, air_reservations, or hpg_reservations must feed its own WINDOW_SELECT before any join, filter, or aggregation; use date_column=event_date, start=context window_start, end=context window_end, boundary=half_open.",
    "Use genre exactly through a predicate FILTER after stores is joined: column=genre, predicate=eq, and value is the context parameter genre.",
    "A dependency=scope input is legal only at input index 1 of FILTER(mode=scope_match) or FIRST_AFTER. Use at least two distinct genuine scope consumers, and a later scope consumer must depend on the earlier stage so the scopes form a real cascade.",
    "candidate_contract.node_id must directly feed the single final SELECT_TOP. ranking.node_id and every answer_fields.node_id must equal that final SELECT_TOP node id.",
    "The final SELECT_TOP score_fields, directions, and tie_break_fields arrays must exactly equal the corresponding ranking arrays; limit=1 and tie breaks must be ascending and deterministic.",
    "context_search must declare exactly window_start, window_end, and genre with the frozen domains supplied here, max_contexts=24, and selection_policy=canonical_hash.",
    "Context-valued parameters contain the context parameter name, never a concrete date or genre literal.",
    "Use at least 3 source roles, at least 2 substantive KEY_JOIN nodes, and no dead nodes, unused sources, identity operations, or decorative scope edges.",
    "Use only the frozen primitive contracts. Do not emit SQL, Python, conditional-aggregation syntax, natural-language-only operators, or columns not derived by the DAG.",
]


def proposer_messages(llm_profile: dict[str, Any], slot: int) -> list[dict[str, str]]:
    validate_recruit_llm_profile(llm_profile)
    hardness_mechanism = HARDNESS_MECHANISMS[slot % len(HARDNESS_MECHANISMS)]
    requirements = {
        "protocol_version": PROTOCOL_VERSION,
        "proposal_slot": slot,
        "slot_brief": SLOT_BRIEFS[slot % len(SLOT_BRIEFS)],
        "hardness_mechanism": hardness_mechanism,
        "logical_agent_visible_sources": ALLOWED_SOURCE_COLUMNS,
        "frozen_context_domains": FROZEN_CONTEXT_DOMAINS,
        "operator_parameter_contracts": operator_prompt_contract(),
        "operator_semantics": OP_SEMANTICS,
        "strict_execution_constraints": STRICT_EXECUTION_CONSTRAINTS,
        "additional_constraints": [
            "Use at least 3 primitive classes.",
            "Difficulty must come from data-dependent relation choice, provenance, or temporal anchor lineage; a merely longer DAG is not hard enough.",
            "When joining temporal relations, retain unambiguous left/right date lineage and make every later anchor_column refer to the intended lineage.",
            "A later successor stage must anchor on the row selected by the preceding stage, not on the original scope date.",
            "The final answer exposes 2 to 5 simple fields, preferably identifiers/dates plus one or two finite numbers.",
            "candidate_contract points to the pre-selection candidate relation and finite_fields are numeric columns present there.",
            "Add at least 2 executable-looking metamorphic claims, one necessity claim per used source, and shortcut hypotheses.",
        ],
        "parameter_encoding": {
            "column": {
                "kind": "column",
                "value_type": "string",
                "value": "column_name",
            },
            "columns": {"kind": "columns", "value_type": "json", "value": ["col_a"]},
            "semantic_json": {"kind": "semantic", "value_type": "json", "value": {}},
            "context": {
                "kind": "context",
                "value_type": "date",
                "value": "window_start",
            },
            "literal": {"kind": "literal", "value_type": "number", "value": 1},
        },
    }
    return [
        {
            "role": "system",
            "content": (
                "You are the Generator v3 program proposer. Discover one semantically defensible "
                "multi-table temporal analysis task as a closed typed DAG. You never see raw rows or gold. "
                "The approved logical-view profile in the user payload is your sole dataset context. "
                "Return only through submit_task_program. Satisfy the executable contracts exactly; "
                "creative prose does not compensate for an invalid DAG."
            ),
        },
        {
            "role": "user",
            "content": _json(
                {
                    "requirements": requirements,
                    "approved_dataset_profile": llm_profile,
                }
            ),
        },
    ]


def critic_messages(
    program_payload: dict[str, Any],
    *,
    llm_profile: dict[str, Any],
    local_errors: list[str],
    slot: int = 0,
) -> list[dict[str, str]]:
    validate_recruit_llm_profile(llm_profile)
    hardness_mechanism = HARDNESS_MECHANISMS[slot % len(HARDNESS_MECHANISMS)]
    return [
        {
            "role": "system",
            "content": (
                "You are a three-lens benchmark-program critic. Inspect the exact typed DAG under "
                "semantic, shortcut, and verification lenses. Do not invent gold or raw-row facts. "
                "Use only the approved logical-view profile included in the user payload. "
                "Return accept only when the program is executable, temporally meaningful, and every "
                "claimed table/scope edge is substantively required. Return via submit_critic_findings."
            ),
        },
        {
            "role": "user",
            "content": _json(
                {
                    "approved_dataset_profile": llm_profile,
                    "program": program_payload,
                    "hardness_mechanism": hardness_mechanism,
                    "deterministic_local_validation_errors": local_errors,
                    "operator_semantics": OP_SEMANTICS,
                    "strict_execution_constraints": STRICT_EXECUTION_CONSTRAINTS,
                    "required_lenses": ["semantic", "shortcut", "verification"],
                    "instruction": (
                        "Use typed concise finding codes and cover all three lenses. Under the shortcut lens, "
                        "reject a merely long DAG and verify that the requested hardness mechanism changes "
                        "relation membership, date provenance, or a downstream temporal anchor."
                    ),
                }
            ),
        },
    ]


def repair_messages(
    program_payload: dict[str, Any],
    *,
    llm_profile: dict[str, Any],
    slot: int,
    local_errors: list[str],
    critic: dict[str, Any],
) -> list[dict[str, str]]:
    validate_recruit_llm_profile(llm_profile)
    return [
        {
            "role": "system",
            "content": (
                "You repair one Generator v3 typed program. Return a complete replacement IR, not a patch. "
                "Preserve the original analytical intent and proposal slot while fixing every deterministic "
                "and critic error. The approved logical-view profile is your sole dataset context. "
                "Never add SQL/Python or unavailable columns. Return only through "
                "submit_repaired_task_program."
            ),
        },
        {
            "role": "user",
            "content": _json(
                {
                    "approved_dataset_profile": llm_profile,
                    "proposal_slot": slot,
                    "hardness_mechanism": HARDNESS_MECHANISMS[
                        slot % len(HARDNESS_MECHANISMS)
                    ],
                    "program": program_payload,
                    "local_errors": local_errors,
                    "critic": critic,
                    "logical_agent_visible_sources": ALLOWED_SOURCE_COLUMNS,
                    "operator_parameter_contracts": operator_prompt_contract(),
                    "operator_semantics": OP_SEMANTICS,
                    "frozen_context_domains": FROZEN_CONTEXT_DOMAINS,
                    "strict_execution_constraints": STRICT_EXECUTION_CONSTRAINTS,
                }
            ),
        },
    ]


def _json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


__all__ = [
    "HARDNESS_MECHANISMS",
    "OP_SEMANTICS",
    "SLOT_BRIEFS",
    "STRICT_EXECUTION_CONSTRAINTS",
    "critic_messages",
    "proposer_messages",
    "repair_messages",
]
