"""Format selected skills into a bounded prompt block."""

from __future__ import annotations

from .base import Skill

SKILL_CONTEXT_START = "[ACTIVE SKILLS SELECTED BY SKILL MANAGER]"
SKILL_CONTEXT_END = "[END ACTIVE SKILLS]"
DEFAULT_SKILL_CONTEXT_MAX_CHARS = 6000


def format_skill_context(
    skills: list[Skill],
    max_chars: int = DEFAULT_SKILL_CONTEXT_MAX_CHARS,
) -> str | None:
    if not skills:
        return None
    if max_chars <= 0:
        return None

    reserved = len(SKILL_CONTEXT_START) + len(SKILL_CONTEXT_END) + 8
    budget = max(1, max_chars - reserved)
    per_skill = max(400, budget // len(skills))

    blocks = []
    for skill in skills:
        instructions = (skill.instructions or "").strip()
        if len(instructions) > per_skill:
            instructions = (
                instructions[:per_skill].rstrip()
                + "\n... [skill truncated to fit context budget] ..."
            )
        blocks.append(f"## Skill: {skill.name}\n{instructions}")

    body = "\n\n".join(blocks)
    if len(body) > budget:
        body = body[:budget].rstrip() + "\n... [skills truncated to fit context budget] ..."

    result = f"{SKILL_CONTEXT_START}\n\n{body}\n\n{SKILL_CONTEXT_END}"
    if len(result) > max_chars:
        result = result[:max_chars].rstrip()
    return result
