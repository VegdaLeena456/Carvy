from __future__ import annotations

import asyncio
import base64
import json
import time
import unittest

import numpy as np
import websockets

from carvy.desktop_agent import (
    CaptureState,
    CapturedFrame,
    DesktopAgentWSClient,
    FramePipeline,
    FrameProcessorConfig,
    ProcessedFrame,
    ScreenCaptureBackend,
    ScreenCaptureEngine,
)
from desktop_agent import DesktopAgent, build_parser


class _StaticFakeBackend(ScreenCaptureBackend):
    def __init__(self) -> None:
        self._is_open = False

    @property
    def name(self) -> str:
        return "fake"

    @property
    def monitor_index(self) -> int:
        return 0

    @property
    def resolution(self) -> tuple[int, int] | None:
        return (64, 36) if self._is_open else None

    @property
    def is_open(self) -> bool:
        return self._is_open

    def open(self) -> None:
        self._is_open = True

    def grab(self) -> np.ndarray | None:
        return np.full((36, 64, 3), 120, dtype=np.uint8)

    def close(self) -> None:
        self._is_open = False


def _make_processed_frame(seq: int, *, changed: bool = True) -> ProcessedFrame:
    return ProcessedFrame(
        sequence=seq,
        timestamp=1700000000.0 + seq,
        width=64,
        height=36,
        original_width=128,
        original_height=72,
        jpeg_bytes=f"fake-jpeg-{seq}".encode("ascii"),
        phash=0x0102030405060708 + seq,
        changed=changed,
        change_score=0.5 if changed else 0.0,
        monitor_index=0,
    )


async def _wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return bool(predicate())


class DesktopAgentWSClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_auth_headers_and_bounded_queue_drops_stale_frames(self) -> None:
        received_headers: dict[str, str] = {}
        received_messages: list[dict] = []

        async def handler(websocket):
            received_headers.update(
                {k.lower(): v for k, v in websocket.request.headers.items()}
            )
            async for raw in websocket:
                received_messages.append(json.loads(raw))

        server = await websockets.serve(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}/desktop-agent"

        client = DesktopAgentWSClient(
            ws_url=ws_url,
            token="secret-agent-token",
            session_id="sess-1",
            max_frame_queue_size=1,
            initial_reconnect_delay=0.05,
            max_reconnect_delay=0.2,
        )

        # Queue 3 frames before connecting; newest-wins queue drops 2 stale frames.
        client.enqueue_frame(_make_processed_frame(1))
        client.enqueue_frame(_make_processed_frame(2))
        client.enqueue_frame(_make_processed_frame(3, changed=True))

        task = asyncio.create_task(client.run_async())
        try:
            ok = await _wait_for(
                lambda: any(m.get("sequence") == 3 and m.get("type") == "screen_changed" for m in received_messages)
            )
            self.assertTrue(ok)
            self.assertEqual(
                received_headers.get("authorization"),
                "Bearer secret-agent-token",
            )
            self.assertEqual(
                received_headers.get("x-carvy-token"),
                "secret-agent-token",
            )
            stats = client.get_stats()
            self.assertEqual(stats.frames_dropped_ws, 2)
            self.assertEqual(stats.frames_sent, 1)

            frame_msg = next(
                m for m in received_messages if m.get("type") == "screen_changed"
            )
            self.assertEqual(frame_msg["sessionId"], "sess-1")
            self.assertEqual(
                base64.b64decode(frame_msg["jpegBase64"]),
                b"fake-jpeg-3",
            )
            self.assertEqual(frame_msg["width"], 64)
            self.assertEqual(frame_msg["height"], 36)
            self.assertEqual(frame_msg["originalWidth"], 128)
            self.assertEqual(frame_msg["originalHeight"], 72)
            self.assertEqual(frame_msg["monitorIndex"], 0)
        finally:
            client.stop()
            await asyncio.wait_for(task, timeout=2.0)
            server.close()
            await server.wait_closed()

    async def test_reconnects_after_server_drops_connection(self) -> None:
        connections = 0
        received_types: list[str] = []

        async def handler(websocket):
            nonlocal connections
            connections += 1
            if connections == 1:
                # Read initial status then drop connection.
                await websocket.recv()
                await websocket.close(code=1011, reason="simulated drop")
                return
            async for raw in websocket:
                received_types.append(json.loads(raw)["type"])

        server = await websockets.serve(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}/desktop-agent"

        client = DesktopAgentWSClient(
            ws_url=ws_url,
            initial_reconnect_delay=0.05,
            max_reconnect_delay=0.1,
        )
        task = asyncio.create_task(client.run_async())
        try:
            ok = await _wait_for(
                lambda: connections >= 2 and "desktop_agent_status" in received_types
            )
            self.assertTrue(ok)
            self.assertGreaterEqual(client.get_stats().reconnect_count, 1)
        finally:
            client.stop()
            await asyncio.wait_for(task, timeout=2.0)
            server.close()
            await server.wait_closed()

    async def test_observation_request_and_emergency_stop_commands(self) -> None:
        received_messages: list[dict] = []

        async def handler(websocket):
            # Send observation request, then wait for result, then emergency_stop.
            await websocket.send(
                json.dumps({"type": "screen_observation_request", "requestId": "obs-1"})
            )
            async for raw in websocket:
                msg = json.loads(raw)
                received_messages.append(msg)
                if msg.get("type") == "screen_observation_result":
                    await websocket.send(
                        json.dumps({"type": "emergency_stop", "requestId": "estop-1"})
                    )

        server = await websockets.serve(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}/desktop-agent"

        pipeline = FramePipeline(FrameProcessorConfig(max_width=320, max_height=180))
        engine = ScreenCaptureEngine(
            target_fps=25.0,
            backend_factory=lambda: _StaticFakeBackend(),
            on_frame=pipeline.push_frame,
        )
        engine.start()
        # Ensure at least one frame is in pipeline before observation request.
        await _wait_for(lambda: pipeline.get_stats().frames_received >= 1)

        client = DesktopAgentWSClient(
            ws_url=ws_url,
            engine=engine,
            pipeline=pipeline,
            initial_reconnect_delay=0.05,
            max_reconnect_delay=0.1,
        )
        task = asyncio.create_task(client.run_async())
        try:
            ok = await _wait_for(
                lambda: any(m.get("type") == "emergency_stop" for m in received_messages)
            )
            self.assertTrue(ok)

            obs_result = next(
                m
                for m in received_messages
                if m.get("type") == "screen_observation_result"
            )
            self.assertEqual(obs_result["requestId"], "obs-1")
            self.assertTrue(obs_result["jpegBase64"])
            self.assertEqual(obs_result["width"], 64)
            self.assertEqual(obs_result["height"], 36)

            estop_ack = next(
                m for m in received_messages if m.get("type") == "emergency_stop"
            )
            self.assertEqual(estop_ack["requestId"], "estop-1")
            self.assertTrue(estop_ack["acknowledged"])
            self.assertTrue(client.get_stats().emergency_stopped)
            self.assertEqual(engine.get_status().state, CaptureState.PAUSED)
        finally:
            client.stop()
            await asyncio.wait_for(task, timeout=2.0)
            engine.stop()
            server.close()
            await server.wait_closed()


class DesktopAgentCLIConnectTests(unittest.TestCase):
    def test_cli_connect_flags_and_standalone_default(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args([])
        self.assertFalse(default_args.connect)

        connect_args = parser.parse_args(
            [
                "--connect",
                "--ws-url",
                "ws://127.0.0.1:9001/desktop-agent",
                "--token",
                "abc",
                "--session-id",
                "s-42",
            ]
        )
        self.assertTrue(connect_args.connect)
        self.assertEqual(connect_args.ws_url, "ws://127.0.0.1:9001/desktop-agent")
        self.assertEqual(connect_args.token, "abc")
        self.assertEqual(connect_args.session_id, "s-42")

        standalone_agent = DesktopAgent(
            fps=20.0,
            backend="fake",
            backend_factory=lambda: _StaticFakeBackend(),
        )
        self.assertIsNone(standalone_agent.ws_client)
        self.assertIsNone(standalone_agent.get_ws_stats())


if __name__ == "__main__":
    unittest.main()
