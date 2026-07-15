from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from hybrid_benchmark.task_views import assert_agent_safe_task, assert_gold_safe_row

from .fingerprints import composition_fingerprint, instantiated_program_fingerprint
from .models import FieldBinding, TaskProgramIR
from .semantics import parameter_values
from .validate import ValidatedEpisode, validation_summary


def materialize_episode_rows(
    program: TaskProgramIR,
    episode: ValidatedEpisode,
    *,
    relative_source_paths: Mapping[str, str],
    view_manifest: Mapping[str, Any],
    arm: str,
    proposal_slot: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    program_hash = instantiated_program_fingerprint(program)
    composition_hash = composition_fingerprint(program)
    episode_payload = {
        "program_sha256": program_hash,
        "composition_sha256": composition_hash,
        "context": episode.context,
        "answer": episode.result.answer,
        "view_sha256": view_manifest["view_sha256"],
    }
    episode_hash = _canonical_sha256(episode_payload)
    task_id = f"public_mtts:v3exp:{episode_hash[:24]}"
    used_roles = [source.role for source in program.source_roles]
    input_files = [relative_source_paths[role] for role in used_roles]
    output_schema = answer_output_schema(program.answer_fields)
    agent_task = {
        "task_id": task_id,
        "source": "public_mtts_v3exp",
        "source_item_id": f"{program.program_id}:{episode_hash[:16]}",
        "split": "discovery_smoke",
        "track": "business_multi_table_ts",
        "question": render_question(program, episode.context),
        "input_files": input_files,
        "input_context": {
            "dataset": "Recruit Restaurant Visitor Forecasting",
            "context": episode.context,
            "source_files": {
                role: relative_source_paths[role] for role in used_roles
            },
            "source_view_version": view_manifest["view_version"],
            "window_semantics": "half_open",
        },
        "metrics": ["strict_answer"],
        "answer_contract": "raw_json",
        "expected_output_schema": output_schema,
        "output_mode": "raw_json",
        "reporting": {
            "headline_eligible": False,
            "exclusion_reason": "generator_v3_engineering_smoke_screened_hardness",
        },
    }
    scoring_fields = {
        binding.name: {
            "value_type": binding.value_type,
            "absolute_tolerance": 1e-6 if binding.value_type == "number" else 0,
        }
        for binding in program.answer_fields
    }
    gold_row = {
        "task_id": task_id,
        "gold_answer": episode.result.answer,
        "gold_evidence": input_files,
        "gold_program": {
            "task_program_ir": program.to_dict(),
            "context": episode.context,
            "checkpoints": episode.result.checkpoints,
            "node_relation_hashes": episode.result.relation_hashes,
            "candidate_count": episode.result.candidate_count,
        },
        "validation": validation_summary(episode),
        "provenance": {
            "generation_arm": arm,
            "proposal_slot": proposal_slot,
            "program_sha256": program_hash,
            "composition_sha256": composition_hash,
            "episode_sha256": episode_hash,
            "view_sha256": {
                role: view_manifest["view_sha256"][role] for role in used_roles
            },
        },
        "scoring": {
            "contract": "generator_v3_simple_fields_v1",
            "fields": scoring_fields,
            "require_exact_schema": True,
        },
    }
    assert_agent_safe_task(agent_task)
    assert_gold_safe_row(gold_row)
    return agent_task, gold_row


def render_question(program: TaskProgramIR, context: Mapping[str, Any]) -> str:
    source_lines = []
    for source in program.source_roles:
        axis = (
            f"; temporal axis {source.temporal_axis.column} at {source.temporal_axis.grain} grain"
            if source.temporal_axis
            else ""
        )
        source_lines.append(
            f"- `{source.role}`: columns {', '.join(source.required_columns)}{axis}."
        )

    node_lines = []
    for index, node in enumerate(_topological_nodes(program), start=1):
        input_text = ", ".join(
            f"{item.kind}:{item.ref}"
            + (" [data-dependent scope]" if item.dependency == "scope" else "")
            for item in node.inputs
        )
        resolved = parameter_values(node, dict(context))
        node_lines.extend(
            [
                f"{index}. `{node.node_id}` = `{node.op}` over {input_text}, with "
                f"{json.dumps(resolved, ensure_ascii=False, allow_nan=False, sort_keys=True)}.",
                f"   Exact semantics: {_render_node_semantics(node.op, resolved)}",
            ]
        )

    answer_names = [binding.name for binding in program.answer_fields]
    answer_binding_lines = [
        _render_binding(binding, checkpoint=False) for binding in program.answer_fields
    ]
    checkpoint_binding_lines = [
        _render_binding(binding, checkpoint=True)
        for binding in program.checkpoint_fields
    ]
    return "\n".join(
        [
            "Analyze the supplied Recruit Restaurant tables. Missing observations are not zeros, "
            "intervals are half-open `[start, end)`, and all rankings use the stated deterministic tie breaks.",
            "",
            "Available logical sources:",
            *source_lines,
            "",
            "Frozen context:",
            f"- window_start = `{context['window_start']}`",
            f"- window_end = `{context['window_end']}`",
            f"- genre = `{context['genre']}`",
            "",
            "Execute this temporal-relational program exactly:",
            *node_lines,
            "",
            f"Candidate relation: `{program.candidate_contract.node_id}` must contain at least "
            f"{program.candidate_contract.minimum_count} row(s), with finite "
            f"{', '.join(program.candidate_contract.finite_fields)}.",
            f"The final ranking is on `{program.ranking.node_id}` by "
            + ", ".join(
                f"{field} {direction}"
                for field, direction in zip(
                    program.ranking.score_fields,
                    program.ranking.directions,
                    strict=True,
                )
            )
            + f"; tie-break by {', '.join(program.ranking.tie_break_fields)} ascending.",
            "",
            "Visible answer bindings (each value comes from the exactly one-row bound relation):",
            *answer_binding_lines,
            *(
                [
                    "",
                    "Evaluator checkpoint bindings (compute for verification, but do not return):",
                    *checkpoint_binding_lines,
                ]
                if checkpoint_binding_lines
                else []
            ),
            "",
            "Return exactly one raw JSON object and no Markdown or prose. "
            f"It must contain only these fields: {', '.join(answer_names)}. "
            "Do not round intermediate calculations; `number` final fields must be finite and "
            "accurate within 1e-6, `integer` fields must be JSON integers, dates must use "
            "YYYY-MM-DD, timestamps must use ISO-8601, and booleans must be true/false.",
        ]
    )


def answer_output_schema(bindings: tuple[FieldBinding, ...]) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for binding in bindings:
        if binding.value_type == "number":
            schema: dict[str, Any] = {"type": "number"}
        elif binding.value_type == "integer":
            schema = {"type": "integer"}
        elif binding.value_type == "boolean":
            schema = {"type": "boolean"}
        elif binding.value_type in {"string", "identifier", "date", "timestamp"}:
            schema = {"type": "string"}
            if binding.value_type == "date":
                schema["pattern"] = r"^\d{4}-\d{2}-\d{2}$"
            elif binding.value_type == "timestamp":
                schema["format"] = "date-time"
            elif binding.value_type == "identifier":
                schema["minLength"] = 1
        else:
            raise ValueError(
                f"unsupported answer binding value_type: {binding.value_type}"
            )
        properties[binding.name] = schema
    return {
        "type": "object",
        "required": [binding.name for binding in bindings],
        "properties": properties,
        "additionalProperties": False,
    }


def _render_binding(binding: FieldBinding, *, checkpoint: bool) -> str:
    if checkpoint and binding.column == "candidate_count":
        source = f"row count of `{binding.node_id}`"
    else:
        source = f"`{binding.node_id}`.`{binding.column}`"
    return f"- `{binding.name}` (`{binding.value_type}`) = {source}."


def _render_node_semantics(op: str, values: Mapping[str, Any]) -> str:
    if op == "FILTER":
        if values["mode"] == "scope_match":
            pairs = ", ".join(
                f"data.`{item['data_column']}` = scope.`{item['scope_column']}`"
                for item in values["scope_pairs"]
            )
            return (
                "Treat input 2 as a scope relation and semi-filter input 1: retain a data "
                f"row iff at least one scope row matches every pair ({pairs}). NULL never "
                "matches NULL, and multiple matching scope rows never duplicate a data row."
            )
        predicate = values["predicate"]
        if predicate == "not_null":
            condition = f"`{values['column']}` is not NULL"
        elif predicate == "is_null":
            condition = f"`{values['column']}` is NULL"
        else:
            symbols = {
                "eq": "=",
                "ne": "!=",
                "lt": "<",
                "lte": "<=",
                "gt": ">",
                "gte": ">=",
            }
            literal = json.dumps(values["value"], ensure_ascii=False, allow_nan=False)
            condition = f"`{values['column']}` {symbols[predicate]} {literal}"
        return (
            f"Retain exactly rows where {condition}; ordinary comparisons against NULL are "
            "false, including NULL != value. Preserve columns and duplicate rows."
        )
    if op == "KEY_JOIN":
        pairs = ", ".join(
            f"left.`{left}` = right.`{right}`"
            for left, right in zip(values["left_on"], values["right_on"], strict=True)
        )
        suffixes = values.get("suffixes", ["_left", "_right"])
        return (
            f"Perform a `{values['how']}` join using all pairwise key equalities ({pairs}); "
            "NULL keys never match and all many-to-many multiplicities are preserved. Keep a "
            "same-named shared join key once; suffix other colliding left/right columns with "
            f"`{suffixes[0]}` and `{suffixes[1]}` respectively."
        )
    if op == "GROUP_AGG":
        aggregates = []
        for output, specification in values["aggregations"].items():
            function = specification["function"]
            column = specification.get("column")
            source = "rows" if column is None else f"`{column}`"
            aggregates.append(f"`{output}` = {function}({source})")
        return (
            f"Produce one row per distinct ({', '.join(values['group_by'])}) group, including "
            "one group for NULL keys. Compute "
            + "; ".join(aggregates)
            + ". `count_rows` counts rows, `count`/`count_distinct` exclude NULL, and "
            "sum/mean/min/max ignore NULL (an all-NULL sum remains NULL)."
        )
    if op == "CALENDAR_SHIFT":
        return (
            f"Copy every row and set `{values['output_column']}` to "
            f"`{values['date_column']}` plus {int(values['days'])} calendar day(s); NULL dates "
            "remain NULL."
        )
    if op == "WINDOW_SELECT":
        return (
            f"Parse `{values['date_column']}` as time and retain rows with "
            f"{values['start']} <= value < {values['end']}; the end boundary is excluded."
        )
    if op == "SEGMENT_CONTIGUOUS":
        prefix = values.get("output_prefix", "segment")
        condition = ""
        if "condition_column" in values:
            condition = (
                f" First retain rows where `{values['condition_column']}` equals "
                f"{json.dumps(values.get('condition_value'), ensure_ascii=False, allow_nan=False)}; "
                "NULL does not pass."
            )
        return (
            f"Within each ({', '.join(values['group_by'])}) group, normalize "
            f"`{values['date_column']}` to calendar dates and remove duplicate dates.{condition} "
            "After ascending sort, start a new segment whenever the day gap is not exactly 1. "
            f"Emit one row per segment with `{prefix}_id` starting at 1, inclusive "
            f"`{prefix}_start`/`{prefix}_end`, and `{prefix}_length` equal to its number of "
            "distinct calendar dates."
        )
    if op == "FIRST_AFTER":
        relation = ">=" if values.get("inclusive", False) else ">"
        ties = ", ".join(values.get("tie_break_fields", [])) or "no extra fields"
        return (
            "Treat every input-2 row as an independent anchor. Match input-1 data rows on "
            f"({', '.join(values['group_by'])}) with NULL keys never matching; require data."
            f"`{values['date_column']}` {relation} scope.`{values['anchor_column']}`. Select the "
            f"earliest eligible date, then {ties} ascending; omit anchors with no eligible row. "
            "Retain data columns and scope non-key columns, prefixing a colliding scope column "
            "repeatedly with `scope_` until its name is unique."
        )
    if op == "MEAN":
        return (
            f"Produce one row per ({', '.join(values['group_by'])}) group and set "
            f"`{values['output_column']}` to the arithmetic mean of non-NULL "
            f"`{values['value_column']}` values."
        )
    if op == "DIFFERENCE":
        return (
            f"Copy every row and set `{values['output_column']}` = "
            f"`{values['left_column']}` - `{values['right_column']}`; NULL propagates."
        )
    if op == "RATIO":
        return (
            f"Reject the context if any `{values['denominator_column']}` is NULL or zero; "
            f"otherwise copy every row and set `{values['output_column']}` = "
            f"`{values['numerator_column']}` / `{values['denominator_column']}`."
        )
    if op == "SUPPORT_GATE":
        maximum = (
            f" and <= {values['maximum']}" if "maximum" in values else ""
        )
        return (
            f"Retain rows whose `{values['support_column']}` is >= {values['minimum']}"
            f"{maximum}; all bounds are inclusive and NULL does not pass."
        )
    if op == "SELECT_TOP":
        ordering = ", ".join(
            f"`{field}` {direction}"
            for field, direction in zip(
                values["score_fields"], values["directions"], strict=True
            )
        )
        return (
            f"Sort by {ordering}, then by "
            f"{', '.join(f'`{field}` asc' for field in values['tie_break_fields'])}; place NULL "
            f"last for every key and retain the first {int(values.get('limit', 1))} row(s). "
            "Accepted episodes must be row-order invariant under these keys."
        )
    raise ValueError(f"unsupported render operation: {op}")


def _topological_nodes(program: TaskProgramIR) -> list[Any]:
    pending = {node.node_id: node for node in program.nodes}
    emitted: set[str] = set()
    result = []
    while pending:
        ready = [
            node
            for node in pending.values()
            if all(item.kind == "source" or item.ref in emitted for item in node.inputs)
        ]
        if not ready:
            raise ValueError("program has no topological order")
        for node in sorted(ready, key=lambda item: item.node_id):
            result.append(node)
            emitted.add(node.node_id)
            del pending[node.node_id]
    return result


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "answer_output_schema",
    "materialize_episode_rows",
    "render_question",
]
