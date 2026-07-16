from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


PROTOCOL_VERSION = "generator_v3_experimental_v1"
SMOKE_PRIMITIVES = frozenset(
    {
        "FILTER",
        "KEY_JOIN",
        "GROUP_AGG",
        "CALENDAR_SHIFT",
        "WINDOW_SELECT",
        "SEGMENT_CONTIGUOUS",
        "FIRST_AFTER",
        "MEAN",
        "DIFFERENCE",
        "RATIO",
        "SUPPORT_GATE",
        "SELECT_TOP",
    }
)

PARAMETER_KINDS = frozenset({"literal", "column", "columns", "semantic", "context"})
INPUT_KINDS = frozenset({"source", "node"})
DEPENDENCY_KINDS = frozenset({"data", "scope"})
TARGET_KINDS = frozenset({"program", "source", "node"})
VALUE_TYPES = frozenset(
    {
        "string",
        "integer",
        "number",
        "boolean",
        "date",
        "timestamp",
        "duration",
        "identifier",
        "predicate",
        "boundary",
        "grain",
        "aggregation",
        "direction",
        "json",
    }
)
OUTPUT_VALUE_TYPES = frozenset(
    {"string", "identifier", "integer", "number", "boolean", "date", "timestamp"}
)


@dataclass(frozen=True)
class _FrozenObject:
    entries: tuple[tuple[str, Any], ...]


def _freeze_json(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, _FrozenObject):
        return value
    if isinstance(value, Mapping):
        return _FrozenObject(
            tuple(sorted((str(key), _freeze_json(item)) for key, item in value.items()))
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item) for item in value)
    raise TypeError(f"IR values must be JSON-compatible, got {type(value).__name__}")


def thaw_json(value: Any) -> Any:
    if isinstance(value, _FrozenObject):
        return {key: thaw_json(item) for key, item in value.entries}
    if isinstance(value, tuple):
        return [thaw_json(item) for item in value]
    return value


def _closed_object(
    payload: Mapping[str, Any], *, required: set[str], optional: set[str], label: str
) -> None:
    if not isinstance(payload, Mapping):
        raise TypeError(f"{label} must be an object")
    keys = set(payload)
    missing = sorted(required - keys)
    unknown = sorted(keys - required - optional)
    if missing:
        raise ValueError(f"{label} missing required fields: {', '.join(missing)}")
    if unknown:
        raise ValueError(f"{label} has unknown fields: {', '.join(unknown)}")


def _tuple_of_strings(value: Any, *, label: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise TypeError(f"{label} must be an array of strings")
    return tuple(value)


@dataclass(frozen=True)
class TemporalAxis:
    column: str
    grain: str
    timezone: str = "naive"

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "TemporalAxis":
        _closed_object(
            payload,
            required={"column", "grain"},
            optional={"timezone"},
            label="temporal_axis",
        )
        return cls(
            column=str(payload["column"]),
            grain=str(payload["grain"]),
            timezone=str(payload.get("timezone", "naive")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"column": self.column, "grain": self.grain, "timezone": self.timezone}


@dataclass(frozen=True)
class SourceRole:
    role: str
    required_columns: tuple[str, ...]
    entity_keys: tuple[str, ...] = ()
    temporal_axis: TemporalAxis | None = None

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "SourceRole":
        _closed_object(
            payload,
            required={"role", "required_columns"},
            optional={"entity_keys", "temporal_axis"},
            label="source_role",
        )
        axis = payload.get("temporal_axis")
        return cls(
            role=str(payload["role"]),
            required_columns=_tuple_of_strings(
                payload["required_columns"], label="source_role.required_columns"
            ),
            entity_keys=_tuple_of_strings(
                payload.get("entity_keys", []), label="source_role.entity_keys"
            ),
            temporal_axis=TemporalAxis.from_dict(axis) if axis is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "role": self.role,
            "required_columns": list(self.required_columns),
            "entity_keys": list(self.entity_keys),
        }
        if self.temporal_axis is not None:
            result["temporal_axis"] = self.temporal_axis.to_dict()
        return result


@dataclass(frozen=True)
class IRParameter:
    name: str
    kind: str
    value_type: str
    value: Any

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _freeze_json(self.value))

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "IRParameter":
        _closed_object(
            payload,
            required={"name", "kind", "value_type", "value"},
            optional=set(),
            label="parameter",
        )
        return cls(
            name=str(payload["name"]),
            kind=str(payload["kind"]),
            value_type=str(payload["value_type"]),
            value=payload["value"],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "value_type": self.value_type,
            "value": thaw_json(self.value),
        }


@dataclass(frozen=True)
class InputRef:
    kind: str
    ref: str
    dependency: str = "data"

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "InputRef":
        _closed_object(
            payload,
            required={"kind", "ref"},
            optional={"dependency"},
            label="input_ref",
        )
        return cls(
            kind=str(payload["kind"]),
            ref=str(payload["ref"]),
            dependency=str(payload.get("dependency", "data")),
        )

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "ref": self.ref, "dependency": self.dependency}


@dataclass(frozen=True)
class ProgramNode:
    node_id: str
    op: str
    inputs: tuple[InputRef, ...]
    parameters: tuple[IRParameter, ...] = ()

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ProgramNode":
        _closed_object(
            payload,
            required={"id", "op", "inputs"},
            optional={"parameters"},
            label="node",
        )
        return cls(
            node_id=str(payload["id"]),
            op=str(payload["op"]),
            inputs=tuple(InputRef.from_dict(item) for item in payload["inputs"]),
            parameters=tuple(
                IRParameter.from_dict(item) for item in payload.get("parameters", [])
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.node_id,
            "op": self.op,
            "inputs": [item.to_dict() for item in self.inputs],
            "parameters": [item.to_dict() for item in self.parameters],
        }


@dataclass(frozen=True)
class ContextParameter:
    name: str
    value_type: str
    values: tuple[Any, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", tuple(_freeze_json(value) for value in self.values))

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ContextParameter":
        _closed_object(
            payload,
            required={"name", "value_type", "values"},
            optional=set(),
            label="context_parameter",
        )
        values = payload["values"]
        if not isinstance(values, (list, tuple)):
            raise TypeError("context_parameter.values must be an array")
        return cls(str(payload["name"]), str(payload["value_type"]), tuple(values))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value_type": self.value_type,
            "values": [thaw_json(value) for value in self.values],
        }


@dataclass(frozen=True)
class ContextSearchPolicy:
    max_contexts: int
    selection_policy: str
    parameters: tuple[ContextParameter, ...]

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ContextSearchPolicy":
        _closed_object(
            payload,
            required={"max_contexts", "selection_policy", "parameters"},
            optional=set(),
            label="context_search",
        )
        return cls(
            max_contexts=int(payload["max_contexts"]),
            selection_policy=str(payload["selection_policy"]),
            parameters=tuple(ContextParameter.from_dict(item) for item in payload["parameters"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_contexts": self.max_contexts,
            "selection_policy": self.selection_policy,
            "parameters": [item.to_dict() for item in self.parameters],
        }


@dataclass(frozen=True)
class FieldBinding:
    name: str
    node_id: str
    column: str
    value_type: str

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "FieldBinding":
        _closed_object(
            payload,
            required={"name", "node_id", "column", "value_type"},
            optional=set(),
            label="field_binding",
        )
        return cls(*(str(payload[key]) for key in ("name", "node_id", "column", "value_type")))

    def to_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "node_id": self.node_id,
            "column": self.column,
            "value_type": self.value_type,
        }


@dataclass(frozen=True)
class CandidateContract:
    node_id: str
    minimum_count: int
    finite_fields: tuple[str, ...]

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "CandidateContract":
        _closed_object(
            payload,
            required={"node_id", "minimum_count", "finite_fields"},
            optional=set(),
            label="candidate_contract",
        )
        return cls(
            node_id=str(payload["node_id"]),
            minimum_count=int(payload["minimum_count"]),
            finite_fields=_tuple_of_strings(
                payload["finite_fields"], label="candidate_contract.finite_fields"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "minimum_count": self.minimum_count,
            "finite_fields": list(self.finite_fields),
        }


@dataclass(frozen=True)
class RankingContract:
    node_id: str
    score_fields: tuple[str, ...]
    directions: tuple[str, ...]
    tie_break_fields: tuple[str, ...]

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "RankingContract":
        _closed_object(
            payload,
            required={"node_id", "score_fields", "directions", "tie_break_fields"},
            optional=set(),
            label="ranking",
        )
        return cls(
            node_id=str(payload["node_id"]),
            score_fields=_tuple_of_strings(payload["score_fields"], label="ranking.score_fields"),
            directions=_tuple_of_strings(payload["directions"], label="ranking.directions"),
            tie_break_fields=_tuple_of_strings(
                payload["tie_break_fields"], label="ranking.tie_break_fields"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "score_fields": list(self.score_fields),
            "directions": list(self.directions),
            "tie_break_fields": list(self.tie_break_fields),
        }


@dataclass(frozen=True)
class Claim:
    claim_type: str
    target_kind: str
    target_ref: str | None = None
    parameters: tuple[IRParameter, ...] = ()

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "Claim":
        _closed_object(
            payload,
            required={"claim_type", "target_kind"},
            optional={"target_ref", "parameters"},
            label="claim",
        )
        return cls(
            claim_type=str(payload["claim_type"]),
            target_kind=str(payload["target_kind"]),
            target_ref=None if payload.get("target_ref") is None else str(payload["target_ref"]),
            parameters=tuple(
                IRParameter.from_dict(item) for item in payload.get("parameters", [])
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "claim_type": self.claim_type,
            "target_kind": self.target_kind,
            "parameters": [item.to_dict() for item in self.parameters],
        }
        if self.target_ref is not None:
            result["target_ref"] = self.target_ref
        return result


class ProgramValidationError(ValueError):
    def __init__(self, errors: Sequence[str]):
        self.errors = tuple(errors)
        super().__init__("invalid TaskProgramIR: " + "; ".join(self.errors))


@dataclass(frozen=True)
class TaskProgramIR:
    program_id: str
    source_roles: tuple[SourceRole, ...]
    nodes: tuple[ProgramNode, ...]
    context_search: ContextSearchPolicy
    candidate_contract: CandidateContract
    ranking: RankingContract
    answer_fields: tuple[FieldBinding, ...]
    checkpoint_fields: tuple[FieldBinding, ...]
    metamorphic_claims: tuple[Claim, ...]
    necessity_claims: tuple[Claim, ...]
    shortcut_hypotheses: tuple[Claim, ...]
    rationale: str = ""
    protocol_version: str = field(default=PROTOCOL_VERSION)

    @classmethod
    def from_dict(
        cls, payload: Mapping[str, Any], *, validate: bool = True
    ) -> "TaskProgramIR":
        _closed_object(
            payload,
            required={
                "program_id",
                "source_roles",
                "nodes",
                "context_search",
                "candidate_contract",
                "ranking",
                "answer_fields",
                "checkpoint_fields",
                "metamorphic_claims",
                "necessity_claims",
                "shortcut_hypotheses",
            },
            optional={"protocol_version", "rationale"},
            label="TaskProgramIR",
        )
        program = cls(
            program_id=str(payload["program_id"]),
            source_roles=tuple(SourceRole.from_dict(item) for item in payload["source_roles"]),
            nodes=tuple(ProgramNode.from_dict(item) for item in payload["nodes"]),
            context_search=ContextSearchPolicy.from_dict(payload["context_search"]),
            candidate_contract=CandidateContract.from_dict(payload["candidate_contract"]),
            ranking=RankingContract.from_dict(payload["ranking"]),
            answer_fields=tuple(FieldBinding.from_dict(item) for item in payload["answer_fields"]),
            checkpoint_fields=tuple(
                FieldBinding.from_dict(item) for item in payload["checkpoint_fields"]
            ),
            metamorphic_claims=tuple(
                Claim.from_dict(item) for item in payload["metamorphic_claims"]
            ),
            necessity_claims=tuple(Claim.from_dict(item) for item in payload["necessity_claims"]),
            shortcut_hypotheses=tuple(
                Claim.from_dict(item) for item in payload["shortcut_hypotheses"]
            ),
            rationale=str(payload.get("rationale", "")),
            protocol_version=str(payload.get("protocol_version", PROTOCOL_VERSION)),
        )
        if validate:
            program.validate()
        return program

    def to_dict(self) -> dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "program_id": self.program_id,
            "source_roles": [item.to_dict() for item in self.source_roles],
            "nodes": [item.to_dict() for item in self.nodes],
            "context_search": self.context_search.to_dict(),
            "candidate_contract": self.candidate_contract.to_dict(),
            "ranking": self.ranking.to_dict(),
            "answer_fields": [item.to_dict() for item in self.answer_fields],
            "checkpoint_fields": [item.to_dict() for item in self.checkpoint_fields],
            "metamorphic_claims": [item.to_dict() for item in self.metamorphic_claims],
            "necessity_claims": [item.to_dict() for item in self.necessity_claims],
            "shortcut_hypotheses": [item.to_dict() for item in self.shortcut_hypotheses],
            "rationale": self.rationale,
        }

    def validation_errors(self, *, reject_normalization_issues: bool = True) -> tuple[str, ...]:
        errors: list[str] = []
        if self.protocol_version != PROTOCOL_VERSION:
            errors.append("unsupported_protocol_version")
        if not self.program_id:
            errors.append("empty_program_id")
        if not self.source_roles:
            errors.append("no_source_roles")
        if not self.nodes:
            errors.append("no_nodes")
        if not self.answer_fields:
            errors.append("no_answer_fields")
        elif not 2 <= len(self.answer_fields) <= 5:
            errors.append("answer_field_count_must_be_2_to_5")

        role_names = [item.role for item in self.source_roles]
        node_ids = [item.node_id for item in self.nodes]
        context_names = [item.name for item in self.context_search.parameters]
        errors.extend(_duplicate_errors(role_names, "source_role"))
        errors.extend(_duplicate_errors(node_ids, "node_id"))
        errors.extend(_duplicate_errors(context_names, "context_parameter"))
        errors.extend(
            _duplicate_errors(
                [
                    item.name
                    for item in (*self.answer_fields, *self.checkpoint_fields)
                ],
                "binding_name",
            )
        )

        role_set = set(role_names)
        node_set = set(node_ids)
        context_set = set(context_names)
        for role in self.source_roles:
            if not role.role:
                errors.append("empty_source_role")
            if not role.required_columns:
                errors.append(f"source_without_required_columns:{role.role}")
            if len(set(role.required_columns)) != len(role.required_columns):
                errors.append(f"duplicate_required_column:{role.role}")
            if not set(role.entity_keys).issubset(role.required_columns):
                errors.append(f"entity_key_not_required:{role.role}")
            if role.temporal_axis and role.temporal_axis.column not in role.required_columns:
                errors.append(f"temporal_axis_not_required:{role.role}")

        if self.context_search.max_contexts <= 0:
            errors.append("nonpositive_context_budget")
        if self.context_search.selection_policy != "canonical_hash":
            errors.append("unsupported_context_selection_policy")
        for parameter in self.context_search.parameters:
            if parameter.value_type not in VALUE_TYPES:
                errors.append(f"unsupported_context_value_type:{parameter.name}")
            if not parameter.values:
                errors.append(f"empty_context_domain:{parameter.name}")
            if any(_contains_nonfinite(value) for value in parameter.values):
                errors.append(f"nonfinite_context_value:{parameter.name}")

        graph: dict[str, set[str]] = {node_id: set() for node_id in node_ids}
        referenced_roles: set[str] = set()
        for node in self.nodes:
            if not node.node_id:
                errors.append("empty_node_id")
            if node.op not in SMOKE_PRIMITIVES:
                errors.append(f"unsupported_primitive:{node.node_id}:{node.op}")
            if not node.inputs:
                errors.append(f"node_without_inputs:{node.node_id}")
            errors.extend(_duplicate_errors([item.name for item in node.parameters], f"parameter:{node.node_id}"))
            for item in node.inputs:
                if item.kind not in INPUT_KINDS:
                    errors.append(f"unsupported_input_kind:{node.node_id}:{item.kind}")
                if item.dependency not in DEPENDENCY_KINDS:
                    errors.append(f"unsupported_dependency_kind:{node.node_id}:{item.dependency}")
                if item.kind == "source":
                    if item.ref not in role_set:
                        errors.append(f"unknown_source_ref:{node.node_id}:{item.ref}")
                    referenced_roles.add(item.ref)
                elif item.kind == "node":
                    if item.ref not in node_set:
                        errors.append(f"unknown_node_ref:{node.node_id}:{item.ref}")
                    elif item.ref == node.node_id:
                        errors.append(f"self_cycle:{node.node_id}")
                    else:
                        graph[node.node_id].add(item.ref)
            for parameter in node.parameters:
                errors.extend(_validate_parameter(parameter, context_set, node.node_id))

        if _has_cycle(graph):
            errors.append("cyclic_program")

        material_node_refs = {
            self.candidate_contract.node_id,
            self.ranking.node_id,
            *(item.node_id for item in self.answer_fields),
            *(item.node_id for item in self.checkpoint_fields),
        }
        for binding in (*self.answer_fields, *self.checkpoint_fields):
            if not binding.name:
                errors.append("empty_binding_name")
            if not binding.node_id:
                errors.append(f"empty_binding_node:{binding.name}")
            if not binding.column:
                errors.append(f"empty_binding_column:{binding.name}")
            if binding.value_type not in OUTPUT_VALUE_TYPES:
                errors.append(
                    f"unsupported_output_value_type:{binding.name}:{binding.value_type}"
                )
        for claim in (
            *self.metamorphic_claims,
            *self.necessity_claims,
            *self.shortcut_hypotheses,
        ):
            if claim.target_kind not in TARGET_KINDS:
                errors.append(f"unsupported_claim_target:{claim.claim_type}:{claim.target_kind}")
            elif claim.target_kind == "program" and claim.target_ref is not None:
                errors.append(f"program_claim_has_target_ref:{claim.claim_type}")
            elif claim.target_kind == "node":
                if claim.target_ref not in node_set:
                    errors.append(f"unknown_claim_node:{claim.claim_type}:{claim.target_ref}")
            elif claim.target_kind == "source" and claim.target_ref not in role_set:
                errors.append(f"unknown_claim_source:{claim.claim_type}:{claim.target_ref}")
            for parameter in claim.parameters:
                errors.extend(_validate_parameter(parameter, context_set, f"claim:{claim.claim_type}"))

        for ref in material_node_refs:
            if ref not in node_set:
                errors.append(f"unknown_material_node:{ref}")
        if self.candidate_contract.minimum_count < 1:
            errors.append("invalid_minimum_candidate_count")
        if not self.candidate_contract.finite_fields:
            errors.append("no_finite_candidate_fields")
        if not self.ranking.score_fields:
            errors.append("no_ranking_score_fields")
        if len(self.ranking.score_fields) != len(self.ranking.directions):
            errors.append("ranking_direction_count_mismatch")
        if any(item not in {"asc", "desc"} for item in self.ranking.directions):
            errors.append("unsupported_ranking_direction")
        if not self.ranking.tie_break_fields:
            errors.append("no_tie_break_fields")

        if reject_normalization_issues and not _has_cycle(graph):
            live_nodes = _ancestor_nodes(graph, material_node_refs & node_set)
            for checkpoint in self.checkpoint_fields:
                if checkpoint.node_id in node_set and checkpoint.node_id not in live_nodes:
                    errors.append(f"checkpoint_off_answer_path:{checkpoint.node_id}")
            for node_id in node_set - live_nodes:
                errors.append(f"dead_node:{node_id}")
            for role in role_set - referenced_roles:
                errors.append(f"unused_source_role:{role}")
            for node in self.nodes:
                if _obvious_noop_reason(node) is not None:
                    errors.append(f"operator_soup_or_noop:{node.node_id}")

        return tuple(dict.fromkeys(errors))

    def validate(self, *, reject_normalization_issues: bool = True) -> None:
        errors = self.validation_errors(reject_normalization_issues=reject_normalization_issues)
        if errors:
            raise ProgramValidationError(errors)


def _duplicate_errors(values: Sequence[str], label: str) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for value in values:
        if value in seen:
            duplicates.append(f"duplicate_{label}:{value}")
        seen.add(value)
    return duplicates


def _validate_parameter(parameter: IRParameter, contexts: set[str], owner: str) -> list[str]:
    errors: list[str] = []
    if parameter.kind not in PARAMETER_KINDS:
        errors.append(f"unsupported_parameter_kind:{owner}:{parameter.name}")
    if parameter.value_type not in VALUE_TYPES:
        errors.append(f"unsupported_parameter_value_type:{owner}:{parameter.name}")
    if _contains_nonfinite(parameter.value):
        errors.append(f"nonfinite_parameter_value:{owner}:{parameter.name}")
    if parameter.kind == "context":
        value = thaw_json(parameter.value)
        if not isinstance(value, str) or value not in contexts:
            errors.append(f"unknown_context_parameter:{owner}:{parameter.name}")
    if parameter.kind == "column" and not isinstance(thaw_json(parameter.value), str):
        errors.append(f"column_parameter_not_string:{owner}:{parameter.name}")
    if parameter.kind == "columns":
        value = thaw_json(parameter.value)
        if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
            errors.append(f"columns_parameter_not_string_array:{owner}:{parameter.name}")
    return errors


def _contains_nonfinite(value: Any) -> bool:
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, _FrozenObject):
        return any(_contains_nonfinite(item) for _, item in value.entries)
    if isinstance(value, tuple):
        return any(_contains_nonfinite(item) for item in value)
    return False


def _has_cycle(graph: Mapping[str, set[str]]) -> bool:
    pending = {node: set(dependencies) for node, dependencies in graph.items()}
    while pending:
        ready = {node for node, dependencies in pending.items() if not dependencies}
        if not ready:
            return True
        pending = {
            node: dependencies - ready
            for node, dependencies in pending.items()
            if node not in ready
        }
    return False


def _ancestor_nodes(graph: Mapping[str, set[str]], roots: set[str]) -> set[str]:
    live: set[str] = set()
    pending = list(roots)
    while pending:
        node = pending.pop()
        if node in live:
            continue
        live.add(node)
        pending.extend(graph.get(node, ()))
    return live


def _obvious_noop_reason(node: ProgramNode) -> str | None:
    values = {item.name: thaw_json(item.value) for item in node.parameters}
    if node.op == "FILTER" and values.get("predicate") in (True, "true", "always_true"):
        return "always_true_filter"
    if node.op == "CALENDAR_SHIFT":
        offsets = [
            value
            for name, value in values.items()
            if name in {"offset", "days", "delta", "shift"}
        ]
        if offsets and all(value in (0, "0", "P0D") for value in offsets):
            return "zero_calendar_shift"
    if node.op == "SUPPORT_GATE" and values.get("minimum_count") in (0, "0"):
        return "zero_support_gate"
    if node.op in {"DIFFERENCE", "RATIO"} and len(node.inputs) == 2:
        if node.inputs[0] == node.inputs[1]:
            return "identical_operands"
    return None


__all__ = [
    "OUTPUT_VALUE_TYPES",
    "PROTOCOL_VERSION",
    "SMOKE_PRIMITIVES",
    "CandidateContract",
    "Claim",
    "ContextParameter",
    "ContextSearchPolicy",
    "FieldBinding",
    "InputRef",
    "IRParameter",
    "ProgramNode",
    "ProgramValidationError",
    "RankingContract",
    "SourceRole",
    "TaskProgramIR",
    "TemporalAxis",
    "thaw_json",
]
