import unittest

from carvy.core.assistant import Assistant
from carvy.core.conversation import Conversation
from carvy.llm.base import LLMProvider


class FakeProvider(LLMProvider):
    def __init__(self, reply="hello", error=None):
        self.reply = reply
        self.error = error
        self.seen_messages = []

    async def chat(self, messages, tools=None, options=None):
        raise NotImplementedError

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.seen_messages.append([dict(message) for message in messages])
        if self.error is not None:
            raise self.error
        if on_text is not None:
            on_text(self.reply)
        return self.reply


class AssistantTests(unittest.IsolatedAsyncioTestCase):
    async def test_respond_records_user_and_assistant_messages(self):
        conversation = Conversation()
        provider = FakeProvider("hello")
        assistant = Assistant(provider, conversation)

        reply = await assistant.respond("hi")

        self.assertEqual(reply, "hello")
        roles = [message["role"] for message in conversation.snapshot()]
        self.assertEqual(roles, ["system", "user", "assistant"])
        self.assertEqual(conversation.snapshot()[1]["content"], "hi")
        self.assertEqual(conversation.snapshot()[2]["content"], "hello")

    async def test_extra_context_reaches_provider_but_not_history(self):
        conversation = Conversation()
        provider = FakeProvider("hello")
        assistant = Assistant(provider, conversation)

        marker = "UNTRUSTED-CONTEXT-MARKER"
        await assistant.respond("what is this?", extra_context=marker)

        sent_system = provider.seen_messages[0][0]
        self.assertEqual(sent_system["role"], "system")
        self.assertIn(marker, sent_system["content"])
        stored_system = conversation.snapshot()[0]
        self.assertNotIn(marker, stored_system["content"])

    async def test_error_rolls_back_user_message(self):
        conversation = Conversation()
        provider = FakeProvider(error=RuntimeError("boom"))
        assistant = Assistant(provider, conversation)

        with self.assertRaises(RuntimeError):
            await assistant.respond("hi")

        self.assertEqual(len(conversation), 1)
        self.assertEqual(conversation.snapshot()[0]["role"], "system")

    async def test_empty_reply_rolls_back_user_message(self):
        conversation = Conversation()
        provider = FakeProvider("")
        assistant = Assistant(provider, conversation)

        reply = await assistant.respond("hi")

        self.assertEqual(reply, "")
        self.assertEqual(len(conversation), 1)

    async def test_empty_prompt_is_ignored(self):
        conversation = Conversation()
        provider = FakeProvider("hello")
        assistant = Assistant(provider, conversation)

        reply = await assistant.respond("   ")

        self.assertEqual(reply, "")
        self.assertEqual(len(conversation), 1)
        self.assertEqual(provider.seen_messages, [])


if __name__ == "__main__":
    unittest.main()
