"""Consistent WebSocket event payload builders.

Keeping the wire contract in one place prevents the frontend and backend from
drifting apart as the assistant grows.
"""

from __future__ import annotations

from typing import Any

# Client -> server message types.
CLIENT_TEXT = "text"
CLIENT_AUDIO = "audio"
CLIENT_SETTINGS = "settings"
CLIENT_CLEAR = "clear"
CLIENT_PREVIEW_CONTEXT = "preview_context"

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
SERVER_MISSION_SNAPSHOT = "mission_snapshot"
SERVER_MISSION_EVENT = "mission_event"
SERVER_BRAIN_SNAPSHOT = "brain_snapshot"
SERVER_BRAIN_EVENT = "brain_event"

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


def settings(permissions: dict[str, Any]) -> dict[str, Any]:
    return {"type": SERVER_SETTINGS, "permissions": permissions}


def extension_status(connected: bool) -> dict[str, Any]:
    return {"type": SERVER_EXTENSION_STATUS, "connected": connected}


def context_preview(context: dict[str, Any] | None) -> dict[str, Any]:
    return {"type": SERVER_CONTEXT_PREVIEW, "context": context}


def history_cleared() -> dict[str, Any]:
    return {"type": SERVER_HISTORY_CLEARED}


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
