"""Skill definitions."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Skill:
    name: str
    description: str
    triggers: list[str]
    instructions: str
    path: str
    mode: str = "any"
