import asyncio
import base64
import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from carvy.core import events
from carvy.core.auth import authorize_connection
from desktop_agent_bridge import DesktopAgentManager


class DesktopAgentAuthTests(unittest.TestCase):
    def test_allow_missing_origin_accepts_loopback_without_token(self):
        decision = authorize_connection(
            headers={},
            query_params={},
            client_host="127.0.0.1",
            auth_token="",
            allowed_origins=("http://localhost:5173",),
            allow_missing_origin=True,
        )
        self.assertTrue(decision.allowed)

    def test_allow_missing_origin_rejects_non_loopback_without_token(self):
        decision = authorize_connection(
            headers={},
            query_params={},
            client_host="10.0.0.5",
            auth_token="",
            allowed_origins=("http://localhost:5173",),
            allow_missing_origin=True,
        )
        self.assertFalse(decision.allowed)

    def test_allow_missing_origin_still_rejects_disallowed_explicit_origin(self):
        for origin in ("https://evil.example", "null", "file://"):
            decision = authorize_connection(
                headers={"origin": origin, "x-carvy-token": "secret"},
                query_params={},
                client_host="127.0.0.1",
                auth_token="secret",
                allowed_origins=("http://localhost:5173",),
                allow_missing_origin=True,
            )
            self.assertFalse(decision.allowed, origin)

    def test_allow_missing_origin_requires_token_when_configured(self):
        denied = authorize_connection(
            headers={},
            query_params={},
            client_host="127.0.0.1",
            auth_token="agent-secret",
            allowed_origins=("http://localhost:5173",),
            allow_missing_origin=True,
        )
        self.assertFalse(denied.allowed)

        allowed = authorize_connection(
            headers={"authorization": "Bearer agent-secret"},
            query_params={},
            client_host="10.0.0.5",
            auth_token="agent-secret",
            allowed_origins=("http://localhost:5173",),
            allow_missing_origin=True,
        )
        self.assertTrue(allowed.allowed)


class DesktopAgentManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_frames_are_dropped_in_newest_only_cache_and_subscriber(self):
        manager = DesktopAgentManager(frame_cache_size=1)
        sub_queue = manager.subscribe_frames(maxsize=1)

        jpeg1 = b"\xff\xd8\xff\xe0frame1"
        jpeg2 = b"\xff\xd8\xff\xe0frame2"

        manager._handle_json_message(
            events.screen_frame(
                jpeg_base64=base64.b64encode(jpeg1).decode("ascii"),
                width=640,
                height=360,
                original_width=1920,
                original_height=1080,
                phash="0001",
                changed=True,
                change_score=0.5,
                monitor_index=0,
                sequence=1,
            )
        )
        manager._handle_json_message(
            events.screen_changed(
                jpeg_base64=base64.b64encode(jpeg2).decode("ascii"),
                width=640,
                height=360,
                original_width=1920,
                original_height=1080,
                phash="0002",
                changed=True,
                change_score=0.9,
                monitor_index=0,
                sequence=2,
            )
        )

        latest = manager.latest_frame()
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.sequence, 2)
        self.assertEqual(latest.jpeg_bytes, jpeg2)
        self.assertEqual(manager.frames_received, 2)
        # 1 dropped in newest-only cache + 1 dropped in bounded subscriber queue.
        self.assertEqual(manager.frames_dropped, 2)

        queued = sub_queue.get_nowait()
        self.assertEqual(queued["sequence"], 2)
        self.assertEqual(queued["type"], events.SCREEN_CHANGED)
        self.assertTrue(sub_queue.empty())

    async def test_binary_frame_updates_latest_frame(self):
        manager = DesktopAgentManager(frame_cache_size=1)
        jpeg_bytes = b"\xff\xd8\xff\xe0binary-jpeg"
        header = (
            b'{"type":"screen_frame","width":800,"height":450,'
            b'"originalWidth":1600,"originalHeight":900,"sequence":7}\n'
        )
        manager._handle_binary_message(header + jpeg_bytes)

        latest = manager.latest_frame()
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.jpeg_bytes, jpeg_bytes)
        self.assertEqual(latest.sequence, 7)
        self.assertEqual(latest.width, 800)
        self.assertEqual(manager.resolution, {"width": 1600, "height": 900})

    async def test_request_observation_and_emergency_stop(self):
        manager = DesktopAgentManager()
        sent_payloads: list[dict] = []

        class FakeWS:
            async def send_json(self, payload: dict) -> None:
                sent_payloads.append(payload)
                if payload.get("type") == events.SCREEN_OBSERVATION_REQUEST:
                    manager._handle_json_message(
                        events.screen_observation_result(
                            request_id=payload["requestId"],
                            observation={"summary": "desktop visible"},
                            sequence=10,
                        )
                    )

            async def close(self, code: int = 1000, reason: str = "") -> None:
                pass

        manager._ws = FakeWS()
        result = await manager.request_observation(reason="test", timeout=2.0)
        self.assertEqual(result["observation"]["summary"], "desktop visible")

        status_evt = await manager.emergency_stop(reason="halt")
        self.assertTrue(status_evt["emergencyStopped"])
        self.assertFalse(status_evt["capturing"])
        self.assertTrue(status_evt["paused"])
        self.assertEqual(sent_payloads[-1]["type"], events.EMERGENCY_STOP)

        with self.assertRaises(RuntimeError):
            await manager.request_observation(reason="blocked")


class DesktopAgentEndpointTests(unittest.TestCase):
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

    def test_desktop_agent_rejects_missing_or_wrong_token(self):
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect("/desktop-agent"):
                pass
        self.assertEqual(ctx.exception.code, 1008)

        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect(
                "/desktop-agent",
                headers={"authorization": "Bearer ws-secret"},
            ):
                pass
        self.assertEqual(ctx.exception.code, 1008)

    def test_desktop_agent_falls_back_to_auth_token_when_agent_token_empty(self):
        fallback_settings = replace(self.settings, desktop_agent_token="")
        with patch.object(main, "_settings", fallback_settings):
            with patch.object(
                self.manager, "handle_connection", new=AsyncMock()
            ) as mock_handle:
                with self.client.websocket_connect(
                    "/desktop-agent",
                    headers={"x-carvy-token": "ws-secret"},
                ):
                    pass
                mock_handle.assert_awaited_once()

    def _recv_until_type(self, ws, target_type: str, max_reads: int = 10) -> dict:
        for _ in range(max_reads):
            msg = ws.receive_json()
            if msg.get("type") == target_type:
                return msg
        self.fail(f"Did not receive message of type {target_type!r} within {max_reads} reads")

    def test_ws_receives_desktop_agent_status_and_handles_emergency_stop(self):
        with self.client.websocket_connect(
            "/ws?token=ws-secret", headers={"origin": "http://testserver"}
        ) as ui_ws:
            self.assertEqual(ui_ws.receive_json()["type"], "settings")
            self.assertEqual(ui_ws.receive_json()["type"], "extension_status")
            initial_status = ui_ws.receive_json()
            self.assertEqual(initial_status["type"], events.DESKTOP_AGENT_STATUS)
            self.assertFalse(initial_status["connected"])

            ui_ws.send_json(events.emergency_stop(reason="user panic"))
            seen: dict[str, dict] = {}
            for _ in range(6):
                msg = ui_ws.receive_json()
                seen[msg.get("type", "")] = msg
                if (
                    events.DESKTOP_AGENT_STATUS in seen
                    and events.EMERGENCY_STOP in seen
                ):
                    break
            self.assertIn(events.DESKTOP_AGENT_STATUS, seen)
            self.assertTrue(seen[events.DESKTOP_AGENT_STATUS]["emergencyStopped"])
            self.assertIn(events.EMERGENCY_STOP, seen)
            self.assertEqual(seen[events.EMERGENCY_STOP]["reason"], "user panic")
            self.assertTrue(self.manager.emergency_stopped)

    def test_desktop_agent_streams_frames_and_broadcasts_status(self):
        jpeg_bytes = b"\xff\xd8\xff\xe0live-frame"
        jpeg_b64 = base64.b64encode(jpeg_bytes).decode("ascii")
        published: list[dict] = []

        with patch.object(
            main.telemetry_hub,
            "publish",
            side_effect=lambda payload: published.append(payload),
        ):
            with self.client.websocket_connect(
                "/desktop-agent",
                headers={"authorization": "Bearer agent-secret"},
            ) as agent_ws:
                agent_ws.send_json(
                    events.screen_capture_started(
                        fps=5.0,
                        width=1280,
                        height=720,
                        monitor_index=0,
                        sequence=1,
                        session_id="sess-1",
                    )
                )
                agent_ws.send_json(
                    events.screen_frame(
                        jpeg_base64=jpeg_b64,
                        width=1280,
                        height=720,
                        original_width=1920,
                        original_height=1080,
                        phash="abcd",
                        changed=True,
                        change_score=0.25,
                        monitor_index=0,
                        sequence=2,
                        session_id="sess-1",
                    )
                )
                agent_ws.send_json(
                    events.screen_capture_stopped(
                        reason="done",
                        sequence=3,
                        session_id="sess-1",
                    )
                )

        latest = self.manager.latest_frame()
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.jpeg_bytes, jpeg_bytes)
        self.assertEqual(latest.sequence, 2)

        status_events = [
            p for p in published if p.get("type") == events.DESKTOP_AGENT_STATUS
        ]
        self.assertGreaterEqual(len(status_events), 3)
        self.assertTrue(any(p.get("connected") and p.get("capturing") for p in status_events))
        self.assertFalse(status_events[-1]["connected"])
        self.assertFalse(status_events[-1]["capturing"])


if __name__ == "__main__":
    unittest.main()
