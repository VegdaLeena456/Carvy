"""Task construction and independent validation of model-proposed tool calls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from carvy.brain.intent import Intent, classify_intent
from carvy.brain.task_state import DEFAULT_MAX_TASK_STEPS, TaskState
from carvy.tools.base import ToolRegistry

MAX_OBJECTIVE_CHARS = 500


@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    reason: str = ""


def build_task(
    prompt: str,
    *,
    use_tools: bool,
    include_browser: bool = False,
    include_github: bool = False,
    include_notion: bool = False,
    include_desktop_observe: bool = False,
    include_desktop_control: bool = False,
    max_steps: int = DEFAULT_MAX_TASK_STEPS,
) -> tuple[TaskState, Intent]:
    intent = classify_intent(
        prompt,
        use_tools=use_tools,
        include_browser=include_browser,
        include_github=include_github,
        include_notion=include_notion,
        include_desktop_observe=include_desktop_observe,
        include_desktop_control=include_desktop_control,
    )
    task = TaskState(
        objective=(prompt or "").strip()[:MAX_OBJECTIVE_CHARS],
        intent=intent.kind.value,
        max_steps=max(1, int(max_steps)),
    )
    return task, intent


def validate_tool_call(
    name: str, arguments: Any, registry: ToolRegistry
) -> ValidationResult:
    """Validate a model-proposed call before execution.

    The model may choose a tool, but it cannot bypass registry membership or
    required-argument checks. Deep schema/type validation belongs to Stage 4.
    """
    if not isinstance(name, str) or not name.strip():
        return ValidationResult(False, "tool name is missing")

    spec = registry.spec(name)
    if spec is None:
        return ValidationResult(
            False, f"tool '{name}' is not available in this request"
        )

    if not isinstance(arguments, dict):
        return ValidationResult(False, "tool arguments must be an object")

    parameters = spec.parameters or {}
    required = parameters.get("required") or []
    missing = [
        str(key)
        for key in required
        if isinstance(key, str) and key not in arguments
    ]
    if missing:
        return ValidationResult(
            False,
            "missing required argument(s): " + ", ".join(sorted(missing)),
        )

    properties = parameters.get("properties") or {}
    if isinstance(properties, dict):
        for key, value in arguments.items():
            schema = properties.get(key)
            if not isinstance(schema, dict):
                continue
            expected_type = schema.get("type")
            if expected_type and not _matches_json_type(value, str(expected_type)):
                return ValidationResult(
                    False,
                    f"argument '{key}' must be of type {expected_type}",
                )
            enum_values = schema.get("enum")
            if isinstance(enum_values, list) and value not in enum_values:
                return ValidationResult(
                    False,
                    f"argument '{key}' must be one of {enum_values}",
                )
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                minimum = schema.get("minimum")
                maximum = schema.get("maximum")
                if minimum is not None and value < minimum:
                    return ValidationResult(
                        False,
                        f"argument '{key}' must be >= {minimum}",
                    )
                if maximum is not None and value > maximum:
                    return ValidationResult(
                        False,
                        f"argument '{key}' must be <= {maximum}",
                    )

    return ValidationResult(True)


def _matches_json_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return True
