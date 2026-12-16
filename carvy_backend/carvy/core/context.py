"""Assemble and bound extra prompt context."""

from __future__ import annotations

DEFAULT_CONTEXT_MAX_CHARS = 20000
TRUNCATION_MARKER = "\n... [context truncated to fit prompt budget] ..."


def build_context(
    *parts: str | None,
    max_chars: int = DEFAULT_CONTEXT_MAX_CHARS,
) -> str | None:
    """Join non-empty context parts, de-duplicate, and cap the total size.

    Earlier parts have priority. This keeps trusted skill instructions ahead of
    untrusted desktop context when the budget is tight.
    """
    if max_chars <= 0:
        return None

    cleaned: list[str] = []
    seen: set[str] = set()
    for part in parts:
        text = (part or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)

    if not cleaned:
        return None

    remaining = max_chars
    output: list[str] = []
    for part in cleaned:
        separator = 2 if output else 0
        available = remaining - separator
        if available <= 0:
            break
        if len(part) <= available:
            output.append(part)
            remaining -= len(part) + separator
            continue

        if available <= len(TRUNCATION_MARKER):
            output.append(part[:available])
        else:
            cut = available - len(TRUNCATION_MARKER)
            output.append(part[:cut].rstrip() + TRUNCATION_MARKER)
        remaining = 0
        break

    result = "\n\n".join(output)
    if len(result) > max_chars:
        result = result[:max_chars].rstrip()
    return result or None
