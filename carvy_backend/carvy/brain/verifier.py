"""Result verification interfaces shared by the task executor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol

VerifierCallback = Callable[[str, dict[str, Any], str], "VerificationResult"]


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    reason: str = ""

    @classmethod
    def passed(cls) -> "VerificationResult":
        return cls(True, "result accepted")

    @classmethod
    def failed(cls, reason: str) -> "VerificationResult":
        return cls(False, reason)


class Verifier(Protocol):
    def verify(
        self, tool_name: str, arguments: dict[str, Any], result: str
    ) -> VerificationResult: ...


class DefaultVerifier:
    """Baseline checks that do not assume tool-specific semantics."""

    def __init__(self) -> None:
        self._callbacks: dict[str, VerifierCallback] = {}

    def register(self, tool_name: str, callback: VerifierCallback) -> None:
        self._callbacks[tool_name] = callback

    def verify(
        self, tool_name: str, arguments: dict[str, Any], result: str
    ) -> VerificationResult:
        text = "" if result is None else str(result)
        if text.startswith("TOOL ERROR:"):
            return VerificationResult.failed(text[:500])
        if not text.strip():
            return VerificationResult.failed("tool returned an empty result")
        callback = self._callbacks.get(tool_name)
        if callback is None:
            return VerificationResult.passed()
        try:
            return callback(tool_name, arguments, text)
        except Exception as exc:
            return VerificationResult.failed(
                f"verification failed: {type(exc).__name__}: {exc}"
            )
