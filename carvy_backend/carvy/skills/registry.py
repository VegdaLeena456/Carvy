"""Discover, cache, and select modular skill files."""

from __future__ import annotations

import re
from pathlib import Path

from .base import Skill

DEFAULT_SKILLS_DIR = Path(__file__).resolve().parents[2] / "skills"
VALID_MODES = {"any", "chat", "tools"}


def parse_skill_file(path: str | Path) -> Skill | None:
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except Exception:
        return None

    name = path.stem
    description = ""
    triggers: list[str] = []
    mode = "any"
    body = raw

    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            frontmatter, body = parts[1], parts[2].strip()
            for line in frontmatter.splitlines():
                if ":" not in line:
                    continue
                key, value = line.split(":", 1)
                key = key.strip().lower()
                value = value.strip()
                if key == "name" and value:
                    name = value
                elif key == "description":
                    description = value
                elif key == "triggers":
                    triggers = [
                        trigger.strip().lower()
                        for trigger in value.split(",")
                        if trigger.strip()
                    ]
                elif key in {"mode", "scope"}:
                    candidate = value.lower()
                    mode = candidate if candidate in VALID_MODES else "any"

    return Skill(
        name=name,
        description=description,
        triggers=triggers,
        instructions=body,
        path=str(path),
        mode=mode,
    )


class SkillRegistry:
    """A cached view of a skills directory.

    The registry reloads automatically when a file's size or modification time
    changes, so editing a skill during development does not require a restart.
    """

    def __init__(self, skills_dir: str | Path | None = None) -> None:
        self.skills_dir = Path(skills_dir) if skills_dir else DEFAULT_SKILLS_DIR
        self._skills: list[Skill] = []
        self._signature: tuple[tuple[str, int, int], ...] | None = None
        self.warnings: list[str] = []

    def _signature_for_dir(self) -> tuple[tuple[str, int, int], ...]:
        if not self.skills_dir.is_dir():
            return ()
        entries = []
        for path in sorted(self.skills_dir.glob("*.md")):
            try:
                stat = path.stat()
            except OSError:
                continue
            entries.append((path.name, stat.st_mtime_ns, stat.st_size))
        return tuple(entries)

    def reload(self) -> list[Skill]:
        signature = self._signature_for_dir()
        skills: list[Skill] = []
        warnings: list[str] = []
        seen: set[str] = set()

        for path in sorted(self.skills_dir.glob("*.md")):
            skill = parse_skill_file(path)
            if skill is None:
                warnings.append(f"Could not read skill file: {path.name}")
                continue
            if skill.name in seen:
                warnings.append(f"Duplicate skill name ignored: {skill.name}")
                continue
            seen.add(skill.name)
            skills.append(skill)

        self._skills = skills
        self._signature = signature
        self.warnings = warnings
        return list(self._skills)

    def discover(self) -> list[Skill]:
        signature = self._signature_for_dir()
        if signature != self._signature:
            self.reload()
        return list(self._skills)

    def get(self, name: str) -> Skill | None:
        return next((skill for skill in self.discover() if skill.name == name), None)

    def select(self, prompt: str, max_skills: int = 2) -> list[Skill]:
        prompt_l = (prompt or "").lower()
        if not prompt_l:
            return []

        skills = self.discover()
        scored: list[tuple[int, Skill]] = []

        for skill in skills:
            score = 0
            for trigger in skill.triggers:
                if not trigger:
                    continue
                if re.search(rf"\b{re.escape(trigger)}\b", prompt_l):
                    score += 10 + len(trigger)
                elif len(trigger) >= 4 and trigger in prompt_l:
                    score += 5
            if score > 0:
                scored.append((score, skill))

        scored.sort(key=lambda item: item[0], reverse=True)
        selected = [skill for _, skill in scored[:max_skills]]

        # Browser sub-skills work best when navigation guidance is present.
        names = {skill.name for skill in selected}
        if selected and "browser_navigation" not in names:
            nav = next(
                (skill for skill in skills if skill.name == "browser_navigation"), None
            )
            if nav and len(selected) < max_skills + 1:
                selected.append(nav)

        return selected


default_skill_registry = SkillRegistry()
