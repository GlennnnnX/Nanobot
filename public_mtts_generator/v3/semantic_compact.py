from __future__ import annotations

from typing import Any, Mapping

from .models import TaskProgramIR
from .semantic_render import (
    _assert_no_internal_leakage,
    _literal,
    compile_public_semantic_plan,
)


RENDER_CONTRACT = "semantic_compact_plan_induction_v1"


def render_semantic_compact(
    program: TaskProgramIR,
    context: Mapping[str, Any],
) -> str:
    """Render complete business semantics without disclosing DAG execution order."""

    plan = compile_public_semantic_plan(program, context)
    answer_names = [output.name for output in plan.outputs]
    preparation = sorted(plan.preparation_clauses, key=_declarative_sort_key)
    lines = [
        "Analyze the supplied Recruit Restaurant logical tables.",
        (
            f"Use window `{plan.context['window_start']}` (inclusive) through "
            f"`{plan.context['window_end']}` (exclusive), and genre "
            f"{_literal(plan.context['genre'])}. Missing observations are not zeros."
        ),
        "Logical table grains and keys:",
        *plan.source_lines,
        plan.window_line,
        (
            "NULL join keys never match, matched-row multiplicities are preserved, "
            "and NULL does not satisfy a filter."
        ),
        "",
        (
            "Business definition: treat the following as simultaneous declarative "
            "constraints, not as an execution recipe. Recover the required relation "
            "lineage and temporal logic yourself."
        ),
        _paragraph("Candidate eligibility and derived quantities", preparation),
        _paragraph("Temporal response", plan.cascade_clauses),
        _paragraph("Decision rule", plan.scoring_clauses),
        "",
        "Return fields from the selected row:",
        *[
            f"- `{output.name}` ({output.value_type}): {output.description}."
            for output in plan.outputs
        ],
        "",
        (
            "Return exactly one raw JSON object and no Markdown or prose. It must "
            f"contain only these fields: {', '.join(answer_names)}. Do not round "
            "intermediate calculations; finite number fields must be accurate within "
            "1e-6, integer fields must be JSON integers, and dates must use YYYY-MM-DD."
        ),
    ]
    text = "\n".join(lines)
    _assert_no_internal_leakage(program, text)
    return text


def _paragraph(label: str, clauses: tuple[str, ...] | list[str]) -> str:
    if not clauses:
        return f"{label}: no additional constraint."
    normalized = [clause.rstrip(".") for clause in clauses]
    return f"{label}: " + "; ".join(normalized) + "."


def _declarative_sort_key(clause: str) -> tuple[int, str]:
    lowered = clause.lower()
    if "retain rows" in lowered or "context is valid only" in lowered:
        group = 0
    elif lowered.startswith("compute"):
        group = 1
    elif "join" in lowered:
        group = 2
    else:
        group = 3
    return group, clause


__all__ = ["RENDER_CONTRACT", "render_semantic_compact"]
