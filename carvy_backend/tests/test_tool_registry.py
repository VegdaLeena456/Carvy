import unittest

from carvy.tools.base import REPEATED_CALL_MESSAGE, ToolRegistry, ToolSpec


async def echo_handler(arguments):
    return "echo:" + str(arguments.get("value"))


class ToolRegistryTests(unittest.IsolatedAsyncioTestCase):
    def registry(self):
        registry = ToolRegistry()
        registry.add(
            ToolSpec(
                name="echo",
                description="Echo a value",
                parameters={
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                },
                handler=echo_handler,
            )
        )
        return registry

    def test_schema_is_ollama_compatible(self):
        schema = self.registry().schemas()[0]

        self.assertEqual(schema["type"], "function")
        self.assertEqual(schema["function"]["name"], "echo")
        self.assertEqual(schema["function"]["parameters"]["type"], "object")

    async def test_dispatches_to_handler_with_arguments(self):
        result = await self.registry().execute("echo", {"value": 7})

        self.assertEqual(result, "echo:7")

    async def test_unknown_tool_returns_tool_error(self):
        result = await self.registry().execute("missing", {})

        self.assertIn("'missing' is not available", result)
        self.assertTrue(result.startswith("TOOL ERROR:"))

    async def test_identical_call_is_blocked_after_two_tries(self):
        registry = self.registry()

        first = await registry.execute("echo", {"value": "x"})
        second = await registry.execute("echo", {"value": "x"})
        third = await registry.execute("echo", {"value": "x"})

        self.assertEqual(first, "echo:x")
        self.assertEqual(second, "echo:x")
        self.assertEqual(third, REPEATED_CALL_MESSAGE)

    async def test_different_arguments_are_not_blocked(self):
        registry = self.registry()

        await registry.execute("echo", {"value": "a"})
        await registry.execute("echo", {"value": "a"})
        result = await registry.execute("echo", {"value": "b"})

        self.assertEqual(result, "echo:b")

    async def test_handler_error_is_returned_to_the_model(self):
        async def failing(_arguments):
            raise RuntimeError("boom")

        registry = ToolRegistry()
        registry.add(
            ToolSpec(
                name="fail",
                description="",
                parameters={"type": "object", "properties": {}},
                handler=failing,
                error_hint="Try again.",
            )
        )

        result = await registry.execute("fail", {})

        self.assertIn("RuntimeError: boom", result)
        self.assertIn("Try again.", result)

    async def test_audit_callback_receives_tool_call(self):
        calls = []
        registry = ToolRegistry(
            audit_callback=lambda name, args, source: calls.append(
                (name, args, source)
            )
        )
        registry.add(
            ToolSpec(
                name="echo",
                description="",
                parameters={"type": "object", "properties": {}},
                handler=echo_handler,
                source="test",
            )
        )

        await registry.execute("echo", {"value": "x"})

        self.assertEqual(calls, [("echo", {"value": "x"}, "test")])

    async def test_audit_callback_errors_do_not_break_tool_call(self):
        def broken(_name, _args, _source):
            raise RuntimeError("audit down")

        registry = ToolRegistry(audit_callback=broken)
        registry.add(
            ToolSpec(
                name="echo",
                description="",
                parameters={"type": "object", "properties": {}},
                handler=echo_handler,
            )
        )

        self.assertEqual(await registry.execute("echo", {"value": "x"}), "echo:x")

    async def test_last_registration_wins(self):
        registry = self.registry()

        async def replacement(_arguments):
            return "replaced"

        registry.add(
            ToolSpec(
                name="echo",
                description="",
                parameters={"type": "object", "properties": {}},
                handler=replacement,
            )
        )

        self.assertEqual(await registry.execute("echo", {"value": "x"}), "replaced")


if __name__ == "__main__":
    unittest.main()
