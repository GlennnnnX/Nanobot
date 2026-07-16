from __future__ import annotations

from typing import Any

from public_mtts_generator.v3.models import (
    DEPENDENCY_KINDS,
    INPUT_KINDS,
    OUTPUT_VALUE_TYPES,
    PARAMETER_KINDS,
    SMOKE_PRIMITIVES,
    TARGET_KINDS,
    VALUE_TYPES,
)


def task_program_tool_schema() -> dict[str, Any]:
    parameter = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "kind", "value_type", "value"],
        "properties": {
            "name": {"type": "string"},
            "kind": {"type": "string", "enum": sorted(PARAMETER_KINDS)},
            "value_type": {"type": "string", "enum": sorted(VALUE_TYPES)},
            "value": {},
        },
    }
    input_ref = {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "ref", "dependency"],
        "properties": {
            "kind": {"type": "string", "enum": sorted(INPUT_KINDS)},
            "ref": {"type": "string"},
            "dependency": {
                "type": "string",
                "enum": sorted(DEPENDENCY_KINDS),
            },
        },
    }
    field_binding = {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "node_id", "column", "value_type"],
        "properties": {
            "name": {"type": "string", "minLength": 1},
            "node_id": {"type": "string", "minLength": 1},
            "column": {"type": "string", "minLength": 1},
            "value_type": {
                "type": "string",
                "enum": sorted(OUTPUT_VALUE_TYPES),
            },
        },
    }
    claim = {
        "type": "object",
        "additionalProperties": False,
        "required": ["claim_type", "target_kind", "parameters"],
        "properties": {
            "claim_type": {"type": "string"},
            "target_kind": {"type": "string", "enum": sorted(TARGET_KINDS)},
            "target_ref": {"type": "string"},
            "parameters": {"type": "array", "items": parameter},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "protocol_version",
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
            "rationale",
        ],
        "properties": {
            "protocol_version": {"type": "string"},
            "program_id": {"type": "string"},
            "source_roles": {
                "type": "array",
                "minItems": 3,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["role", "required_columns", "entity_keys"],
                    "properties": {
                        "role": {"type": "string"},
                        "required_columns": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "entity_keys": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "temporal_axis": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["column", "grain", "timezone"],
                            "properties": {
                                "column": {"type": "string"},
                                "grain": {"type": "string"},
                                "timezone": {"type": "string"},
                            },
                        },
                    },
                },
            },
            "nodes": {
                "type": "array",
                "minItems": 6,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "op", "inputs", "parameters"],
                    "properties": {
                        "id": {"type": "string"},
                        "op": {"type": "string", "enum": sorted(SMOKE_PRIMITIVES)},
                        "inputs": {"type": "array", "items": input_ref},
                        "parameters": {"type": "array", "items": parameter},
                    },
                },
            },
            "context_search": {
                "type": "object",
                "additionalProperties": False,
                "required": ["max_contexts", "selection_policy", "parameters"],
                "properties": {
                    "max_contexts": {"type": "integer", "minimum": 2},
                    "selection_policy": {"type": "string", "enum": ["canonical_hash"]},
                    "parameters": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["name", "value_type", "values"],
                            "properties": {
                                "name": {"type": "string"},
                                "value_type": {"type": "string"},
                                "values": {
                                    "type": "array",
                                    "minItems": 1,
                                    "items": {"type": "string"},
                                },
                            },
                        },
                    },
                },
            },
            "candidate_contract": {
                "type": "object",
                "additionalProperties": False,
                "required": ["node_id", "minimum_count", "finite_fields"],
                "properties": {
                    "node_id": {"type": "string"},
                    "minimum_count": {"type": "integer", "minimum": 1},
                    "finite_fields": {"type": "array", "items": {"type": "string"}},
                },
            },
            "ranking": {
                "type": "object",
                "additionalProperties": False,
                "required": ["node_id", "score_fields", "directions", "tie_break_fields"],
                "properties": {
                    "node_id": {"type": "string"},
                    "score_fields": {"type": "array", "items": {"type": "string"}},
                    "directions": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["asc", "desc"]},
                    },
                    "tie_break_fields": {"type": "array", "items": {"type": "string"}},
                },
            },
            "answer_fields": {
                "type": "array",
                "minItems": 2,
                "maxItems": 5,
                "items": field_binding,
            },
            "checkpoint_fields": {"type": "array", "items": field_binding},
            "metamorphic_claims": {"type": "array", "items": claim},
            "necessity_claims": {"type": "array", "items": claim},
            "shortcut_hypotheses": {"type": "array", "items": claim},
            "rationale": {"type": "string"},
        },
    }


def critic_tool_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["proposal_id", "decision", "findings"],
        "properties": {
            "proposal_id": {"type": "string"},
            "decision": {"type": "string", "enum": ["accept", "repair", "reject"]},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["critic_role", "code", "severity", "message"],
                    "properties": {
                        "critic_role": {
                            "type": "string",
                            "enum": ["semantic", "shortcut", "verification"],
                        },
                        "code": {"type": "string"},
                        "node_id": {"type": "string"},
                        "severity": {"type": "string", "enum": ["warning", "error"]},
                        "message": {"type": "string"},
                    },
                },
            },
        },
    }


__all__ = ["critic_tool_schema", "task_program_tool_schema"]
