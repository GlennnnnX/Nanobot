from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any


_SOURCE_PATH = Path(__file__).resolve().parents[1] / "nanobot/skills/skill_registry.py"
_SPEC = importlib.util.spec_from_file_location("_nanobot_skill_registry", _SOURCE_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"Cannot load Nanobot skill registry from {_SOURCE_PATH}")
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

PROFILE_SKILLS: dict[str, list[str]] = _MODULE.PROFILE_SKILLS
PROFILE_ALIASES: dict[str, str] = _MODULE.PROFILE_ALIASES
REQUIRED_CARD_FIELDS: list[str] = _MODULE.REQUIRED_CARD_FIELDS


def normalize_profile(profile: str) -> str:
    return _MODULE.normalize_profile(profile)


def get_profile_skill_names(profile: str) -> list[str]:
    return _MODULE.get_profile_skill_names(profile)


def load_skill_card(skill_name: str, cards_dir: Path | None = None) -> dict[str, Any]:
    return _MODULE.load_skill_card(skill_name, cards_dir=cards_dir)


def load_skill_cards(
    profile: str | None = None,
    skill_names: list[str] | None = None,
    cards_dir: Path | None = None,
) -> list[dict[str, Any]]:
    return _MODULE.load_skill_cards(
        profile=profile,
        skill_names=skill_names,
        cards_dir=cards_dir,
    )


def available_profiles() -> dict[str, list[str]]:
    return _MODULE.available_profiles()
