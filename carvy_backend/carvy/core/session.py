"""Per-connection session state."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field

from .conversation import Conversation


@dataclass
class SessionState:
    conversation: Conversation = field(default_factory=Conversation)
    session_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def clear(self) -> None:
        self.conversation.clear()
