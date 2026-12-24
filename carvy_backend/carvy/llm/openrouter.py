"""OpenRouter (OpenAI-compatible) LLM provider adapter."""

from __future__ import annotations

import asyncio
import inspect
import json
import socket
import uuid
from typing import Any, Callable
from urllib import error as urllib_error
from urllib import request as urllib_request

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
    "context length",
    "context window",
    "maximum context",
    "too many tokens",
    "too large",
    "reduce the length",
)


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


def _content_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    return ""


def _prepare_openai_content(value: Any) -> str | list[dict[str, Any]]:
    """Preserve multimodal image_url parts while keeping text-only content as str."""
    if not isinstance(value, list):
        return _content_text(value)

    has_image = False
    parts: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, str):
            parts.append({"type": "text", "text": item})
        elif isinstance(item, dict):
            part_type = item.get("type")
            if part_type == "image_url":
                image_url = item.get("image_url")
                if isinstance(image_url, dict) and isinstance(image_url.get("url"), str):
                    url = image_url["url"].strip()
                    if url:
                        has_image = True
                        normalised_image: dict[str, Any] = {"url": url}
                        if isinstance(image_url.get("detail"), str):
                            normalised_image["detail"] = image_url["detail"]
                        parts.append(
                            {"type": "image_url", "image_url": normalised_image}
                        )
            elif isinstance(item.get("text"), str):
                parts.append({"type": "text", "text": item["text"]})

    if not has_image:
        return _content_text(value)
    return parts


def _as_message_dict(message: Any) -> dict[str, Any]:
    if isinstance(message, dict):
        return dict(message)
    model_dump = getattr(message, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump(exclude_none=True)
            if isinstance(dumped, dict):
                return dict(dumped)
        except Exception:
            pass
    result: dict[str, Any] = {}
    for key in ("role", "content", "tool_calls", "tool_call_id", "name", "tool_name"):
        if hasattr(message, key):
            result[key] = getattr(message, key)
    return result


def _normalise_tool_call_entry(entry: Any) -> dict[str, Any] | None:
    if not isinstance(entry, dict):
        model_dump = getattr(entry, "model_dump", None)
        if callable(model_dump):
            try:
                entry = model_dump(exclude_none=True)
            except Exception:
                entry = None
        if not isinstance(entry, dict):
            function = getattr(entry, "function", None)
            name = getattr(function, "name", None) or getattr(entry, "name", "")
            arguments = getattr(function, "arguments", None)
            if arguments is None:
                arguments = getattr(entry, "arguments", None)
            if not name:
                return None
            entry = {
                "id": getattr(entry, "id", None),
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
    function = entry.get("function") if isinstance(entry.get("function"), dict) else {}
    name = function.get("name") or entry.get("name")
    if not name:
        return None
    arguments = function.get("arguments")
    if arguments is None:
        arguments = entry.get("arguments")
    if arguments is None:
        arguments = "{}"
    if not isinstance(arguments, str):
        try:
            arguments = json.dumps(arguments)
        except (TypeError, ValueError):
            arguments = "{}"
    call_id = str(entry.get("id") or f"call_{uuid.uuid4().hex[:12]}")
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": str(name), "arguments": arguments},
    }


def prepare_openai_messages(messages: list[Any]) -> list[dict[str, Any]]:
    """Convert stored Carvy/Ollama messages into OpenAI-compatible messages."""
    prepared: list[dict[str, Any]] = []
    pending_ids: list[str] = []
    pending_by_name: dict[str, list[str]] = {}

    for raw_message in messages:
        message = _as_message_dict(raw_message)
        role = str(message.get("role") or "user")

        if role == "assistant":
            tool_calls = [
                normalised
                for normalised in (
                    _normalise_tool_call_entry(entry)
                    for entry in (message.get("tool_calls") or [])
                )
                if normalised is not None
            ]
            cleaned: dict[str, Any] = {
                "role": "assistant",
                "content": _content_text(message.get("content")),
            }
            if tool_calls:
                cleaned["tool_calls"] = tool_calls
                pending_ids = [call["id"] for call in tool_calls]
                pending_by_name = {}
                for call in tool_calls:
                    pending_by_name.setdefault(
                        call["function"]["name"], []
                    ).append(call["id"])
            prepared.append(cleaned)
            continue

        if role == "tool":
            tool_name = str(message.get("tool_name") or message.get("name") or "")
            tool_call_id = str(message.get("tool_call_id") or "")
            if not tool_call_id:
                bucket = pending_by_name.get(tool_name)
                if bucket:
                    tool_call_id = bucket.pop(0)
                    if tool_call_id in pending_ids:
                        pending_ids.remove(tool_call_id)
                elif pending_ids:
                    tool_call_id = pending_ids.pop(0)
            cleaned = {
                "role": "tool",
                "content": _content_text(message.get("content")),
            }
            if tool_call_id:
                cleaned["tool_call_id"] = tool_call_id
            prepared.append(cleaned)
            continue

        cleaned = dict(message)
        cleaned["role"] = role
        cleaned["content"] = _prepare_openai_content(cleaned.get("content"))
        cleaned.pop("tool_name", None)
        prepared.append(cleaned)

    return prepared


def _error_message(value: Any) -> str:
    if isinstance(value, dict):
        message = value.get("message") or value.get("error") or value.get("detail")
        if isinstance(message, str) and message.strip():
            return message.strip()
        code = value.get("code")
        if code is not None:
            return f"OpenRouter error {code}"
        return "OpenRouter returned an error."
    if isinstance(value, str) and value.strip():
        return value.strip()
    return "OpenRouter returned an error."


class OpenRouterProvider(LLMProvider):
    """One OpenRouter model. Model-to-model fallback lives in the router."""

    def __init__(
        self,
        settings: LLMSettings,
        model: str,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.settings = settings
        self.model = str(model)
        self.api_key = (
            api_key if api_key is not None else settings.openrouter_api_key
        ).strip()
        self.base_url = (
            base_url or settings.openrouter_base_url or "https://openrouter.ai/api/v1"
        ).rstrip("/")
        self.timeout_seconds = float(
            timeout_seconds
            if timeout_seconds is not None
            else settings.openrouter_timeout_seconds
        )
        self._endpoint = f"{self.base_url}/chat/completions"

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise LLMError(
                "OpenRouter is not configured. Set OPENROUTER_API_KEY in the backend .env file."
            )
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Carvy-Backend/1.0",
            "HTTP-Referer": "https://carvy.local",
            "X-Title": "Carvy Assistant",
        }

    def _http_error(self, status: int, body: str) -> LLMError:
        detail = ""
        if body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    detail = _error_message(parsed.get("error") or parsed)
            except ValueError:
                detail = body.strip()[:240]
        lowered = f"{detail} {body}".lower()
        if any(marker in lowered for marker in _CONTEXT_MARKERS):
            return LLMContextError(
                "The request exceeded the model's context window."
            )
        if status == 429:
            return LLMConnectionError(
                "OpenRouter rate limit exceeded (HTTP 429)."
            )
        if status in {401, 403}:
            return LLMError(
                "OpenRouter authentication failed. Check OPENROUTER_API_KEY."
            )
        if status == 404:
            return LLMConnectionError(
                "OpenRouter model is unavailable (HTTP 404)."
            )
        if status >= 500:
            return LLMConnectionError(
                f"OpenRouter is temporarily unavailable (HTTP {status})."
            )
        suffix = f": {detail[:200]}" if detail else ""
        return LLMError(f"OpenRouter rejected the request (HTTP {status}){suffix}")

    def _chat_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib_request.Request(
            self._endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=self._headers(),
        )
        try:
            with urllib_request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib_error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise self._http_error(int(exc.code), body) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise LLMTimeoutError("OpenRouter did not respond in time.") from exc
        except urllib_error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise LLMTimeoutError("OpenRouter did not respond in time.") from exc
            raise LLMConnectionError(
                "OpenRouter is offline or unreachable."
            ) from exc
        except OSError as exc:
            raise LLMConnectionError(
                "OpenRouter is offline or unreachable."
            ) from exc

        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError as exc:
            raise LLMError("OpenRouter returned an invalid response.") from exc
        if not isinstance(parsed, dict):
            raise LLMError("OpenRouter returned an invalid response.")
        if parsed.get("error"):
            raise LLMError(_error_message(parsed.get("error")))
        return parsed

    def _stream_sync(
        self, payload: dict[str, Any], emit: Callable[[str], None]
    ) -> None:
        request = urllib_request.Request(
            self._endpoint,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
            headers=self._headers(),
        )
        try:
            with urllib_request.urlopen(
                request, timeout=self.timeout_seconds
            ) as response:
                for raw_line in response:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    if not data:
                        continue
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    if chunk.get("error"):
                        raise LLMError(_error_message(chunk.get("error")))
                    choices = chunk.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    first = choices[0]
                    if not isinstance(first, dict):
                        continue
                    delta = first.get("delta")
                    if not isinstance(delta, dict):
                        continue
                    piece = _content_text(delta.get("content"))
                    if piece:
                        emit(piece)
        except urllib_error.HTTPError as exc:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise self._http_error(int(exc.code), body) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise LLMTimeoutError("OpenRouter did not respond in time.") from exc
        except urllib_error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise LLMTimeoutError("OpenRouter did not respond in time.") from exc
            raise LLMConnectionError(
                "OpenRouter is offline or unreachable."
            ) from exc
        except LLMError:
            raise
        except OSError as exc:
            raise LLMConnectionError(
                "OpenRouter is offline or unreachable."
            ) from exc

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
    ) -> LLMResponse:
        del options
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": prepare_openai_messages(messages),
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
        data = await asyncio.to_thread(self._chat_sync, payload)

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("OpenRouter returned an empty response.")
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") if isinstance(first.get("message"), dict) else {}
        content = _content_text(message.get("content"))

        tool_calls: list[ToolCall] = []
        raw_calls: list[dict[str, Any]] = []
        for raw_call in message.get("tool_calls") or []:
            normalised = _normalise_tool_call_entry(raw_call)
            if normalised is None:
                continue
            function = normalised["function"]
            tool_calls.append(
                ToolCall(
                    name=function["name"],
                    arguments=_parse_arguments(function["arguments"]),
                )
            )
            raw_calls.append(normalised)

        raw_message: dict[str, Any] = {
            "role": "assistant",
            "content": content,
        }
        if raw_calls:
            raw_message["tool_calls"] = raw_calls

        if not content and not tool_calls:
            raise LLMError("OpenRouter returned an empty response.")

        return LLMResponse(content=content, tool_calls=tool_calls, raw=raw_message)

    async def stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        options: dict[str, Any] | None = None,
        on_text: TextCallback | None = None,
    ) -> str:
        del options
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": prepare_openai_messages(messages),
            "stream": True,
        }
        if tools:
            payload["tools"] = tools

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        errors: list[BaseException] = []

        def emit(piece: str) -> None:
            loop.call_soon_threadsafe(queue.put_nowait, ("piece", piece))

        def worker() -> None:
            try:
                self._stream_sync(payload, emit)
            except BaseException as exc:
                errors.append(exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        task = asyncio.create_task(asyncio.to_thread(worker))
        pieces: list[str] = []
        while True:
            kind, value = await queue.get()
            if kind == "done":
                break
            pieces.append(value)
            if on_text is not None:
                result = on_text(value)
                if inspect.isawaitable(result):
                    await result
        await task
        if errors:
            raise errors[0]
        return "".join(pieces)
