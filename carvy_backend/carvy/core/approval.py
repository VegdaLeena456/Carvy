"""Interactive approval gate for mutating or sensitive tool calls."""

from __future__ import annotations

import asyncio
import inspect
import json
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from carvy.core import audit, events

DEFAULT_APPROVAL_TIMEOUT = 120.0
ARGUMENT_VALUE_MAX_CHARS = 2000
ARGUMENT_TOTAL_MAX_CHARS = 20000

ApprovalSender = Callable[[dict[str, Any]], Awaitable[None] | None]


def preview_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Return JSON-safe argument values for the approval prompt.

    Values are real tool arguments, capped so one huge payload (for example a
    full file body) cannot bloat the WebSocket frame. The marker makes any
    truncation explicit instead of silently hiding data.
    """
    if not isinstance(arguments, dict):
        return {}

    preview: dict[str, Any] = {}
    budget = ARGUMENT_TOTAL_MAX_CHARS
    for key, value in arguments.items():
        if budget <= 0:
            preview["__truncated__"] = "Additional arguments omitted."
            break
        name = str(key)
        if isinstance(value, str):
            text = value
            if len(text) > ARGUMENT_VALUE_MAX_CHARS:
                text = (
                    text[:ARGUMENT_VALUE_MAX_CHARS]
                    + f"… (+{len(value) - ARGUMENT_VALUE_MAX_CHARS} chars)"
                )
            if len(text) > budget:
                text = text[:budget] + "…"
            preview[name] = text
            budget -= len(text)
            continue

        try:
            serialized = json.dumps(value, default=str)
        except (TypeError, ValueError):
            serialized = str(value)
        if len(serialized) > ARGUMENT_VALUE_MAX_CHARS:
            serialized = serialized[:ARGUMENT_VALUE_MAX_CHARS] + "…"
        if len(serialized) > budget:
            serialized = serialized[:budget] + "…"
        budget -= len(serialized)
        try:
            preview[name] = json.loads(serialized)
        except (TypeError, ValueError):
            preview[name] = serialized
    return preview


@dataclass(frozen=True)
class ApprovalDecision:
    approved: bool
    reason: str = ""
    request_id: str = ""


class ApprovalService:
    """Manages pending interactive tool-approval requests (deny-by-default)."""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_APPROVAL_TIMEOUT,
        sender: ApprovalSender | None = None,
    ) -> None:
        self.timeout_seconds = max(0.05, float(timeout_seconds))
        self._sender = sender
        self._pending: dict[str, asyncio.Future[ApprovalDecision]] = {}

    def set_sender(self, sender: ApprovalSender | None) -> None:
        self._sender = sender

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    async def request_approval(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        source: str = "local",
        reason: str = "",
    ) -> ApprovalDecision:
        if self._sender is None:
            audit.record(
                "approval_denied",
                tool=tool_name,
                source=source,
                reason="no_approver",
            )
            return ApprovalDecision(
                False,
                "No interactive approver is connected.",
                request_id="",
            )

        request_id = f"apr-{uuid.uuid4().hex[:12]}"
        loop = asyncio.get_running_loop()
        future: asyncio.Future[ApprovalDecision] = loop.create_future()
        self._pending[request_id] = future
        argument_keys = sorted(str(key) for key in (arguments or {}))

        audit.record(
            "approval_requested",
            requestId=request_id,
            tool=tool_name,
            source=source,
            argumentKeys=argument_keys,
        )

        payload = events.approval_request(
            request_id,
            tool_name,
            argument_keys,
            source=source,
            reason=reason,
            arguments=preview_arguments(arguments),
        )

        try:
            sent = self._sender(payload)
            if inspect.isawaitable(sent):
                await sent
            return await asyncio.wait_for(future, timeout=self.timeout_seconds)
        except asyncio.TimeoutError:
            audit.record(
                "approval_timeout",
                requestId=request_id,
                tool=tool_name,
                source=source,
            )
            return ApprovalDecision(
                False,
                "Approval timed out (denied by default).",
                request_id=request_id,
            )
        except asyncio.CancelledError:
            audit.record(
                "approval_cancelled",
                requestId=request_id,
                tool=tool_name,
                source=source,
            )
            raise
        except Exception as exc:
            audit.record(
                "approval_error",
                requestId=request_id,
                tool=tool_name,
                source=source,
                error=type(exc).__name__,
            )
            return ApprovalDecision(
                False,
                "Failed to request approval (denied by default).",
                request_id=request_id,
            )
        finally:
            self._pending.pop(request_id, None)

    def resolve(
        self,
        request_id: str,
        approved: bool,
        reason: str = "",
    ) -> bool:
        future = self._pending.get(request_id)
        if future is None or future.done():
            return False

        is_approved = approved is True
        resolved_reason = (
            reason.strip()
            if isinstance(reason, str) and reason.strip()
            else ("Approved by user." if is_approved else "Denied by user.")
        )
        audit.record(
            "approval_granted" if is_approved else "approval_denied",
            requestId=request_id,
            reason=resolved_reason,
        )
        future.set_result(
            ApprovalDecision(
                is_approved,
                resolved_reason,
                request_id=request_id,
            )
        )
        return True

    def cancel_all(self, reason: str = "Session ended.") -> None:
        for request_id, future in list(self._pending.items()):
            if not future.done():
                future.set_result(
                    ApprovalDecision(False, reason, request_id=request_id)
                )
        self._pending.clear()
