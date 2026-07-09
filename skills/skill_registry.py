from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

CARD_DIR = Path(__file__).resolve().parent / "skill_cards"

PROFILE_SKILLS: dict[str, list[str]] = {
    "v0": [],
    "v1": ["output_contract"],
    "v2": ["output_contract", "schema_grounding"],
    "v3": [
        "output_contract",
        "schema_grounding",
        "temporal_alignment",
        "denominator_discipline",
    ],
    "v4": [
        "output_contract",
        "schema_grounding",
        "temporal_alignment",
        "denominator_discipline",
        "diagnosis_evidence",
    ],
    "v5": [
        "output_contract",
        "schema_grounding",
        "temporal_alignment",
        "denominator_discipline",
        "hierarchy_rollup_drilldown",
        "diagnosis_evidence",
        "abstention",
    ],
    "v6_public_mtts": [
        "multitable_join_plan",
        "time_window_metric_computation",
        "controlled_metric_denominator",
        "final_raw_json_guard",
    ],
    "v7_raw_json_schema_adapter": ["raw_json_schema_ledger"],
    "v8_public_mtts_legacy_exact_paths": [
        "multitable_join_plan",
        "time_window_metric_computation",
        "controlled_metric_denominator",
        "public_mtts_exact_answer_paths",
        "final_raw_json_guard",
    ],
}

PROFILE_ALIASES = {
    "baseline": "v0",
    "output_contract": "v1",
    "schema_grounding": "v2",
    "temporal_denominator": "v3",
    "diagnosis_evidence": "v4",
    "full": "v5",
    "nanobot_v0_baseline": "v0",
    "nanobot_v1_output_contract": "v1",
    "nanobot_v2_schema_grounding": "v2",
    "nanobot_v3_temporal_denominator": "v3",
    "nanobot_v4_diagnosis_evidence": "v4",
    "nanobot_v5_full": "v5",
    "public_mtts_v1": "v6_public_mtts",
    "nanobot_public_mtts_v1": "v6_public_mtts",
    "public_mtts_general_v1": "v6_public_mtts",
    "raw_json_schema_adapter_v1": "v7_raw_json_schema_adapter",
    "public_mtts_legacy_exact_paths": "v8_public_mtts_legacy_exact_paths",
}

REQUIRED_CARD_FIELDS = [
    "skill_name",
    "version",
    "problem_it_fixes",
    "trigger_conditions",
    "procedure",
    "required_tools",
    "output_contract",
    "failure_checks",
    "anti_patterns",
    "examples",
    "metrics_to_watch",
]


def normalize_profile(profile: str) -> str:
    key = profile.strip().lower()
    normalized = PROFILE_ALIASES.get(key, key)
    if normalized not in PROFILE_SKILLS:
        known = ", ".join(sorted(PROFILE_SKILLS | PROFILE_ALIASES))
        raise ValueError(f"Unknown skill_profile '{profile}'. Known profiles: {known}")
    return normalized


def get_profile_skill_names(profile: str) -> list[str]:
    return list(PROFILE_SKILLS[normalize_profile(profile)])


def load_skill_card(skill_name: str, cards_dir: Path | None = None) -> dict[str, Any]:
    base_dir = cards_dir or CARD_DIR
    path = base_dir / f"{skill_name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"Skill card not found: {path}")
    card = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(card, dict):
        raise ValueError(f"Skill card must be a YAML object: {path}")

    missing = [field for field in REQUIRED_CARD_FIELDS if field not in card]
    if missing:
        raise ValueError(f"Skill card {path} missing required fields: {', '.join(missing)}")
    if card["skill_name"] != skill_name:
        raise ValueError(f"Skill card {path} has skill_name={card['skill_name']!r}")
    return card


def load_skill_cards(
    profile: str | None = None,
    skill_names: list[str] | None = None,
    cards_dir: Path | None = None,
) -> list[dict[str, Any]]:
    names = skill_names if skill_names is not None else get_profile_skill_names(profile or "v5")
    return [load_skill_card(name, cards_dir=cards_dir) for name in names]


def available_profiles() -> dict[str, list[str]]:
    return {profile: list(cards) for profile, cards in PROFILE_SKILLS.items()}
