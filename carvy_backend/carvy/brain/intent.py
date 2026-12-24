"""Deterministic intent classification for one request.

The classifier does not call the model. It uses the route plan built by
``carvy.core.planner`` plus cheap prompt cues, so it is safe to run before any
tool or provider call.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class IntentKind(str, Enum):
    CHAT = "chat"
    ACTION = "action"
    MULTI_STEP = "multi_step"


@dataclass(frozen=True)
class Intent:
    kind: IntentKind
    domains: tuple[str, ...]
    reasons: tuple[str, ...] = ()

    @property
    def requires_tools(self) -> bool:
        return self.kind is not IntentKind.CHAT

    @property
    def multi_step(self) -> bool:
        return self.kind is IntentKind.MULTI_STEP


SEQUENCE_RE = re.compile(
    r"\b("
    r"first|second|third|then|after\s+that|afterwards|next|finally"
    r"|and\s+then|once\s+(?:that|done)|followed\s+by"
    r")\b",
    re.IGNORECASE,
)

MULTI_ACTION_RE = re.compile(
    r"\b(?:open|search|read|summarize|create|update|delete|send|write|"
    r"compare|research|collect|prepare|upload|download|click|fill)\b"
    r".+\b(?:and|then)\b.+"
    r"\b(?:open|search|read|summarize|create|update|delete|send|write|"
    r"compare|research|collect|prepare|upload|download|click|fill)\b",
    re.IGNORECASE,
)


def classify_intent(
    prompt: str,
    *,
    use_tools: bool,
    include_browser: bool = False,
    include_github: bool = False,
    include_notion: bool = False,
    include_desktop_observe: bool = False,
    include_desktop_control: bool = False,
) -> Intent:
    """Classify a request without side effects.

    ``ACTION`` means one tool domain / one clear operation. ``MULTI_STEP``
    means multiple tool domains or explicit sequencing cues. The execution
    layer still validates every tool call the model proposes.
    """
    text = (prompt or "").strip()
    domains = tuple(
        name
        for name, enabled in (
            ("browser", include_browser),
            ("github", include_github),
            ("notion", include_notion),
            ("desktop", include_desktop_observe or include_desktop_control),
        )
        if enabled
    )
    if not use_tools or not domains:
        return Intent(IntentKind.CHAT, domains=())

    reasons: list[str] = []
    if len(domains) > 1:
        reasons.append("multiple tool domains")
    if SEQUENCE_RE.search(text):
        reasons.append("sequencing cue")
    if MULTI_ACTION_RE.search(text):
        reasons.append("multiple actions")

    kind = IntentKind.MULTI_STEP if reasons else IntentKind.ACTION
    return Intent(kind, domains=domains, reasons=tuple(reasons))
