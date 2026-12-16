import tempfile
import unittest
from pathlib import Path

from carvy.core.uploads import resolve_upload_path


class UploadPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "allowed"
        self.root.mkdir()
        self.file = self.root / "notes.txt"
        self.file.write_text("hello", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_uploads_are_disabled_without_roots(self):
        decision = resolve_upload_path(self.file, (), 1024)

        self.assertFalse(decision.allowed)
        self.assertIn("disabled", decision.reason)

    def test_file_inside_allowed_root_is_accepted(self):
        decision = resolve_upload_path(self.file, [self.root], 1024)

        self.assertTrue(decision.allowed)
        self.assertEqual(decision.path, self.file.resolve())
        self.assertEqual(decision.size, 5)

    def test_file_outside_allowed_root_is_rejected(self):
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("no", encoding="utf-8")

        decision = resolve_upload_path(outside, [self.root], 1024)

        self.assertFalse(decision.allowed)
        self.assertIn("outside", decision.reason)

    def test_traversal_is_rejected(self):
        outside = Path(self.temp.name) / "outside.txt"
        outside.write_text("no", encoding="utf-8")
        traversal = str(self.root / ".." / "outside.txt")

        decision = resolve_upload_path(traversal, [self.root], 1024)

        self.assertFalse(decision.allowed)

    def test_missing_file_is_rejected(self):
        decision = resolve_upload_path(self.root / "missing.txt", [self.root], 1024)

        self.assertFalse(decision.allowed)
        self.assertIn("not found", decision.reason.lower())

    def test_directory_is_rejected(self):
        decision = resolve_upload_path(self.root, [self.root], 1024)

        self.assertFalse(decision.allowed)
        self.assertIn("not a file", decision.reason.lower())

    def test_oversized_file_is_rejected(self):
        decision = resolve_upload_path(self.file, [self.root], 4)

        self.assertFalse(decision.allowed)
        self.assertIn("too large", decision.reason.lower())

    def test_blank_path_is_rejected(self):
        decision = resolve_upload_path("", [self.root], 1024)

        self.assertFalse(decision.allowed)


if __name__ == "__main__":
    unittest.main()
