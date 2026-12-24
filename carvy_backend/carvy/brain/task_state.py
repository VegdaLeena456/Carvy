"""Bounded task state and execution tracking for one assistant turn."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

DEFAULT_MAX_TASK_STEPS = 50
MAX_ERROR_CHARS = 500

TaskObserver = Callable[["TaskState", str, "TaskStep | None"], None]


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class StepLimitExceeded(RuntimeError):
    """Raised when a task tries to record more than its configured steps."""


@dataclass
class TaskStep:
    index: int
    tool: str
    argument_keys: tuple[str, ...]
    status: StepStatus = StepStatus.RUNNING
    result_chars: int = 0
    error: str | None = None
    verification_ok: bool | None = None
    verification_reason: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None


@dataclass
class TaskState:
    """Per-turn state; never shared between sessions."""

    objective: str
    intent: str
    max_steps: int = DEFAULT_MAX_TASK_STEPS
    status: TaskStatus = TaskStatus.PENDING
    steps: list[TaskStep] = field(default_factory=list)
    approval_requests: int = 0
    approval_grants: int = 0
    pending_approval_tool: str | None = None
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    observer: TaskObserver | None = field(
        default=None, repr=False, compare=False
    )

    def _notify(self, change: str, step: TaskStep | None = None) -> None:
        if self.observer is None:
            return
        try:
            self.observer(self, change, step)
        except Exception:
            # Telemetry must never break task execution.
            pass

    def start(self) -> None:
        if self.status is TaskStatus.PENDING:
            self.status = TaskStatus.RUNNING
            self._notify("started")

    def await_approval(self, tool_name: str) -> None:
        if self.status in {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
        }:
            return
        self.pending_approval_tool = str(tool_name)
        self.approval_requests += 1
        self.status = TaskStatus.WAITING_FOR_APPROVAL
        self._notify("waiting_approval")

    def resume(self, approved: bool | None = None) -> None:
        if self.status is not TaskStatus.WAITING_FOR_APPROVAL:
            return
        self.pending_approval_tool = None
        if approved is True:
            self.approval_grants += 1
        self.status = TaskStatus.RUNNING
        self._notify("resumed")

    def start_step(self, tool: str, arguments: dict[str, Any]) -> TaskStep:
        if len(self.steps) >= self.max_steps:
            raise StepLimitExceeded(
                f"task step limit reached ({self.max_steps})"
            )
        self.start()
        step = TaskStep(
            index=len(self.steps) + 1,
            tool=str(tool),
            argument_keys=tuple(sorted(str(key) for key in arguments)),
        )
        self.steps.append(step)
        self._notify("step_started", step)
        return step

    def finish_step(
        self,
        step: TaskStep,
        *,
        result_chars: int = 0,
        error: str | None = None,
        verification_ok: bool | None = None,
        verification_reason: str | None = None,
    ) -> None:
        step.result_chars = max(0, int(result_chars))
        step.error = _short(error)
        step.verification_ok = verification_ok
        step.verification_reason = _short(verification_reason)
        step.status = StepStatus.FAILED if error else StepStatus.COMPLETED
        step.finished_at = time.time()
        self._notify("step_finished", step)

    def complete(self) -> None:
        if self.status in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            return
        self.pending_approval_tool = None
        self.status = TaskStatus.COMPLETED
        self.finished_at = time.time()
        self._notify("completed")

    def fail(self, reason: str) -> None:
        if self.status is TaskStatus.CANCELLED:
            return
        self.pending_approval_tool = None
        self.status = TaskStatus.FAILED
        self.finished_at = time.time()
        failure = TaskStep(
            index=len(self.steps) + 1,
            tool="task",
            argument_keys=(),
            status=StepStatus.FAILED,
            error=_short(reason),
            finished_at=self.finished_at,
        )
        self.steps.append(failure)
        self._notify("failed", failure)

    def cancel(self, reason: str = "cancelled") -> None:
        if self.status is TaskStatus.COMPLETED:
            return
        self.pending_approval_tool = None
        self.status = TaskStatus.CANCELLED
        self.finished_at = time.time()
        for step in self.steps:
            if step.status is StepStatus.RUNNING:
                step.status = StepStatus.SKIPPED
                step.error = _short(reason)
                step.finished_at = self.finished_at
        self._notify("cancelled")

    @property
    def failed_steps(self) -> int:
        return sum(1 for step in self.steps if step.status is StepStatus.FAILED)

    @property
    def completed_steps(self) -> int:
        return sum(
            1 for step in self.steps if step.status is StepStatus.COMPLETED
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "intent": self.intent,
            "status": self.status.value,
            "createdAt": self.created_at,
            "finishedAt": self.finished_at,
            "approvalRequests": self.approval_requests,
            "approvalGrants": self.approval_grants,
            "pendingApprovalTool": self.pending_approval_tool,
            "steps": [
                {
                    "index": step.index,
                    "tool": step.tool,
                    "argumentKeys": list(step.argument_keys),
                    "status": step.status.value,
                    "resultChars": step.result_chars,
                    "error": step.error,
                    "verificationOk": step.verification_ok,
                    "verificationReason": step.verification_reason,
                    "startedAt": step.started_at,
                    "finishedAt": step.finished_at,
                }
                for step in self.steps
            ],
        }


def _short(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text[:MAX_ERROR_CHARS]
