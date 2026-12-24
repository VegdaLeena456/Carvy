"""Detect short natural-language commands for switching provider or model."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .runtime import (
    PROVIDER_AUTO,
    PROVIDER_OLLAMA,
    PROVIDER_OPENROUTER,
)

@dataclass(frozen=True)
class SwitchCommand:
    provider: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class DesktopControlCommand:
    action: str
    reason: str = ""


_TRAILING = re.compile(r"[.!?]+\s*$")
_AUTO_RE = re.compile(
    r"^(?:please\s+)?(?:switch|change|set|use)\s+"
    r"(?:to\s+|me\s+to\s+)?(?:the\s+)?"
    r"(?:auto|automatic|fallback(?:\s+mode)?)$",
    re.IGNORECASE,
)
_PROVIDER_RE = re.compile(
    r"^(?:please\s+)?(?:switch|change|set|use)\s+"
    r"(?:to\s+|me\s+to\s+)?(?:the\s+)?"
    r"(local|ollama|openrouter)"
    r"(\s+model)?"
    r"(?:\s+(?:to\s+)?(.+?))?$",
    re.IGNORECASE,
)
_MODEL_RE = re.compile(
    r"^(?:please\s+)?(?:switch|change|set|use)\s+"
    r"(?:to\s+|me\s+to\s+)?(?:the\s+)?"
    r"(?:model\s+)?([A-Za-z0-9._:/@+\-]+)(?:\s+model)?$",
    re.IGNORECASE,
)

_EMERGENCY_STOP_RE = re.compile(
    r"^(?:please\s+)?(?:"
    r"emergency\s+stop"
    r"|(?:stop|abort|halt|kill|cancel)\s+(?:the\s+|all\s+)?(?:desktop\s+agent|computer\s+control|desktop\s+control|desktop\s+actions|screen\s+control)"
    r")$",
    re.IGNORECASE,
)
_PAUSE_DESKTOP_RE = re.compile(
    r"^(?:please\s+)?pause\s+(?:the\s+)?(?:"
    r"desktop\s+agent"
    r"|observation"
    r"|screen\s+observation"
    r"|screen\s+sharing"
    r"|screen\s+capture"
    r"|desktop\s+control"
    r"|computer\s+control"
    r")$",
    re.IGNORECASE,
)
_RESUME_DESKTOP_RE = re.compile(
    r"^(?:please\s+)?resume\s+(?:the\s+)?(?:"
    r"desktop\s+agent"
    r"|observation"
    r"|screen\s+observation"
    r"|screen\s+sharing"
    r"|screen\s+capture"
    r"|desktop\s+control"
    r"|computer\s+control"
    r")$",
    re.IGNORECASE,
)


def parse_desktop_control_command(text: str) -> DesktopControlCommand | None:
    """Detect deterministic voice/text commands for desktop stop, pause, or resume."""
    cleaned = " ".join((text or "").strip().split())
    if not cleaned:
        return None
    cleaned = _TRAILING.sub("", cleaned).strip()
    if not cleaned:
        return None

    if _EMERGENCY_STOP_RE.fullmatch(cleaned):
        return DesktopControlCommand(
            action="emergency_stop",
            reason=f"Voice command: {cleaned}",
        )
    if _PAUSE_DESKTOP_RE.fullmatch(cleaned):
        return DesktopControlCommand(
            action="pause",
            reason=f"Voice command: {cleaned}",
        )
    if _RESUME_DESKTOP_RE.fullmatch(cleaned):
        return DesktopControlCommand(
            action="resume",
            reason=f"Voice command: {cleaned}",
        )
    return None


def parse_switch_command(
    prompt: str, *, openrouter_models: tuple[str, ...] = ()
) -> SwitchCommand | None:
    text = " ".join((prompt or "").strip().split())
    if not text:
        return None
    text = _TRAILING.sub("", text).strip()
    if not text:
        return None

    if _AUTO_RE.fullmatch(text):
        return SwitchCommand(provider=PROVIDER_AUTO, model="")

    provider_match = _PROVIDER_RE.fullmatch(text)
    if provider_match:
        raw_provider = provider_match.group(1).lower()
        provider = (
            PROVIDER_OLLAMA if raw_provider in {"local", "ollama"} else PROVIDER_OPENROUTER
        )
        has_model_keyword = bool(provider_match.group(2))
        model = (provider_match.group(3) or "").strip()
        if model and not has_model_keyword and " " in model:
            return None
        if model.lower() in {"auto", "automatic", "default"}:
            model = ""
        return SwitchCommand(provider=provider, model=model or "")

    model_match = _MODEL_RE.fullmatch(text)
    if model_match:
        model = model_match.group(1).strip()
        if model.lower() in {"local", "ollama", "openrouter", "auto", "automatic"}:
            return None
        configured = {name.lower() for name in openrouter_models}
        lower = model.lower()
        if lower in configured:
            return SwitchCommand(provider=PROVIDER_OPENROUTER, model=model)
        if lower.startswith("hf.co/") or (":" in model and "/" not in model):
            return SwitchCommand(provider=PROVIDER_OLLAMA, model=model)
        if "/" in model:
            return SwitchCommand(provider=PROVIDER_OPENROUTER, model=model)
        return SwitchCommand(provider=PROVIDER_OLLAMA, model=model)

    return None
