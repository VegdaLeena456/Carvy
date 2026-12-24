"""Desktop computer-control tools with safety validation, approval gating,
and post-action fresh-frame verification."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any, Callable

from context_reader import load_permissions
from desktop_agent_bridge import DesktopAgentManager, desktop_agent_manager

from .base import DEFAULT_ERROR_HINT, ToolSpec

if TYPE_CHECKING:
    from carvy.brain.screen_observer import ScreenObserver

DESKTOP_ERROR_HINT = (
    "Check the Desktop Agent connection, permissions, and action parameters, "
    "then adjust and try again."
)

_SHELL_PATTERNS = (
    re.compile(r"\bpowershell(?:\.exe)?\b.*(?:-enc|-encodedcommand|-command|\biex\b)", re.IGNORECASE),
    re.compile(r"\bcmd(?:\.exe)?\s+/c\b", re.IGNORECASE),
    re.compile(r"\b(?:bash|sh|zsh)\s+-c\b", re.IGNORECASE),
    re.compile(r"\b(?:invoke-expression|iex)\s*\(", re.IGNORECASE),
    re.compile(r"\brm\s+-rf\b", re.IGNORECASE),
    re.compile(r"\bdel\s+/f\b", re.IGNORECASE),
    re.compile(r"\bformat\s+[a-z]:", re.IGNORECASE),
    re.compile(r"\b(?:curl|wget)\b.*\|\s*(?:sh|bash|powershell|iex)\b", re.IGNORECASE),
)

_SENSITIVE_TEXT_PATTERNS = (
    re.compile(r"\b(?:password|passwd|passphrase|cvv|ssn|pin\s*code)\b", re.IGNORECASE),
    re.compile(r"\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|private[_-]?key)\b", re.IGNORECASE),
    re.compile(r"\b(?:credit\s*card|card\s*number|bank\s*account|routing\s*number)\b", re.IGNORECASE),
    re.compile(r"\b(?:pay\s*now|confirm\s*payment|wire\s*transfer|delete\s*account)\b", re.IGNORECASE),
)

_BLOCKED_HOTKEYS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("ctrl", "alt", "del"),
        ("ctrl", "alt", "delete"),
        ("win", "l"),
        ("winleft", "l"),
        ("win", "r"),
        ("winleft", "r"),
        ("alt", "f4"),
        ("ctrl", "shift", "esc"),
    }
)

_KEY_ALIASES = {
    "control": "ctrl",
    "lctrl": "ctrl",
    "rctrl": "ctrl",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "command": "win",
    "escape": "esc",
    "return": "enter",
    "del": "delete",
}


def _normalize_key(raw: Any) -> str:
    cleaned = str(raw or "").strip().lower()
    return _KEY_ALIASES.get(cleaned, cleaned)


def _validate_coordinates(
    x: Any, y: Any, resolution: dict[str, int] | None, *, label: str = ""
) -> str | None:
    if (x is None) != (y is None):
        return f"Both {label}x and {label}y must be provided together."
    if x is None and y is None:
        return None
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, int) or not isinstance(y, int):
        return f"{label}x and {label}y must be integers."
    if x < 0 or y < 0:
        return f"{label}x and {label}y must be >= 0."
    if isinstance(resolution, dict):
        w = resolution.get("width", 0)
        h = resolution.get("height", 0)
        if w > 0 and x >= w:
            return f"{label}x={x} is outside screen width {w}."
        if h > 0 and y >= h:
            return f"{label}y={y} is outside screen height {h}."
    return None


def validate_desktop_action(
    action: str,
    params: dict[str, Any],
    *,
    resolution: dict[str, int] | None = None,
) -> str | None:
    """Return an error string if the desktop action violates safety policy."""
    if not isinstance(params, dict):
        return "Action arguments must be a JSON object."

    if params.get("destructive") is True or params.get("payment") is True or params.get("credential") is True:
        if params.get("confirmed") is not True:
            return (
                "Sensitive, destructive, payment, or credential actions require "
                "explicit confirmation and are blocked by default."
            )

    if action in ("move_mouse", "click", "double_click", "right_click", "scroll"):
        err = _validate_coordinates(params.get("x"), params.get("y"), resolution)
        if err:
            return err
        if action == "move_mouse" and (params.get("x") is None or params.get("y") is None):
            return "move_mouse requires x and y coordinates."
        if action == "scroll":
            clicks = params.get("clicks")
            if isinstance(clicks, bool) or not isinstance(clicks, int) or clicks == 0:
                return "scroll requires a non-zero integer 'clicks' value."

    elif action == "drag_drop":
        for prefix in ("start_", "end_"):
            x = params.get(f"{prefix}x")
            y = params.get(f"{prefix}y")
            if x is None or y is None:
                return f"drag_drop requires {prefix}x and {prefix}y."
            err = _validate_coordinates(x, y, resolution, label=prefix)
            if err:
                return err

    elif action == "type_text":
        text = params.get("text")
        if not isinstance(text, str) or not text:
            return "type_text requires a non-empty string 'text'."
        for pattern in _SHELL_PATTERNS:
            if pattern.search(text):
                return "Blocked unrestricted shell command pattern in type_text."
        for pattern in _SENSITIVE_TEXT_PATTERNS:
            if pattern.search(text):
                return "Blocked credential, secret, or payment text in type_text."

    elif action == "press_key":
        key = _normalize_key(params.get("key"))
        if not key:
            return "press_key requires a non-empty 'key'."
        if key in ("win", "winleft", "winright"):
            return f"Blocked system key '{key}'."

    elif action == "hotkey":
        raw_keys = params.get("keys")
        if not isinstance(raw_keys, list) or len(raw_keys) < 2:
            return "hotkey requires a list of at least 2 keys."
        normalized = tuple(_normalize_key(k) for k in raw_keys if str(k).strip())
        if len(normalized) < 2:
            return "hotkey requires at least 2 non-empty keys."
        if normalized in _BLOCKED_HOTKEYS or tuple(sorted(normalized)) in {
            tuple(sorted(hk)) for hk in _BLOCKED_HOTKEYS
        }:
            return f"Blocked dangerous system hotkey: {'+'.join(normalized)}."

    elif action == "focus_window":
        title = params.get("title")
        if not isinstance(title, str) or not title.strip():
            return "focus_window requires a non-empty 'title'."
        for pattern in _SHELL_PATTERNS:
            if pattern.search(title):
                return "Blocked shell command pattern in focus_window."

    else:
        return f"Unsupported desktop action '{action}'."

    return None


def _build_desktop_handler(
    action: str,
    *,
    manager: DesktopAgentManager,
    observer: "ScreenObserver | None",
    permissions_loader: Callable[[], dict[str, Any]],
):
    async def _handler(args: dict[str, Any]) -> str:
        perms = permissions_loader()
        if perms.get("desktopControlEnabled") is not True:
            return (
                "TOOL ERROR: Desktop control is disabled (observe-only mode). "
                "Enable desktopControlEnabled in permissions to allow actuation."
            )
        if not manager.connected:
            return "TOOL ERROR: Desktop Agent is not connected."
        if manager.emergency_stopped:
            return "TOOL ERROR: Desktop Agent is in emergency_stop state."
        if manager.paused:
            return "TOOL ERROR: Desktop Agent is paused."

        clean_args = dict(args or {})
        error = validate_desktop_action(
            action, clean_args, resolution=manager.resolution
        )
        if error:
            return f"TOOL ERROR: {error}"

        # Normalize action payload for the Desktop Agent controller.
        action_params = dict(clean_args)
        if action == "hotkey" and isinstance(action_params.get("keys"), list):
            action_params["keys"] = [
                _normalize_key(k) for k in action_params["keys"]
            ]
        elif action == "press_key" and "key" in action_params:
            action_params["key"] = _normalize_key(action_params["key"])

        try:
            action_result = await manager.send_action(action, action_params)
        except Exception as exc:
            return f"TOOL ERROR: Desktop action '{action}' failed: {exc}"

        verification: dict[str, Any] = {"observed": False}
        if observer is not None:
            try:
                obs = await observer.get_observation(
                    force=True, reason=f"post_{action}"
                )
                if obs is not None:
                    verification = {
                        "observed": True,
                        "sequence": obs.sequence,
                        "changed": obs.changed,
                        "changeScore": obs.change_score,
                        "summary": obs.summary_text(),
                    }
            except Exception as exc:
                verification = {
                    "observed": False,
                    "error": str(exc),
                }

        payload = {
            "action": action,
            "ok": bool(action_result.get("ok", True)),
            "result": action_result.get("result"),
            "verification": verification,
        }
        return json.dumps(payload, ensure_ascii=False)

    return _handler


def desktop_tool_specs(
    manager: DesktopAgentManager | None = None,
    observer: "ScreenObserver | None" = None,
    *,
    permissions_loader: Callable[[], dict[str, Any]] = load_permissions,
) -> list[ToolSpec]:
    """Return approval-gated ToolSpecs for Desktop Agent computer control."""
    mgr = manager or desktop_agent_manager

    specs_def: list[tuple[str, str, str, dict[str, Any]]] = [
        (
            "desktop_move_mouse",
            "move_mouse",
            "Move the mouse cursor smoothly to screen coordinates (x, y).",
            {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0},
                    "y": {"type": "integer", "minimum": 0},
                    "duration": {"type": "number", "minimum": 0.15, "maximum": 5.0},
                },
                "required": ["x", "y"],
            },
        ),
        (
            "desktop_click",
            "click",
            "Click the mouse at (x, y) or the current cursor position.",
            {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0},
                    "y": {"type": "integer", "minimum": 0},
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                    },
                    "clicks": {"type": "integer", "minimum": 1, "maximum": 3},
                    "duration": {"type": "number", "minimum": 0.15, "maximum": 5.0},
                },
            },
        ),
        (
            "desktop_double_click",
            "double_click",
            "Double-click at (x, y) or the current cursor position.",
            {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0},
                    "y": {"type": "integer", "minimum": 0},
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                    },
                },
            },
        ),
        (
            "desktop_right_click",
            "right_click",
            "Right-click at (x, y) or the current cursor position.",
            {
                "type": "object",
                "properties": {
                    "x": {"type": "integer", "minimum": 0},
                    "y": {"type": "integer", "minimum": 0},
                },
            },
        ),
        (
            "desktop_scroll",
            "scroll",
            "Scroll vertically (positive=up, negative=down), optionally at (x, y).",
            {
                "type": "object",
                "properties": {
                    "clicks": {"type": "integer", "minimum": -5000, "maximum": 5000},
                    "x": {"type": "integer", "minimum": 0},
                    "y": {"type": "integer", "minimum": 0},
                },
                "required": ["clicks"],
            },
        ),
        (
            "desktop_drag_drop",
            "drag_drop",
            "Drag from (start_x, start_y) to (end_x, end_y).",
            {
                "type": "object",
                "properties": {
                    "start_x": {"type": "integer", "minimum": 0},
                    "start_y": {"type": "integer", "minimum": 0},
                    "end_x": {"type": "integer", "minimum": 0},
                    "end_y": {"type": "integer", "minimum": 0},
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                    },
                    "duration": {"type": "number", "minimum": 0.15, "maximum": 5.0},
                },
                "required": ["start_x", "start_y", "end_x", "end_y"],
            },
        ),
        (
            "desktop_type_text",
            "type_text",
            "Type text into the focused window with human-like pacing.",
            {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "interval": {"type": "number", "minimum": 0.02, "maximum": 1.0},
                    "press_enter": {"type": "boolean"},
                },
                "required": ["text"],
            },
        ),
        (
            "desktop_press_key",
            "press_key",
            "Press a single keyboard key (e.g. 'enter', 'tab', 'escape').",
            {
                "type": "object",
                "properties": {
                    "key": {"type": "string"},
                    "presses": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["key"],
            },
        ),
        (
            "desktop_hotkey",
            "hotkey",
            "Press a safe keyboard shortcut combination (e.g. ['ctrl', 'c']).",
            {
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                    }
                },
                "required": ["keys"],
            },
        ),
        (
            "desktop_focus_window",
            "focus_window",
            "Bring a visible desktop window matching title to the foreground.",
            {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                },
                "required": ["title"],
            },
        ),
    ]

    return [
        ToolSpec(
            name=tool_name,
            description=description,
            parameters=parameters,
            handler=_build_desktop_handler(
                action,
                manager=mgr,
                observer=observer,
                permissions_loader=permissions_loader,
            ),
            source="desktop",
            error_hint=DESKTOP_ERROR_HINT or DEFAULT_ERROR_HINT,
            requires_approval=True,
        )
        for tool_name, action, description, parameters in specs_def
    ]
