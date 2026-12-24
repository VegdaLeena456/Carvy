"""Bridge between the Carvy backend and the local Desktop Agent.

The Desktop Agent connects over WebSocket (``/desktop-agent``), streams
in-memory screen capture frames and status events, and accepts observation,
capture control, and emergency-stop commands from the backend.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from carvy.core import events


@dataclass(frozen=True, slots=True)
class CachedFrame:
    """In-memory latest frame metadata plus decoded JPEG bytes."""

    jpeg_bytes: bytes
    jpeg_base64: str
    width: int
    height: int
    original_width: int
    original_height: int
    phash: str | int
    changed: bool
    change_score: float
    monitor_index: int
    sequence: int
    timestamp: float | str
    session_id: str | None = None
    event_type: str = events.SCREEN_FRAME

    def to_preview_payload(self) -> dict[str, Any]:
        builder = (
            events.screen_changed
            if self.event_type == events.SCREEN_CHANGED
            else events.screen_frame
        )
        return builder(
            jpeg_base64=self.jpeg_base64,
            width=self.width,
            height=self.height,
            original_width=self.original_width,
            original_height=self.original_height,
            phash=self.phash,
            changed=self.changed,
            change_score=self.change_score,
            monitor_index=self.monitor_index,
            timestamp=self.timestamp,
            sequence=self.sequence,
            session_id=self.session_id,
        )


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_resolution(value: Any) -> dict[str, int] | None:
    """Normalize ``[width, height]`` or ``{"width": w, "height": h}``."""
    if isinstance(value, dict):
        w = _safe_int(value.get("width"))
        h = _safe_int(value.get("height"))
        if w > 0 and h > 0:
            return {"width": w, "height": h}
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        w = _safe_int(value[0])
        h = _safe_int(value[1])
        if w > 0 and h > 0:
            return {"width": w, "height": h}
        return None
    return None


class DesktopAgentManager:
    """Manages the active Desktop Agent WebSocket, newest-only frame cache,
    non-blocking subscriber fan-out, and command/observation dispatch."""

    def __init__(self, *, frame_cache_size: int = 1) -> None:
        self._ws: Any = None
        self._send_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._frame_cache: deque[CachedFrame] = deque(
            maxlen=max(1, int(frame_cache_size))
        )
        self._frame_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

        self.capturing: bool = False
        self.paused: bool = False
        self.fps: float = 0.0
        self.resolution: dict[str, int] | None = None
        self.emergency_stopped: bool = False
        self.frames_received: int = 0
        self.frames_dropped: int = 0
        self.last_sequence: int = 0
        self.session_id: str | None = None
        self.last_error: str | None = None

        self.on_status_change: Callable[[dict[str, Any]], None] | None = None
        self.on_frame_preview: Callable[[dict[str, Any]], None] | None = None

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def latest_frame(self) -> CachedFrame | None:
        if not self._frame_cache:
            return None
        return self._frame_cache[-1]

    def status(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "capturing": self.capturing,
            "paused": self.paused,
            "fps": self.fps,
            "resolution": dict(self.resolution) if self.resolution else None,
            "emergencyStopped": self.emergency_stopped,
            "framesReceived": self.frames_received,
            "framesDropped": self.frames_dropped,
            "lastSequence": self.last_sequence,
            "sessionId": self.session_id,
            "lastError": self.last_error,
        }

    def status_event(self) -> dict[str, Any]:
        return events.desktop_agent_status(
            connected=self.connected,
            capturing=self.capturing,
            paused=self.paused,
            fps=self.fps,
            resolution=dict(self.resolution) if self.resolution else None,
            emergency_stopped=self.emergency_stopped,
            frames_received=self.frames_received,
            frames_dropped=self.frames_dropped,
            sequence=self.last_sequence,
            session_id=self.session_id,
            error=self.last_error,
        )

    def subscribe_frames(self, *, maxsize: int = 1) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(
            maxsize=max(1, int(maxsize))
        )
        self._frame_subscribers.add(queue)
        return queue

    def unsubscribe_frames(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._frame_subscribers.discard(queue)

    def _notify_status(self) -> None:
        cb = self.on_status_change
        if callable(cb):
            try:
                cb(self.status_event())
            except Exception:
                pass

    def _publish_frame_preview(self, payload: dict[str, Any]) -> None:
        for queue in list(self._frame_subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                    self.frames_dropped += 1
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                self.frames_dropped += 1

        cb = self.on_frame_preview
        if callable(cb):
            try:
                cb(payload)
            except Exception:
                pass

    def _store_frame(self, frame: CachedFrame) -> None:
        if (
            self._frame_cache.maxlen is not None
            and len(self._frame_cache) >= self._frame_cache.maxlen
        ):
            # Newest-only cache evicts the unread stale frame.
            self.frames_dropped += 1
        self._frame_cache.append(frame)
        self.frames_received += 1
        self.last_sequence = frame.sequence
        if frame.original_width > 0 and frame.original_height > 0:
            self.resolution = {
                "width": frame.original_width,
                "height": frame.original_height,
            }
        elif frame.width > 0 and frame.height > 0:
            self.resolution = {"width": frame.width, "height": frame.height}
        self._publish_frame_preview(frame.to_preview_payload())

    def _fail_pending(self, reason: str) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(RuntimeError(reason))
        self._pending.clear()

    async def handle_connection(self, ws: Any) -> None:
        if self._ws is not None and self._ws is not ws:
            try:
                await self._ws.close(code=1001, reason="Replaced by new Desktop Agent")
            except Exception:
                pass

        self._ws = ws
        self.last_error = None
        self._notify_status()
        try:
            while True:
                raw_msg = await ws.receive()
                msg_kind = raw_msg.get("type")
                if msg_kind == "websocket.disconnect":
                    break

                text = raw_msg.get("text")
                if text is not None:
                    try:
                        message = json.loads(text)
                    except Exception:
                        continue
                    if isinstance(message, dict):
                        self._handle_json_message(message)
                    continue

                raw_bytes = raw_msg.get("bytes")
                if raw_bytes is not None:
                    self._handle_binary_message(raw_bytes)
        except Exception:
            pass
        finally:
            if self._ws is ws:
                self._ws = None
                self.capturing = False
                self._fail_pending("Desktop Agent disconnected.")
                self._notify_status()

    def _handle_binary_message(self, raw_bytes: bytes) -> None:
        if not raw_bytes:
            return
        meta: dict[str, Any] = {}
        jpeg_bytes = raw_bytes

        # Optional `JSON\n<jpeg_bytes>` framing for binary WS transport.
        if raw_bytes.startswith(b"{") and b"\n" in raw_bytes:
            header_bytes, rest = raw_bytes.split(b"\n", 1)
            try:
                parsed = json.loads(header_bytes.decode("utf-8"))
                if isinstance(parsed, dict):
                    meta = parsed
                    jpeg_bytes = rest
            except Exception:
                pass

        b64 = base64.b64encode(jpeg_bytes).decode("ascii")
        frame = CachedFrame(
            jpeg_bytes=jpeg_bytes,
            jpeg_base64=b64,
            width=_safe_int(meta.get("width")),
            height=_safe_int(meta.get("height")),
            original_width=_safe_int(meta.get("originalWidth")),
            original_height=_safe_int(meta.get("originalHeight")),
            phash=meta.get("phash", ""),
            changed=bool(meta.get("changed", True)),
            change_score=_safe_float(meta.get("changeScore")),
            monitor_index=_safe_int(meta.get("monitorIndex")),
            sequence=_safe_int(meta.get("sequence"), self.last_sequence + 1),
            timestamp=meta.get("timestamp", time.time()),
            session_id=meta.get("sessionId") or self.session_id,
            event_type=str(meta.get("type") or events.SCREEN_FRAME),
        )
        self._store_frame(frame)

    def _handle_json_message(self, message: dict[str, Any]) -> None:
        msg_type = message.get("type")
        if "sequence" in message:
            self.last_sequence = _safe_int(message.get("sequence"), self.last_sequence)
        if message.get("sessionId"):
            self.session_id = str(message.get("sessionId"))
        if message.get("error") is not None:
            self.last_error = str(message.get("error"))

        if msg_type == events.SCREEN_CAPTURE_STARTED:
            self.capturing = True
            self.paused = False
            self.emergency_stopped = False
            if message.get("fps") is not None:
                self.fps = _safe_float(message.get("fps"), self.fps)
            w = _safe_int(message.get("width"))
            h = _safe_int(message.get("height"))
            if w > 0 and h > 0:
                self.resolution = {"width": w, "height": h}
            self._notify_status()
            return

        if msg_type == events.SCREEN_CAPTURE_STOPPED:
            self.capturing = False
            self._notify_status()
            return

        if msg_type in (events.SCREEN_FRAME, events.SCREEN_CHANGED):
            jpeg_b64 = str(message.get("jpegBase64") or "")
            jpeg_bytes = b""
            if jpeg_b64:
                try:
                    jpeg_bytes = base64.b64decode(jpeg_b64, validate=False)
                except (binascii.Error, ValueError):
                    jpeg_bytes = b""
            frame = CachedFrame(
                jpeg_bytes=jpeg_bytes,
                jpeg_base64=jpeg_b64,
                width=_safe_int(message.get("width")),
                height=_safe_int(message.get("height")),
                original_width=_safe_int(message.get("originalWidth")),
                original_height=_safe_int(message.get("originalHeight")),
                phash=message.get("phash", ""),
                changed=bool(
                    message.get("changed", msg_type == events.SCREEN_CHANGED)
                ),
                change_score=_safe_float(message.get("changeScore")),
                monitor_index=_safe_int(message.get("monitorIndex")),
                sequence=_safe_int(message.get("sequence")),
                timestamp=message.get("timestamp", time.time()),
                session_id=message.get("sessionId") or self.session_id,
                event_type=str(msg_type),
            )
            self._store_frame(frame)
            return

        if msg_type in (
            events.SCREEN_OBSERVATION_RESULT,
            events.DESKTOP_ACTION_RESULT,
        ):
            self._resolve_pending(message)
            return

        if msg_type == events.DESKTOP_AGENT_STATUS:
            if "capturing" in message:
                self.capturing = bool(message.get("capturing"))
            if "paused" in message:
                self.paused = bool(message.get("paused"))
            if message.get("fps") is not None:
                self.fps = _safe_float(message.get("fps"), self.fps)
            if "resolution" in message:
                normalized_res = _normalize_resolution(message.get("resolution"))
                if normalized_res is not None:
                    self.resolution = normalized_res
            if "emergencyStopped" in message:
                self.emergency_stopped = bool(message.get("emergencyStopped"))
            self._notify_status()
            return

        if msg_type == events.EMERGENCY_STOP:
            self.emergency_stopped = bool(message.get("active", True))
            if self.emergency_stopped:
                self.capturing = False
                self.paused = True
                self._fail_pending("Emergency stop active.")
            self._notify_status()
            return

    def _resolve_pending(self, message: dict[str, Any]) -> None:
        request_id = str(message.get("requestId") or "")
        future = self._pending.get(request_id) if request_id else None
        if future is None and not request_id and self._pending:
            # Fallback to oldest pending request if agent omitted requestId.
            first_key = next(iter(self._pending))
            future = self._pending.get(first_key)
        if future is None or future.done():
            return
        if message.get("error"):
            future.set_exception(RuntimeError(str(message.get("error"))))
        else:
            future.set_result(message)

    async def send_command(
        self,
        msg_type: str,
        payload: dict[str, Any] | None = None,
        *,
        request_id: str | None = None,
        expect_reply: bool = False,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        ws = self._ws
        if ws is None:
            raise RuntimeError("Desktop Agent is not connected.")

        outbound = dict(payload or {})
        outbound.setdefault("type", msg_type)
        outbound.setdefault("timestamp", time.time())
        outbound.setdefault("sequence", self.last_sequence)

        if not expect_reply:
            if request_id:
                outbound.setdefault("requestId", request_id)
            async with self._send_lock:
                await ws.send_json(outbound)
            return outbound

        req_id = request_id or uuid.uuid4().hex
        outbound["requestId"] = req_id
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending[req_id] = future
        try:
            async with self._send_lock:
                await ws.send_json(outbound)
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(req_id, None)

    async def request_observation(
        self,
        *,
        session_id: str | None = None,
        reason: str = "",
        force: bool = True,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        if self.emergency_stopped:
            raise RuntimeError("Desktop Agent is in emergency_stop state.")
        req_id = uuid.uuid4().hex
        payload = events.screen_observation_request(
            request_id=req_id,
            reason=reason,
            force=force,
            sequence=self.last_sequence,
            session_id=session_id or self.session_id,
        )
        return await self.send_command(
            events.SCREEN_OBSERVATION_REQUEST,
            payload,
            request_id=req_id,
            expect_reply=True,
            timeout=timeout,
        )

    async def send_action(
        self,
        action: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if not self.connected:
            raise RuntimeError("Desktop Agent is not connected.")
        if self.emergency_stopped:
            raise RuntimeError("Desktop Agent is in emergency_stop state.")
        if self.paused:
            raise RuntimeError("Desktop Agent is paused.")
        req_id = uuid.uuid4().hex
        payload = events.desktop_action_request(
            request_id=req_id,
            action=action,
            params=params or {},
            sequence=self.last_sequence,
            session_id=session_id or self.session_id,
        )
        return await self.send_command(
            events.DESKTOP_ACTION_REQUEST,
            payload,
            request_id=req_id,
            expect_reply=True,
            timeout=timeout,
        )

    async def pause(
        self,
        *,
        reason: str = "Paused by user",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        self.paused = True
        self._fail_pending(reason or "Desktop Agent paused.")
        if self._ws is not None:
            try:
                await self.send_command(
                    "pause",
                    {
                        "type": "pause",
                        "reason": reason,
                        "sessionId": session_id or self.session_id,
                    },
                    expect_reply=False,
                )
            except Exception:
                pass
        self._notify_status()
        return self.status_event()

    async def resume(
        self,
        *,
        reason: str = "Resumed by user",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if self.emergency_stopped:
            raise RuntimeError(
                "Cannot resume while emergency_stop is active."
            )
        self.paused = False
        if self._ws is not None:
            try:
                await self.send_command(
                    "resume",
                    {
                        "type": "resume",
                        "reason": reason,
                        "sessionId": session_id or self.session_id,
                    },
                    expect_reply=False,
                )
            except Exception:
                pass
        self._notify_status()
        return self.status_event()

    async def emergency_stop(
        self,
        *,
        reason: str = "Emergency stop triggered",
        session_id: str | None = None,
    ) -> dict[str, Any]:
        self.emergency_stopped = True
        self.capturing = False
        self.paused = True
        self._fail_pending(reason)
        payload = events.emergency_stop(
            reason=reason,
            active=True,
            sequence=self.last_sequence,
            session_id=session_id or self.session_id,
        )
        if self._ws is not None:
            try:
                async with self._send_lock:
                    await self._ws.send_json(payload)
            except Exception:
                pass
        self._notify_status()
        return self.status_event()

    async def close(self) -> None:
        ws = self._ws
        self._ws = None
        self.capturing = False
        self._fail_pending("Backend shutting down.")
        if ws is not None:
            try:
                await ws.close(code=1001, reason="Server shutdown")
            except Exception:
                pass


desktop_agent_manager = DesktopAgentManager()
