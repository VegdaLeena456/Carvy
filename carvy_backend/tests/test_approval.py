import asyncio
import unittest
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import main
from carvy.core import events
from carvy.core.approval import ApprovalService
from carvy.tools.base import ToolRegistry, ToolSpec


class ApprovalGateTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch("carvy.core.approval.audit.record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    async def test_read_only_tool_bypasses_approval(self):
        called = []

        async def handler(args):
            called.append(args)
            return "ok"

        registry = ToolRegistry()
        registry.add(
            ToolSpec(
                name="chrome_get_active_tab",
                description="Read tab",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute("chrome_get_active_tab", {})
        self.assertEqual(result, "ok")
        self.assertEqual(called, [{}])

    async def test_mutating_tool_is_denied_without_approver(self):
        called = []

        async def handler(args):
            called.append(args)
            return "clicked"

        registry = ToolRegistry()
        registry.add(
            ToolSpec(
                name="chrome_click",
                description="Click element",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute("chrome_click", {"selector": "#btn"})
        self.assertTrue(result.startswith("TOOL ERROR: Approval denied"))
        self.assertEqual(called, [])

    async def test_mutating_tool_times_out_and_denies(self):
        called = []
        sent = []

        async def handler(args):
            called.append(args)
            return "clicked"

        async def sender(payload):
            sent.append(payload)

        service = ApprovalService(timeout_seconds=0.05, sender=sender)
        registry = ToolRegistry(approval_service=service)
        registry.add(
            ToolSpec(
                name="chrome_click",
                description="Click element",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute("chrome_click", {"selector": "#btn"})
        self.assertIn("timed out", result.lower())
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["type"], events.SERVER_APPROVAL_REQUEST)
        self.assertEqual(sent[0]["tool"], "chrome_click")
        self.assertEqual(called, [])

    async def test_explicit_deny_blocks_execution(self):
        called = []

        async def handler(args):
            called.append(args)
            return "deleted"

        service = ApprovalService(timeout_seconds=5.0)

        async def sender(payload):
            service.resolve(payload["requestId"], False, "User rejected delete")

        service.set_sender(sender)
        registry = ToolRegistry(approval_service=service)
        registry.add(
            ToolSpec(
                name="API-delete-a-block",
                description="Delete block",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute("API-delete-a-block", {"block_id": "123"})
        self.assertIn("User rejected delete", result)
        self.assertEqual(called, [])

    async def test_explicit_approve_allows_execution(self):
        called = []

        async def handler(args):
            called.append(args)
            return "uploaded"

        service = ApprovalService(timeout_seconds=5.0)

        async def sender(payload):
            self.assertEqual(payload["argumentKeys"], ["file_path", "selector"])
            self.assertEqual(
                payload["arguments"],
                {"selector": "input", "file_path": "/tmp/a.txt"},
            )
            service.resolve(payload["requestId"], True)

        service.set_sender(sender)
        registry = ToolRegistry(approval_service=service)
        registry.add(
            ToolSpec(
                name="upload_file",
                description="Upload file",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute(
            "upload_file", {"selector": "input", "file_path": "/tmp/a.txt"}
        )
        self.assertEqual(result, "uploaded")
        self.assertEqual(called, [{"selector": "input", "file_path": "/tmp/a.txt"}])


class WebSocketApprovalRoundTripTests(unittest.TestCase):
    def setUp(self):
        settings = replace(
            main._settings,
            auth_token="secret",
            extension_token="",
            allowed_origins=("http://testserver",),
        )
        self.settings_patch = patch.object(main, "_settings", settings)
        self.settings_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.settings_patch.stop()

    def test_ws_approval_response_round_trip(self):
        executed = []

        async def fake_ask(
            prompt, on_text, desktop_context=None, conversation=None, approval_service=None
        ):
            self.assertIsNotNone(approval_service)
            decision = await approval_service.request_approval(
                "chrome_click", {"selector": "#submit"}, source="chrome_extension"
            )
            self.assertTrue(decision.approved)
            executed.append("clicked")
            on_text("Clicked submit.")
            return "Clicked submit."

        with (
            patch.object(main, "get_active_context", return_value={"permitted": False}),
            patch.object(main, "ask_ollama_with_tools", side_effect=fake_ask),
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            with self.client.websocket_connect(
                "/ws?token=secret", headers={"origin": "http://testserver"}
            ) as ws:
                # Drain initial connect frames
                for _ in range(4):
                    ws.receive_json()

                ws.send_json({"type": "text", "text": "click submit"})
                approval_req = None
                for _ in range(6):
                    msg = ws.receive_json()
                    if msg.get("type") == events.SERVER_APPROVAL_REQUEST:
                        approval_req = msg
                        break
                self.assertIsNotNone(approval_req)
                self.assertEqual(approval_req["tool"], "chrome_click")

                ws.send_json(
                    {
                        "type": events.CLIENT_APPROVAL_RESPONSE,
                        "requestId": approval_req["requestId"],
                        "approved": True,
                    }
                )

                done_msg = None
                for _ in range(6):
                    msg = ws.receive_json()
                    if msg.get("type") == events.SERVER_DONE:
                        done_msg = msg
                        break
                self.assertIsNotNone(done_msg)
                self.assertEqual(done_msg["text"], "Clicked submit.")
                self.assertEqual(executed, ["clicked"])


if __name__ == "__main__":
    unittest.main()
