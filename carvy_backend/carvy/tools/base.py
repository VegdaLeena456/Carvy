"""Provider-neutral tool registry and execution primitives."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from carvy.core.approval import ApprovalService

ToolHandler = Callable[[dict[str, Any]], Awaitable[str]]
AuditCallback = Callable[[str, dict[str, Any], str], None]
ApprovalObserver = Callable[[str, str, bool | None], None]

DEFAULT_ERROR_HINT = "Read the error, fix the arguments, and try once more."
EXTENSION_ERROR_HINT = (
    "Read the error, adjust, and try once more. If it says the extension is "
    "not connected, ask the user to enable 'Carvy Browser Bridge' in Chrome."
)
REPEATED_CALL_MESSAGE = (
    "TOOL ERROR: this exact call was already made twice. "
    "Do not repeat it — use the earlier result, or change the "
    "arguments/tool."
)

DEFAULT_MUTATING_TOOLS = frozenset(
    {
        # Chrome extension mutating tools
        "chrome_click",
        "chrome_type",
        "chrome_press_key",
        "chrome_close_tab",
        # Playwright MCP mutating tools
        "click_element",
        "type_text",
        "press_key",
        "upload_file",
        "close_browser",
        "shutdown_browser",
        # Notion mutating tools
        "API-patch-block-children",
        "API-update-page-markdown",
        "API-post-page",
        "API-update-a-block",
        "API-delete-a-block",
        "API-patch-page",
        # GitHub mutating tools
        "create_or_update_file",
        "push_files",
        "create_issue",
        "update_issue",
        "add_issue_comment",
        "create_pull_request",
        "merge_pull_request",
        "create_repository",
        "create_branch",
        "fork_repository",
        "create_pull_request_review",
        # Desktop Agent mutating tools
        "desktop_move_mouse",
        "desktop_click",
        "desktop_double_click",
        "desktop_right_click",
        "desktop_scroll",
        "desktop_drag_drop",
        "desktop_type_text",
        "desktop_press_key",
        "desktop_hotkey",
        "desktop_focus_window",
    }
)


def tool_requires_approval(name: str, explicit: bool | None = None) -> bool:
    if explicit is not None:
        return bool(explicit)
    return name in DEFAULT_MUTATING_TOOLS


def unknown_tool_message(name: str) -> str:
    return (
        f"TOOL ERROR: '{name}' is not available in this request. "
        "Use one of the tools listed in the request."
    )


@dataclass(frozen=True)
class ToolSpec:
    """One callable tool plus the schema exposed to the model."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    source: str = "local"
    error_hint: str = DEFAULT_ERROR_HINT
    requires_approval: bool | None = None

    def schema(self) -> dict[str, Any]:
        parameters = self.parameters or {"type": "object", "properties": {}}
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description or "",
                "parameters": parameters,
            },
        }


class ToolRegistry:
    """Per-request registry with a duplicate-call guard.

    A registry is built per user request so call counts and tool visibility are
    isolated between sessions.
    """

    def __init__(
        self,
        max_repeats: int = 2,
        audit_callback: AuditCallback | None = None,
        approval_service: "ApprovalService | None" = None,
        approval_observer: ApprovalObserver | None = None,
    ) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._call_counts: dict[str, int] = {}
        self.max_repeats = max_repeats
        self._audit_callback = audit_callback
        self._approval_service = approval_service
        self._approval_observer = approval_observer

    def _notify_approval(
        self, phase: str, tool_name: str, approved: bool | None = None
    ) -> None:
        observer = self._approval_observer
        if observer is None:
            return
        try:
            observer(phase, tool_name, approved)
        except Exception:
            pass

    def add(self, tool: ToolSpec) -> ToolSpec:
        # Last registration wins, matching the previous session-map behavior.
        self._tools[tool.name] = tool
        return tool

    def extend(self, tools: list[ToolSpec]) -> None:
        for tool in tools:
            self.add(tool)

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    @property
    def names(self) -> list[str]:
        return list(self._tools)

    def spec(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def reset_call_counts(self) -> None:
        self._call_counts.clear()

    async def execute(self, name: str, arguments: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return unknown_tool_message(name)

        arguments = arguments if isinstance(arguments, dict) else {}
        signature = name + "|" + json.dumps(arguments, sort_keys=True, default=str)
        count = self._call_counts.get(signature, 0) + 1
        self._call_counts[signature] = count
        if count > self.max_repeats:
            return REPEATED_CALL_MESSAGE

        if tool_requires_approval(tool.name, tool.requires_approval):
            if self._approval_service is None:
                return (
                    f"TOOL ERROR: Approval denied for '{tool.name}' "
                    "(no interactive approver configured)."
                )
            approved: bool | None = None
            self._notify_approval("requested", tool.name)
            try:
                decision = await self._approval_service.request_approval(
                    tool.name, arguments, source=tool.source
                )
                approved = bool(decision.approved)
            finally:
                self._notify_approval("resolved", tool.name, approved)
            if not decision.approved:
                reason = decision.reason or "denied by user"
                return f"TOOL ERROR: Approval denied for '{tool.name}': {reason}"

        if self._audit_callback is not None:
            try:
                self._audit_callback(tool.name, arguments, tool.source)
            except Exception:
                pass

        try:
            result = await tool.handler(arguments)
        except Exception as exc:
            return (
                f"TOOL ERROR: {type(exc).__name__}: {str(exc)[:800]}. "
                f"{tool.error_hint}"
            )

        if result is None:
            return "Done."
        return str(result)
