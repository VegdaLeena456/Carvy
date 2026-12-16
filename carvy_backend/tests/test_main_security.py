import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main


class MainPermissionTests(unittest.TestCase):
    def setUp(self):
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", settings)
        self.settings_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.settings_patch.stop()

    def connect(self):
        context = self.client.websocket_connect("/ws?token=secret")
        ws = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.assertEqual(ws.receive_json()["type"], "settings")
        self.assertEqual(ws.receive_json()["type"], "extension_status")
        self.assertEqual(ws.receive_json()["type"], "mission_snapshot")
        self.assertEqual(ws.receive_json()["type"], "brain_snapshot")
        return ws

    def test_text_frame_ignores_client_supplied_permissions(self):
        ws = self.connect()
        active_context = {"permitted": False}

        with (
            patch.object(
                main, "get_active_context", return_value=active_context
            ) as get_context,
            patch.object(
                main, "ask_ollama_with_tools", new=AsyncMock(return_value="hello")
            ),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
            patch.object(main, "save_permissions") as save_permissions,
        ):
            ws.send_json(
                {
                    "type": "text",
                    "text": "hello",
                    "permissions": {
                        "contextEnabled": True,
                        "readVisibleText": True,
                        "browserControl": True,
                    },
                }
            )
            self.assertEqual(ws.receive_json()["type"], "status")
            self.assertEqual(ws.receive_json()["type"], "done")
            self.assertEqual(ws.receive_json()["type"], "status")

        save_permissions.assert_not_called()
        get_context.assert_called_once_with(None, "hello")

    def test_preview_uses_saved_permissions_only(self):
        ws = self.connect()

        with patch.object(
            main, "get_active_context", return_value={"permitted": False}
        ) as get_context:
            ws.send_json(
                {
                    "type": "preview_context",
                    "permissions": {"contextEnabled": True},
                }
            )
            self.assertEqual(ws.receive_json()["type"], "context_preview")

        get_context.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
