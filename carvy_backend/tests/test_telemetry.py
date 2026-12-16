import unittest

from carvy.brain.planner import build_task
from carvy.core.telemetry import TelemetryHub


def drain(queue):
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    return events


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    def task(self):
        task, intent = build_task(
            "open the page and summarize it",
            use_tools=True,
            include_browser=True,
        )
        return task, intent

    async def test_subscribe_replays_empty_snapshots(self):
        hub = TelemetryHub()
        queue = hub.subscribe()

        events = drain(queue)

        self.assertEqual([event["type"] for event in events], [
            "mission_snapshot",
            "brain_snapshot",
        ])
        self.assertEqual(events[0]["missions"], [])
        self.assertEqual(events[1]["signals"], [])

    async def test_tracked_task_emits_mission_and_brain_events(self):
        hub = TelemetryHub()
        task, intent = self.task()
        queue = hub.subscribe()
        drain(queue)

        hub.track(task, domains=intent.domains, reasons=intent.reasons)
        step = task.start_step("browser_open", {"url": "https://example.com"})
        task.finish_step(step, result_chars=42)
        task.complete()

        events = drain(queue)
        types = [event["type"] for event in events]
        changes = [
            event.get("change")
            for event in events
            if event["type"] == "mission_event"
        ]

        self.assertEqual(changes, [
            "created",
            "started",
            "step_started",
            "step_finished",
            "completed",
        ])
        self.assertIn("brain_event", types)
        missions = hub.snapshot_missions()
        self.assertEqual(len(missions), 1)
        self.assertEqual(missions[0]["status"], "completed")
        self.assertEqual(missions[0]["domains"], ["browser"])
        self.assertEqual(missions[0]["steps"][0]["tool"], "browser_open")
        signals = hub.snapshot_signals()
        self.assertEqual(signals[0]["region"], "reasoning")
        self.assertEqual(signals[-1]["region"], "memory")

    async def test_failed_step_emits_governance_signal(self):
        hub = TelemetryHub()
        task, intent = self.task()
        queue = hub.subscribe()
        drain(queue)
        hub.track(task, domains=intent.domains)

        step = task.start_step("browser_click", {})
        task.finish_step(step, error="element not found")

        signals = hub.snapshot_signals()
        self.assertEqual(signals[-1]["region"], "governance")
        self.assertIn("element not found", signals[-1]["summary"])
        mission = hub.snapshot_missions()[0]
        self.assertEqual(mission["steps"][0]["status"], "failed")

    async def test_fail_if_active_does_not_overwrite_terminal_task(self):
        hub = TelemetryHub()
        task, intent = self.task()
        hub.track(task, domains=intent.domains)
        task.complete()

        hub.fail_if_active(task, "request failed")

        self.assertEqual(task.status.value, "completed")
        self.assertEqual(hub.snapshot_missions()[0]["status"], "completed")

    async def test_mission_registry_is_bounded(self):
        hub = TelemetryHub(max_missions=2)
        for index in range(3):
            task, intent = self.task()
            task.objective = f"objective-{index}"
            hub.track(task, domains=intent.domains)
            task.complete()

        missions = hub.snapshot_missions()
        self.assertEqual(len(missions), 2)
        self.assertEqual(
            [mission["objective"] for mission in missions],
            ["objective-2", "objective-1"],
        )

    async def test_subscriber_can_unsubscribe(self):
        hub = TelemetryHub()
        queue = hub.subscribe()
        drain(queue)
        hub.unsubscribe(queue)

        hub.signal("reasoning", "intent", "test")

        self.assertTrue(queue.empty())


if __name__ == "__main__":
    unittest.main()
