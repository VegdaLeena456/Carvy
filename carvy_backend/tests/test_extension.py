import asyncio
import json
import unittest

from browser_extension import ExtensionManager
from carvy.tools.base import ToolRegistry
from carvy.tools.extension import extension_tool_specs


class FakeManager:
    def __init__(self):
        self.commands = []

    async def command(self, action, arguments):
        self.commands.append((action, arguments))
        return {"ok": True, "action": action}


class ExtensionToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_extension_specs_dispatch_through_manager(self):
        manager = FakeManager()
        registry = ToolRegistry()
        registry.extend(extension_tool_specs(manager))

        result = await registry.execute("chrome_get_active_tab", {})

        self.assertEqual(manager.commands, [("get_active_tab", {})])
        self.assertEqual(json.loads(result)["ok"], True)

    def test_all_extension_tool_names_are_chrome_tools(self):
        specs = extension_tool_specs(FakeManager())

        self.assertTrue(specs)
        self.assertTrue(all(spec.name.startswith("chrome_") for spec in specs))

    async def test_closing_an_old_connection_does_not_clear_the_new_one(self):
        class BlockingSocket:
            def __init__(self):
                self.released = asyncio.Event()

            async def receive_text(self):
                await self.released.wait()
                raise RuntimeError("closed")

        manager = ExtensionManager()
        old_socket = BlockingSocket()
        new_socket = BlockingSocket()

        old_task = asyncio.create_task(manager.handle_connection(old_socket))
        await asyncio.sleep(0)
        self.assertIs(manager._ws, old_socket)

        new_task = asyncio.create_task(manager.handle_connection(new_socket))
        await asyncio.sleep(0)
        self.assertIs(manager._ws, new_socket)

        old_socket.released.set()
        await old_task
        self.assertIs(manager._ws, new_socket)

        new_socket.released.set()
        await new_task
        self.assertIsNone(manager._ws)


if __name__ == "__main__":
    unittest.main()
