"""Reusable multi-step tool loop for any LLM provider and tool registry."""

from __future__ import annotations

from typing import Any, Callable

from carvy.brain.executor import TaskExecutor
from carvy.core.untrusted import wrap_tool_output
from carvy.llm.base import LLMProvider
from carvy.llm.errors import is_context_error
from carvy.tools.base import ToolRegistry
from carvy.tools.messages import (
    compact_tool_messages,
    prepare_tool_arguments,
    truncate_tool_text,
)

STOP_TOOL_MESSAGE = (
    "Stop calling tools. Report what you found and did, and state clearly "
    "whether the user's request was completed. If it was not, say exactly "
    "what blocked it."
)


async def run_tool_loop(
    provider: LLMProvider,
    registry: ToolRegistry,
    messages: list[Any],
    on_text: Callable[[str], None],
    *,
    max_rounds: int = 10,
    max_tool_result_chars: int = 12000,
    result_hint: Callable[[str], str | None] | None = None,
    executor: TaskExecutor | None = None,
) -> str:
    """Run model/tool rounds until the model answers without a tool call."""
    schemas = registry.schemas()

    for _ in range(max_rounds):
        try:
            response = await provider.chat(messages=messages, tools=schemas)
        except Exception as exc:
            if not is_context_error(exc):
                raise
            print("→ Prompt overflowed the context; compacting tool results and retrying")
            compact_tool_messages(messages, max_chars=max_tool_result_chars)
            response = await provider.chat(messages=messages, tools=schemas)

        if not response.tool_calls:
            reply = response.content or ""
            if reply:
                on_text(reply)
            if executor is not None:
                if reply.strip():
                    executor.task.complete()
                else:
                    executor.task.fail("empty final reply")
            return reply

        if response.raw is not None:
            messages.append(response.raw)

        for tool_call in response.tool_calls:
            tool_name = tool_call.name
            arguments = prepare_tool_arguments(tool_name, tool_call.arguments)
            print(f"→ Using tool: {tool_name} | {arguments}")

            if executor is not None:
                content_text = await executor.execute_tool(tool_name, arguments)
            else:
                content_text = await registry.execute(tool_name, arguments)
            content_text = truncate_tool_text(content_text, max_tool_result_chars)
            is_error = content_text.startswith("TOOL ERROR:")
            content_text = wrap_tool_output(content_text)
            if result_hint is not None and not is_error:
                hint = result_hint(tool_name)
                if hint:
                    content_text += hint

            messages.append(
                {
                    "role": "tool",
                    "tool_name": tool_name,
                    "content": content_text,
                }
            )

    if executor is not None:
        executor.task.fail("tool round limit reached")
    messages.append({"role": "user", "content": STOP_TOOL_MESSAGE})
    return await provider.stream(messages=messages, on_text=on_text)
