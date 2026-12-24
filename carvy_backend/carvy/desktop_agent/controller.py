"""Supervised Windows desktop computer-control and safety policy (Phase 6).

Provides:
- ``ControlMode`` (``OBSERVE_ONLY`` default, ``SUPERVISED``).
- ``ActionSafetyPolicy`` validating screen coordinate bounds, dangerous system
  hotkeys, shell-execution patterns, credential/payment confirmation flags, and
  action parameters before any actuation occurs.
- ``DesktopController`` wrapping ``pyautogui`` (with ``FAILSAFE = True``,
  visible mouse movement/drag durations, and paced typing) plus Win32 window
  focusing via ``pywin32``, with pause/resume, emergency stop, and user-takeover
  detection.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

logger = logging.getLogger(__name__)

SUPPORTED_ACTIONS: frozenset[str] = frozenset(
    {
        "move_mouse",
        "click",
        "double_click",
        "right_click",
        "scroll",
        "drag_drop",
        "type_text",
        "press_key",
        "hotkey",
        "focus_window",
    }
)

_ALLOWED_BUTTONS: frozenset[str] = frozenset({"left", "right", "middle"})

_BLOCKED_HOTKEYS: frozenset[frozenset[str]] = frozenset(
    {
        frozenset({"ctrl", "alt", "del"}),
        frozenset({"ctrl", "alt", "delete"}),
        frozenset({"ctrl", "shift", "esc"}),
        frozenset({"ctrl", "shift", "escape"}),
        frozenset({"win", "r"}),
        frozenset({"winleft", "r"}),
        frozenset({"winright", "r"}),
        frozenset({"win", "l"}),
        frozenset({"winleft", "l"}),
        frozenset({"winright", "l"}),
        frozenset({"win", "x"}),
        frozenset({"winleft", "x"}),
        frozenset({"alt", "f4"}),
    }
)

_KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "windows": "win",
    "super": "win",
    "cmd": "win",
    "command": "win",
    "return": "enter",
    "esc": "escape",
    "del": "delete",
}

_SHELL_COMMAND_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:powershell|pwsh|cmd\.exe|wscript|cscript|mshta|rundll32|regsvr32)\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)(?:cmd\s+/c|bash\s+-c|sh\s+-c)\b", re.IGNORECASE),
    re.compile(r"\b(?:invoke-expression|iex|start-process|os\.system|subprocess\.)\b", re.IGNORECASE),
    re.compile(r"\b(?:rm\s+-rf|del\s+/f|format\s+[a-z]:|shutdown\s+/[sr]|reg\s+delete)\b", re.IGNORECASE),
)

_CREDENTIAL_MARKERS: tuple[str, ...] = (
    "password",
    "passcode",
    "pin_code",
    "secret_key",
    "api_key",
    "private_key",
    "seed_phrase",
    "recovery_phrase",
    "cvv",
    "credit_card",
    "ssn",
)


class ActionValidationError(ValueError):
    """Raised when a desktop action violates safety policy or bounds."""


class ControlMode(str, Enum):
    """Execution mode for :class:`DesktopController`."""

    OBSERVE_ONLY = "observe_only"
    SUPERVISED = "supervised"


@dataclass(frozen=True, slots=True)
class DesktopActionRequest:
    """Structured request for one supervised desktop UI action."""

    action: str
    params: dict[str, Any] = field(default_factory=dict)
    request_id: str | None = None
    confirmed: bool = False


@dataclass(frozen=True, slots=True)
class DesktopActionResult:
    """Result of validating and executing a :class:`DesktopActionRequest`."""

    ok: bool
    action: str
    request_id: str | None = None
    error: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_protocol_dict(self, *, session_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "type": "desktop_action_result",
            "timestamp": float(self.timestamp),
            "ok": bool(self.ok),
            "action": self.action,
            "details": dict(self.details),
        }
        if self.request_id is not None:
            payload["requestId"] = self.request_id
        if self.error is not None:
            payload["error"] = self.error
        if session_id is not None:
            payload["sessionId"] = session_id
        return payload


def _normalize_key(key: Any) -> str:
    if not isinstance(key, str):
        raise ActionValidationError(f"Key must be a string, got {type(key).__name__}")
    cleaned = key.strip().lower()
    if not cleaned:
        raise ActionValidationError("Key name must not be empty.")
    return _KEY_ALIASES.get(cleaned, cleaned)


class ActionSafetyPolicy:
    """Safety validator enforcing observe-only defaults and action bounds."""

    def __init__(
        self,
        *,
        observe_only: bool = True,
        min_move_duration: float = 0.15,
        min_type_interval: float = 0.02,
        max_text_length: int = 500,
        allow_alt_f4: bool = False,
    ) -> None:
        if min_move_duration < 0:
            raise ValueError("min_move_duration must be >= 0")
        if min_type_interval < 0:
            raise ValueError("min_type_interval must be >= 0")
        if max_text_length < 1:
            raise ValueError("max_text_length must be >= 1")

        self.observe_only = bool(observe_only)
        self.min_move_duration = float(min_move_duration)
        self.min_type_interval = float(min_type_interval)
        self.max_text_length = int(max_text_length)
        self.allow_alt_f4 = bool(allow_alt_f4)

    def validate(
        self,
        request: DesktopActionRequest,
        *,
        screen_size: tuple[int, int],
    ) -> dict[str, Any]:
        """Validate ``request`` and return normalized execution parameters."""
        if self.observe_only:
            raise ActionValidationError(
                "Desktop controller is in observe_only mode; actuation is blocked."
            )

        action = (request.action or "").strip().lower()
        if action not in SUPPORTED_ACTIONS:
            raise ActionValidationError(f"Unsupported desktop action: {request.action!r}")

        params = dict(request.params or {})
        if params.get("requires_confirmation") and not request.confirmed:
            raise ActionValidationError(
                f"Action {action!r} requires explicit user confirmation."
            )
        if params.get("destructive") and not request.confirmed:
            raise ActionValidationError(
                f"Destructive action {action!r} requires explicit user confirmation."
            )
        if params.get("payment") and not request.confirmed:
            raise ActionValidationError(
                f"Payment-related action {action!r} requires explicit user confirmation."
            )

        width, height = screen_size
        if width <= 0 or height <= 0:
            raise ActionValidationError(f"Invalid screen resolution: {screen_size}")

        if action == "move_mouse":
            x, y = self._validate_coords(params.get("x"), params.get("y"), width, height)
            duration = self._validate_duration(params.get("duration"), minimum=self.min_move_duration)
            return {"x": x, "y": y, "duration": duration}

        if action in {"click", "double_click", "right_click"}:
            x_raw = params.get("x")
            y_raw = params.get("y")
            if x_raw is not None or y_raw is not None:
                x, y = self._validate_coords(x_raw, y_raw, width, height)
            else:
                x, y = None, None
            button = str(params.get("button") or ("right" if action == "right_click" else "left")).lower()
            if button not in _ALLOWED_BUTTONS:
                raise ActionValidationError(f"Unsupported mouse button: {button!r}")
            duration = self._validate_duration(params.get("duration"), minimum=self.min_move_duration)
            return {"x": x, "y": y, "button": button, "duration": duration}

        if action == "scroll":
            clicks = params.get("clicks")
            if not isinstance(clicks, int) or isinstance(clicks, bool) or clicks == 0:
                raise ActionValidationError("scroll 'clicks' must be a non-zero integer.")
            if abs(clicks) > 5000:
                raise ActionValidationError("scroll 'clicks' magnitude exceeds safe limit (5000).")
            x_raw = params.get("x")
            y_raw = params.get("y")
            if x_raw is not None or y_raw is not None:
                x, y = self._validate_coords(x_raw, y_raw, width, height)
            else:
                x, y = None, None
            return {"clicks": clicks, "x": x, "y": y}

        if action == "drag_drop":
            start_x, start_y = self._validate_coords(
                params.get("start_x"), params.get("start_y"), width, height, prefix="start_"
            )
            end_x, end_y = self._validate_coords(
                params.get("end_x"), params.get("end_y"), width, height, prefix="end_"
            )
            button = str(params.get("button") or "left").lower()
            if button not in _ALLOWED_BUTTONS:
                raise ActionValidationError(f"Unsupported mouse button: {button!r}")
            duration = self._validate_duration(
                params.get("duration"), minimum=max(self.min_move_duration, 0.2)
            )
            return {
                "start_x": start_x,
                "start_y": start_y,
                "end_x": end_x,
                "end_y": end_y,
                "button": button,
                "duration": duration,
            }

        if action == "type_text":
            text = params.get("text")
            if not isinstance(text, str) or not text:
                raise ActionValidationError("type_text 'text' must be a non-empty string.")
            if len(text) > self.max_text_length:
                raise ActionValidationError(
                    f"type_text exceeds max_text_length ({self.max_text_length})."
                )
            self._check_sensitive_text(text)
            interval = self._validate_duration(params.get("interval"), minimum=self.min_type_interval)
            return {"text": text, "interval": interval}

        if action == "press_key":
            key = _normalize_key(params.get("key"))
            if key in {"win", "winleft", "winright"}:
                raise ActionValidationError(f"Direct OS key {key!r} is blocked.")
            return {"key": key}

        if action == "hotkey":
            raw_keys = params.get("keys")
            if not isinstance(raw_keys, (list, tuple)) or len(raw_keys) < 2:
                raise ActionValidationError("hotkey 'keys' must be a list of at least 2 keys.")
            keys = [_normalize_key(k) for k in raw_keys]
            key_set = frozenset(keys)
            if key_set in _BLOCKED_HOTKEYS:
                if key_set == frozenset({"alt", "f4"}) and self.allow_alt_f4 and request.confirmed:
                    pass
                else:
                    raise ActionValidationError(
                        f"Blocked dangerous system hotkey: {'+'.join(keys)}"
                    )
            return {"keys": keys}

        if action == "focus_window":
            title = params.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ActionValidationError("focus_window 'title' must be a non-empty string.")
            return {"title": title.strip()}

        raise ActionValidationError(f"Unhandled desktop action: {action!r}")

    @staticmethod
    def _validate_coords(
        x_raw: Any,
        y_raw: Any,
        width: int,
        height: int,
        *,
        prefix: str = "",
    ) -> tuple[int, int]:
        if (
            isinstance(x_raw, bool)
            or isinstance(y_raw, bool)
            or not isinstance(x_raw, (int, float))
            or not isinstance(y_raw, (int, float))
        ):
            raise ActionValidationError(
                f"{prefix}x and {prefix}y must be numeric coordinates."
            )
        x = int(round(x_raw))
        y = int(round(y_raw))
        if not (0 <= x < width and 0 <= y < height):
            raise ActionValidationError(
                f"Coordinates ({x}, {y}) out of screen bounds {width}x{height}."
            )
        return x, y

    @staticmethod
    def _validate_duration(raw: Any, *, minimum: float) -> float:
        if raw is None:
            return minimum
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ActionValidationError(f"Duration/interval must be numeric, got {raw!r}")
        value = float(raw)
        if value < 0:
            raise ActionValidationError(f"Duration/interval cannot be negative: {value}")
        if value > 10.0:
            raise ActionValidationError(f"Duration/interval exceeds safe limit (10s): {value}")
        return max(value, minimum)

    @staticmethod
    def _check_sensitive_text(text: str) -> None:
        lowered = text.lower()
        for pattern in _SHELL_COMMAND_PATTERNS:
            if pattern.search(text):
                raise ActionValidationError(
                    "Blocked shell-execution pattern in type_text input."
                )
        for marker in _CREDENTIAL_MARKERS:
            if marker in lowered:
                raise ActionValidationError(
                    f"Blocked potential credential input containing {marker!r}."
                )


class DesktopController:
    """Thread-safe supervised controller executing validated UI actions."""

    def __init__(
        self,
        *,
        observe_only: bool = True,
        policy: ActionSafetyPolicy | None = None,
        pyautogui_module: Any | None = None,
        win32_focus_fn: Callable[[str], bool] | None = None,
        screen_size_fn: Callable[[], tuple[int, int]] | None = None,
        takeover_threshold_px: int = 80,
    ) -> None:
        self._policy = policy or ActionSafetyPolicy(observe_only=observe_only)
        self._pyautogui_module = pyautogui_module
        self._win32_focus_fn = win32_focus_fn
        self._screen_size_fn = screen_size_fn
        self._takeover_threshold_px = max(1, int(takeover_threshold_px))

        self._lock = threading.Lock()
        self._paused = False
        self._emergency_stopped = False
        self._takeover_detected = False
        self._last_commanded_pos: tuple[int, int] | None = None

    @property
    def mode(self) -> ControlMode:
        return ControlMode.OBSERVE_ONLY if self._policy.observe_only else ControlMode.SUPERVISED

    @property
    def observe_only(self) -> bool:
        return self._policy.observe_only

    @property
    def paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def emergency_stopped(self) -> bool:
        with self._lock:
            return self._emergency_stopped

    @property
    def takeover_detected(self) -> bool:
        with self._lock:
            return self._takeover_detected

    def set_observe_only(self, observe_only: bool) -> None:
        """Toggle between ``OBSERVE_ONLY`` and ``SUPERVISED`` modes."""
        with self._lock:
            self._policy.observe_only = bool(observe_only)

    def pause(self) -> None:
        """Pause action execution."""
        with self._lock:
            self._paused = True

    def resume(self) -> None:
        """Resume action execution (unless emergency stopped)."""
        with self._lock:
            self._paused = False
            self._takeover_detected = False
            self._last_commanded_pos = None

    def emergency_stop(self) -> None:
        """Immediately halt all desktop actuation until explicitly reset."""
        with self._lock:
            self._emergency_stopped = True
            self._paused = True

    def reset_emergency_stop(self) -> None:
        """Clear emergency stop flag and reset takeover tracking."""
        with self._lock:
            self._emergency_stopped = False
            self._paused = False
            self._takeover_detected = False
            self._last_commanded_pos = None

    def _load_pyautogui(self) -> Any:
        if self._pyautogui_module is not None:
            pygui = self._pyautogui_module
        else:
            try:
                import pyautogui  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError(
                    "pyautogui is not installed in the active Python environment."
                ) from exc
            self._pyautogui_module = pyautogui
            pygui = pyautogui

        # Always enforce PyAutoGUI corner failsafe.
        pygui.FAILSAFE = True
        return pygui

    def _get_screen_size(self, pygui: Any) -> tuple[int, int]:
        if self._screen_size_fn is not None:
            size = self._screen_size_fn()
            return int(size[0]), int(size[1])
        size = pygui.size()
        return int(size[0]), int(size[1])

    def _check_user_takeover(self, pygui: Any) -> None:
        if self._last_commanded_pos is None:
            return
        pos = pygui.position()
        cur_x, cur_y = int(pos[0]), int(pos[1])
        exp_x, exp_y = self._last_commanded_pos
        if (
            abs(cur_x - exp_x) > self._takeover_threshold_px
            or abs(cur_y - exp_y) > self._takeover_threshold_px
        ):
            self._paused = True
            self._takeover_detected = True
            raise ActionValidationError(
                "User mouse takeover detected; pausing desktop control."
            )

    @staticmethod
    def _default_focus_window(title_query: str) -> bool:
        try:
            import win32con  # type: ignore[import-not-found]
            import win32gui  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError("pywin32 is required for focus_window.") from exc

        target = title_query.lower()
        matched: list[int] = []

        def _enum_cb(hwnd: int, _extra: Any) -> bool:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd) or ""
            if target in title.lower():
                matched.append(hwnd)
                return False
            return True

        win32gui.EnumWindows(_enum_cb, None)
        if not matched:
            return False

        hwnd = matched[0]
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
        return True

    def execute(self, request: DesktopActionRequest) -> DesktopActionResult:
        """Validate and execute one desktop action safely."""
        with self._lock:
            if self._emergency_stopped:
                return DesktopActionResult(
                    ok=False,
                    action=request.action,
                    request_id=request.request_id,
                    error="Desktop controller is emergency_stopped.",
                )
            if self._paused:
                return DesktopActionResult(
                    ok=False,
                    action=request.action,
                    request_id=request.request_id,
                    error="Desktop controller is paused.",
                )

            try:
                pygui = self._load_pyautogui()
                screen_size = self._get_screen_size(pygui)
                norm = self._policy.validate(request, screen_size=screen_size)
                action = (request.action or "").strip().lower()

                if action in {"move_mouse", "click", "double_click", "right_click", "drag_drop"}:
                    self._check_user_takeover(pygui)

                details = self._dispatch_action(pygui, action, norm)
                return DesktopActionResult(
                    ok=True,
                    action=action,
                    request_id=request.request_id,
                    details=details,
                )
            except Exception as exc:
                logger.warning("Desktop action %r rejected/failed: %s", request.action, exc)
                return DesktopActionResult(
                    ok=False,
                    action=request.action,
                    request_id=request.request_id,
                    error=str(exc) or exc.__class__.__name__,
                )

    def _dispatch_action(
        self,
        pygui: Any,
        action: str,
        norm: dict[str, Any],
    ) -> dict[str, Any]:
        if action == "move_mouse":
            pygui.moveTo(norm["x"], norm["y"], duration=norm["duration"])
            self._last_commanded_pos = (norm["x"], norm["y"])
            return {"x": norm["x"], "y": norm["y"]}

        if action == "click":
            if norm["x"] is not None and norm["y"] is not None:
                pygui.moveTo(norm["x"], norm["y"], duration=norm["duration"])
                self._last_commanded_pos = (norm["x"], norm["y"])
            pygui.click(x=norm["x"], y=norm["y"], button=norm["button"])
            return {"x": norm["x"], "y": norm["y"], "button": norm["button"]}

        if action == "double_click":
            if norm["x"] is not None and norm["y"] is not None:
                pygui.moveTo(norm["x"], norm["y"], duration=norm["duration"])
                self._last_commanded_pos = (norm["x"], norm["y"])
            pygui.doubleClick(x=norm["x"], y=norm["y"], button=norm["button"])
            return {"x": norm["x"], "y": norm["y"], "button": norm["button"]}

        if action == "right_click":
            if norm["x"] is not None and norm["y"] is not None:
                pygui.moveTo(norm["x"], norm["y"], duration=norm["duration"])
                self._last_commanded_pos = (norm["x"], norm["y"])
            pygui.rightClick(x=norm["x"], y=norm["y"])
            return {"x": norm["x"], "y": norm["y"], "button": "right"}

        if action == "scroll":
            pygui.scroll(norm["clicks"], x=norm["x"], y=norm["y"])
            return {"clicks": norm["clicks"], "x": norm["x"], "y": norm["y"]}

        if action == "drag_drop":
            pygui.moveTo(norm["start_x"], norm["start_y"], duration=norm["duration"])
            pygui.dragTo(
                norm["end_x"],
                norm["end_y"],
                duration=norm["duration"],
                button=norm["button"],
            )
            self._last_commanded_pos = (norm["end_x"], norm["end_y"])
            return {
                "start_x": norm["start_x"],
                "start_y": norm["start_y"],
                "end_x": norm["end_x"],
                "end_y": norm["end_y"],
                "button": norm["button"],
            }

        if action == "type_text":
            pygui.write(norm["text"], interval=norm["interval"])
            return {"length": len(norm["text"])}

        if action == "press_key":
            pygui.press(norm["key"])
            return {"key": norm["key"]}

        if action == "hotkey":
            pygui.hotkey(*norm["keys"])
            return {"keys": list(norm["keys"])}

        if action == "focus_window":
            focus_fn = self._win32_focus_fn or self._default_focus_window
            focused = bool(focus_fn(norm["title"]))
            if not focused:
                raise ActionValidationError(
                    f"No visible window matching title {norm['title']!r}."
                )
            return {"title": norm["title"], "focused": True}

        raise ActionValidationError(f"Unsupported desktop action: {action!r}")
