"""Per-session conversation state shared by reconnecting clients."""

from __future__ import annotations

import asyncio
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .conversation import Conversation

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def normalize_session_id(value: Any) -> str:
    """Return a safe client-supplied session id, or an empty string."""
    cleaned = str(value or "").strip()
    return cleaned if SESSION_ID_RE.fullmatch(cleaned) else ""


@dataclass
class SessionState:
    conversation: Conversation = field(default_factory=Conversation)
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    last_used_at: float = field(default_factory=time.time)
    busy: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    subscribers: set[asyncio.Queue] = field(default_factory=set, repr=False)

    def touch(self) -> None:
        self.last_used_at = time.time()

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self.subscribers.discard(queue)

    def publish(self, payload: dict[str, Any], *, exclude: asyncio.Queue | None = None) -> None:
        """Queue a session event for every other connected client."""
        for queue in list(self.subscribers):
            if queue is exclude:
                continue
            try:
                queue.put_nowait(payload)
            except Exception:
                continue

    def clear(self) -> None:
        self.conversation.clear()


class SessionRegistry:
    """Bounded in-memory registry of resumable sessions."""

    def __init__(self, max_sessions: int = 64, ttl_seconds: float = 86400.0) -> None:
        self.max_sessions = max(1, int(max_sessions))
        self.ttl_seconds = max(60.0, float(ttl_seconds))
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionState] = {}

    def get_or_create(self, session_id: Any = None, *, max_messages: int = 12) -> SessionState:
        requested = normalize_session_id(session_id)
        now = time.time()
        with self._lock:
            self._prune(now)
            if requested:
                existing = self._sessions.get(requested)
                if existing is not None:
                    existing.touch()
                    return existing
                session_id_value = requested
            else:
                session_id_value = uuid.uuid4().hex
                while session_id_value in self._sessions:
                    session_id_value = uuid.uuid4().hex

            if len(self._sessions) >= self.max_sessions:
                self._evict_one()

            session = SessionState(
                conversation=Conversation(max_messages=max_messages),
                session_id=session_id_value,
            )
            self._sessions[session_id_value] = session
            return session

    def _prune(self, now: float) -> None:
        expired = [
            sid
            for sid, session in self._sessions.items()
            if not session.busy and now - session.last_used_at > self.ttl_seconds
        ]
        for sid in expired:
            self._sessions.pop(sid, None)

    def _evict_one(self) -> None:
        if not self._sessions:
            return
        idle = [
            (session.last_used_at, sid)
            for sid, session in self._sessions.items()
            if not session.busy
        ]
        candidates = idle or [
            (session.last_used_at, sid) for sid, session in self._sessions.items()
        ]
        _, oldest_id = min(candidates)
        self._sessions.pop(oldest_id, None)

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()


session_registry = SessionRegistry()
