"""Compatibility wrapper around :mod:`carvy.skills`.

New code should import from ``carvy.skills`` directly. These names remain so
existing callers and plugins keep working.
"""

from __future__ import annotations

from carvy.skills import (
    DEFAULT_SKILL_CONTEXT_MAX_CHARS,
    Skill,
    default_skill_registry,
    format_skill_context,
    parse_skill_file,
)

SKILLS_DIR = str(default_skill_registry.skills_dir)


def _parse_skill_file(path: str) -> Skill | None:
    return parse_skill_file(path)


def discover_skills() -> list[Skill]:
    return default_skill_registry.discover()


def select_skills(prompt: str, max_skills: int = 2) -> list[Skill]:
    return default_skill_registry.select(prompt, max_skills=max_skills)


def format_skills_for_prompt(
    skills: list[Skill],
    max_chars: int = DEFAULT_SKILL_CONTEXT_MAX_CHARS,
) -> str | None:
    return format_skill_context(skills, max_chars=max_chars)
