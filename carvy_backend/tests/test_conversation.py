import unittest

from carvy.core.conversation import Conversation, DEFAULT_SYSTEM_PROMPT


class ConversationTests(unittest.TestCase):
    def test_starts_with_system_prompt(self):
        conversation = Conversation()
        self.assertEqual(len(conversation), 1)
        self.assertEqual(conversation.snapshot()[0]["role"], "system")
        self.assertEqual(
            conversation.snapshot()[0]["content"], DEFAULT_SYSTEM_PROMPT
        )

    def test_sessions_are_independent(self):
        first = Conversation()
        second = Conversation()
        first.add_user("first session")
        self.assertEqual(len(first), 2)
        self.assertEqual(len(second), 1)

    def test_snapshot_is_a_copy(self):
        conversation = Conversation()
        conversation.add_user("hello")
        snapshot = conversation.snapshot()
        snapshot[0]["content"] = "mutated"
        snapshot.append({"role": "user", "content": "extra"})
        self.assertEqual(conversation.snapshot()[0]["content"], DEFAULT_SYSTEM_PROMPT)
        self.assertEqual(len(conversation), 2)

    def test_clear_preserves_system_prompt(self):
        conversation = Conversation()
        conversation.add_user("hello")
        conversation.add_assistant("hi")
        conversation.clear()
        self.assertEqual(len(conversation), 1)
        self.assertEqual(conversation.snapshot()[0]["role"], "system")

    def test_trim_keeps_system_and_latest_messages(self):
        conversation = Conversation()
        for index in range(6):
            conversation.add_user(f"message-{index}")
        conversation.trim(4)
        snapshot = conversation.snapshot()
        self.assertEqual(snapshot[0]["role"], "system")
        self.assertEqual([m["content"] for m in snapshot[1:]], [
            "message-2",
            "message-3",
            "message-4",
            "message-5",
        ])

    def test_remove_last_only_matching_role(self):
        conversation = Conversation()
        conversation.add_user("hello")
        conversation.add_assistant("hi")
        self.assertFalse(conversation.remove_last("user"))
        self.assertTrue(conversation.remove_last("assistant"))
        self.assertTrue(conversation.remove_last("user"))
        self.assertEqual(len(conversation), 1)

    def test_rejects_unknown_roles(self):
        conversation = Conversation()
        with self.assertRaises(ValueError):
            conversation.add("unknown", "text")


if __name__ == "__main__":
    unittest.main()
