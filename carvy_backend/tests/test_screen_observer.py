import base64
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import card_core
from carvy.brain.screen_observer import (
    ScreenObservation,
    ScreenObservationConfig,
    ScreenObserver,
    screen_observation_tool_specs,
)
from carvy.core.conversation import Conversation
from carvy.core.planner import Plan
from carvy.core.untrusted import UNTRUSTED_DESKTOP_END, UNTRUSTED_DESKTOP_START
from carvy.llm.base import LLMProvider, LLMResponse
from carvy.tools.base import ToolRegistry


def _make_b64(label: str = "frame") -> str:
    return base64.b64encode(f"FAKE-JPEG-{label}".encode("ascii")).decode("ascii")


def _make_cached_frame(
    *,
    label: str = "1",
    sequence: int = 1,
    timestamp: float = 100.0,
    changed: bool = True,
    change_score: float = 0.25,
    phash: str = "abcd1234",
    width: int = 1280,
    height: int = 720,
    original_width: int = 1920,
    original_height: int = 1080,
    monitor_index: int = 0,
):
    b64 = _make_b64(label)
    return SimpleNamespace(
        jpeg_base64=b64,
        width=width,
        height=height,
        original_width=original_width,
        original_height=original_height,
        sequence=sequence,
        timestamp=timestamp,
        changed=changed,
        change_score=change_score,
        monitor_index=monitor_index,
        phash=phash,
    )


class FakeDesktopManager:
    def __init__(self, *, connected: bool = True, frame=None, emergency_stopped: bool = False):
        self.connected = connected
        self._frame = frame
        self.emergency_stopped = emergency_stopped
        self.request_observation = AsyncMock(return_value={})

    def latest_frame(self):
        return self._frame


class RecordingStreamProvider(LLMProvider):
    def __init__(self, reply: str = "I see your screen."):
        self.reply = reply
        self.stream_calls = []
        self.chat_calls = []

    async def chat(self, messages, tools=None, options=None):
        self.chat_calls.append({"messages": list(messages), "tools": list(tools or [])})
        return LLMResponse(content=self.reply)

    async def stream(self, messages, tools=None, options=None, on_text=None):
        self.stream_calls.append(list(messages))
        if on_text is not None:
            on_text(self.reply)
        return self.reply


class ScreenObservationModelTests(unittest.TestCase):
    def test_default_config_values(self):
        cfg = ScreenObservationConfig()
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.min_interval_seconds, 1.0)
        self.assertGreater(cfg.max_frame_age_seconds, 0)
        self.assertGreater(cfg.request_fresh_timeout_seconds, 0)

    def test_data_url_and_summary_omit_base64(self):
        b64 = _make_b64("secret-image-bytes")
        obs = ScreenObservation(
            jpeg_base64=b64,
            width=1280,
            height=720,
            original_width=1920,
            original_height=1080,
            sequence=7,
            timestamp=123.456,
            changed=True,
            change_score=0.42,
            monitor_index=1,
            phash="deadbeef",
        )
        self.assertEqual(obs.to_data_url(), f"data:image/jpeg;base64,{b64}")
        summary = obs.summary_text()
        self.assertNotIn(b64, summary)
        self.assertIn(UNTRUSTED_DESKTOP_START, summary)
        self.assertIn(UNTRUSTED_DESKTOP_END, summary)
        self.assertIn("Sequence: 7", summary)
        self.assertIn("1280x720", summary)
        self.assertIn("1920x1080", summary)


class ScreenObserverTests(unittest.IsolatedAsyncioTestCase):
    async def test_throttling_and_force_bypass(self):
        now = 100.0

        def clock():
            return now

        frame1 = _make_cached_frame(label="f1", sequence=1, timestamp=100.0, changed=True)
        manager = FakeDesktopManager(connected=True, frame=frame1)
        observer = ScreenObserver(manager, clock=clock)

        obs1 = await observer.get_observation()
        self.assertIsNotNone(obs1)
        self.assertEqual(obs1.sequence, 1)

        # Within 1.0s throttle window -> None
        now = 100.5
        manager._frame = _make_cached_frame(label="f2", sequence=2, timestamp=100.5, changed=True)
        self.assertIsNone(await observer.get_observation())

        # force=True bypasses throttle and requests a fresh frame
        fresh_b64 = _make_b64("forced")
        manager.request_observation = AsyncMock(
            return_value={
                "frame": {
                    "jpegBase64": fresh_b64,
                    "width": 1280,
                    "height": 720,
                    "originalWidth": 1920,
                    "originalHeight": 1080,
                    "sequence": 3,
                    "timestamp": 100.5,
                    "changed": False,
                    "changeScore": 0.0,
                    "monitorIndex": 0,
                    "phash": "abcd1234",
                }
            }
        )
        forced = await observer.get_observation(force=True, reason="after_click")
        self.assertIsNotNone(forced)
        self.assertEqual(forced.jpeg_base64, fresh_b64)
        self.assertEqual(forced.sequence, 3)
        manager.request_observation.assert_awaited_once()

        # After min_interval_seconds passes -> allowed again
        now = 102.0
        manager._frame = _make_cached_frame(
            label="f4", sequence=4, timestamp=102.0, changed=True, phash="newhash"
        )
        obs4 = await observer.get_observation()
        self.assertIsNotNone(obs4)
        self.assertEqual(obs4.sequence, 4)

    async def test_unchanged_frame_skipped_when_not_forced(self):
        now = 200.0
        frame = _make_cached_frame(
            label="same", sequence=10, timestamp=200.0, changed=False, phash="samehash"
        )
        manager = FakeDesktopManager(connected=True, frame=frame)
        observer = ScreenObserver(manager, clock=lambda: now)

        # First observation always succeeds
        self.assertIsNotNone(await observer.get_observation())

        # Past throttle, still unchanged sequence/phash -> skipped
        now = 205.0
        manager._frame = _make_cached_frame(
            label="same", sequence=10, timestamp=205.0, changed=False, phash="samehash"
        )
        self.assertIsNone(await observer.get_observation())

        # Changed=False with same phash and newer sequence -> skipped
        now = 210.0
        manager._frame = _make_cached_frame(
            label="same", sequence=11, timestamp=210.0, changed=False, phash="samehash"
        )
        self.assertIsNone(await observer.get_observation())

    async def test_requests_fresh_frame_when_cache_empty_or_stale(self):
        now = 500.0
        fresh_b64 = _make_b64("fresh-empty")
        manager = FakeDesktopManager(connected=True, frame=None)
        manager.request_observation = AsyncMock(
            return_value={
                "observation": {
                    "jpegBase64": fresh_b64,
                    "width": 800,
                    "height": 600,
                    "originalWidth": 1600,
                    "originalHeight": 1200,
                    "sequence": 1,
                    "timestamp": 500.0,
                    "changed": True,
                    "changeScore": 1.0,
                    "monitorIndex": 0,
                    "phash": "h1",
                }
            }
        )
        observer = ScreenObserver(manager, clock=lambda: now)

        obs = await observer.get_observation()
        self.assertIsNotNone(obs)
        self.assertEqual(obs.jpeg_base64, fresh_b64)
        manager.request_observation.assert_awaited_once()

        # Stale frame triggers fresh request
        now = 550.0
        manager._frame = _make_cached_frame(label="old", sequence=2, timestamp=500.0)
        stale_fresh_b64 = _make_b64("fresh-stale")
        manager.request_observation = AsyncMock(
            return_value={
                "frame": {
                    "jpegBase64": stale_fresh_b64,
                    "width": 800,
                    "height": 600,
                    "sequence": 3,
                    "timestamp": 550.0,
                    "changed": True,
                    "changeScore": 0.5,
                    "monitorIndex": 0,
                    "phash": "h3",
                }
            }
        )
        obs2 = await observer.get_observation()
        self.assertIsNotNone(obs2)
        self.assertEqual(obs2.jpeg_base64, stale_fresh_b64)
        manager.request_observation.assert_awaited_once()

    async def test_disabled_disconnected_or_emergency_stopped_returns_none(self):
        frame = _make_cached_frame()
        disconnected = FakeDesktopManager(connected=False, frame=frame)
        self.assertIsNone(await ScreenObserver(disconnected).get_observation())

        stopped = FakeDesktopManager(connected=True, frame=frame, emergency_stopped=True)
        self.assertIsNone(await ScreenObserver(stopped).get_observation())

        disabled_cfg = ScreenObservationConfig(enabled=False)
        connected = FakeDesktopManager(connected=True, frame=frame)
        self.assertIsNone(
            await ScreenObserver(connected, config=disabled_cfg).get_observation()
        )

    def test_build_transient_messages_does_not_mutate_conversation(self):
        conv = Conversation()
        conv.add_user("What is on my screen?")
        base = conv.snapshot()
        b64 = _make_b64("transient-only")
        obs = ScreenObservation(
            jpeg_base64=b64,
            width=1280,
            height=720,
            original_width=1920,
            original_height=1080,
            sequence=2,
            timestamp=10.0,
            changed=True,
            change_score=0.3,
            monitor_index=0,
            phash="xyz",
        )

        transient = ScreenObserver.build_transient_messages(
            base, obs, prompt_note="Inspect the latest frame."
        )

        # Transient message contains multimodal parts and image data URL
        last_msg = transient[-1]
        self.assertEqual(last_msg["role"], "user")
        self.assertIsInstance(last_msg["content"], list)
        self.assertEqual(last_msg["content"][0]["type"], "text")
        self.assertEqual(last_msg["content"][0]["text"], "What is on my screen?")
        self.assertIn("Inspect the latest frame.", last_msg["content"][1]["text"])
        self.assertEqual(last_msg["content"][2]["type"], "image_url")
        self.assertEqual(
            last_msg["content"][2]["image_url"]["url"],
            f"data:image/jpeg;base64,{b64}",
        )

        # Original snapshot and Conversation are completely untouched
        self.assertEqual(base[-1]["content"], "What is on my screen?")
        for msg in conv.snapshot():
            self.assertIsInstance(msg["content"], str)
            self.assertNotIn(b64, msg["content"])

    async def test_observe_screen_tool_is_read_only_and_omits_base64(self):
        b64 = _make_b64("tool-frame")
        manager = FakeDesktopManager(connected=True, frame=None)
        manager.request_observation = AsyncMock(
            return_value={
                "frame": {
                    "jpegBase64": b64,
                    "width": 1280,
                    "height": 720,
                    "sequence": 9,
                    "timestamp": 300.0,
                    "changed": True,
                    "changeScore": 0.75,
                    "monitorIndex": 0,
                    "phash": "ph9",
                }
            }
        )
        observer = ScreenObserver(manager, clock=lambda: 300.0)
        registry = ToolRegistry()
        registry.extend(screen_observation_tool_specs(observer))

        spec = registry.spec("observe_screen")
        self.assertIsNotNone(spec)
        self.assertFalse(spec.requires_approval)

        result = await registry.execute(
            "observe_screen", {"force_fresh": True, "reason": "verify_ui"}
        )
        self.assertIn("Sequence: 9", result)
        self.assertNotIn(b64, result)
        self.assertIn(UNTRUSTED_DESKTOP_START, result)
        manager.request_observation.assert_awaited_once()


class CardCoreScreenObservationIntegrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.audit_patch = patch.object(card_core.audit, "record")
        self.audit_patch.start()

    def tearDown(self):
        self.audit_patch.stop()

    async def test_plain_chat_attaches_transient_frame_without_persisting_base64(self):
        frame = _make_cached_frame(label="plain-chat", sequence=5, timestamp=1000.0)
        manager = FakeDesktopManager(connected=True, frame=frame)
        observer = ScreenObserver(manager, clock=lambda: 1000.0)
        provider = RecordingStreamProvider("Your IDE is open.")
        conv = Conversation()
        plan = Plan(prompt="what is on my screen?", use_tools=False)

        with (
            patch.object(card_core, "desktop_agent_manager", manager),
            patch.object(card_core, "get_screen_observer", lambda: observer),
            patch.object(card_core, "get_provider", lambda: provider),
            patch.object(card_core, "build_plan", return_value=plan),
        ):
            reply = await card_core.ask_ollama_with_tools(
                "what is on my screen?", lambda _c: None, conversation=conv
            )

        self.assertEqual(reply, "Your IDE is open.")
        self.assertEqual(len(provider.stream_calls), 1)
        sent_user = provider.stream_calls[0][-1]
        self.assertIsInstance(sent_user["content"], list)
        self.assertTrue(any(p.get("type") == "image_url" for p in sent_user["content"]))

        for msg in conv.snapshot():
            self.assertIsInstance(msg["content"], str)
            self.assertNotIn(frame.jpeg_base64, msg["content"])

    async def test_tool_path_registers_observe_screen_and_keeps_history_clean(self):
        frame = _make_cached_frame(label="tool-path", sequence=6, timestamp=1000.0)
        manager = FakeDesktopManager(connected=True, frame=frame)
        observer = ScreenObserver(manager, clock=lambda: 1000.0)
        provider = RecordingStreamProvider("Tool turn completed.")
        conv = Conversation()
        conv.add_user("check the screen")

        with (
            patch.object(card_core, "desktop_agent_manager", manager),
            patch.object(card_core, "get_screen_observer", lambda: observer),
            patch.object(card_core, "get_provider", lambda: provider),
        ):
            reply = await card_core.ask_with_tools(
                lambda _c: None,
                include_browser=False,
                include_github=False,
                include_notion=False,
                conversation=conv,
            )

        self.assertEqual(reply, "Tool turn completed.")
        self.assertEqual(len(provider.chat_calls), 1)
        call = provider.chat_calls[0]
        tool_names = [t["function"]["name"] for t in call["tools"]]
        self.assertIn("observe_screen", tool_names)

        sent_user = call["messages"][-1]
        self.assertIsInstance(sent_user["content"], list)
        self.assertTrue(any(p.get("type") == "image_url" for p in sent_user["content"]))

        for msg in conv.snapshot():
            self.assertIsInstance(msg["content"], str)
            self.assertNotIn(frame.jpeg_base64, msg["content"])


if __name__ == "__main__":
    unittest.main()
