"""Consistent WebSocket event payload builders.

Keeping the wire contract in one place prevents the frontend and backend from
drifting apart as the assistant grows.
"""

from __future__ import annotations

import time
from typing import Any

# Client -> server message types.
CLIENT_TEXT = "text"
CLIENT_AUDIO = "audio"
CLIENT_SETTINGS = "settings"
CLIENT_CLEAR = "clear"
CLIENT_PREVIEW_CONTEXT = "preview_context"
CLIENT_APPROVAL_RESPONSE = "approval_response"

# Server -> client message types.
SERVER_STATUS = "status"
SERVER_TOKEN = "token"
SERVER_DONE = "done"
SERVER_ERROR = "error"
SERVER_TRANSCRIPT = "transcript"
SERVER_AUDIO = "audio"
SERVER_SETTINGS = "settings"
SERVER_EXTENSION_STATUS = "extension_status"
SERVER_CONTEXT_PREVIEW = "context_preview"
SERVER_HISTORY_CLEARED = "history_cleared"
SERVER_HISTORY_SNAPSHOT = "history_snapshot"
SERVER_APPROVAL_REQUEST = "approval_request"
SERVER_PROVIDER_STATUS = "provider_status"
SERVER_MISSION_SNAPSHOT = "mission_snapshot"
SERVER_MISSION_EVENT = "mission_event"
SERVER_BRAIN_SNAPSHOT = "brain_snapshot"
SERVER_BRAIN_EVENT = "brain_event"

# Desktop agent / screen stream protocol message types (Phase 4).
SCREEN_CAPTURE_STARTED = "screen_capture_started"
SCREEN_CAPTURE_STOPPED = "screen_capture_stopped"
SCREEN_FRAME = "screen_frame"
SCREEN_CHANGED = "screen_changed"
SCREEN_OBSERVATION_REQUEST = "screen_observation_request"
SCREEN_OBSERVATION_RESULT = "screen_observation_result"
DESKTOP_ACTION_REQUEST = "desktop_action_request"
DESKTOP_ACTION_RESULT = "desktop_action_result"
DESKTOP_AGENT_STATUS = "desktop_agent_status"
EMERGENCY_STOP = "emergency_stop"

STATUS_IDLE = "idle"
STATUS_LISTENING = "listening"
STATUS_THINKING = "thinking"
STATUS_SPEAKING = "speaking"


def status(value: str) -> dict[str, Any]:
    return {"type": SERVER_STATUS, "status": value}


def token(content: str) -> dict[str, Any]:
    return {"type": SERVER_TOKEN, "content": content}


def done(text: str) -> dict[str, Any]:
    return {"type": SERVER_DONE, "text": text}


def error(message: str) -> dict[str, Any]:
    return {"type": SERVER_ERROR, "message": message}


def transcript(text: str) -> dict[str, Any]:
    return {"type": SERVER_TRANSCRIPT, "text": text}


def audio(data: str, mime_type: str = "audio/mp3") -> dict[str, Any]:
    return {"type": SERVER_AUDIO, "data": data, "mimeType": mime_type}


def settings(
    permissions: dict[str, Any],
    session_id: str | None = None,
    *,
    runtime: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": SERVER_SETTINGS,
        "permissions": permissions,
    }
    if session_id:
        payload["sessionId"] = session_id
    if runtime is not None:
        payload["runtime"] = runtime
    return payload


def provider_status(
    provider: str,
    model: str,
    *,
    fallback: bool = False,
    reason: str = "",
) -> dict[str, Any]:
    return {
        "type": SERVER_PROVIDER_STATUS,
        "provider": provider,
        "model": model,
        "fallback": bool(fallback),
        "reason": reason,
    }


def extension_status(connected: bool) -> dict[str, Any]:
    return {"type": SERVER_EXTENSION_STATUS, "connected": connected}


def context_preview(context: dict[str, Any] | None) -> dict[str, Any]:
    return {"type": SERVER_CONTEXT_PREVIEW, "context": context}


def history_cleared() -> dict[str, Any]:
    return {"type": SERVER_HISTORY_CLEARED}


def approval_request(
    request_id: str,
    tool: str,
    argument_keys: list[str] | None = None,
    *,
    source: str = "local",
    reason: str = "",
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": SERVER_APPROVAL_REQUEST,
        "requestId": request_id,
        "tool": tool,
        "argumentKeys": list(argument_keys or []),
        "source": source,
        "reason": reason,
    }
    if arguments is not None:
        payload["arguments"] = arguments
    return payload


def history_snapshot(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": SERVER_HISTORY_SNAPSHOT, "messages": messages}


def mission_snapshot(missions: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": SERVER_MISSION_SNAPSHOT, "missions": missions}


def mission_event(
    mission: dict[str, Any],
    change: str,
    step_index: int | None = None,
) -> dict[str, Any]:
    return {
        "type": SERVER_MISSION_EVENT,
        "mission": mission,
        "change": change,
        "stepIndex": step_index,
    }


def brain_snapshot(signals: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": SERVER_BRAIN_SNAPSHOT, "signals": signals}


def brain_event(
    signal: dict[str, Any],
) -> dict[str, Any]:
    return {"type": SERVER_BRAIN_EVENT, "signal": signal}


def _desktop_envelope(
    msg_type: str,
    *,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": msg_type,
        "timestamp": time.time() if timestamp is None else timestamp,
        "sequence": int(sequence),
    }
    if session_id is not None:
        payload["sessionId"] = session_id
    if error is not None:
        payload["error"] = error
    return payload


def screen_capture_started(
    *,
    fps: float | None = None,
    width: int | None = None,
    height: int | None = None,
    monitor_index: int = 0,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        SCREEN_CAPTURE_STARTED,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["monitorIndex"] = int(monitor_index)
    if fps is not None:
        payload["fps"] = float(fps)
    if width is not None:
        payload["width"] = int(width)
    if height is not None:
        payload["height"] = int(height)
    return payload


def screen_capture_stopped(
    *,
    reason: str = "",
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        SCREEN_CAPTURE_STOPPED,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    if reason:
        payload["reason"] = reason
    return payload


def _build_frame_payload(
    msg_type: str,
    *,
    jpeg_base64: str,
    width: int,
    height: int,
    original_width: int,
    original_height: int,
    phash: str | int,
    changed: bool,
    change_score: float,
    monitor_index: int = 0,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        msg_type,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload.update(
        {
            "jpegBase64": jpeg_base64,
            "width": int(width),
            "height": int(height),
            "originalWidth": int(original_width),
            "originalHeight": int(original_height),
            "phash": phash,
            "changed": bool(changed),
            "changeScore": float(change_score),
            "monitorIndex": int(monitor_index),
        }
    )
    return payload


def screen_frame(
    *,
    jpeg_base64: str,
    width: int,
    height: int,
    original_width: int,
    original_height: int,
    phash: str | int,
    changed: bool,
    change_score: float,
    monitor_index: int = 0,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _build_frame_payload(
        SCREEN_FRAME,
        jpeg_base64=jpeg_base64,
        width=width,
        height=height,
        original_width=original_width,
        original_height=original_height,
        phash=phash,
        changed=changed,
        change_score=change_score,
        monitor_index=monitor_index,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )


def screen_changed(
    *,
    jpeg_base64: str,
    width: int,
    height: int,
    original_width: int,
    original_height: int,
    phash: str | int,
    changed: bool = True,
    change_score: float = 0.0,
    monitor_index: int = 0,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _build_frame_payload(
        SCREEN_CHANGED,
        jpeg_base64=jpeg_base64,
        width=width,
        height=height,
        original_width=original_width,
        original_height=original_height,
        phash=phash,
        changed=changed,
        change_score=change_score,
        monitor_index=monitor_index,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )


def screen_observation_request(
    *,
    request_id: str,
    reason: str = "",
    force: bool = True,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        SCREEN_OBSERVATION_REQUEST,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["requestId"] = request_id
    payload["force"] = bool(force)
    if reason:
        payload["reason"] = reason
    return payload


def screen_observation_result(
    *,
    request_id: str,
    observation: dict[str, Any] | None = None,
    frame: dict[str, Any] | None = None,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        SCREEN_OBSERVATION_RESULT,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["requestId"] = request_id
    if observation is not None:
        payload["observation"] = observation
    if frame is not None:
        payload["frame"] = frame
    return payload


def desktop_action_request(
    *,
    request_id: str,
    action: str,
    params: dict[str, Any] | None = None,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        DESKTOP_ACTION_REQUEST,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["requestId"] = request_id
    payload["action"] = action
    payload["params"] = dict(params or {})
    return payload


def desktop_action_result(
    *,
    request_id: str,
    ok: bool,
    result: Any = None,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        DESKTOP_ACTION_RESULT,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["requestId"] = request_id
    payload["ok"] = bool(ok)
    if result is not None:
        payload["result"] = result
    return payload


def desktop_agent_status(
    connected: bool = False,
    *,
    capturing: bool = False,
    paused: bool = False,
    fps: float = 0.0,
    resolution: dict[str, int] | None = None,
    emergency_stopped: bool = False,
    frames_received: int = 0,
    frames_dropped: int = 0,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        DESKTOP_AGENT_STATUS,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload.update(
        {
            "connected": bool(connected),
            "capturing": bool(capturing),
            "paused": bool(paused),
            "fps": float(fps),
            "resolution": resolution,
            "emergencyStopped": bool(emergency_stopped),
            "framesReceived": int(frames_received),
            "framesDropped": int(frames_dropped),
        }
    )
    return payload


def emergency_stop(
    *,
    reason: str = "",
    active: bool = True,
    timestamp: float | str | None = None,
    sequence: int = 0,
    session_id: str | None = None,
    error: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = _desktop_envelope(
        EMERGENCY_STOP,
        timestamp=timestamp,
        sequence=sequence,
        session_id=session_id,
        error=error,
    )
    payload["active"] = bool(active)
    if reason:
        payload["reason"] = reason
    return payload
