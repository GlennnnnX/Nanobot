"""Experimental Generator v3 typed task-program representation."""

from .fingerprints import composition_fingerprint, instantiated_program_fingerprint
from .models import (
    SMOKE_PRIMITIVES,
    CandidateContract,
    Claim,
    ContextParameter,
    ContextSearchPolicy,
    FieldBinding,
    InputRef,
    IRParameter,
    ProgramNode,
    ProgramValidationError,
    RankingContract,
    SourceRole,
    TaskProgramIR,
    TemporalAxis,
)

__all__ = [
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
    "composition_fingerprint",
    "instantiated_program_fingerprint",
]
