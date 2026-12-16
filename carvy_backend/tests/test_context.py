import unittest

from carvy.core.context import build_context


class ContextTests(unittest.TestCase):
    def test_joins_and_deduplicates_parts(self):
        self.assertEqual(build_context(None, "one", "one", "two"), "one\n\ntwo")

    def test_returns_none_when_empty(self):
        self.assertIsNone(build_context(None, "   "))

    def test_earlier_parts_have_priority(self):
        result = build_context("important", "X" * 1000, max_chars=100)

        self.assertIsNotNone(result)
        self.assertTrue(result.startswith("important"))
        self.assertLessEqual(len(result), 100)

    def test_truncates_with_marker(self):
        result = build_context("A" * 1000, max_chars=120)

        self.assertIsNotNone(result)
        self.assertLessEqual(len(result), 120)
        self.assertIn("truncated", result)

    def test_zero_budget_returns_none(self):
        self.assertIsNone(build_context("anything", max_chars=0))


if __name__ == "__main__":
    unittest.main()
