from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from typing import Any

from .models import (
    FieldBinding,
    InputRef,
    IRParameter,
    ProgramNode,
    ProgramValidationError,
    TaskProgramIR,
    _obvious_noop_reason,
    thaw_json,
)


class FingerprintError(ValueError):
    pass


def instantiated_program_fingerprint(program: TaskProgramIR) -> str:
    """Hash exact parameterized semantics, excluding only proposal ID and prose."""

    program.validate()
    payload = program.to_dict()
    payload.pop("program_id", None)
    payload.pop("rationale", None)
    return _sha256(payload)


def composition_fingerprint(program: TaskProgramIR) -> str:
    """Hash a normalized DAG while abstracting schema names and literal values.

    Obvious identity nodes and nodes that cannot reach an observable output are
    normalized away. All other structural errors remain hard failures.
    """

    try:
        program.validate(reject_normalization_issues=False)
    except ProgramValidationError as exc:
        raise FingerprintError(str(exc)) from exc
    canonical = canonical_composition(program)
    return _sha256(canonical)


def canonical_composition(program: TaskProgramIR) -> dict[str, Any]:
    nodes = {item.node_id: item for item in program.nodes}
    bypass = {
        item.node_id: item.inputs[0]
        for item in program.nodes
        if _obvious_noop_reason(item) is not None and len(item.inputs) == 1
    }

    def resolve(ref: InputRef) -> InputRef:
        seen: set[str] = set()
        current = ref
        while current.kind == "node" and current.ref in bypass:
            if current.ref in seen:
                raise FingerprintError("cycle while normalizing no-op nodes")
            seen.add(current.ref)
            replacement = bypass[current.ref]
            current = InputRef(
                kind=replacement.kind,
                ref=replacement.ref,
                dependency="scope"
                if "scope" in {current.dependency, replacement.dependency}
                else "data",
            )
        return current

    roots = {
        program.candidate_contract.node_id,
        program.ranking.node_id,
        *(item.node_id for item in program.answer_fields),
    }
    resolved_roots = {
        ref.ref for root in roots if (ref := resolve(InputRef("node", root))).kind == "node"
    }
    live: set[str] = set()
    pending = list(resolved_roots)
    while pending:
        node_id = pending.pop()
        if node_id in live:
            continue
        if node_id not in nodes:
            raise FingerprintError(f"unknown normalized node: {node_id}")
        live.add(node_id)
        for item in nodes[node_id].inputs:
            resolved = resolve(item)
            if resolved.kind == "node":
                pending.append(resolved.ref)
    live -= set(bypass)
    if not live:
        raise FingerprintError("operator_soup_or_noop: no material nodes remain")

    role_map = _canonical_role_map(program, live, nodes, resolve)
    context_map = {
        item.name: f"CTX{index}"
        for index, item in enumerate(
            sorted(program.context_search.parameters, key=lambda item: (item.value_type, item.name))
        )
    }
    column_map: dict[str, str] = {}
    canonical_sources = _canonical_sources(program, role_map, column_map)

    structural_keys = _structural_node_keys(live, nodes, resolve, role_map)
    ordered_nodes = _topological_order(live, nodes, resolve, structural_keys)
    node_map = {node_id: f"N{index}" for index, node_id in enumerate(ordered_nodes)}

    canonical_nodes = []
    for node_id in ordered_nodes:
        node = nodes[node_id]
        canonical_nodes.append(
            {
                "id": node_map[node_id],
                "op": node.op,
                "inputs": [
                    _canonical_input(resolve(item), role_map=role_map, node_map=node_map)
                    for item in node.inputs
                    if not (resolve(item).kind == "node" and resolve(item).ref not in live)
                ],
                "parameters": [
                    _canonical_parameter(
                        item,
                        node_op=node.op,
                        context_map=context_map,
                        column_map=column_map,
                    )
                    for item in sorted(node.parameters, key=lambda item: item.name)
                ],
            }
        )

    def resolve_node_id(node_id: str) -> str:
        resolved = resolve(InputRef("node", node_id))
        if resolved.kind != "node" or resolved.ref not in node_map:
            raise FingerprintError(f"observable resolves outside material DAG: {node_id}")
        return node_map[resolved.ref]

    return {
        "protocol": "generator_v3_composition_fingerprint_v1",
        "sources": canonical_sources,
        "context": {
            "selection_policy": program.context_search.selection_policy,
            "parameter_types": [
                {
                    "slot": context_map[item.name],
                    "value_type": item.value_type,
                }
                for item in sorted(
                    program.context_search.parameters,
                    key=lambda item: context_map[item.name],
                )
            ],
        },
        "nodes": canonical_nodes,
        "candidate_contract": {
            "node": resolve_node_id(program.candidate_contract.node_id),
            "minimum_count_type": "integer",
            "finite_fields": [
                _column_slot(item, column_map) for item in program.candidate_contract.finite_fields
            ],
        },
        "ranking": {
            "node": resolve_node_id(program.ranking.node_id),
            "score_fields": [_column_slot(item, column_map) for item in program.ranking.score_fields],
            "directions": list(program.ranking.directions),
            "tie_break_fields": [
                _column_slot(item, column_map) for item in program.ranking.tie_break_fields
            ],
        },
        "answer_fields": [
            _canonical_field(item, resolve_node_id, column_map) for item in program.answer_fields
        ],
        "checkpoint_fields": [
            _canonical_field(item, resolve_node_id, column_map)
            for item in program.checkpoint_fields
        ],
    }


def _canonical_role_map(
    program: TaskProgramIR,
    live: set[str],
    nodes: dict[str, ProgramNode],
    resolve: Any,
) -> dict[str, str]:
    usages: dict[str, list[tuple[str, int, str]]] = defaultdict(list)
    for node_id in live:
        node = nodes[node_id]
        for index, item in enumerate(node.inputs):
            resolved = resolve(item)
            if resolved.kind == "source":
                usages[resolved.ref].append((node.op, index, resolved.dependency))
    source_by_role = {item.role: item for item in program.source_roles}

    def role_key(role: str) -> tuple[Any, ...]:
        source = source_by_role[role]
        axis = source.temporal_axis
        return (
            tuple(sorted(usages.get(role, ()))),
            len(source.entity_keys),
            axis.grain if axis else "",
            axis.timezone if axis else "",
            len(source.required_columns),
            role,
        )

    used_roles = {role for role in source_by_role if usages.get(role)}
    return {
        role: f"S{index}"
        for index, role in enumerate(sorted(used_roles, key=role_key))
    }


def _structural_node_keys(
    live: set[str],
    nodes: dict[str, ProgramNode],
    resolve: Any,
    role_map: dict[str, str],
) -> dict[str, str]:
    keys: dict[str, str] = {}
    pending = set(live)
    while pending:
        progressed = False
        for node_id in sorted(pending):
            node = nodes[node_id]
            inputs = [resolve(item) for item in node.inputs]
            if any(item.kind == "node" and item.ref not in keys for item in inputs):
                continue
            shape = {
                "op": node.op,
                "inputs": [
                    {
                        "kind": item.kind,
                        "ref": role_map[item.ref] if item.kind == "source" else keys[item.ref],
                        "dependency": item.dependency,
                    }
                    for item in inputs
                ],
                "parameters": [
                    {"name": item.name, "kind": item.kind, "value_type": item.value_type}
                    for item in sorted(node.parameters, key=lambda item: item.name)
                ],
            }
            keys[node_id] = _sha256(shape)
            pending.remove(node_id)
            progressed = True
            break
        if not progressed:
            raise FingerprintError("cycle while ordering normalized nodes")
    return keys


def _topological_order(
    live: set[str],
    nodes: dict[str, ProgramNode],
    resolve: Any,
    structural_keys: dict[str, str],
) -> list[str]:
    pending = set(live)
    emitted: set[str] = set()
    result: list[str] = []
    while pending:
        ready = [
            node_id
            for node_id in pending
            if all(
                item.kind != "node" or item.ref in emitted
                for item in (resolve(raw) for raw in nodes[node_id].inputs)
            )
        ]
        if not ready:
            raise FingerprintError("cycle while ordering normalized nodes")
        for node_id in sorted(ready, key=lambda item: (structural_keys[item], item)):
            result.append(node_id)
            emitted.add(node_id)
            pending.remove(node_id)
    return result


def _canonical_input(
    item: InputRef, *, role_map: dict[str, str], node_map: dict[str, str]
) -> dict[str, str]:
    return {
        "kind": item.kind,
        "ref": role_map[item.ref] if item.kind == "source" else node_map[item.ref],
        "dependency": item.dependency,
    }


def _canonical_parameter(
    item: IRParameter,
    *,
    node_op: str,
    context_map: dict[str, str],
    column_map: dict[str, str],
) -> dict[str, Any]:
    value = thaw_json(item.value)
    result: dict[str, Any] = {
        "name": item.name,
        "kind": item.kind,
        "value_type": item.value_type,
    }
    if item.kind == "literal":
        result["value"] = {"typed_slot": item.value_type}
    elif item.kind == "context":
        result["value"] = context_map[value]
    elif item.kind == "column":
        result["value"] = _column_slot(value, column_map)
    elif item.kind == "columns":
        result["value"] = [_column_slot(value_item, column_map) for value_item in value]
    elif node_op == "GROUP_AGG" and item.name == "aggregations":
        result["value"] = _canonical_aggregations(value, column_map)
    elif item.name == "scope_pairs":
        result["value"] = _canonical_scope_pairs(value, column_map)
    else:
        result["value"] = value
    return result


def _canonical_aggregations(
    value: Any, column_map: dict[str, str]
) -> list[dict[str, Any]]:
    if not isinstance(value, dict):
        raise FingerprintError("aggregations must be an object")

    prepared: list[tuple[tuple[str, str], str, dict[str, Any]]] = []
    for output_column, specification in value.items():
        if not isinstance(output_column, str) or not isinstance(specification, dict):
            raise FingerprintError("invalid aggregation entry")
        function = specification.get("function")
        input_column = specification.get("column")
        if not isinstance(function, str):
            raise FingerprintError("aggregation function must be a string")
        if input_column is not None and not isinstance(input_column, str):
            raise FingerprintError("aggregation column must be a string")
        input_slot = "" if input_column is None else _column_slot(input_column, column_map)
        prepared.append(((function, input_slot), output_column, specification))

    result = []
    for (function, input_slot), output_column, _ in sorted(
        prepared, key=lambda item: (item[0], item[1])
    ):
        canonical = {
            "output_column": _column_slot(output_column, column_map),
            "function": function,
        }
        if input_slot:
            canonical["input_column"] = input_slot
        result.append(canonical)
    return result


def _canonical_scope_pairs(
    value: Any, column_map: dict[str, str]
) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise FingerprintError("scope_pairs must be an array")
    result = []
    for item in value:
        if not isinstance(item, dict) or set(item) != {"data_column", "scope_column"}:
            raise FingerprintError("invalid scope_pair entry")
        result.append(
            {
                "data_column": _column_slot(item["data_column"], column_map),
                "scope_column": _column_slot(item["scope_column"], column_map),
            }
        )
    return sorted(
        result,
        key=lambda item: (item["data_column"], item["scope_column"]),
    )


def _column_slot(value: str, column_map: dict[str, str]) -> str:
    if value not in column_map:
        column_map[value] = f"C{len(column_map)}"
    return column_map[value]


def _canonical_sources(
    program: TaskProgramIR, role_map: dict[str, str], column_map: dict[str, str]
) -> list[dict[str, Any]]:
    sources = {item.role: item for item in program.source_roles}
    result = []
    for role, slot in sorted(role_map.items(), key=lambda item: item[1]):
        source = sources[role]
        result.append(
            {
                "role": slot,
                "required_columns": [
                    _column_slot(item, column_map) for item in source.required_columns
                ],
                "entity_keys": [_column_slot(item, column_map) for item in source.entity_keys],
                "temporal_axis": None
                if source.temporal_axis is None
                else {
                    "column": _column_slot(source.temporal_axis.column, column_map),
                    "grain": source.temporal_axis.grain,
                    "timezone": source.temporal_axis.timezone,
                },
            }
        )
    return result


def _canonical_field(
    item: FieldBinding, resolve_node_id: Any, column_map: dict[str, str]
) -> dict[str, str]:
    return {
        "node": resolve_node_id(item.node_id),
        "column": _column_slot(item.column, column_map),
        "value_type": item.value_type,
    }


def _sha256(payload: Any) -> str:
    encoded = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


__all__ = [
    "FingerprintError",
    "canonical_composition",
    "composition_fingerprint",
    "instantiated_program_fingerprint",
]
