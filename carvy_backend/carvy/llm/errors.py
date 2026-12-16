"""LLM error classification shared by the tool loop and API layer."""

from __future__ import annotations

from carvy.llm.base import LLMConnectionError, LLMContextError


def exception_text(exc: BaseException) -> str:
    """Flatten ExceptionGroup text so we can detect the underlying error."""
    parts = [str(exc)]
    for sub in getattr(exc, "exceptions", ()) or ():
        parts.append(exception_text(sub))
    return " ".join(parts)


def is_context_error(exc: BaseException) -> bool:
    if isinstance(exc, LLMContextError):
        return True
    text = exception_text(exc).lower()
    return (
        "no user query found" in text
        or "context length" in text
        or "too large" in text
    )


def is_offline_error(exc: BaseException) -> bool:
    if isinstance(exc, LLMConnectionError):
        return True
    text = exception_text(exc).lower()
    return (
        "err_ngrok_3200" in text
        or "is offline" in text
        or "connection refused" in text
        or "failed to connect" in text
        or "nodename nor servname" in text
        or "name or service not known" in text
        or "temporarily unavailable" in text
    )
