"""Transient screen observation wrapper for the Agent Brain.

Bridges ``DesktopAgentManager`` (in-memory frame cache and on-demand capture)
into the existing LLM provider path without persisting raw base64 image data
into ``Conversation`` history.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

from carvy.core.untrusted import wrap_desktop_context
from carvy.tools.base import ToolSpec


def _coerce_timestamp(value: Any, fallback: float) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            return float(raw)
        except ValueError:
            pass
        try:
            normalized = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
            return datetime.fromisoformat(normalized).timestamp()
        except ValueError:
            pass
    return fallback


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


@dataclass(frozen=True, slots=True)
class ScreenObservationConfig:
    """Throttling and freshness settings for live screen observation."""

    enabled: bool = True
    min_interval_seconds: float = 1.0
    max_frame_age_seconds: float = 10.0
    request_fresh_timeout_seconds: float = 3.0


@dataclass(frozen=True, slots=True)
class ScreenObservation:
    """One in-memory screen frame snapshot ready for transient LLM attachment."""

    jpeg_base64: str
    width: int
    height: int
    original_width: int
    original_height: int
    sequence: int
    timestamp: float
    changed: bool
    change_score: float
    monitor_index: int
    phash: str

    def to_data_url(self) -> str:
        """Return an OpenAI-compatible JPEG data URL."""
        return f"data:image/jpeg;base64,{self.jpeg_base64}"

    def summary_text(self) -> str:
        """Return compact metadata only (no raw base64), wrapped as untrusted."""
        orig_w = self.original_width or self.width
        orig_h = self.original_height or self.height
        changed_label = "yes" if self.changed else "no"
        body = (
            f"Live screen frame captured\n"
            f"- Sequence: {self.sequence}\n"
            f"- Monitor: {self.monitor_index}\n"
            f"- Image size: {self.width}x{self.height} (original: {orig_w}x{orig_h})\n"
            f"- Changed: {changed_label} (score: {self.change_score:.3f})\n"
            f"- Timestamp: {self.timestamp:.3f}"
        )
        if self.phash:
            body += f"\n- Perceptual hash: {self.phash}"
        return wrap_desktop_context(body)


def _observation_from_cached_frame(
    frame: Any, fallback_timestamp: float
) -> ScreenObservation | None:
    if frame is None:
        return None
    jpeg_base64 = str(getattr(frame, "jpeg_base64", "") or "").strip()
    if not jpeg_base64:
        return None
    width = _safe_int(getattr(frame, "width", 0))
    height = _safe_int(getattr(frame, "height", 0))
    return ScreenObservation(
        jpeg_base64=jpeg_base64,
        width=width,
        height=height,
        original_width=_safe_int(getattr(frame, "original_width", 0), width),
        original_height=_safe_int(getattr(frame, "original_height", 0), height),
        sequence=_safe_int(getattr(frame, "sequence", 0)),
        timestamp=_coerce_timestamp(
            getattr(frame, "timestamp", None), fallback_timestamp
        ),
        changed=bool(getattr(frame, "changed", True)),
        change_score=_safe_float(getattr(frame, "change_score", 0.0)),
        monitor_index=_safe_int(getattr(frame, "monitor_index", 0)),
        phash=str(getattr(frame, "phash", "") or ""),
    )


def _observation_from_payload(
    payload: Any, fallback_timestamp: float
) -> ScreenObservation | None:
    if not isinstance(payload, dict):
        return None
    candidate: dict[str, Any] = payload
    for key in ("frame", "observation"):
        nested = payload.get(key)
        if isinstance(nested, dict) and nested.get("jpegBase64"):
            candidate = nested
            break
    jpeg_base64 = str(
        candidate.get("jpegBase64") or candidate.get("jpeg_base64") or ""
    ).strip()
    if not jpeg_base64:
        return None
    width = _safe_int(candidate.get("width", 0))
    height = _safe_int(candidate.get("height", 0))
    return ScreenObservation(
        jpeg_base64=jpeg_base64,
        width=width,
        height=height,
        original_width=_safe_int(
            candidate.get("originalWidth", candidate.get("original_width", width)),
            width,
        ),
        original_height=_safe_int(
            candidate.get("originalHeight", candidate.get("original_height", height)),
            height,
        ),
        sequence=_safe_int(candidate.get("sequence", payload.get("sequence", 0))),
        timestamp=_coerce_timestamp(
            candidate.get("timestamp", payload.get("timestamp")),
            fallback_timestamp,
        ),
        changed=bool(candidate.get("changed", True)),
        change_score=_safe_float(
            candidate.get("changeScore", candidate.get("change_score", 0.0))
        ),
        monitor_index=_safe_int(
            candidate.get("monitorIndex", candidate.get("monitor_index", 0))
        ),
        phash=str(candidate.get("phash", "") or ""),
    )


class ScreenObserver:
    """Provides throttled, change-aware screen observations for the LLM loop."""

    def __init__(
        self,
        manager: Any,
        config: ScreenObservationConfig | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._manager = manager
        self.config = config or ScreenObservationConfig()
        self._clock = clock or time.time
        self._last_observation_at: float | None = None
        self._last_sequence: int | None = None
        self._last_phash: str | None = None

    @property
    def connected(self) -> bool:
        return bool(getattr(self._manager, "connected", False))

    def _is_stale(self, observation: ScreenObservation, now: float) -> bool:
        max_age = self.config.max_frame_age_seconds
        if max_age <= 0:
            return False
        return (now - observation.timestamp) > max_age

    def _is_unchanged(self, observation: ScreenObservation) -> bool:
        if self._last_sequence is None:
            return False
        if observation.sequence == self._last_sequence and not observation.changed:
            return True
        if (
            not observation.changed
            and observation.phash
            and self._last_phash
            and observation.phash == self._last_phash
        ):
            return True
        return False

    def _record_observation(
        self, observation: ScreenObservation, now: float
    ) -> ScreenObservation:
        self._last_observation_at = now
        self._last_sequence = observation.sequence
        self._last_phash = observation.phash
        return observation

    async def _request_fresh(
        self, *, force: bool, reason: str, now: float
    ) -> ScreenObservation | None:
        request_fn = getattr(self._manager, "request_observation", None)
        if not callable(request_fn):
            return None
        try:
            response = await request_fn(
                force=force,
                reason=reason,
                timeout=self.config.request_fresh_timeout_seconds,
            )
        except Exception:
            return None

        obs = _observation_from_payload(response, fallback_timestamp=now)
        if obs is not None:
            return obs
        return _observation_from_cached_frame(
            self._manager.latest_frame(), fallback_timestamp=now
        )

    async def get_observation(
        self, force: bool = False, *, reason: str = ""
    ) -> ScreenObservation | None:
        """Return a ``ScreenObservation`` or ``None`` if unavailable/throttled/unchanged."""
        if not self.config.enabled:
            return None
        if not self.connected:
            return None
        if getattr(self._manager, "emergency_stopped", False):
            return None

        now = self._clock()

        if (
            not force
            and self._last_observation_at is not None
            and (now - self._last_observation_at) < self.config.min_interval_seconds
        ):
            return None

        if force:
            obs = await self._request_fresh(force=True, reason=reason, now=now)
            if obs is None:
                obs = _observation_from_cached_frame(
                    self._manager.latest_frame(), fallback_timestamp=now
                )
            if obs is None:
                return None
            return self._record_observation(obs, now)

        obs = _observation_from_cached_frame(
            self._manager.latest_frame(), fallback_timestamp=now
        )
        if obs is None or self._is_stale(obs, now):
            fresh = await self._request_fresh(force=False, reason=reason, now=now)
            if fresh is not None:
                obs = fresh
            elif obs is None:
                return None

        if self._is_unchanged(obs):
            return None

        return self._record_observation(obs, now)

    @staticmethod
    def build_transient_messages(
        base_messages: list[dict[str, Any]],
        observation: ScreenObservation,
        prompt_note: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return a shallow copy of ``base_messages`` with the image attached transiently.

        Never mutates ``base_messages`` or any message dict inside it (and
        therefore never persists raw base64 data into ``Conversation`` history).
        """
        copied: list[dict[str, Any]] = list(base_messages)
        note_text = observation.summary_text()
        if prompt_note and prompt_note.strip():
            note_text = f"{prompt_note.strip()}\n\n{note_text}"

        image_part: dict[str, Any] = {
            "type": "image_url",
            "image_url": {"url": observation.to_data_url()},
        }
        note_part: dict[str, Any] = {"type": "text", "text": note_text}

        target_index: int | None = None
        for idx in range(len(copied) - 1, -1, -1):
            if copied[idx].get("role") == "user":
                target_index = idx
                break

        if target_index is None:
            copied.append({"role": "user", "content": [note_part, image_part]})
            return copied

        target = dict(copied[target_index])
        existing_content = target.get("content")
        if isinstance(existing_content, list):
            parts = list(existing_content)
        elif existing_content is not None and str(existing_content):
            parts = [{"type": "text", "text": str(existing_content)}]
        else:
            parts = []

        parts.append(note_part)
        parts.append(image_part)
        target["content"] = parts
        copied[target_index] = target
        return copied


def screen_observation_tool_specs(observer: ScreenObserver) -> list[ToolSpec]:
    """Build the read-only ``observe_screen`` tool spec bound to ``observer``."""

    async def _handle_observe_screen(arguments: dict[str, Any]) -> str:
        force_fresh = bool(arguments.get("force_fresh", True))
        reason = str(arguments.get("reason") or "")
        observation = await observer.get_observation(
            force=force_fresh, reason=reason
        )
        if observation is None:
            return (
                "No screen frame is currently available from the Desktop Agent "
                "(it may be disconnected, paused, throttled, or stopped)."
            )
        return observation.summary_text()

    return [
        ToolSpec(
            name="observe_screen",
            description=(
                "Request and inspect the current live screen frame from the "
                "local Desktop Agent. Read-only; returns compact metadata "
                "about the captured frame."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "force_fresh": {
                        "type": "boolean",
                        "description": (
                            "If true, bypass throttling and request an immediate "
                            "fresh frame from the Desktop Agent."
                        ),
                        "default": True,
                    },
                    "reason": {
                        "type": "string",
                        "description": "Short reason for inspecting the screen.",
                        "default": "",
                    },
                },
            },
            handler=_handle_observe_screen,
            source="desktop_agent",
            requires_approval=False,
        )
    ]
