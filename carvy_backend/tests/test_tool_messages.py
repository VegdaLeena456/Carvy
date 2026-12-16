import unittest

from carvy.tools.messages import (
    clean_tool_arguments,
    compact_tool_messages,
    extract_tool_text,
    prepare_tool_arguments,
    truncate_tool_text,
)


class ToolMessageTests(unittest.TestCase):
    def test_clean_arguments_parses_json_and_digits(self):
        result = clean_tool_arguments('{"count": "3", "name": "x"}')

        self.assertEqual(result, {"count": 3, "name": "x"})

    def test_clean_arguments_rejects_invalid_input(self):
        self.assertEqual(clean_tool_arguments("not json"), {})
        self.assertEqual(clean_tool_arguments(["x"]), {})

    def test_prepare_arguments_normalizes_notion_ids(self):
        result = prepare_tool_arguments(
            "API-retrieve-a-page",
            {"page_id": "0123456789abcdef0123456789abcdef"},
        )

        self.assertEqual(
            result["page_id"], "01234567-89ab-cdef-0123-456789abcdef"
        )

    def test_extract_tool_text_joins_content_items(self):
        class Item:
            def __init__(self, text):
                self.text = text

        class Result:
            content = [Item("first"), Item("second")]

        self.assertEqual(extract_tool_text(Result()), "first\nsecond")

    def test_extract_tool_text_handles_missing_result(self):
        self.assertEqual(extract_tool_text(None), "Tool unavailable.")

    def test_truncate_keeps_head_and_tail(self):
        text = "H" * 50 + "M" * 100 + "T" * 50
        result = truncate_tool_text(text, 100)

        self.assertIn("H" * 50, result)
        self.assertIn("T" * 50, result)
        self.assertIn("omitted", result)
        self.assertNotIn("M" * 100, result)

    def test_compact_tool_messages_shrinks_old_results(self):
        messages = [
            {"role": "tool", "content": "A" * 3000},
            {"role": "tool", "content": "B" * 3000},
            {"role": "tool", "content": "C" * 3000},
        ]

        compact_tool_messages(messages, keep_full=1, max_chars=900)

        self.assertLess(len(messages[0]["content"]), 3000)
        self.assertLess(len(messages[1]["content"]), 3000)
        self.assertLess(len(messages[2]["content"]), 3000)
        self.assertGreater(len(messages[2]["content"]), len(messages[0]["content"]))


if __name__ == "__main__":
    unittest.main()
