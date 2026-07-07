from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .skill_registry import load_skill_cards, normalize_profile


PROMPT_FIELDS = [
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


def _format_scalar(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _format_value(value: Any, indent: int = 0) -> list[str]:
    pad = " " * indent
    child_pad = " " * (indent + 2)
    if isinstance(value, list):
        if not value:
            return [f"{pad}- none"]
        lines: list[str] = []
        for item in value:
            if isinstance(item, dict):
                lines.append(f"{pad}-")
                for key, nested in item.items():
                    lines.append(f"{child_pad}{key}:")
                    lines.extend(_format_value(nested, indent + 4))
            else:
                lines.append(f"{pad}- {_format_scalar(item)}")
        return lines
    if isinstance(value, dict):
        if not value:
            return [f"{pad}none"]
        lines = []
        for key, nested in value.items():
            if isinstance(nested, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.extend(_format_value(nested, indent + 2))
            else:
                lines.append(f"{pad}{key}: {_format_scalar(nested)}")
        return lines
    return [f"{pad}{_format_scalar(value)}"]


def render_skill_prompt(
    skill_profile: str = "v5",
    skill_names: list[str] | None = None,
    cards_dir: Path | None = None,
) -> str:
    profile = normalize_profile(skill_profile)
    cards = load_skill_cards(profile=profile, skill_names=skill_names, cards_dir=cards_dir)
    lines = [
        f"Nanobot industrial diagnosis skill_profile: {profile}",
        "",
        "Use the following skill cards as visible evaluation guidance.",
        "Do not record hidden chain-of-thought; record only visible trace, tool calls, final answer, and validator results.",
    ]
    if not cards:
        lines.extend(["", "No additional industrial diagnosis skill cards are enabled."])
        return "\n".join(lines)

    for card in cards:
        lines.extend(["", f"## {card['skill_name']} v{card['version']}"])
        for field in PROMPT_FIELDS:
            lines.append(f"{field}:")
            lines.extend(_format_value(card[field], indent=2))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render Nanobot evaluation skill cards.")
    parser.add_argument("--profile", default="v5", help="Skill profile, e.g. v0..v6_public_mtts")
    parser.add_argument(
        "--card",
        action="append",
        dest="cards",
        help="Render explicit card name; can be passed multiple times.",
    )
    args = parser.parse_args()
    print(render_skill_prompt(args.profile, skill_names=args.cards))


if __name__ == "__main__":
    main()
