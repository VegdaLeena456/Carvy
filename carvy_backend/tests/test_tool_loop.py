import unittest

from carvy.core.tool_loop import STOP_TOOL_MESSAGE, run_tool_loop
from carvy.core.untrusted import UNTRUSTED_TOOL_END, UNTRUSTED_TOOL_START
from carvy.llm.base import LLMContextError, LLMProvider, LLMResponse, ToolCall
from carvy.tools.base import ToolRegistry, ToolSpec


class ScriptedProvider(LLMProvider):
    def __init__(self, responses):
        self.responses = list(responses)
        self.chat_messages = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_messages.append(list(messages))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response

    async def stream(self, messages, tools=None, options=None, on_text=None):
        if on_text is not None:
            on_text("final answer")
        return "final answer"


async def echo_handler(arguments):
    return "echo:" + str(arguments.get("value"))


def registry():
    result = ToolRegistry()
    result.add(
        ToolSpec(
            name="echo",
            description="",
            parameters={"type": "object", "properties": {}},
            handler=echo_handler,
        )
    )
    return result


class ToolLoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_executes_tool_then_returns_model_answer(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "1"})],
                    raw={"role": "assistant", "content": "", "tool_calls": ["echo"]},
                ),
                LLMResponse(content="done", raw={"role": "assistant", "content": "done"}),
            ]
        )
        pieces = []
        messages = [{"role": "user", "content": "use echo"}]

        reply = await run_tool_loop(provider, registry(), messages, pieces.append)

        self.assertEqual(reply, "done")
        self.assertEqual(pieces, ["done"])
        self.assertIn(
            {
                "role": "tool",
                "tool_name": "echo",
                "content": f"{UNTRUSTED_TOOL_START}\necho:1\n{UNTRUSTED_TOOL_END}",
            },
            messages,
        )

    async def test_successful_result_includes_hint(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "1"})],
                    raw={"role": "assistant"},
                ),
                LLMResponse(content="done"),
            ]
        )
        messages = [{"role": "user", "content": "use echo"}]

        await run_tool_loop(
            provider,
            registry(),
            messages,
            lambda _piece: None,
            result_hint=lambda _name: "\nHINT",
        )

        self.assertEqual(
            messages[-1]["content"],
            f"{UNTRUSTED_TOOL_START}\necho:1\n{UNTRUSTED_TOOL_END}\nHINT",
        )

    async def test_context_overflow_compacts_and_retries(self):
        provider = ScriptedProvider(
            [
                LLMContextError("context length exceeded"),
                LLMResponse(content="after retry"),
            ]
        )
        messages = [{"role": "user", "content": "hi"}]
        pieces = []

        reply = await run_tool_loop(provider, registry(), messages, pieces.append)

        self.assertEqual(reply, "after retry")
        self.assertEqual(pieces, ["after retry"])
        self.assertEqual(len(provider.chat_messages), 2)

    async def test_round_limit_forces_final_answer(self):
        provider = ScriptedProvider(
            [
                LLMResponse(
                    tool_calls=[ToolCall("echo", {"value": "x"})],
                    raw={"role": "assistant"},
                )
            ]
        )
        messages = [{"role": "user", "content": "loop"}]

        reply = await run_tool_loop(
            provider, registry(), messages, lambda _piece: None, max_rounds=1
        )

        self.assertEqual(reply, "final answer")
        self.assertEqual(messages[-1], {"role": "user", "content": STOP_TOOL_MESSAGE})


if __name__ == "__main__":
    unittest.main()
