import unittest
from unittest.mock import AsyncMock, patch

import card_core
from carvy.core.conversation import Conversation
from carvy.core.planner import BROWSER_DISABLED_MESSAGE, Plan
from carvy.core.telemetry import TelemetryHub
from carvy.llm.base import LLMProvider, LLMResponse, ToolCall


class FakeProvider(LLMProvider):
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen_messages = []

    async def chat(self, messages, tools=None, options=None):
        raise NotImplementedError

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.seen_messages.append([dict(message) for message in messages])
        reply = self.replies.pop(0)
        if on_text is not None:
            on_text(reply)
        return reply


class ToolProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)

    async def stream(self, messages, tools=None, options=None, on_text=None):
        reply = "The active tab is Example"
        if on_text is not None:
            on_text(reply)
        return reply


class CardCoreSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch.object(card_core.audit, "record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    async def test_websocket_conversations_are_isolated(self):
        provider = FakeProvider(["first-reply", "second-reply"])
        first = Conversation()
        second = Conversation()
        first_pieces = []
        second_pieces = []

        with patch.object(card_core, "get_provider", lambda: provider):
            first_reply = await card_core.ask_ollama_with_tools(
                "hello", first_pieces.append, conversation=first
            )
            second_reply = await card_core.ask_ollama_with_tools(
                "hello again", second_pieces.append, conversation=second
            )

        self.assertEqual(first_reply, "first-reply")
        self.assertEqual(second_reply, "second-reply")
        self.assertEqual(first_pieces, ["first-reply"])
        self.assertEqual(second_pieces, ["second-reply"])

        first_history = [m["content"] for m in first.snapshot()]
        second_history = [m["content"] for m in second.snapshot()]
        self.assertIn("hello", first_history)
        self.assertIn("first-reply", first_history)
        self.assertNotIn("hello again", first_history)
        self.assertIn("hello again", second_history)
        self.assertIn("second-reply", second_history)
        self.assertNotIn("first-reply", second_history)
        self.assertEqual(len(provider.seen_messages), 2)

    async def test_browser_tool_path_uses_extension_registry(self):
        provider = ToolProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("chrome_get_active_tab", {})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="The active tab is Example"),
            ]
        )
        conversation = Conversation()
        pieces = []
        command = AsyncMock(return_value={"title": "Example", "url": "https://example.com"})

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "_browser_control_enabled", lambda: True),
            patch.object(card_core.extension_manager, "_ws", object()),
            patch.object(card_core.extension_manager, "command", command),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "what is on this page", pieces.append, conversation=conversation
            )

        self.assertEqual(reply, "The active tab is Example")
        self.assertEqual(pieces, ["The active tab is Example"])
        command.assert_awaited_once_with("get_active_tab", {})
        history = conversation.snapshot()
        self.assertEqual([m["role"] for m in history], ["system", "user", "assistant"])
        self.assertEqual(history[-1]["content"], "The active tab is Example")

    async def test_tool_path_publishes_tracked_mission(self):
        provider = ToolProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("chrome_get_active_tab", {})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="The active tab is Example"),
            ]
        )
        conversation = Conversation()
        hub = TelemetryHub()
        command = AsyncMock(
            return_value={"title": "Example", "url": "https://example.com"}
        )

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "telemetry_hub", hub),
            patch.object(card_core, "_browser_control_enabled", lambda: True),
            patch.object(card_core.extension_manager, "_ws", object()),
            patch.object(card_core.extension_manager, "command", command),
        ):
            await card_core.ask_ollama_with_tools(
                "what is on this page", lambda _piece: None, conversation=conversation
            )

        missions = hub.snapshot_missions()
        self.assertEqual(len(missions), 1)
        self.assertEqual(missions[0]["status"], "completed")
        self.assertEqual(missions[0]["intent"], "action")
        self.assertEqual(missions[0]["steps"][0]["tool"], "chrome_get_active_tab")
        signals = hub.snapshot_signals()
        self.assertEqual(signals[0]["region"], "reasoning")
        self.assertEqual(signals[-1]["region"], "memory")

    async def test_plain_chat_injects_skill_context(self):
        provider = FakeProvider(["Hello!"])
        conversation = Conversation()
        plan = Plan(
            prompt="hello",
            use_tools=False,
            skill_context="ACTIVE-SKILL-MARKER",
        )

        with (
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "build_plan", return_value=plan),
        ):
            await card_core.ask_ollama_with_tools(
                "hello", lambda _chunk: None, conversation=conversation
            )

        system_prompt = provider.seen_messages[0][0]["content"]
        self.assertIn("ACTIVE-SKILL-MARKER", system_prompt)

    async def test_planner_preflight_message_does_not_touch_history(self):
        conversation = Conversation()
        pieces = []

        with patch.object(card_core, "_browser_control_enabled", lambda: False):
            reply = await card_core.ask_ollama_with_tools(
                "open example.com", pieces.append, conversation=conversation
            )

        self.assertEqual(reply, BROWSER_DISABLED_MESSAGE)
        self.assertEqual(pieces, [BROWSER_DISABLED_MESSAGE])
        self.assertEqual(len(conversation.snapshot()), 1)


if __name__ == "__main__":
    unittest.main()
