from __future__ import annotations

import asyncio
import json
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import websockets

from carvy.desktop_agent import (
    ActionSafetyPolicy,
    ActionValidationError,
    ControlMode,
    DesktopActionRequest,
    DesktopAgentWSClient,
    DesktopController,
)
from desktop_agent import DesktopAgent, build_parser


def _make_fake_pyautogui(pos: tuple[int, int] = (500, 500)) -> MagicMock:
    pygui = MagicMock()
    pygui.FAILSAFE = False
    pygui.size.return_value = (1920, 1080)
    pygui.position.return_value = pos
    return pygui


class ActionSafetyPolicyTests(unittest.TestCase):
    def test_observe_only_default_blocks_actuation(self) -> None:
        policy = ActionSafetyPolicy()
        self.assertTrue(policy.observe_only)
        with self.assertRaises(ActionValidationError):
            policy.validate(
                DesktopActionRequest("click", {"x": 100, "y": 100}),
                screen_size=(1920, 1080),
            )

    def test_coordinate_bounds_and_invalid_params(self) -> None:
        policy = ActionSafetyPolicy(observe_only=False)
        for bad in (
            DesktopActionRequest("click", {"x": -1, "y": 10}),
            DesktopActionRequest("click", {"x": 1920, "y": 10}),
            DesktopActionRequest("click", {"x": 10, "y": 1080}),
            DesktopActionRequest("move_mouse", {"x": 10, "y": 10, "duration": -0.1}),
            DesktopActionRequest("scroll", {"clicks": 0}),
            DesktopActionRequest("type_text", {"text": ""}),
            DesktopActionRequest("unknown_action", {}),
        ):
            with self.assertRaises(ActionValidationError):
                policy.validate(bad, screen_size=(1920, 1080))

    def test_blocks_dangerous_hotkeys_shell_and_credentials(self) -> None:
        policy = ActionSafetyPolicy(observe_only=False)
        for keys in (
            ["ctrl", "alt", "del"],
            ["win", "r"],
            ["win", "l"],
            ["alt", "f4"],
            ["ctrl", "shift", "esc"],
        ):
            with self.assertRaises(ActionValidationError):
                policy.validate(
                    DesktopActionRequest("hotkey", {"keys": keys}),
                    screen_size=(1920, 1080),
                )

        for text in (
            "powershell -enc abc",
            "cmd /c dir",
            "my password is 123",
            "api_key=sk-1234",
        ):
            with self.assertRaises(ActionValidationError):
                policy.validate(
                    DesktopActionRequest("type_text", {"text": text}),
                    screen_size=(1920, 1080),
                )

    def test_destructive_and_payment_flags_require_confirmation(self) -> None:
        policy = ActionSafetyPolicy(observe_only=False)
        with self.assertRaises(ActionValidationError):
            policy.validate(
                DesktopActionRequest(
                    "click", {"x": 200, "y": 200, "destructive": True}
                ),
                screen_size=(1920, 1080),
            )
        with self.assertRaises(ActionValidationError):
            policy.validate(
                DesktopActionRequest(
                    "click", {"x": 200, "y": 200, "payment": True}
                ),
                screen_size=(1920, 1080),
            )
        norm = policy.validate(
            DesktopActionRequest(
                "click",
                {"x": 200, "y": 200, "payment": True},
                confirmed=True,
            ),
            screen_size=(1920, 1080),
        )
        self.assertEqual((norm["x"], norm["y"]), (200, 200))


class DesktopControllerTests(unittest.TestCase):
    def test_all_supported_actions_with_mocked_pyautogui_and_win32(self) -> None:
        pygui = _make_fake_pyautogui()
        focused_titles: list[str] = []
        controller = DesktopController(
            observe_only=False,
            pyautogui_module=pygui,
            win32_focus_fn=lambda title: focused_titles.append(title) or True,
        )
        self.assertEqual(controller.mode, ControlMode.SUPERVISED)

        res_move = controller.execute(
            DesktopActionRequest("move_mouse", {"x": 300, "y": 400, "duration": 0.05})
        )
        self.assertTrue(res_move.ok)
        self.assertTrue(pygui.FAILSAFE)
        pygui.moveTo.assert_called_with(300, 400, duration=0.15)  # Enforces min duration

        pygui.position.return_value = (300, 400)
        res_click = controller.execute(
            DesktopActionRequest("click", {"x": 310, "y": 410})
        )
        self.assertTrue(res_click.ok)
        pygui.click.assert_called_once_with(x=310, y=410, button="left")

        pygui.position.return_value = (310, 410)
        self.assertTrue(
            controller.execute(
                DesktopActionRequest("double_click", {"x": 315, "y": 415})
            ).ok
        )
        pygui.doubleClick.assert_called_once_with(x=315, y=415, button="left")

        pygui.position.return_value = (315, 415)
        self.assertTrue(
            controller.execute(
                DesktopActionRequest("right_click", {"x": 320, "y": 420})
            ).ok
        )
        pygui.rightClick.assert_called_once_with(x=320, y=420)

        self.assertTrue(
            controller.execute(
                DesktopActionRequest("scroll", {"clicks": -200, "x": 320, "y": 420})
            ).ok
        )
        pygui.scroll.assert_called_once_with(-200, x=320, y=420)

        pygui.position.return_value = (320, 420)
        self.assertTrue(
            controller.execute(
                DesktopActionRequest(
                    "drag_drop",
                    {"start_x": 100, "start_y": 100, "end_x": 500, "end_y": 500},
                )
            ).ok
        )
        pygui.dragTo.assert_called_once_with(500, 500, duration=0.2, button="left")

        self.assertTrue(
            controller.execute(
                DesktopActionRequest("type_text", {"text": "hello world", "interval": 0.0})
            ).ok
        )
        pygui.write.assert_called_once_with("hello world", interval=0.02)

        self.assertTrue(
            controller.execute(DesktopActionRequest("press_key", {"key": "enter"})).ok
        )
        pygui.press.assert_called_once_with("enter")

        self.assertTrue(
            controller.execute(
                DesktopActionRequest("hotkey", {"keys": ["ctrl", "c"]})
            ).ok
        )
        pygui.hotkey.assert_called_once_with("ctrl", "c")

        self.assertTrue(
            controller.execute(
                DesktopActionRequest("focus_window", {"title": "Notepad"})
            ).ok
        )
        self.assertEqual(focused_titles, ["Notepad"])

    def test_pause_resume_emergency_stop_and_user_takeover(self) -> None:
        pygui = _make_fake_pyautogui()
        controller = DesktopController(
            observe_only=False,
            pyautogui_module=pygui,
            takeover_threshold_px=50,
        )

        # Pause blocks execution until resumed.
        controller.pause()
        paused_res = controller.execute(
            DesktopActionRequest("move_mouse", {"x": 100, "y": 100})
        )
        self.assertFalse(paused_res.ok)
        self.assertIn("paused", paused_res.error or "")

        controller.resume()
        self.assertTrue(
            controller.execute(
                DesktopActionRequest("move_mouse", {"x": 100, "y": 100})
            ).ok
        )

        # Simulate user moving mouse far away from (100, 100).
        pygui.position.return_value = (900, 900)
        takeover_res = controller.execute(
            DesktopActionRequest("click", {"x": 110, "y": 110})
        )
        self.assertFalse(takeover_res.ok)
        self.assertTrue(controller.paused)
        self.assertTrue(controller.takeover_detected)
        self.assertIn("takeover", (takeover_res.error or "").lower())

        controller.resume()
        self.assertFalse(controller.paused)

        # Emergency stop halts everything until reset.
        controller.emergency_stop()
        estop_res = controller.execute(
            DesktopActionRequest("press_key", {"key": "enter"})
        )
        self.assertFalse(estop_res.ok)
        self.assertIn("emergency_stopped", estop_res.error or "")

        controller.reset_emergency_stop()
        self.assertTrue(
            controller.execute(DesktopActionRequest("press_key", {"key": "enter"})).ok
        )


class WSClientActionIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_ws_client_executes_desktop_action_request_and_respects_observe_only(self) -> None:
        received: list[dict] = []

        async def handler(websocket):
            await websocket.send(
                json.dumps(
                    {
                        "type": "desktop_action_request",
                        "requestId": "act-1",
                        "action": "click",
                        "params": {"x": 250, "y": 250},
                    }
                )
            )
            async for raw in websocket:
                msg = json.loads(raw)
                received.append(msg)
                if msg.get("type") == "desktop_action_result":
                    break

        server = await websockets.serve(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}/desktop-agent"

        pygui = _make_fake_pyautogui()
        controller = DesktopController(observe_only=False, pyautogui_module=pygui)
        client = DesktopAgentWSClient(
            ws_url=ws_url,
            controller=controller,
            initial_reconnect_delay=0.05,
            max_reconnect_delay=0.1,
        )

        task = asyncio.create_task(client.run_async())
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if any(m.get("type") == "desktop_action_result" for m in received):
                    break
                await asyncio.sleep(0.02)

            result_msg = next(
                m for m in received if m.get("type") == "desktop_action_result"
            )
            self.assertTrue(result_msg["ok"])
            self.assertEqual(result_msg["requestId"], "act-1")
            self.assertEqual(result_msg["action"], "click")
            pygui.click.assert_called_once_with(x=250, y=250, button="left")
        finally:
            client.stop()
            await asyncio.wait_for(task, timeout=2.0)
            server.close()
            await server.wait_closed()

    def test_desktop_agent_defaults_to_observe_only(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args([])
        self.assertFalse(default_args.allow_control)
        allow_args = parser.parse_args(["--allow-control"])
        self.assertTrue(allow_args.allow_control)

        agent = DesktopAgent(backend="fake")
        self.assertTrue(agent.controller.observe_only)
        agent_ctrl = DesktopAgent(backend="fake", allow_control=True)
        self.assertFalse(agent_ctrl.controller.observe_only)


if __name__ == "__main__":
    unittest.main()
