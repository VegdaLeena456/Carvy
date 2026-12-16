"""Assistant orchestration for plain text conversations."""

from __future__ import annotations

from typing import Any

from carvy.llm.base import LLMProvider, TextCallback

from .conversation import Conversation


class Assistant:
    """Binds one provider to one conversation.

    Tool-enabled execution is handled by the planner and the shared tool loop;
    this class covers the plain-chat path.
    """

    def __init__(self, provider: LLMProvider, conversation: Conversation) -> None:
        self.provider = provider
        self.conversation = conversation

    async def respond(
        self,
        prompt: str,
        on_text: TextCallback | None = None,
        extra_context: str | None = None,
    ) -> str:
        prompt = (prompt or "").strip()
        if not prompt:
            return ""

        self.conversation.add_user(prompt)
        messages = self.conversation.snapshot()
        if extra_context:
            _append_system_context(messages, extra_context)

        try:
            reply = await self.provider.stream(messages, on_text=on_text)
        except Exception:
            self.conversation.remove_last("user")
            raise

        reply = reply or ""
        if reply.strip():
            self.conversation.add_assistant(reply)
            self.conversation.trim()
        else:
            self.conversation.remove_last("user")
        return reply


def _append_system_context(
    messages: list[dict[str, Any]], extra_context: str
) -> None:
    """Attach trusted-by-policy context to the system message.

    Sanitisation of untrusted desktop content is handled in Stage 5/7; this
    preserves the current prompt shape while the session refactor lands.
    """
    if messages and messages[0].get("role") == "system":
        messages[0]["content"] = (
            str(messages[0].get("content", "")) + "\n\n" + extra_context
        )
    else:
        messages.insert(0, {"role": "system", "content": extra_context})
