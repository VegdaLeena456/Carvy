"""Execute validated tool steps while recording bounded task state."""

from __future__ import annotations

from typing import Any, Callable, Iterable

from carvy.brain.planner import ValidationResult, validate_tool_call
from carvy.brain.task_state import StepLimitExceeded, TaskState
from carvy.brain.verifier import DefaultVerifier, VerificationResult, Verifier
from carvy.tools.base import ToolRegistry

CallValidator = Callable[[str, Any, ToolRegistry], ValidationResult]


class TaskExecutor:
    """One executor per task/registry pair."""

    def __init__(
        self,
        registry: ToolRegistry,
        task: TaskState,
        *,
        verifier: Verifier | None = None,
        validator: CallValidator = validate_tool_call,
    ) -> None:
        self.registry = registry
        self.task = task
        self.verifier = verifier or DefaultVerifier()
        self.validator = validator

    async def execute_tool(self, name: str, arguments: Any) -> str:
        try:
            step = self.task.start_step(name, arguments if isinstance(arguments, dict) else {})
        except StepLimitExceeded as exc:
            self.task.fail(str(exc))
            return f"TOOL ERROR: {exc}"

        validation = self.validator(name, arguments, self.registry)
        if not validation.ok:
            self.task.finish_step(step, error=validation.reason)
            return f"TOOL ERROR: {validation.reason}"

        content = await self.registry.execute(name, arguments)
        verification: VerificationResult = self.verifier.verify(
            name, arguments, content
        )
        self.task.finish_step(
            step,
            result_chars=len(content),
            error=None if verification.ok else verification.reason,
            verification_ok=verification.ok,
            verification_reason=verification.reason,
        )
        return content

    async def execute_steps(
        self,
        steps: Iterable[tuple[str, dict[str, Any]]],
        *,
        stop_on_error: bool = True,
    ) -> list[str]:
        """Execute a pre-validated sequence and stop at the first failure."""
        results: list[str] = []
        for name, arguments in steps:
            content = await self.execute_tool(name, arguments)
            results.append(content)
            if stop_on_error and content.startswith("TOOL ERROR:"):
                self.task.fail("tool step failed")
                break
        else:
            self.task.complete()
        return results
