"""Provider-neutral LLM interface and error types.

The rest of Carvy talks to ``LLMProvider``. Adding a different backend later
(Ollama, OpenAI-compatible, local server) means adding one adapter here rather
than changing the assistant, API, or tool code.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable


class LLMError(RuntimeError):
    """Base class for provider failures safe to show to a user."""


class LLMConnectionError(LLMError):
    """The endpoint is offline, unreachable, or returned a gateway error."""


class LLMContextError(LLMError):
    """The prompt exceeded the model's context window."""


class LLMTimeoutError(LLMError):
    """The model did not respond in time."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw: Any = None


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None


TextCallback = Callable[[str], Any]


class LLMProvider(ABC):
    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        """Return one complete model response (may contain tool calls)."""

    @abstractmethod
    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        """Stream text pieces to ``on_text`` and return the full response."""

    async def aclose(self) -> None:
        """Release provider resources. Default: nothing to do."""
