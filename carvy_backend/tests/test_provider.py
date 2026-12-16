import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from carvy.core.config import LLMSettings
from carvy.llm.base import (
    LLMConnectionError,
    LLMContextError,
    LLMTimeoutError,
)
from carvy.llm.ollama import OllamaProvider


class FakeFunction:
    def __init__(self, name, arguments):
        self.name = name
        self.arguments = arguments


class FakeToolCall:
    def __init__(self, function):
        self.function = function


class FakeMessage:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []


class FakeResponse:
    def __init__(self, message):
        self.message = message


class FakeChunk:
    def __init__(self, content):
        self.message = FakeMessage(content)


class FakeStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


class FakeClient:
    def __init__(self, responses=None, streams=None):
        self.responses = list(responses or [])
        self.streams = list(streams or [])
        self.calls = []

    async def chat(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs.get("stream"):
            item = self.streams.pop(0)
        else:
            item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def settings(retries=1):
    return LLMSettings(
        host="http://test",
        model="test-model",
        num_ctx=1024,
        retries=retries,
        timeout_seconds=10.0,
        tool_result_max_chars=2000,
    )


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_normalises_tool_calls(self):
        client = FakeClient(
            responses=[
                FakeResponse(
                    FakeMessage(
                        content="",
                        tool_calls=[
                            FakeToolCall(
                                FakeFunction(
                                    "open_website", '{"url": "https://example.com"}'
                                )
                            )
                        ],
                    )
                )
            ]
        )
        provider = OllamaProvider(settings(), client_factory=lambda host: client)

        response = await provider.chat([{"role": "user", "content": "open"}])

        self.assertEqual(response.content, "")
        self.assertEqual(len(response.tool_calls), 1)
        self.assertEqual(response.tool_calls[0].name, "open_website")
        self.assertEqual(
            response.tool_calls[0].arguments, {"url": "https://example.com"}
        )
        self.assertIsNotNone(response.raw)
        self.assertEqual(client.calls[0]["model"], "test-model")
        self.assertEqual(client.calls[0]["options"], {"num_ctx": 1024})

    async def test_chat_parses_invalid_tool_arguments_as_empty(self):
        client = FakeClient(
            responses=[
                FakeResponse(
                    FakeMessage(
                        tool_calls=[
                            FakeToolCall(FakeFunction("tool", "not-json"))
                        ]
                    )
                )
            ]
        )
        provider = OllamaProvider(settings(), client_factory=lambda host: client)
        response = await provider.chat([{"role": "user", "content": "x"}])
        self.assertEqual(response.tool_calls[0].arguments, {})

    async def test_stream_accumulates_and_forwards_pieces(self):
        client = FakeClient(
            streams=[FakeStream([FakeChunk("Hel"), FakeChunk("lo")])]
        )
        provider = OllamaProvider(settings(), client_factory=lambda host: client)
        pieces = []

        reply = await provider.stream(
            [{"role": "user", "content": "hi"}], on_text=pieces.append
        )

        self.assertEqual(reply, "Hello")
        self.assertEqual(pieces, ["Hel", "lo"])

    async def test_chat_retries_connection_errors(self):
        client = FakeClient(
            responses=[
                Exception("is offline"),
                FakeResponse(FakeMessage(content="ok")),
            ]
        )
        provider = OllamaProvider(
            settings(retries=2), client_factory=lambda host: client
        )

        with patch("asyncio.sleep", new=AsyncMock()):
            response = await provider.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(response.content, "ok")
        self.assertEqual(len(client.calls), 2)

    async def test_stream_retries_only_before_output(self):
        client = FakeClient(
            streams=[
                Exception("is offline"),
                FakeStream([FakeChunk("ok")]),
            ]
        )
        provider = OllamaProvider(
            settings(retries=2), client_factory=lambda host: client
        )

        with patch("asyncio.sleep", new=AsyncMock()):
            reply = await provider.stream([{"role": "user", "content": "hi"}])

        self.assertEqual(reply, "ok")
        self.assertEqual(len(client.calls), 2)

    async def test_context_error_is_classified(self):
        client = FakeClient(responses=[Exception("context length exceeded")])
        provider = OllamaProvider(settings(), client_factory=lambda host: client)
        with self.assertRaises(LLMContextError):
            await provider.chat([{"role": "user", "content": "hi"}])

    async def test_connection_error_is_classified(self):
        client = FakeClient(responses=[Exception("connection refused")])
        provider = OllamaProvider(settings(), client_factory=lambda host: client)
        with self.assertRaises(LLMConnectionError):
            await provider.chat([{"role": "user", "content": "hi"}])

    async def test_timeout_error_is_classified(self):
        client = FakeClient(responses=[asyncio.TimeoutError()])
        provider = OllamaProvider(settings(), client_factory=lambda host: client)
        with self.assertRaises(LLMTimeoutError):
            await provider.chat([{"role": "user", "content": "hi"}])


if __name__ == "__main__":
    unittest.main()
