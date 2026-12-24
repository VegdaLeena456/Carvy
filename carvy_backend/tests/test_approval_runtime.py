import unittest
from unittest.mock import patch

from carvy.brain.task_state import TaskState, TaskStatus
from carvy.core import events
from carvy.core.approval import ApprovalService, preview_arguments
from carvy.core.telemetry import TelemetryHub
from carvy.tools.base import ToolRegistry, ToolSpec


def drain(queue):
    items = []
    while not queue.empty():
        items.append(queue.get_nowait())
    return items


class ApprovalRuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch("carvy.core.approval.audit.record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    def test_preview_arguments_truncates_but_keeps_real_shape(self):
        preview = preview_arguments(
            {
                "repo": "owner/name",
                "path": "notes/today.md",
                "content": "x" * 2500,
                "meta": {"branch": "main"},
            }
        )

        self.assertEqual(preview["repo"], "owner/name")
        self.assertEqual(preview["path"], "notes/today.md")
        self.assertEqual(preview["meta"], {"branch": "main"})
        self.assertIn("+500 chars", preview["content"])

    async def test_approval_event_carries_real_arguments(self):
        sent = []

        async def sender(payload):
            sent.append(payload)

        async def handler(arguments):
            return "created"

        service = ApprovalService(timeout_seconds=0.05, sender=sender)
        registry = ToolRegistry(approval_service=service)
        registry.add(
            ToolSpec(
                name="create_or_update_file",
                description="Create file",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        await registry.execute(
            "create_or_update_file",
            {"path": "hello.txt", "content": "hello world", "message": "add file"},
        )

        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["type"], events.SERVER_APPROVAL_REQUEST)
        self.assertEqual(sent[0]["tool"], "create_or_update_file")
        self.assertEqual(
            sent[0]["arguments"],
            {"path": "hello.txt", "content": "hello world", "message": "add file"},
        )
        self.assertEqual(
            sent[0]["argumentKeys"], ["content", "message", "path"]
        )

    async def test_observer_transitions_task_into_and_out_of_approval(self):
        phases = []
        seen_statuses = []
        service = ApprovalService(timeout_seconds=5.0)

        async def sender(payload):
            service.resolve(payload["requestId"], True, "Approved in test")

        service.set_sender(sender)
        task = TaskState(objective="Create a file", intent="action")

        def observer(phase, tool_name, approved=None):
            phases.append((phase, tool_name, approved))
            if phase == "requested":
                task.await_approval(tool_name)
                seen_statuses.append(task.status)
            else:
                task.resume(approved)
                seen_statuses.append(task.status)

        async def handler(arguments):
            return "created"

        registry = ToolRegistry(
            approval_service=service, approval_observer=observer
        )
        registry.add(
            ToolSpec(
                name="create_or_update_file",
                description="Create file",
                parameters={"type": "object", "properties": {}},
                handler=handler,
            )
        )

        result = await registry.execute("create_or_update_file", {"path": "a.txt"})

        self.assertEqual(result, "created")
        self.assertEqual(
            phases,
            [
                ("requested", "create_or_update_file", None),
                ("resolved", "create_or_update_file", True),
            ],
        )
        self.assertEqual(
            seen_statuses,
            [TaskStatus.WAITING_FOR_APPROVAL, TaskStatus.RUNNING],
        )
        self.assertEqual(task.approval_requests, 1)
        self.assertEqual(task.approval_grants, 1)
        self.assertIsNone(task.pending_approval_tool)

    async def test_telemetry_publishes_waiting_and_resumed(self):
        hub = TelemetryHub()
        task = TaskState(objective="Create a file", intent="action")
        queue = hub.subscribe()
        drain(queue)

        hub.track(task, domains=("github",))
        drain(queue)
        task.start_step("create_or_update_file", {"path": "a.txt"})
        task.await_approval("create_or_update_file")
        task.resume(True)

        published = drain(queue)
        changes = [
            item.get("change")
            for item in published
            if item["type"] == "mission_event"
        ]
        self.assertEqual(
            changes,
            ["started", "step_started", "waiting_approval", "resumed"],
        )
        waiting = next(
            item
            for item in published
            if item["type"] == "mission_event"
            and item.get("change") == "waiting_approval"
        )
        self.assertEqual(waiting["mission"]["status"], "waiting_for_approval")
        self.assertEqual(
            waiting["mission"]["pendingApprovalTool"], "create_or_update_file"
        )
        signals = [
            item["signal"]
            for item in published
            if item["type"] == "brain_event"
        ]
        self.assertEqual(
            [signal["phase"] for signal in signals],
            ["dispatch", "approval", "approval"],
        )


if __name__ == "__main__":
    unittest.main()
