import asyncio
import json
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

import card_core
import context_reader
import main
from carvy.brain.planner import validate_tool_call
from carvy.brain.screen_observer import ScreenObservation
from carvy.core import events
from carvy.core.approval import ApprovalService
from carvy.tools.base import DEFAULT_MUTATING_TOOLS, ToolRegistry, tool_requires_approval
from carvy.tools.desktop import desktop_tool_specs, validate_desktop_action
from desktop_agent_bridge import DesktopAgentManager


def _make_observation(sequence: int = 42) -> ScreenObservation:
    return ScreenObservation(
        jpeg_base64="aGVsbG8=",
        width=1280,
        height=720,
        original_width=1920,
        original_height=1080,
        sequence=sequence,
        timestamp=1234.5,
        changed=True,
        change_score=0.4,
        monitor_index=0,
        phash="abcd",
    )


class DesktopPermissionsTests(unittest.TestCase):
    def test_permissions_default_observe_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "permissions.json")
            with patch.object(context_reader, "PERMISSIONS_FILE", path):
                perms = context_reader.load_permissions()
                self.assertFalse(perms["desktopControlEnabled"])
                self.assertTrue(perms["screenObservationEnabled"])

    def test_permissions_normalize_desktop_and_screen_flags(self):
        norm = context_reader._normalize_permissions(
            {"desktopControlEnabled": "yes", "screenObservationEnabled": False}
        )
        self.assertFalse(norm["desktopControlEnabled"])
        self.assertFalse(norm["screenObservationEnabled"])

        norm2 = context_reader._normalize_permissions(
            {"desktopControlEnabled": True}
        )
        self.assertTrue(norm2["desktopControlEnabled"])
        self.assertTrue(norm2["screenObservationEnabled"])


class DesktopSafetyValidationTests(unittest.TestCase):
    def test_all_desktop_tools_require_approval_and_are_mutating(self):
        specs = desktop_tool_specs()
        self.assertEqual(len(specs), 10)
        for spec in specs:
            self.assertIn(spec.name, DEFAULT_MUTATING_TOOLS)
            self.assertTrue(spec.requires_approval)
            self.assertTrue(tool_requires_approval(spec.name, spec.requires_approval))

    def test_planner_validate_tool_call_checks_types_ranges_and_enums(self):
        registry = ToolRegistry()
        registry.extend(desktop_tool_specs())

        self.assertFalse(
            validate_tool_call("desktop_click", {"x": "10", "y": 20}, registry).ok
        )
        self.assertFalse(
            validate_tool_call("desktop_click", {"x": -1, "y": 20}, registry).ok
        )
        self.assertFalse(
            validate_tool_call(
                "desktop_click", {"button": "side"}, registry
            ).ok
        )
        self.assertFalse(
            validate_tool_call(
                "desktop_click", {"x": True, "y": 10}, registry
            ).ok
        )
        self.assertTrue(
            validate_tool_call(
                "desktop_click", {"x": 10, "y": 20, "button": "left"}, registry
            ).ok
        )

    def test_rejects_out_of_bounds_coordinates(self):
        err = validate_desktop_action(
            "click", {"x": 1920, "y": 100}, resolution={"width": 1920, "height": 1080}
        )
        self.assertIsNotNone(err)

    def test_rejects_shell_credential_payment_destructive_and_dangerous_hotkeys(self):
        self.assertIsNotNone(
            validate_desktop_action("type_text", {"text": "powershell -enc SQBFAFgA"})
        )
        self.assertIsNotNone(
            validate_desktop_action("type_text", {"text": "cmd /c del /f secret.txt"})
        )
        self.assertIsNotNone(
            validate_desktop_action("type_text", {"text": "my password is 123"})
        )
        self.assertIsNotNone(
            validate_desktop_action("type_text", {"text": "credit card 4111"})
        )
        self.assertIsNotNone(
            validate_desktop_action(
                "click", {"x": 10, "y": 10, "destructive": True}
            )
        )
        self.assertIsNotNone(
            validate_desktop_action("hotkey", {"keys": ["ctrl", "alt", "del"]})
        )
        self.assertIsNotNone(
            validate_desktop_action("hotkey", {"keys": ["win", "r"]})
        )
        self.assertIsNotNone(
            validate_desktop_action("hotkey", {"keys": ["alt", "f4"]})
        )
        self.assertIsNone(
            validate_desktop_action("hotkey", {"keys": ["ctrl", "c"]})
        )


class DesktopToolExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch("carvy.core.approval.audit.record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    async def test_observe_only_default_blocks_desktop_tool_execution(self):
        manager = DesktopAgentManager()
        manager._ws = MagicMock()
        observer = MagicMock()

        async def approve_all(_payload):
            pass

        service = ApprovalService(sender=approve_all)
        specs = desktop_tool_specs(
            manager,
            observer,
            permissions_loader=lambda: {"desktopControlEnabled": False},
        )
        click_spec = next(s for s in specs if s.name == "desktop_click")
        res = await click_spec.handler({"x": 10, "y": 10})
        self.assertIn("observe-only", res)

    async def test_approval_service_gates_desktop_tools(self):
        manager = DesktopAgentManager()
        manager._ws = MagicMock()
        registry = ToolRegistry()  # No approval_service -> deny-by-default
        registry.extend(
            desktop_tool_specs(
                manager,
                permissions_loader=lambda: {"desktopControlEnabled": True},
            )
        )
        res = await registry.execute("desktop_click", {"x": 10, "y": 10})
        self.assertTrue(res.startswith("TOOL ERROR: Approval denied"))

    async def test_approved_action_executes_and_captures_post_action_frame(self):
        manager = DesktopAgentManager()
        manager.resolution = {"width": 1920, "height": 1080}
        sent_actions: list[dict] = []

        class FakeWS:
            async def send_json(self, payload: dict) -> None:
                sent_actions.append(payload)
                if payload.get("type") == events.DESKTOP_ACTION_REQUEST:
                    manager._handle_json_message(
                        events.desktop_action_result(
                            request_id=payload["requestId"],
                            ok=True,
                            result={"clicked": [100, 200]},
                        )
                    )

            async def close(self, code: int = 1000, reason: str = "") -> None:
                pass

        manager._ws = FakeWS()
        observer = MagicMock()
        observer.get_observation = AsyncMock(return_value=_make_observation(sequence=99))

        async def auto_approve(payload: dict):
            service.resolve(payload["requestId"], True)

        service = ApprovalService(sender=auto_approve)
        registry = ToolRegistry(approval_service=service)
        registry.extend(
            desktop_tool_specs(
                manager,
                observer,
                permissions_loader=lambda: {"desktopControlEnabled": True},
            )
        )

        raw = await registry.execute(
            "desktop_click", {"x": 100, "y": 200, "button": "left"}
        )
        parsed = json.loads(raw)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["action"], "click")
        self.assertTrue(parsed["verification"]["observed"])
        self.assertEqual(parsed["verification"]["sequence"], 99)
        observer.get_observation.assert_awaited_once_with(
            force=True, reason="post_click"
        )

    async def test_pause_resume_and_emergency_stop_block_actions(self):
        manager = DesktopAgentManager()
        manager._ws = MagicMock()
        manager.send_command = AsyncMock(return_value={"ok": True})

        await manager.pause(reason="hold")
        self.assertTrue(manager.paused)
        with self.assertRaises(RuntimeError):
            await manager.send_action("click", {"x": 1, "y": 1})

        await manager.resume(reason="go")
        self.assertFalse(manager.paused)

        await manager.emergency_stop(reason="halt")
        self.assertTrue(manager.emergency_stopped)
        with self.assertRaises(RuntimeError):
            await manager.resume()
        with self.assertRaises(RuntimeError):
            await manager.send_action("click", {"x": 1, "y": 1})

    async def test_card_core_registers_desktop_tools_only_when_enabled(self):
        manager = DesktopAgentManager()
        manager._ws = MagicMock()

        captured_registries: list[ToolRegistry] = []

        async def fake_run_tool_loop(_provider, registry, _messages, _on_text, **_kwargs):
            captured_registries.append(registry)
            return "done"

        with patch.object(card_core, "desktop_agent_manager", manager), patch.object(
            card_core, "run_tool_loop", side_effect=fake_run_tool_loop
        ), patch.object(card_core, "get_provider", return_value=MagicMock()), patch.object(
            card_core,
            "load_permissions",
            return_value={"desktopControlEnabled": False, "browserControl": False},
        ):
            await card_core.ask_with_tools(lambda _t: None, include_browser=False)
            self.assertNotIn("desktop_click", captured_registries[-1].names)

        with patch.object(card_core, "desktop_agent_manager", manager), patch.object(
            card_core, "run_tool_loop", side_effect=fake_run_tool_loop
        ), patch.object(card_core, "get_provider", return_value=MagicMock()), patch.object(
            card_core,
            "load_permissions",
            return_value={"desktopControlEnabled": True, "browserControl": False},
        ):
            await card_core.ask_with_tools(lambda _t: None, include_browser=False)
            self.assertIn("desktop_click", captured_registries[-1].names)


class DesktopControlWebsocketTests(unittest.TestCase):
    def setUp(self):
        self.settings = replace(
            main._settings,
            auth_token="ws-secret",
            desktop_agent_token="agent-secret",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", self.settings)
        self.settings_patch.start()
        self.temp = tempfile.TemporaryDirectory()
        self.audit_patch = patch.dict(
            os.environ,
            {"CARVY_AUDIT_LOG": os.path.join(self.temp.name, "audit.log")},
            clear=False,
        )
        self.audit_patch.start()
        self.manager = DesktopAgentManager(frame_cache_size=1)
        self.manager.on_status_change = main._broadcast_desktop_agent_status
        self.manager_patch = patch.object(main, "desktop_agent_manager", self.manager)
        self.manager_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.manager_patch.stop()
        self.audit_patch.stop()
        self.temp.cleanup()
        self.settings_patch.stop()

    def test_ws_pause_and_resume_controls(self):
        with self.client.websocket_connect(
            "/ws?token=ws-secret", headers={"origin": "http://testserver"}
        ) as ui_ws:
            self.assertEqual(ui_ws.receive_json()["type"], "settings")
            self.assertEqual(ui_ws.receive_json()["type"], "extension_status")
            self.assertEqual(ui_ws.receive_json()["type"], events.DESKTOP_AGENT_STATUS)

            ui_ws.send_json({"type": "pause", "reason": "user pause"})
            for _ in range(6):
                msg = ui_ws.receive_json()
                if msg.get("type") == events.DESKTOP_AGENT_STATUS:
                    self.assertTrue(msg["paused"])
                    break
            else:
                self.fail("Did not receive paused status")

            ui_ws.send_json({"type": "resume", "reason": "user resume"})
            for _ in range(6):
                msg = ui_ws.receive_json()
                if msg.get("type") == events.DESKTOP_AGENT_STATUS:
                    self.assertFalse(msg["paused"])
                    break
            else:
                self.fail("Did not receive resumed status")

    def test_ws_mid_turn_emergency_stop_cancels_active_turn(self):
        cancelled_flag = False

        async def slow_turn(*_args, **_kwargs):
            nonlocal cancelled_flag
            try:
                await asyncio.sleep(10)
                return "finished"
            except asyncio.CancelledError:
                cancelled_flag = True
                raise

        with patch.object(main, "ask_ollama_with_tools", side_effect=slow_turn):
            with self.client.websocket_connect(
                "/ws?token=ws-secret", headers={"origin": "http://testserver"}
            ) as ui_ws:
                self.assertEqual(ui_ws.receive_json()["type"], "settings")
                self.assertEqual(ui_ws.receive_json()["type"], "extension_status")
                self.assertEqual(
                    ui_ws.receive_json()["type"], events.DESKTOP_AGENT_STATUS
                )

                ui_ws.send_json({"type": "text", "text": "click something"})
                # Wait until thinking status arrives
                for _ in range(6):
                    msg = ui_ws.receive_json()
                    if msg.get("type") == events.SERVER_STATUS and msg.get("status") == "thinking":
                        break

                ui_ws.send_json(events.emergency_stop(reason="abort now"))
                seen_stop = False
                seen_idle = False
                for _ in range(10):
                    msg = ui_ws.receive_json()
                    if msg.get("type") == events.EMERGENCY_STOP:
                        seen_stop = True
                    elif msg.get("type") == events.SERVER_STATUS and msg.get("status") == "idle":
                        seen_idle = True
                    if seen_stop and seen_idle:
                        break

                self.assertTrue(seen_stop)
                self.assertTrue(seen_idle)
                self.assertTrue(cancelled_flag)
                self.assertTrue(self.manager.emergency_stopped)


if __name__ == "__main__":
    unittest.main()
