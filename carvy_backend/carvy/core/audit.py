"""Append-only JSONL audit log for security-relevant actions."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AUDIT_LOG = BACKEND_ROOT / "audit.log"
_SENSITIVE_KEYS = {"token", "authorization", "password", "secret", "api_key"}
_lock = threading.Lock()


def audit_log_path() -> Path:
    configured = os.getenv("CARVY_AUDIT_LOG", "").strip()
    if configured:
        return Path(configured).expanduser()
    return DEFAULT_AUDIT_LOG


def record(event: str, **fields: Any) -> None:
    """Write one audit record. Never raises into a request path."""
    if not event:
        return

    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
    }
    for key, value in fields.items():
        if key.lower() in _SENSITIVE_KEYS:
            entry[key] = "[redacted]"
        else:
            entry[key] = value

    path = audit_log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, default=str)
        with _lock:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass
