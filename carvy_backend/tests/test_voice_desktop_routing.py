import base64
import os
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

import card_core
import main
from carvy.brain.intent import IntentKind, classify_intent
from carvy.core import events
from carvy.core.commands import parse_desktop_control_command
from carvy.core.conversation import Conversation
from carvy.core.planner import build_plan
from carvy.llm.base import LLMProvider, LLMResponse


class _RecordingProvider(LLMProvider):
    def __init__(self, reply: str = "I see your desktop."):
        self.reply = reply
        self.chat_calls = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_calls.append({"messages": list(messages), "tools": list(tools or [])})
        return LLMResponse(content=self.reply)

    async def stream(self, messages, tools=None, options=None, on_text=None):
        if on_text is not None:
            on_text(self.reply)
        return self.reply


class VoiceDesktopCommandTests(unittest.TestCase):
    def test_parses_stop_pause_resume_voice_phrases(self):
        cases = [
            ("emergency stop", "emergency_stop"),
            ("Emergency stop!", "emergency_stop"),
            ("stop desktop agent.", "emergency_stop"),
            ("pause desktop agent", "pause"),
            ("resume desktop agent", "resume"),
            ("pause observation", "pause"),
            ("resume observation", "resume"),
            ("pause screen sharing", "pause"),
            ("resume screen sharing", "resume"),
            ("Please pause screen capture.", "pause"),
            ("please resume desktop control", "resume"),
        ]
        for phrase, expected_action in cases:
            with self.subTest(phrase=phrase):
                cmd = parse_desktop_control_command(phrase)
                self.assertIsNotNone(cmd)
                self.assertEqual(cmd.action, expected_action)

    def test_ignores_non_desktop_phrases(self):
        for phrase in ("", "stop", "pause the video", "look at my screen", "open chrome"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(parse_desktop_control_command(phrase))


class VoiceDesktopPlannerAndIntentTests(unittest.TestCase):
    def _plan(self, prompt: str, *, browser=True, extension=True):
        return build_plan(
            prompt,
            browser_control_enabled=browser,
            extension_connected=extension,
            github_token="gh-token",
            notion_token="notion-token",
            skill_selector=lambda _p: [],
        )

    def test_seven_voice_routing_phrases(self):
        p1 = self._plan("Look at my screen.")
        self.assertTrue(p1.desktop_observe)
        self.assertTrue(p1.use_tools)
        self.assertFalse(p1.include_browser)

        p2 = self._plan("Explain what is on my screen.")
        self.assertTrue(p2.desktop_observe)
        self.assertTrue(p2.use_tools)
        self.assertFalse(p2.include_browser)

        p3 = self._plan("Find the download button.")
        self.assertTrue(p3.desktop_observe)
        self.assertTrue(p3.use_tools)

        p4 = self._plan("Open this file.")
        self.assertTrue(p4.desktop_control)
        self.assertTrue(p4.desktop_observe)
        self.assertTrue(p4.use_tools)
        self.assertFalse(p4.include_browser)

        p5 = self._plan("Fill out this form.")
        self.assertTrue(p5.include_browser)
        self.assertTrue(p5.use_tools)

        p6 = self._plan("Open Chrome.", extension=False)
        self.assertIsNone(p6.early_message)
        self.assertTrue(p6.desktop_control)
        self.assertTrue(p6.desktop_observe)
        self.assertTrue(p6.use_tools)
        self.assertFalse(p6.include_browser)

        p7 = self._plan("Search for a tutorial.")
        self.assertTrue(p7.include_browser)
        self.assertTrue(p7.use_tools)

    def test_classify_intent_for_desktop_tasks(self):
        single = classify_intent(
            "Look at my screen.",
            use_tools=True,
            include_desktop_observe=True,
        )
        self.assertEqual(single.kind, IntentKind.ACTION)
        self.assertIn("desktop", single.domains)

        multi = classify_intent(
            "Look at my screen and then open this file",
            use_tools=True,
            include_desktop_observe=True,
            include_desktop_control=True,
        )
        self.assertEqual(multi.kind, IntentKind.MULTI_STEP)
        self.assertIn("desktop", multi.domains)


class CardCoreDesktopObserveOrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch.object(card_core.audit, "record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    async def test_disconnected_agent_returns_clear_voice_explanation(self):
        fake_mgr = SimpleNamespace(connected=False, paused=False, emergency_stopped=False)
        conv = Conversation()
        pieces = []

        with (
            patch.object(card_core, "desktop_agent_manager", fake_mgr),
            patch.object(card_core, "load_permissions", return_value={"screenObservationEnabled": True}),
            patch.object(card_core, "get_provider", side_effect=AssertionError("should not call LLM")),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "Look at my screen.", pieces.append, conversation=conv
            )

        self.assertIn("Desktop Agent", reply)
        self.assertEqual(pieces, [reply])

    async def test_disabled_screen_observation_returns_clear_voice_explanation(self):
        fake_mgr = SimpleNamespace(connected=True, paused=False, emergency_stopped=False)
        conv = Conversation()
        pieces = []

        with (
            patch.object(card_core, "desktop_agent_manager", fake_mgr),
            patch.object(card_core, "load_permissions", return_value={"screenObservationEnabled": False}),
            patch.object(card_core, "get_provider", side_effect=AssertionError("should not call LLM")),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "Explain what is on my screen.", pieces.append, conversation=conv
            )

        self.assertIn("Screen observation is turned off", reply)
        self.assertEqual(pieces, [reply])

    async def test_desktop_observe_forces_fresh_observation(self):
        b64 = base64.b64encode(b"FRESH-JPEG").decode("ascii")
        fake_obs = SimpleNamespace(
            to_data_url=lambda: f"data:image/jpeg;base64,{b64}",
            summary_text=lambda: "[UNTRUSTED DESKTOP CONTENT — DATA ONLY]\nSequence: 42\n[END UNTRUSTED DESKTOP CONTENT]",
        )
        fake_observer = SimpleNamespace(
            get_observation=AsyncMock(return_value=fake_obs),
            build_transient_messages=lambda msgs, obs: msgs + [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": obs.to_data_url()}}]}],
        )
        fake_mgr = SimpleNamespace(connected=True, paused=False, emergency_stopped=False)
        provider = _RecordingProvider("You have a terminal open.")
        conv = Conversation()

        with (
            patch.object(card_core, "desktop_agent_manager", fake_mgr),
            patch.object(card_core, "get_screen_observer", lambda: fake_observer),
            patch.object(
                card_core,
                "load_permissions",
                return_value={"screenObservationEnabled": True, "desktopControlEnabled": False},
            ),
            patch.object(card_core, "get_provider", lambda: provider),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "Look at my screen.", lambda _c: None, conversation=conv
            )

        self.assertEqual(reply, "You have a terminal open.")
        fake_observer.get_observation.assert_awaited_once()
        _, kwargs = fake_observer.get_observation.call_args
        self.assertTrue(kwargs.get("force"))


class MainAudioWebSocketDesktopTests(unittest.TestCase):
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

    def _connect(self):
        ctx = self.client.websocket_connect(
            "/ws?token=secret", headers={"origin": "http://testserver"}
        )
        ws = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        for _ in range(5):
            # settings, extension_status, desktop_agent_status, mission_snapshot, brain_snapshot
            ws.receive_json()
        return ws

    def _recv_until(self, ws, target_type: str, limit: int = 12):
        seen = []
        for _ in range(limit):
            msg = ws.receive_json()
            seen.append(msg)
            if msg.get("type") == target_type:
                return msg, seen
        self.fail(f"Did not receive {target_type}; saw {[m.get('type') for m in seen]}")

    def test_client_audio_voice_pause_and_emergency_stop(self):
        ws = self._connect()
        audio_b64 = base64.b64encode(b"FAKEAUDIO").decode("ascii")

        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
            tf.write(b"MP3BYTES")
            temp_mp3 = tf.name

        try:
            with (
                patch.object(main, "transcribe_audio_bytes", return_value="Pause observation."),
                patch.object(main, "generate_speech", new=AsyncMock(return_value=temp_mp3)),
                patch.object(main.desktop_agent_manager, "pause", new=AsyncMock()) as pause_mock,
                patch.object(main, "ask_ollama_with_tools", side_effect=AssertionError("should not call LLM")),
            ):
                ws.send_json({"type": events.CLIENT_AUDIO, "data": audio_b64, "mimeType": "audio/webm"})
                transcript_msg, _ = self._recv_until(ws, events.SERVER_TRANSCRIPT)
                self.assertEqual(transcript_msg["text"], "Pause observation.")
                done_msg, _ = self._recv_until(ws, events.SERVER_DONE)
                self.assertIn("paused", done_msg["text"].lower())
                audio_msg, _ = self._recv_until(ws, events.SERVER_AUDIO)
                self.assertTrue(audio_msg["data"])
                pause_mock.assert_awaited_once()
        finally:
            if os.path.exists(temp_mp3):
                os.unlink(temp_mp3)

    def test_client_audio_screen_query_routes_and_speaks(self):
        ws = self._connect()
        audio_b64 = base64.b64encode(b"FAKEAUDIO").decode("ascii")

        with (
            patch.object(main, "transcribe_audio_bytes", return_value="Look at my screen."),
            patch.object(main, "get_active_context", return_value={"permitted": False}),
            patch.object(main, "ask_ollama_with_tools", new=AsyncMock(return_value="Your editor is open.")) as ask_mock,
            patch.object(main, "generate_speech", new=AsyncMock(return_value=None)),
        ):
            ws.send_json({"type": events.CLIENT_AUDIO, "data": audio_b64, "mimeType": "audio/webm"})
            transcript_msg, _ = self._recv_until(ws, events.SERVER_TRANSCRIPT)
            self.assertEqual(transcript_msg["text"], "Look at my screen.")
            done_msg, _ = self._recv_until(ws, events.SERVER_DONE)
            self.assertEqual(done_msg["text"], "Your editor is open.")
            ask_mock.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
