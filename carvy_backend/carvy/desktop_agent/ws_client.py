"""WebSocket client connecting the Desktop Agent to the Carvy FastAPI backend.

Implements the Desktop Agent side of Phase 4:
- Non-blocking async send/receive loops over ``websockets``.
- Bounded newest-wins frame queue that drops stale frames when the socket is
  busy or disconnected (never building an unbounded backlog).
- Structured JSON protocol messages matching ``carvy/core/events.py`` and
  ``desktop_agent_bridge.py``.
- Automatic reconnect with bounded exponential backoff and clean shutdown.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

import websockets

from .capture import CaptureState, ScreenCaptureEngine
from .controller import DesktopActionRequest, DesktopController
from .processor import FramePipeline, ProcessedFrame

logger = logging.getLogger(__name__)

DEFAULT_WS_URL = "ws://127.0.0.1:8001/desktop-agent"
TOKEN_ENV_VAR = "CARVY_DESKTOP_AGENT_TOKEN"


@dataclass(frozen=True, slots=True)
class WSClientStats:
    """Point-in-time snapshot of WebSocket client metrics."""

    connected: bool
    ws_url: str
    frames_sent: int
    frames_dropped_ws: int
    reconnect_count: int
    emergency_stopped: bool
    last_error: str | None


def encode_processed_frame_message(
    frame: ProcessedFrame,
    *,
    message_type: str = "screen_frame",
    sequence: int | None = None,
    session_id: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Serialize a :class:`ProcessedFrame` into the shared Phase 4 JSON schema."""
    payload: dict[str, Any] = {
        "type": message_type,
        "timestamp": float(frame.timestamp),
        "sequence": int(frame.sequence if sequence is None else sequence),
        "jpegBase64": base64.b64encode(frame.jpeg_bytes).decode("ascii"),
        "width": int(frame.width),
        "height": int(frame.height),
        "originalWidth": int(frame.original_width),
        "originalHeight": int(frame.original_height),
        "phash": f"{frame.phash:016x}",
        "changed": bool(frame.changed),
        "changeScore": float(frame.change_score),
        "monitorIndex": int(frame.monitor_index),
    }
    if session_id is not None:
        payload["sessionId"] = session_id
    if request_id is not None:
        payload["requestId"] = request_id
    return payload


class DesktopAgentWSClient:
    """Resilient async WebSocket client for streaming Desktop Agent frames."""

    def __init__(
        self,
        *,
        ws_url: str = DEFAULT_WS_URL,
        token: str | None = None,
        session_id: str | None = None,
        engine: ScreenCaptureEngine | None = None,
        pipeline: FramePipeline | None = None,
        controller: DesktopController | None = None,
        max_frame_queue_size: int = 1,
        initial_reconnect_delay: float = 0.5,
        max_reconnect_delay: float = 10.0,
        connect_fn: Callable[..., Any] | None = None,
    ) -> None:
        if not ws_url or not isinstance(ws_url, str):
            raise ValueError("ws_url must be a non-empty string")
        if max_frame_queue_size < 1:
            raise ValueError(
                f"max_frame_queue_size must be >= 1, got {max_frame_queue_size}"
            )
        if initial_reconnect_delay <= 0:
            raise ValueError("initial_reconnect_delay must be > 0")
        if max_reconnect_delay < initial_reconnect_delay:
            raise ValueError("max_reconnect_delay must be >= initial_reconnect_delay")

        self._ws_url = ws_url.strip()
        resolved_token = token if token is not None else os.getenv(TOKEN_ENV_VAR, "")
        self._token = resolved_token.strip() or None
        self._session_id = session_id.strip() if isinstance(session_id, str) and session_id.strip() else None
        self._engine = engine
        self._pipeline = pipeline
        self._controller = controller
        self._max_frame_queue_size = int(max_frame_queue_size)
        self._initial_reconnect_delay = float(initial_reconnect_delay)
        self._max_reconnect_delay = float(max_reconnect_delay)
        self._connect_fn = connect_fn or websockets.connect

        self._lock = threading.Lock()
        self._frame_queue: deque[dict[str, Any]] = deque(
            maxlen=self._max_frame_queue_size
        )
        self._control_queue: deque[dict[str, Any]] = deque(maxlen=64)

        self._connected = False
        self._emergency_stopped = False
        self._frames_sent = 0
        self._frames_dropped_ws = 0
        self._reconnect_count = 0
        self._sequence = 0
        self._last_error: str | None = None

        self._stop_requested = False
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_stop_event: asyncio.Event | None = None
        self._async_wake_event: asyncio.Event | None = None

    def _next_sequence(self) -> int:
        with self._lock:
            self._sequence += 1
            return self._sequence

    def _build_headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {
            "Authorization": f"Bearer {self._token}",
            "X-Carvy-Token": self._token,
        }

    def _wake_sender(self) -> None:
        loop = self._loop
        wake = self._async_wake_event
        if loop is not None and wake is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(wake.set)
            except RuntimeError:
                pass

    def _build_status_message(self) -> dict[str, Any]:
        engine_status = self._engine.get_status() if self._engine is not None else None
        proc_stats = self._pipeline.get_stats() if self._pipeline is not None else None
        with self._lock:
            connected = self._connected
            emergency_stopped = self._emergency_stopped
            frames_dropped_ws = self._frames_dropped_ws
            reconnect_count = self._reconnect_count
            self._sequence += 1
            seq = self._sequence

        payload: dict[str, Any] = {
            "type": "desktop_agent_status",
            "timestamp": time.time(),
            "sequence": seq,
            "connected": connected,
            "capturing": (
                engine_status.state == CaptureState.RUNNING
                if engine_status is not None
                else False
            ),
            "paused": (
                engine_status.state == CaptureState.PAUSED
                if engine_status is not None
                else False
            ),
            "emergencyStopped": emergency_stopped,
            "observeOnly": (
                self._controller.observe_only
                if self._controller is not None
                else True
            ),
            "controlPaused": (
                self._controller.paused
                if self._controller is not None
                else False
            ),
            "state": engine_status.state.value if engine_status is not None else "unknown",
            "fps": engine_status.actual_fps if engine_status is not None else 0.0,
            "targetFps": engine_status.target_fps if engine_status is not None else 0.0,
            "resolution": (
                list(engine_status.resolution)
                if engine_status is not None and engine_status.resolution is not None
                else None
            ),
            "monitorIndex": engine_status.monitor_index if engine_status is not None else 0,
            "framesCaptured": engine_status.frames_captured if engine_status is not None else 0,
            "framesProcessed": proc_stats.frames_processed if proc_stats is not None else 0,
            "framesDroppedStale": proc_stats.frames_dropped_stale if proc_stats is not None else 0,
            "framesDroppedWs": frames_dropped_ws,
            "reconnectCount": reconnect_count,
        }
        if self._session_id is not None:
            payload["sessionId"] = self._session_id
        return payload

    def _build_simple_event(
        self,
        message_type: str,
        *,
        error: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": message_type,
            "timestamp": time.time(),
            "sequence": self._next_sequence(),
        }
        if self._session_id is not None:
            payload["sessionId"] = self._session_id
        if error is not None:
            payload["error"] = error
        if extra:
            payload.update(extra)
        return payload

    def enqueue_frame(
        self,
        frame: ProcessedFrame,
        *,
        message_type: str | None = None,
    ) -> None:
        """Queue a processed frame for WS delivery, dropping stale frames if full."""
        msg_type = message_type or ("screen_changed" if frame.changed else "screen_frame")
        payload = encode_processed_frame_message(
            frame,
            message_type=msg_type,
            session_id=self._session_id,
        )
        with self._lock:
            if len(self._frame_queue) >= self._max_frame_queue_size:
                self._frames_dropped_ws += 1
            self._frame_queue.append(payload)
        self._wake_sender()

    def enqueue_control(self, payload: dict[str, Any]) -> None:
        """Queue a control or status event for WS delivery."""
        with self._lock:
            self._control_queue.append(dict(payload))
        self._wake_sender()

    def notify_capture_started(self) -> None:
        """Queue ``screen_capture_started`` and status update."""
        self.enqueue_control(self._build_simple_event("screen_capture_started"))
        self.enqueue_control(self._build_status_message())

    def notify_capture_stopped(self) -> None:
        """Queue ``screen_capture_stopped`` and status update."""
        self.enqueue_control(self._build_simple_event("screen_capture_stopped"))
        self.enqueue_control(self._build_status_message())

    def get_stats(self) -> WSClientStats:
        """Return a thread-safe snapshot of client counters."""
        with self._lock:
            return WSClientStats(
                connected=self._connected,
                ws_url=self._ws_url,
                frames_sent=self._frames_sent,
                frames_dropped_ws=self._frames_dropped_ws,
                reconnect_count=self._reconnect_count,
                emergency_stopped=self._emergency_stopped,
                last_error=self._last_error,
            )

    def start(self) -> None:
        """Start the WebSocket client loop in a dedicated daemon thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_requested = False
            thread = threading.Thread(
                target=self._run_thread,
                name="carvy-desktop-ws-client",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the WebSocket client cleanly and wait for the background thread."""
        with self._lock:
            self._stop_requested = True
            thread = self._thread

        loop = self._loop
        stop_ev = self._async_stop_event
        wake_ev = self._async_wake_event
        if loop is not None and not loop.is_closed():
            if stop_ev is not None:
                try:
                    loop.call_soon_threadsafe(stop_ev.set)
                except RuntimeError:
                    pass
            if wake_ev is not None:
                try:
                    loop.call_soon_threadsafe(wake_ev.set)
                except RuntimeError:
                    pass

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=timeout)

        with self._lock:
            if thread is None or not thread.is_alive():
                self._thread = None
            self._connected = False

    def close(self, timeout: float = 5.0) -> None:
        """Alias for :meth:`stop`."""
        self.stop(timeout=timeout)

    def _run_thread(self) -> None:
        try:
            asyncio.run(self.run_async())
        except Exception:
            logger.exception("Unhandled error in DesktopAgentWSClient thread.")

    async def run_async(self) -> None:
        """Connect, send/receive messages, and reconnect until stopped."""
        loop = asyncio.get_running_loop()
        stop_event = asyncio.Event()
        wake_event = asyncio.Event()
        with self._lock:
            self._loop = loop
            self._async_stop_event = stop_event
            self._async_wake_event = wake_event
            already_stopped = self._stop_requested

        if already_stopped:
            stop_event.set()

        delay = self._initial_reconnect_delay
        try:
            while not stop_event.is_set():
                headers = self._build_headers()
                connect_kwargs: dict[str, Any] = {}
                if headers:
                    connect_kwargs["additional_headers"] = headers

                try:
                    async with self._connect_fn(
                        self._ws_url, **connect_kwargs
                    ) as websocket:
                        with self._lock:
                            self._connected = True
                            self._last_error = None
                        delay = self._initial_reconnect_delay
                        self.enqueue_control(self._build_status_message())
                        if (
                            self._engine is not None
                            and self._engine.get_status().state == CaptureState.RUNNING
                        ):
                            self.enqueue_control(
                                self._build_simple_event("screen_capture_started")
                            )

                        await self._serve_connection(
                            websocket, stop_event, wake_event
                        )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    with self._lock:
                        self._connected = False
                        self._last_error = str(exc) or exc.__class__.__name__
                    if stop_event.is_set():
                        break
                    logger.warning(
                        "DesktopAgentWSClient connection error (%s); "
                        "reconnecting in %.2fs.",
                        exc,
                        delay,
                    )
                finally:
                    with self._lock:
                        self._connected = False

                if stop_event.is_set():
                    break

                with self._lock:
                    self._reconnect_count += 1
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    pass
                delay = min(self._max_reconnect_delay, delay * 2.0)
        finally:
            with self._lock:
                self._connected = False
                self._loop = None
                self._async_stop_event = None
                self._async_wake_event = None

    async def _serve_connection(
        self,
        websocket: Any,
        stop_event: asyncio.Event,
        wake_event: asyncio.Event,
    ) -> None:
        sender = asyncio.create_task(
            self._send_loop(websocket, stop_event, wake_event)
        )
        receiver = asyncio.create_task(
            self._receive_loop(websocket, stop_event)
        )
        done, pending = await asyncio.wait(
            {sender, receiver},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, asyncio.CancelledError):
                raise exc

    def _pop_next_outbound(self) -> tuple[dict[str, Any] | None, bool]:
        with self._lock:
            if self._control_queue:
                return self._control_queue.popleft(), False
            if self._frame_queue:
                return self._frame_queue.popleft(), True
            return None, False

    async def _send_loop(
        self,
        websocket: Any,
        stop_event: asyncio.Event,
        wake_event: asyncio.Event,
    ) -> None:
        while not stop_event.is_set():
            payload, is_frame = self._pop_next_outbound()
            if payload is None:
                wake_event.clear()
                payload, is_frame = self._pop_next_outbound()
                if payload is None:
                    stop_task = asyncio.create_task(stop_event.wait())
                    wake_task = asyncio.create_task(wake_event.wait())
                    done, pending = await asyncio.wait(
                        {stop_task, wake_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
                    continue

            await websocket.send(json.dumps(payload))
            if is_frame:
                with self._lock:
                    self._frames_sent += 1

    async def _receive_loop(
        self,
        websocket: Any,
        stop_event: asyncio.Event,
    ) -> None:
        while not stop_event.is_set():
            raw = await websocket.recv()
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            try:
                message = json.loads(raw)
            except ValueError:
                logger.warning("Ignoring non-JSON message from backend.")
                continue
            if not isinstance(message, dict):
                continue
            self._handle_incoming_message(message)

    def _handle_incoming_message(self, message: dict[str, Any]) -> None:
        msg_type = str(message.get("type") or "").strip().lower()
        request_id = message.get("requestId")
        req_id_str = str(request_id) if request_id is not None else None

        if msg_type == "emergency_stop":
            with self._lock:
                self._emergency_stopped = True
                self._frame_queue.clear()
            if self._controller is not None:
                self._controller.emergency_stop()
            if self._engine is not None:
                self._engine.pause()
            self.enqueue_control(
                self._build_simple_event(
                    "emergency_stop",
                    extra={"acknowledged": True, "requestId": req_id_str}
                    if req_id_str is not None
                    else {"acknowledged": True},
                )
            )
            self.enqueue_control(self._build_status_message())
            return

        if msg_type == "screen_observation_request":
            processed: ProcessedFrame | None = None
            if self._pipeline is not None:
                processed = self._pipeline.process_latest(force=True)
                if processed is None:
                    processed = self._pipeline.get_latest_processed()
            if processed is not None:
                self.enqueue_control(
                    encode_processed_frame_message(
                        processed,
                        message_type="screen_observation_result",
                        session_id=self._session_id,
                        request_id=req_id_str,
                    )
                )
            else:
                self.enqueue_control(
                    self._build_simple_event(
                        "screen_observation_result",
                        error="no_frame_available",
                        extra=(
                            {"requestId": req_id_str}
                            if req_id_str is not None
                            else None
                        ),
                    )
                )
            return

        if msg_type in {"screen_capture_started", "start_capture", "resume_capture", "resume"}:
            with self._lock:
                self._emergency_stopped = False
            if self._controller is not None:
                if msg_type == "resume_capture" or msg_type == "resume":
                    self._controller.resume()
            if self._engine is not None:
                state = self._engine.get_status().state
                if state == CaptureState.PAUSED:
                    self._engine.resume()
                elif state == CaptureState.STOPPED:
                    self._engine.start()
            self.notify_capture_started()
            return

        if msg_type in {"screen_capture_stopped", "stop_capture", "stop"}:
            if self._controller is not None:
                self._controller.pause()
            if self._engine is not None:
                self._engine.stop()
            self.notify_capture_stopped()
            return

        if msg_type in {"pause_capture", "pause"}:
            if self._controller is not None:
                self._controller.pause()
            if self._engine is not None:
                self._engine.pause()
            self.enqueue_control(self._build_status_message())
            return

        if msg_type in {"desktop_agent_status", "status", "get_status"}:
            self.enqueue_control(self._build_status_message())
            return

        if msg_type == "desktop_action_request":
            if self._controller is None:
                self.enqueue_control(
                    self._build_simple_event(
                        "desktop_action_result",
                        error="desktop_controller_not_configured",
                        extra=(
                            {"requestId": req_id_str}
                            if req_id_str is not None
                            else None
                        ),
                    )
                )
                return

            action = str(message.get("action") or "")
            raw_params = message.get("params")
            params = dict(raw_params) if isinstance(raw_params, dict) else {}
            confirmed = bool(message.get("confirmed", False))
            result = self._controller.execute(
                DesktopActionRequest(
                    action=action,
                    params=params,
                    request_id=req_id_str,
                    confirmed=confirmed,
                )
            )
            payload = result.to_protocol_dict(session_id=self._session_id)
            payload["sequence"] = self._next_sequence()
            self.enqueue_control(payload)
            return

        logger.debug("Ignoring unhandled backend message type: %s", msg_type)

    def __enter__(self) -> "DesktopAgentWSClient":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.stop()
        return False
