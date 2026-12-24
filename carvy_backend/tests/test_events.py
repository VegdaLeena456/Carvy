import unittest

from carvy.core import events


class EventTests(unittest.TestCase):
    def test_status(self):
        self.assertEqual(events.status(events.STATUS_THINKING), {
            "type": "status",
            "status": "thinking",
        })

    def test_token_and_done(self):
        self.assertEqual(events.token("abc"), {"type": "token", "content": "abc"})
        self.assertEqual(events.done("full"), {"type": "done", "text": "full"})

    def test_error(self):
        self.assertEqual(events.error("bad"), {"type": "error", "message": "bad"})

    def test_audio_and_transcript(self):
        self.assertEqual(
            events.audio("abc", "audio/mp3"),
            {"type": "audio", "data": "abc", "mimeType": "audio/mp3"},
        )
        self.assertEqual(
            events.transcript("hello"),
            {"type": "transcript", "text": "hello"},
        )

    def test_mission_and_brain_events(self):
        mission = {"id": "mission-1", "status": "running"}
        self.assertEqual(
            events.mission_snapshot([mission]),
            {"type": "mission_snapshot", "missions": [mission]},
        )
        self.assertEqual(
            events.mission_event(mission, "step_started", 2),
            {
                "type": "mission_event",
                "mission": mission,
                "change": "step_started",
                "stepIndex": 2,
            },
        )
        signal = {"id": "signal-1", "region": "execution"}
        self.assertEqual(
            events.brain_snapshot([signal]),
            {"type": "brain_snapshot", "signals": [signal]},
        )
        self.assertEqual(
            events.brain_event(signal),
            {"type": "brain_event", "signal": signal},
        )

    def test_settings_and_context(self):
        perms = {"browserControl": False}
        self.assertEqual(
            events.settings(perms),
            {"type": "settings", "permissions": perms},
        )
        context = {"permitted": True}
        self.assertEqual(
            events.context_preview(context),
            {"type": "context_preview", "context": context},
        )
        self.assertEqual(
            events.extension_status(True),
            {"type": "extension_status", "connected": True},
        )

    def test_approval_request_includes_real_arguments(self):
        payload = events.approval_request(
            "apr-1",
            "create_or_update_file",
            ["path"],
            source="mcp",
            reason="mutating",
            arguments={"path": "README.md"},
        )
        self.assertEqual(payload["type"], "approval_request")
        self.assertEqual(payload["requestId"], "apr-1")
        self.assertEqual(payload["tool"], "create_or_update_file")
        self.assertEqual(payload["source"], "mcp")
        self.assertEqual(payload["reason"], "mutating")
        self.assertEqual(payload["arguments"], {"path": "README.md"})


if __name__ == "__main__":
    unittest.main()
