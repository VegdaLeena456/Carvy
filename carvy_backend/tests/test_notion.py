import unittest

from carvy.tools.notion import (
    NOTION_TOOL_ALLOWLIST,
    normalize_notion_arguments,
    normalize_uuid,
    verification_hint,
)


class NotionTests(unittest.TestCase):
    def test_normalize_uuid_bare_hex(self):
        self.assertEqual(
            normalize_uuid("0123456789abcdef0123456789abcdef"),
            "01234567-89ab-cdef-0123-456789abcdef",
        )

    def test_normalize_uuid_extracts_prefixed_value(self):
        self.assertEqual(
            normalize_uuid("HSI-01234567-89AB-CDEF-0123-456789ABCDEF"),
            "01234567-89ab-cdef-0123-456789abcdef",
        )

    def test_normalize_arguments_repairs_ids_and_after(self):
        result = normalize_notion_arguments(
            "API-patch-block-children",
            {
                "block_id": "0123456789abcdef0123456789abcdef",
                "after": "0123456789abcdef0123456789abcdef",
            },
        )

        self.assertEqual(result["block_id"], "01234567-89ab-cdef-0123-456789abcdef")
        self.assertEqual(result["after"], "01234567-89ab-cdef-0123-456789abcdef")

    def test_normalize_arguments_repairs_children(self):
        result = normalize_notion_arguments(
            "API-patch-block-children",
            {
                "children": [
                    {"paragraph": {"rich_text": "hello"}},
                ]
            },
        )

        block = result["children"][0]
        self.assertEqual(block["type"], "paragraph")
        self.assertEqual(block["paragraph"]["rich_text"][0]["text"]["content"], "hello")

    def test_verification_hint_only_for_mutations(self):
        self.assertIsNotNone(verification_hint("API-post-page"))
        self.assertIsNone(verification_hint("API-retrieve-a-page"))

    def test_large_schema_tools_are_allowlisted(self):
        self.assertIn("API-retrieve-page-markdown", NOTION_TOOL_ALLOWLIST)
        self.assertNotIn("API-list-users", NOTION_TOOL_ALLOWLIST)


if __name__ == "__main__":
    unittest.main()
