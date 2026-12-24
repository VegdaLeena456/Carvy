import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
from carvy.core import runtime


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
        context = self.client.websocket_connect(
            "/ws?token=secret", headers={"origin": "http://testserver"}
        )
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

    def receive_until(self, ws, target, limit=12):
        seen = []
        for _ in range(limit):
            message = ws.receive_json()
            seen.append(message)
            if message.get("type") == target:
                return message, seen
        self.fail(f"Did not receive {target}; saw {[m.get('type') for m in seen]}")

    def connect_shared(self, session_id):
        context = self.client.websocket_connect(
            f"/ws?token=secret&session_id={session_id}",
            headers={"origin": "http://testserver"},
        )
        ws = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return ws

    def test_shared_session_resumes_and_syncs_between_windows(self):
        session_id = uuid.uuid4().hex
        calls = []

        async def fake_ask(prompt, on_text, desktop_context=None, conversation=None):
            calls.append(prompt)
            conversation.add_user(prompt)
            reply = f"echo:{prompt}"
            on_text(reply)
            conversation.add_assistant(reply)
            return reply

        with (
            patch.object(main, "get_active_context", return_value={"permitted": False}),
            patch.object(main, "ask_ollama_with_tools", side_effect=fake_ask),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            ws1 = self.connect_shared(session_id)
            _, first_init = self.receive_until(ws1, "brain_snapshot")
            self.assertIn("settings", [message["type"] for message in first_init])
            settings = next(
                message for message in first_init if message["type"] == "settings"
            )
            self.assertEqual(settings["sessionId"], session_id)

            ws1.send_json({"type": "text", "text": "first"})
            done1, _ = self.receive_until(ws1, "done")
            self.assertEqual(done1["text"], "echo:first")

            ws2 = self.connect_shared(session_id)
            history = None
            seen_types = set()
            for _ in range(10):
                message = ws2.receive_json()
                seen_types.add(message["type"])
                if message["type"] == "history_snapshot":
                    history = message
                if {"settings", "extension_status", "mission_snapshot", "brain_snapshot"} <= seen_types:
                    break

            self.assertIsNotNone(history)
            self.assertEqual(
                [item["content"] for item in history["messages"]],
                ["first", "echo:first"],
            )

            ws2.send_json({"type": "text", "text": "second"})
            done2, _ = self.receive_until(ws2, "done")
            self.assertEqual(done2["text"], "echo:second")

            done_from_ws1, seen_on_ws1 = self.receive_until(ws1, "done")
            self.assertEqual(done_from_ws1["text"], "echo:second")
            self.assertTrue(
                any(
                    message["type"] == "transcript"
                    and message["text"] == "second"
                    for message in seen_on_ws1
                )
            )
            self.assertEqual(calls, ["first", "second"])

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

    def test_settings_frame_is_rejected_unless_remote_settings_enabled(self):
        ws = self.connect()
        with patch.object(main, "save_permissions") as save_permissions:
            ws.send_json(
                {
                    "type": "settings",
                    "permissions": {
                        "contextEnabled": True,
                        "readVisibleText": True,
                        "browserControl": True,
                    },
                }
            )
            err = ws.receive_json()
        self.assertEqual(err["type"], "error")
        self.assertIn("Remote permission changes are disabled", err["message"])
        save_permissions.assert_not_called()

    def test_settings_frame_allowed_when_remote_settings_enabled(self):
        enabled_settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
            allow_remote_settings=True,
        )
        with patch.object(main, "_settings", enabled_settings):
            ws = self.connect()
            with patch.object(
                main,
                "save_permissions",
                return_value={
                    "contextEnabled": True,
                    "readVisibleText": False,
                    "browserControl": False,
                    "apps": {"vscode": False, "browser": False, "terminal": False},
                    "customApps": [],
                },
            ) as save_permissions:
                ws.send_json(
                    {
                        "type": "settings",
                        "permissions": {"contextEnabled": True},
                    }
                )
                msg = ws.receive_json()
        self.assertEqual(msg["type"], "settings")
        self.assertTrue(msg["permissions"]["contextEnabled"])
        save_permissions.assert_called_once_with({"contextEnabled": True})

    def test_runtime_settings_update_allowed_without_remote_permissions(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "runtime_settings.json"
            with patch.dict(
                "os.environ", {"CARVY_RUNTIME_SETTINGS_PATH": str(path)}
            ):
                runtime.reset_preferences_cache()
                self.addCleanup(runtime.reset_preferences_cache)
                ws = self.connect()
                with (
                    patch.object(main, "reset_provider") as reset_provider,
                    patch.object(main, "save_permissions") as save_permissions,
                ):
                    ws.send_json(
                        {
                            "type": "settings",
                            "runtime": {
                                "provider": "local",
                                "voice": "en-US-AriaNeural",
                                "openrouterModel": "",
                            },
                        }
                    )
                    msg = ws.receive_json()

            self.assertEqual(msg["type"], "settings")
            self.assertEqual(msg["runtime"]["provider"], "ollama")
            self.assertEqual(msg["runtime"]["voice"], "en-US-AriaNeural")
            self.assertTrue(path.exists())
            reset_provider.assert_called_once_with()
            save_permissions.assert_not_called()


if __name__ == "__main__":
    unittest.main()
