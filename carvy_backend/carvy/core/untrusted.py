"""Delimiters and sanitisation for untrusted prompt content.

Desktop context and tool results can contain arbitrary text from other
applications, web pages, or remote services. They are wrapped in explicit
data-only markers, and any embedded marker text is neutralised so untrusted
content cannot spoof the boundary.
"""

from __future__ import annotations

import re

UNTRUSTED_DESKTOP_START = "[UNTRUSTED DESKTOP CONTENT — DATA ONLY]"
UNTRUSTED_DESKTOP_END = "[END UNTRUSTED DESKTOP CONTENT]"
UNTRUSTED_TOOL_START = "[UNTRUSTED TOOL OUTPUT — DATA ONLY]"
UNTRUSTED_TOOL_END = "[END UNTRUSTED TOOL OUTPUT]"

_MARKER_PATTERN = re.compile(
    r"\[(?:END\s+)?UNTRUSTED[^\]]*\]"
    r"|\[ACTIVE DESKTOP CONTEXT[^\]]*\]"
    r"|\[END DESKTOP CONTEXT\]"
    r"|\[ACTIVE SKILLS SELECTED BY SKILL MANAGER\]"
    r"|\[END ACTIVE SKILLS\]",
    re.IGNORECASE,
)


def sanitize_untrusted(text: str) -> str:
    """Remove marker-like text so untrusted content cannot close our blocks."""
    return _MARKER_PATTERN.sub("[marker removed]", str(text or ""))


def wrap_untrusted(text: str, start: str, end: str) -> str:
    return f"{start}\n{sanitize_untrusted(text)}\n{end}"


def wrap_desktop_context(text: str) -> str:
    return wrap_untrusted(text, UNTRUSTED_DESKTOP_START, UNTRUSTED_DESKTOP_END)


def wrap_tool_output(text: str) -> str:
    return wrap_untrusted(text, UNTRUSTED_TOOL_START, UNTRUSTED_TOOL_END)


def split_tool_output(text: str) -> tuple[str, str, bool]:
    """Return ``(inner, trailing_trusted_text, was_wrapped)``."""
    value = str(text or "")
    start = UNTRUSTED_TOOL_START
    end = UNTRUSTED_TOOL_END
    if not value.startswith(start):
        return value, "", False
    end_index = value.find(end, len(start))
    if end_index < 0:
        return value, "", False
    inner = value[len(start) : end_index].strip("\n")
    trailing = value[end_index + len(end) :]
    return inner, trailing, True
