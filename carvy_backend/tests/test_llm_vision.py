import unittest
from types import SimpleNamespace

from carvy.core import events
from carvy.core.config import LLMSettings
from carvy.llm.ollama import OllamaProvider, prepare_ollama_messages
from carvy.llm.openrouter import _content_text, prepare_openai_messages
from desktop_agent_bridge import DesktopAgentManager


def _make_settings() -> LLMSettings:
    return LLMSettings(
        host="http://127.0.0.1:11434",
        model="test-model",
        num_ctx=4096,
        retries=1,
        timeout_seconds=10.0,
        tool_result_max_chars=4000,
    )


class OpenRouterVisionTests(unittest.TestCase):
    def test_text_only_messages_remain_strings(self):
        messages = [
            {"role": "system", "content": "You are Carvy."},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there"},
        ]
        prepared = prepare_openai_messages(messages)
        self.assertEqual(prepared[0], {"role": "system", "content": "You are Carvy."})
        self.assertEqual(prepared[1], {"role": "user", "content": "Hello"})
        self.assertEqual(prepared[2], {"role": "assistant", "content": "Hi there"})

    def test_list_without_images_collapses_to_text_string(self):
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Part A "},
                    {"type": "text", "text": "Part B"},
                ],
            }
        ]
        prepared = prepare_openai_messages(messages)
        self.assertEqual(prepared[0]["content"], "Part A Part B")

    def test_multimodal_user_message_preserves_image_url_parts(self):
        data_url = "data:image/jpeg;base64,aGVsbG8="
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "What is on screen?"},
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url, "detail": "low"},
                    },
                ],
            }
        ]
        prepared = prepare_openai_messages(messages)
        content = prepared[0]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[0], {"type": "text", "text": "What is on screen?"})
        self.assertEqual(
            content[1],
            {"type": "image_url", "image_url": {"url": data_url, "detail": "low"}},
        )

    def test_content_text_ignores_image_url_base64(self):
        data_url = "data:image/jpeg;base64," + ("A" * 5000)
        parts = [
            {"type": "text", "text": "Describe screen"},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]
        text = _content_text(parts)
        self.assertEqual(text, "Describe screen")
        self.assertNotIn("AAAA", text)


class OllamaVisionTests(unittest.IsolatedAsyncioTestCase):
    def test_text_only_messages_are_untouched(self):
        original = {"role": "user", "content": "Hello"}
        prepared = prepare_ollama_messages([original])
        self.assertIs(prepared[0], original)
        self.assertNotIn("images", prepared[0])

    def test_multimodal_message_extracts_base64_into_images(self):
        b64_payload = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAAB"
        original = {
            "role": "user",
            "content": [
                {"type": "text", "text": "Click the button"},
                {"type": "text", "text": "Screen attached"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64_payload}"},
                },
            ],
        }
        prepared = prepare_ollama_messages([original])
        self.assertIsNot(prepared[0], original)
        self.assertEqual(prepared[0]["content"], "Click the button\nScreen attached")
        self.assertEqual(prepared[0]["images"], [b64_payload])
        # Original message must not be mutated.
        self.assertIsInstance(original["content"], list)
        self.assertNotIn("images", original)

    def test_non_data_url_image_is_skipped(self):
        original = {
            "role": "user",
            "content": [
                {"type": "text", "text": "Check this"},
                {
                    "type": "image_url",
                    "image_url": {"url": "https://example.com/screen.jpg"},
                },
            ],
        }
        prepared = prepare_ollama_messages([original])
        self.assertEqual(prepared[0]["content"], "Check this")
        self.assertNotIn("images", prepared[0])

    async def test_ollama_provider_chat_and_stream_convert_multimodal(self):
        captured: list[dict] = []
        b64_payload = "YWJjZA=="

        class FakeAsyncClient:
            async def chat(self, **kwargs):
                captured.append(kwargs)
                if kwargs.get("stream"):
                    async def _gen():
                        yield SimpleNamespace(message=SimpleNamespace(content="ok"))
                    return _gen()
                return SimpleNamespace(
                    message=SimpleNamespace(content="seen", tool_calls=[])
                )

        provider = OllamaProvider(
            _make_settings(), client_factory=lambda _host: FakeAsyncClient()
        )
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Look"},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_payload}"},
                    },
                ],
            }
        ]

        res = await provider.chat(messages)
        self.assertEqual(res.content, "seen")
        self.assertEqual(captured[0]["messages"][0]["content"], "Look")
        self.assertEqual(captured[0]["messages"][0]["images"], [b64_payload])

        streamed = await provider.stream(messages)
        self.assertEqual(streamed, "ok")
        self.assertEqual(captured[1]["messages"][0]["content"], "Look")
        self.assertEqual(captured[1]["messages"][0]["images"], [b64_payload])


class ResolutionNormalizationTests(unittest.TestCase):
    def test_status_normalizes_list_and_dict_resolution(self):
        manager = DesktopAgentManager()
        manager._handle_json_message(
            {
                "type": events.DESKTOP_AGENT_STATUS,
                "capturing": True,
                "resolution": [1920, 1080],
            }
        )
        self.assertEqual(manager.resolution, {"width": 1920, "height": 1080})

        manager._handle_json_message(
            {
                "type": events.DESKTOP_AGENT_STATUS,
                "resolution": {"width": 1280, "height": 720},
            }
        )
        self.assertEqual(manager.resolution, {"width": 1280, "height": 720})

        # Invalid resolution values leave the last valid resolution intact.
        manager._handle_json_message(
            {
                "type": events.DESKTOP_AGENT_STATUS,
                "resolution": [0, -1],
            }
        )
        self.assertEqual(manager.resolution, {"width": 1280, "height": 720})


if __name__ == "__main__":
    unittest.main()
