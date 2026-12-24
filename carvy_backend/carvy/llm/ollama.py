"""Ollama implementation of the LLM provider interface."""

from __future__ import annotations

import asyncio
import inspect
import json
from typing import Any

from ollama import AsyncClient, ResponseError

from carvy.core.config import LLMSettings

from .base import (
    LLMConnectionError,
    LLMContextError,
    LLMError,
    LLMProvider,
    LLMResponse,
    LLMTimeoutError,
    TextCallback,
    ToolCall,
)

_CONTEXT_MARKERS = (
    "no user query found",
    "context length",
    "context window",
    "too large",
    "exceeds the available context",
)

_CONNECTION_MARKERS = (
    "err_ngrok_3200",
    "is offline",
    "connection refused",
    "failed to connect",
    "nodename nor servname",
    "name or service not known",
    "temporary failure in name resolution",
    "unreachable",
)


def _flatten_exception_text(exc: BaseException) -> str:
    parts = [str(exc)]
    for sub in getattr(exc, "exceptions", ()) or ():
        parts.append(_flatten_exception_text(sub))
    return " ".join(parts)


def _is_context_text(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _CONTEXT_MARKERS)


def _is_connection_text(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _CONNECTION_MARKERS)


def classify_llm_error(exc: BaseException) -> LLMError:
    """Translate provider exceptions into stable, user-safe error types."""
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, asyncio.TimeoutError):
        return LLMTimeoutError("The AI model did not respond in time.")

    text = _flatten_exception_text(exc)
    if _is_context_text(text):
        return LLMContextError(
            "The request exceeded the model's context window."
        )

    status_code = getattr(exc, "status_code", None)
    retryable_status = {429, 500, 502, 503, 504}
    if isinstance(exc, ResponseError) and status_code in retryable_status:
        return LLMConnectionError(
            "The AI model endpoint is temporarily unavailable."
        )
    if _is_connection_text(text):
        return LLMConnectionError(
            "The AI model endpoint is offline or unreachable."
        )
    return LLMError("The AI model request failed.")


def _parse_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _normalise_tool_calls(message: Any) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for raw_call in getattr(message, "tool_calls", None) or []:
        function = getattr(raw_call, "function", None)
        name = getattr(function, "name", None) or getattr(raw_call, "name", "")
        arguments = getattr(function, "arguments", None)
        if arguments is None:
            arguments = getattr(raw_call, "arguments", None)
        calls.append(
            ToolCall(
                name=str(name or ""),
                arguments=_parse_arguments(arguments),
                raw=raw_call,
            )
        )
    return calls


def _extract_data_url_base64(url: str) -> str | None:
    """Return raw base64 payload from a ``data:...;base64,<data>`` URL."""
    cleaned = url.strip()
    if not cleaned.lower().startswith("data:"):
        return None
    header, sep, data = cleaned.partition(",")
    if not sep or ";base64" not in header.lower():
        return None
    payload = data.strip()
    return payload or None


def prepare_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert OpenAI-style multimodal list content into Ollama ``images`` format.

    Text-only messages (where ``content`` is already a string) are returned
    untouched to preserve backwards compatibility.
    """
    prepared: list[dict[str, Any]] = []
    for message in messages:
        if not isinstance(message, dict):
            prepared.append(message)
            continue
        content = message.get("content")
        if not isinstance(content, list):
            prepared.append(message)
            continue

        text_parts: list[str] = []
        extracted_images: list[str] = []
        for item in content:
            if isinstance(item, str):
                if item:
                    text_parts.append(item)
            elif isinstance(item, dict):
                part_type = item.get("type")
                if part_type == "image_url":
                    image_url = item.get("image_url")
                    if isinstance(image_url, dict) and isinstance(
                        image_url.get("url"), str
                    ):
                        b64 = _extract_data_url_base64(image_url["url"])
                        if b64:
                            extracted_images.append(b64)
                elif isinstance(item.get("text"), str) and item["text"]:
                    text_parts.append(item["text"])

        cleaned = dict(message)
        cleaned["content"] = "\n".join(text_parts)
        if extracted_images:
            existing = message.get("images")
            combined = list(existing) if isinstance(existing, list) else []
            combined.extend(extracted_images)
            cleaned["images"] = combined
        prepared.append(cleaned)
    return prepared


class OllamaProvider(LLMProvider):
    def __init__(
        self,
        settings: LLMSettings,
        client_factory: Any | None = None,
    ) -> None:
        self.settings = settings
        self._client_factory = client_factory or (
            lambda host: AsyncClient(host=host)
        )
        self._clients: dict[int, tuple[asyncio.AbstractEventLoop, AsyncClient]] = {}

    def _client(self) -> AsyncClient:
        loop = asyncio.get_running_loop()
        key = id(loop)
        cached = self._clients.get(key)
        if cached is not None and cached[0] is loop:
            return cached[1]
        client = self._client_factory(self.settings.host)
        self._clients[key] = (loop, client)
        return client

    def _options(self, options: dict[str, Any] | None) -> dict[str, Any]:
        return options or {"num_ctx": self.settings.num_ctx}

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.settings.model,
            "messages": prepare_ollama_messages(messages),
            "options": self._options(options),
        }
        if tools:
            kwargs["tools"] = tools

        for attempt in range(self.settings.retries):
            try:
                response = await self._client().chat(**kwargs)
                message = response.message
                return LLMResponse(
                    content=getattr(message, "content", "") or "",
                    tool_calls=_normalise_tool_calls(message),
                    raw=message,
                )
            except Exception as exc:
                error = classify_llm_error(exc)
                if (
                    isinstance(error, LLMConnectionError)
                    and attempt < self.settings.retries - 1
                ):
                    await asyncio.sleep(2 * (attempt + 1))
                    continue
                raise error from exc

        raise LLMError("The AI model request failed.")

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {
            "model": self.settings.model,
            "messages": prepare_ollama_messages(messages),
            "stream": True,
            "options": self._options(options),
        }
        if tools:
            kwargs["tools"] = tools

        for attempt in range(self.settings.retries):
            full_text = ""
            try:
                stream = await self._client().chat(**kwargs)
                async for chunk in stream:
                    piece = getattr(getattr(chunk, "message", None), "content", "") or ""
                    if not piece:
                        continue
                    full_text += piece
                    if on_text is not None:
                        result = on_text(piece)
                        if inspect.isawaitable(result):
                            await result
                return full_text
            except Exception as exc:
                error = classify_llm_error(exc)
                if (
                    isinstance(error, LLMConnectionError)
                    and not full_text
                    and attempt < self.settings.retries - 1
                ):
                    await asyncio.sleep(2 * (attempt + 1))
                    continue
                raise error from exc

        return ""
