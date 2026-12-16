import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from carvy.core import audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "audit.log"
        self.patch = patch.dict(
            os.environ, {"CARVY_AUDIT_LOG": str(self.path)}, clear=False
        )
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def read_entries(self):
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def test_records_jsonl_entries(self):
        audit.record("tool_call", tool="echo", source="test")

        entries = self.read_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["event"], "tool_call")
        self.assertEqual(entries[0]["tool"], "echo")
        self.assertIn("timestamp", entries[0])

    def test_sensitive_fields_are_redacted(self):
        audit.record("auth", token="secret", authorization="Bearer x", ok=True)

        entry = self.read_entries()[0]
        self.assertEqual(entry["token"], "[redacted]")
        self.assertEqual(entry["authorization"], "[redacted]")
        self.assertTrue(entry["ok"])

    def test_empty_event_is_ignored(self):
        audit.record("")

        self.assertFalse(self.path.exists())

    def test_failure_to_write_never_raises(self):
        with patch.object(audit, "audit_log_path", return_value=Path("\0bad")):
            audit.record("tool_call", tool="echo")


if __name__ == "__main__":
    unittest.main()
