import sys
import types
import unittest
from unittest.mock import patch

from carvy.core.config import AppSettings, LLMSettings
from carvy.core.runtime import RuntimePreferences
from carvy.llm.base import LLMConnectionError, LLMError, LLMProvider, LLMResponse
from carvy.llm.openrouter import prepare_openai_messages
from carvy.llm.router import (
    ProviderCandidate,
    ProviderRouter,
    build_provider_router,
    ordered_openrouter_models,
)


def make_settings(**llm_overrides):
    llm = LLMSettings(
        host="http://127.0.0.1:11434",
        model="qwen-default",
        num_ctx=4096,
        retries=1,
        timeout_seconds=10.0,
        tool_result_max_chars=500,
        provider_order=("openrouter", "ollama"),
        openrouter_models=("model/one:free", "model/two:free"),
        **{"openrouter_api_key": "secret-key", **llm_overrides},
    )
    return AppSettings(llm=llm)


class FakeProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    async def chat(self, messages, tools=None, options=None):
        self.calls += 1
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.calls += 1
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        if on_text is not None and result:
            on_text(result)
        return result


class RouterTests(unittest.IsolatedAsyncioTestCase):
    async def test_falls_back_to_next_openrouter_model(self):
        first = FakeProvider([LLMError("rate limit exceeded")])
        second = FakeProvider([LLMResponse(content="hello from model two")])
        observed = []
        router = ProviderRouter(
            [
                ProviderCandidate("openrouter", "model/one:free", first),
                ProviderCandidate("openrouter", "model/two:free", second),
            ],
            on_active=lambda *args: observed.append(args),
        )

        result = await router.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(result.content, "hello from model two")
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)
        self.assertEqual(observed[0], ("openrouter", "model/one:free", False, ""))
        self.assertEqual(observed[1][0], "openrouter")
        self.assertEqual(observed[1][1], "model/two:free")
        self.assertTrue(observed[1][2])
        self.assertIn("rate limit", observed[1][3])

    async def test_empty_response_counts_as_failure(self):
        first = FakeProvider([LLMResponse(content="", tool_calls=[])])
        second = FakeProvider([LLMResponse(content="recovered")])
        router = ProviderRouter(
            [
                ProviderCandidate("openrouter", "model/one:free", first),
                ProviderCandidate("openrouter", "model/two:free", second),
            ]
        )
        result = await router.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result.content, "recovered")

    async def test_all_failures_raise_combined_connection_error(self):
        first = FakeProvider([LLMConnectionError("timeout one")])
        second = FakeProvider([LLMConnectionError("timeout two")])
        router = ProviderRouter(
            [
                ProviderCandidate("openrouter", "model/one:free", first),
                ProviderCandidate("ollama", "qwen-default", second),
            ]
        )
        with self.assertRaises(LLMConnectionError) as ctx:
            await router.chat([{"role": "user", "content": "hi"}])
        self.assertIn("All AI providers failed", str(ctx.exception))
        self.assertIn("timeout two", str(ctx.exception))

    async def test_stream_falls_back_before_emitting_text(self):
        first = FakeProvider([LLMError("rate limit")])
        second = FakeProvider(["streamed answer"])
        pieces = []
        router = ProviderRouter(
            [
                ProviderCandidate("openrouter", "model/one:free", first),
                ProviderCandidate("openrouter", "model/two:free", second),
            ]
        )
        result = await router.stream(
            [{"role": "user", "content": "hi"}],
            on_text=pieces.append,
        )
        self.assertEqual(result, "streamed answer")
        self.assertEqual(pieces, ["streamed answer"])

    async def test_stream_does_not_switch_after_partial_output(self):
        class PartialThenFail(LLMProvider):
            async def chat(self, messages, tools=None, options=None):
                raise NotImplementedError

            async def stream(self, messages, tools=None, options=None, on_text=None):
                on_text("partial")
                raise LLMError("stream broke")

        second = FakeProvider(["should not be used"])
        pieces = []
        router = ProviderRouter(
            [
                ProviderCandidate("openrouter", "model/one:free", PartialThenFail()),
                ProviderCandidate("ollama", "qwen-default", second),
            ]
        )
        with self.assertRaises(LLMError):
            await router.stream(
                [{"role": "user", "content": "hi"}],
                on_text=pieces.append,
            )
        self.assertEqual(pieces, ["partial"])
        self.assertEqual(second.calls, 0)


class BuilderTests(unittest.TestCase):
    def test_ordered_models_puts_selected_first_without_duplicates(self):
        settings = make_settings()
        prefs = RuntimePreferences(
            provider="auto", openrouter_model="model/two:free"
        )
        self.assertEqual(
            ordered_openrouter_models(settings, prefs),
            ["model/two:free", "model/one:free"],
        )
        enabled = ordered_openrouter_models(
            settings, RuntimePreferences(openrouter_model="custom/model:free")
        )
        self.assertEqual(
            enabled,
            ["custom/model:free", "model/one:free", "model/two:free"],
        )

    def test_build_router_uses_selected_model_and_local_fallback(self):
        settings = make_settings()
        prefs = RuntimePreferences(
            provider="openrouter", openrouter_model="model/two:free"
        )
        fake_ollama = types.ModuleType("carvy.llm.ollama")

        class FakeOllama:
            def __init__(self, llm):
                self.llm = llm

        fake_ollama.OllamaProvider = FakeOllama
        with patch.dict(sys.modules, {"carvy.llm.ollama": fake_ollama}):
            router = build_provider_router(settings, prefs)
        self.assertEqual(
            [(c.provider, c.model) for c in router.candidates],
            [
                ("openrouter", "model/two:free"),
                ("openrouter", "model/one:free"),
                ("ollama", "qwen-default"),
            ],
        )

    def test_build_router_local_only_and_fallback_metadata(self):
        settings = make_settings(openrouter_api_key="")
        fake_ollama = types.ModuleType("carvy.llm.ollama")

        class FakeOllama:
            def __init__(self, llm):
                self.llm = llm

        fake_ollama.OllamaProvider = FakeOllama
        with patch.dict(sys.modules, {"carvy.llm.ollama": fake_ollama}):
            local_router = build_provider_router(
                settings, RuntimePreferences(provider="ollama")
            )
            auto_router = build_provider_router(
                settings, RuntimePreferences(provider="auto")
            )

        self.assertEqual(len(local_router.candidates), 1)
        self.assertFalse(local_router.candidates[0].fallback)
        self.assertEqual(len(auto_router.candidates), 1)
        self.assertTrue(auto_router.candidates[0].fallback)
        self.assertIn("not configured", auto_router.candidates[0].fallback_reason)

    def test_prepare_openai_messages_repairs_tool_ids(self):
        prepared = prepare_openai_messages(
            [
                {"role": "system", "content": "sys"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"function": {"name": "lookup", "arguments": "{}"}}],
                },
                {"role": "tool", "tool_name": "lookup", "content": "ok"},
            ]
        )
        call_id = prepared[1]["tool_calls"][0]["id"]
        self.assertTrue(call_id)
        self.assertEqual(prepared[2]["tool_call_id"], call_id)
        self.assertNotIn("tool_name", prepared[2])


if __name__ == "__main__":
    unittest.main()
