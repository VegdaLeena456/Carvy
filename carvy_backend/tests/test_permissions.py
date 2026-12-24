import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import context_reader


class PermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.permissions_path = Path(self.temp.name) / "permissions.json"
        self.patch = patch.object(
            context_reader, "PERMISSIONS_FILE", str(self.permissions_path)
        )
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_defaults_are_deny_by_default(self):
        perms = context_reader.load_permissions()

        self.assertFalse(perms["contextEnabled"])
        self.assertFalse(perms["readVisibleText"])
        self.assertFalse(perms["browserControl"])
        self.assertEqual(
            perms["apps"], {"vscode": False, "browser": False, "terminal": False}
        )
        self.assertEqual(perms["customApps"], [])

    def test_malformed_file_fails_closed(self):
        self.permissions_path.write_text("{not json", encoding="utf-8")

        perms = context_reader.load_permissions()

        self.assertFalse(perms["contextEnabled"])
        self.assertFalse(perms["browserControl"])

    def test_string_true_is_not_treated_as_enabled(self):
        self.permissions_path.write_text(
            json.dumps(
                {
                    "contextEnabled": "true",
                    "readVisibleText": 1,
                    "browserControl": "yes",
                    "apps": {"vscode": "true"},
                }
            ),
            encoding="utf-8",
        )

        perms = context_reader.load_permissions()

        self.assertFalse(perms["contextEnabled"])
        self.assertFalse(perms["readVisibleText"])
        self.assertFalse(perms["browserControl"])
        self.assertFalse(perms["apps"]["vscode"])

    def test_save_normalizes_and_round_trips(self):
        saved = context_reader.save_permissions(
            {
                "contextEnabled": True,
                "readVisibleText": True,
                "browserControl": True,
                "apps": {"vscode": True, "browser": False, "terminal": True},
                "customApps": ["  MyApp.EXE  ", "myapp.exe", "", 123],
                "unexpected": "ignored",
            }
        )

        self.assertTrue(saved["contextEnabled"])
        self.assertEqual(saved["customApps"], ["myapp.exe", "123"])
        self.assertNotIn("unexpected", saved)
        self.assertEqual(context_reader.load_permissions(), saved)

    def test_custom_apps_are_capped(self):
        saved = context_reader.save_permissions(
            {"customApps": [f"app-{index}" for index in range(100)]}
        )

        self.assertEqual(len(saved["customApps"]), context_reader.MAX_CUSTOM_APPS)

    def test_get_active_context_fails_closed_when_disabled(self):
        result = context_reader.get_active_context({"contextEnabled": False})

        self.assertFalse(result["permitted"])

    def test_saved_file_path_can_be_overridden_for_tests(self):
        self.assertIn("permissions", os.path.basename(context_reader.PERMISSIONS_FILE))

    def test_query_mentioned_file_resolves_when_title_tab_is_not_a_filename(self):
        project = Path(self.temp.name) / "carvy-workspace"
        project.mkdir()
        target = project / "UNIQUE_CONTEXT_GUIDE.md"
        target.write_text("guide-marker", encoding="utf-8")
        title = f"opencode - {project.name} - Visual Studio Code"

        with patch.object(context_reader, "PROJECT_ROOT", str(project)):
            resolved = context_reader._resolve_vscode_file(
                title, "read UNIQUE_CONTEXT_GUIDE and remember it"
            )

        self.assertIsNotNone(resolved)
        path, content = resolved
        self.assertEqual(path, str(target.resolve()))
        self.assertIn("guide-marker", content)

    def test_out_of_workspace_file_is_not_resolved(self):
        project = Path(self.temp.name) / "carvy-workspace"
        project.mkdir()
        outside = Path(self.temp.name) / "OUTSIDE_SECRET.txt"
        outside.write_text("top-secret", encoding="utf-8")
        title = f"OUTSIDE_SECRET.txt - {project.name} - Visual Studio Code"

        with patch.object(context_reader, "PROJECT_ROOT", str(project)):
            resolved = context_reader._resolve_vscode_file(
                title, "read OUTSIDE_SECRET.txt"
            )

        self.assertIsNone(resolved)

    def test_vscode_context_falls_back_to_visible_text_when_no_file_resolves(self):
        perms = {
            "contextEnabled": True,
            "readVisibleText": True,
            "browserControl": False,
            "apps": {"vscode": True},
        }
        found = (123, "code.exe", "opencode - workspace - Visual Studio Code", "vscode")

        with (
            patch.object(context_reader, "_find_top_permitted_window", return_value=found),
            patch.object(context_reader, "_resolve_vscode_file", return_value=None),
            patch.object(context_reader, "_read_uia_text", return_value="visible-editor-text"),
        ):
            ctx = context_reader.get_active_context(perms, "read this")

        self.assertTrue(ctx["permitted"])
        self.assertEqual(ctx["activeFile"], "")
        self.assertEqual(ctx["visibleText"], "visible-editor-text")


if __name__ == "__main__":
    unittest.main()
