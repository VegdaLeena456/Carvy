from __future__ import annotations

import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np

from carvy.desktop_agent import (
    CaptureError,
    CaptureState,
    CapturedFrame,
    DXcamCaptureBackend,
    ResolutionChangeError,
    ScreenCaptureBackend,
    ScreenCaptureEngine,
    create_capture_backend,
)
from desktop_agent import DesktopAgent, build_parser


def _wait_until(predicate, timeout: float = 2.0, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


class FakeBackend(ScreenCaptureBackend):
    """Configurable in-memory backend for ScreenCaptureEngine unit tests."""

    def __init__(
        self,
        scripted_actions: list[object] | None = None,
        *,
        name: str = "fake",
        monitor_index: int = 0,
        open_delay: float = 0.0,
        open_error: Exception | None = None,
        initial_resolution: tuple[int, int] | None = None,
    ) -> None:
        self._name = name
        self._monitor_index = monitor_index
        self._open_delay = open_delay
        self._open_error = open_error
        self._resolution = initial_resolution
        self._is_open = False

        self.scripted_actions = list(scripted_actions or [])
        self.open_calls = 0
        self.grab_calls = 0
        self.close_calls = 0

    @property
    def name(self) -> str:
        return self._name

    @property
    def monitor_index(self) -> int:
        return self._monitor_index

    @property
    def resolution(self) -> tuple[int, int] | None:
        return self._resolution

    @property
    def is_open(self) -> bool:
        return self._is_open

    def open(self) -> None:
        self.open_calls += 1
        if self._open_delay > 0:
            time.sleep(self._open_delay)
        if self._open_error is not None:
            raise self._open_error
        self._is_open = True

    def grab(self) -> np.ndarray | None:
        if not self._is_open:
            raise CaptureError("FakeBackend is not open")
        self.grab_calls += 1
        if self.scripted_actions:
            action = self.scripted_actions.pop(0)
            if callable(action):
                action = action()
            if isinstance(action, Exception):
                raise action
            if action is None:
                return None
            self._resolution = (int(action.shape[1]), int(action.shape[0]))
            return action
        # Default steady 4x6 RGB frame
        frame = np.full((4, 6, 3), 42, dtype=np.uint8)
        self._resolution = (6, 4)
        return frame

    def close(self) -> None:
        self.close_calls += 1
        self._is_open = False


class CaptureFactoryTests(unittest.TestCase):
    def test_create_dxcam_backend_defaults_and_monitor_alias(self) -> None:
        backend = create_capture_backend("dxcam", monitor_index=1, output_color="bgr")
        self.assertIsInstance(backend, DXcamCaptureBackend)
        self.assertEqual(backend.name, "dxcam")
        self.assertEqual(backend.monitor_index, 1)

    def test_create_wgc_raises_not_implemented(self) -> None:
        with self.assertRaises(NotImplementedError):
            create_capture_backend("wgc")

    def test_create_unknown_backend_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            create_capture_backend("unknown_backend")


class DXcamCaptureBackendTests(unittest.TestCase):
    def test_open_grab_static_and_close_release_resources(self) -> None:
        fake_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        fake_camera = MagicMock()
        fake_camera.width = 1920
        fake_camera.height = 1080
        fake_camera.is_capturing = False
        fake_camera.grab.side_effect = [fake_frame, None]

        fake_dxcam = SimpleNamespace(create=MagicMock(return_value=fake_camera))
        fake_comtypes = SimpleNamespace(
            CoInitialize=MagicMock(),
            CoUninitialize=MagicMock(),
        )

        backend = DXcamCaptureBackend(
            output_idx=0,
            output_color="RGB",
            dxcam_module=fake_dxcam,
            comtypes_module=fake_comtypes,
        )

        backend.open()
        self.assertTrue(backend.is_open)
        self.assertEqual(backend.resolution, (1920, 1080))
        fake_comtypes.CoInitialize.assert_called_once()
        fake_dxcam.create.assert_called_once_with(
            device_idx=0,
            output_idx=0,
            output_color="RGB",
            processor_backend="numpy",
        )

        first = backend.grab()
        self.assertIsNotNone(first)
        self.assertEqual(first.shape, (1080, 1920, 3))

        # Static/unchanged frame returns None cleanly without raising.
        second = backend.grab()
        self.assertIsNone(second)

        backend.close()
        backend.close()  # Idempotent
        self.assertFalse(backend.is_open)
        fake_camera.release.assert_called_once()
        fake_comtypes.CoUninitialize.assert_called_once()

    def test_open_failure_uninitializes_com(self) -> None:
        fake_dxcam = SimpleNamespace(
            create=MagicMock(side_effect=RuntimeError("no adapter"))
        )
        fake_comtypes = SimpleNamespace(
            CoInitialize=MagicMock(),
            CoUninitialize=MagicMock(),
        )
        backend = DXcamCaptureBackend(
            dxcam_module=fake_dxcam,
            comtypes_module=fake_comtypes,
        )

        with self.assertRaises(CaptureError):
            backend.open()

        self.assertFalse(backend.is_open)
        fake_comtypes.CoUninitialize.assert_called_once()

    def test_grab_mode_change_raises_resolution_change_error(self) -> None:
        class FakeCOMError(Exception):
            def __init__(self, hresult: int, message: str) -> None:
                super().__init__(message)
                self.hresult = hresult

        fake_camera = MagicMock()
        fake_camera.width = 1920
        fake_camera.height = 1080
        fake_camera.is_capturing = False
        fake_camera.grab.side_effect = FakeCOMError(
            0x887A0025, "DXGI_ERROR_MODE_CHANGE"
        )

        fake_dxcam = SimpleNamespace(create=MagicMock(return_value=fake_camera))
        fake_comtypes = SimpleNamespace(
            CoInitialize=MagicMock(),
            CoUninitialize=MagicMock(),
        )

        backend = DXcamCaptureBackend(
            dxcam_module=fake_dxcam,
            comtypes_module=fake_comtypes,
        )
        with backend:
            with self.assertRaises(ResolutionChangeError):
                backend.grab()


class ScreenCaptureEngineTests(unittest.TestCase):
    def test_invalid_arguments_raise_value_error(self) -> None:
        for bad_fps in (0, -5, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                ScreenCaptureEngine(target_fps=bad_fps)
        with self.assertRaises(ValueError):
            ScreenCaptureEngine(monitor_index=-1)

    def test_start_is_non_blocking_uses_daemon_thread_and_stop_releases(self) -> None:
        created: list[FakeBackend] = []

        def factory() -> FakeBackend:
            backend = FakeBackend(open_delay=0.15)
            created.append(backend)
            return backend

        engine = ScreenCaptureEngine(target_fps=30.0, backend_factory=factory)
        t0 = time.monotonic()
        engine.start()
        elapsed = time.monotonic() - t0

        self.assertLess(elapsed, 0.1)
        self.assertIsNotNone(engine._thread)
        self.assertTrue(engine._thread.daemon)

        self.assertTrue(
            _wait_until(lambda: engine.get_status().frames_captured >= 1, timeout=2.0)
        )
        engine.stop(timeout=2.0)

        status = engine.get_status()
        self.assertEqual(status.state, CaptureState.STOPPED)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].close_calls, 1)
        self.assertFalse(created[0].is_open)

    def test_pause_and_resume_control_grabbing(self) -> None:
        backend = FakeBackend()
        engine = ScreenCaptureEngine(
            target_fps=40.0,
            backend_factory=lambda: backend,
        )
        with engine:
            self.assertTrue(
                _wait_until(lambda: engine.get_status().frames_captured >= 2)
            )
            engine.pause()
            self.assertEqual(engine.get_status().state, CaptureState.PAUSED)
            grabs_at_pause = backend.grab_calls
            time.sleep(0.12)
            # At most 1 in-flight grab started right as pause() was called.
            self.assertLessEqual(backend.grab_calls - grabs_at_pause, 1)

            engine.resume()
            self.assertEqual(engine.get_status().state, CaptureState.RUNNING)
            self.assertTrue(
                _wait_until(lambda: engine.get_status().frames_captured >= grabs_at_pause + 2)
            )

        self.assertEqual(engine.get_status().state, CaptureState.STOPPED)

    def test_fps_pacing_and_dynamic_reconfiguration(self) -> None:
        backend = FakeBackend()
        engine = ScreenCaptureEngine(
            target_fps=5.0,
            backend_factory=lambda: backend,
        )
        with engine:
            self.assertTrue(
                _wait_until(lambda: engine.get_status().frames_captured >= 1)
            )
            time.sleep(0.25)
            slow_count = engine.get_status().frames_captured
            self.assertLessEqual(slow_count, 4)

            engine.set_fps(40.0)
            self.assertEqual(engine.get_status().target_fps, 40.0)
            self.assertTrue(
                _wait_until(
                    lambda: engine.get_status().frames_captured >= slow_count + 5,
                    timeout=1.5,
                )
            )
            with self.assertRaises(ValueError):
                engine.set_fps(0)

    def test_independent_frame_copies_and_callback_isolation(self) -> None:
        source_frame = np.full((8, 10, 3), 77, dtype=np.uint8)
        callback_frames: list[CapturedFrame] = []

        def on_frame(frame: CapturedFrame) -> None:
            callback_frames.append(frame)
            frame.image[:] = 11  # Mutate callback copy
            if len(callback_frames) == 1:
                raise RuntimeError("consumer error should not crash capture")

        backend = FakeBackend(scripted_actions=[source_frame])
        engine = ScreenCaptureEngine(
            target_fps=30.0,
            backend_factory=lambda: backend,
            on_frame=on_frame,
        )
        with engine:
            self.assertTrue(
                _wait_until(lambda: engine.get_status().frames_captured >= 2)
            )
            snap1 = engine.get_latest_frame()
            self.assertIsNotNone(snap1)
            snap1.image[:] = 0  # Mutate caller snapshot

            snap2 = engine.get_latest_frame()
            self.assertIsNotNone(snap2)
            self.assertFalse(np.all(snap2.image == 0))
            self.assertFalse(np.all(snap2.image == 11))

    def test_error_recovery_recreates_backend_with_bounded_backoff(self) -> None:
        attempts = 0
        backends: list[FakeBackend] = []

        def factory() -> FakeBackend:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                b = FakeBackend(
                    scripted_actions=[
                        CaptureError("transient grab failure"),
                    ]
                )
            elif attempts == 2:
                b = FakeBackend(open_error=CaptureError("transient open failure"))
            else:
                b = FakeBackend()
            backends.append(b)
            return b

        engine = ScreenCaptureEngine(
            target_fps=50.0,
            backend_factory=factory,
            initial_backoff_seconds=0.01,
            max_backoff_seconds=0.04,
            error_state_threshold=1,
        )
        with engine:
            self.assertTrue(
                _wait_until(
                    lambda: (
                        len(backends) >= 3
                        and engine.get_status().frames_captured >= 2
                        and engine.get_status().state == CaptureState.RUNNING
                    ),
                    timeout=2.0,
                )
            )
            status = engine.get_status()
            self.assertEqual(status.consecutive_errors, 0)
            self.assertIsNone(status.last_error)

        self.assertGreaterEqual(backends[0].close_calls, 1)
        self.assertGreaterEqual(backends[-1].close_calls, 1)

    def test_error_state_is_reported_when_errors_persist(self) -> None:
        def factory() -> FakeBackend:
            return FakeBackend(open_error=CaptureError("persistent failure"))

        engine = ScreenCaptureEngine(
            target_fps=30.0,
            backend_factory=factory,
            initial_backoff_seconds=0.01,
            max_backoff_seconds=0.02,
            error_state_threshold=2,
        )
        with engine:
            self.assertTrue(
                _wait_until(
                    lambda: engine.get_status().state == CaptureState.ERROR,
                    timeout=2.0,
                )
            )
            status = engine.get_status()
            self.assertGreaterEqual(status.consecutive_errors, 2)
            self.assertIn("persistent failure", status.last_error or "")

    def test_resolution_change_by_frame_shape_and_error_recreates_backend(self) -> None:
        frame_1080 = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frame_720 = np.zeros((720, 1280, 3), dtype=np.uint8)
        backends: list[FakeBackend] = []

        def factory() -> FakeBackend:
            idx = len(backends)
            if idx == 0:
                b = FakeBackend(scripted_actions=[frame_1080, frame_720])
            elif idx == 1:
                b = FakeBackend(
                    scripted_actions=[
                        ResolutionChangeError("DXGI_ERROR_MODE_CHANGE"),
                    ]
                )
            else:
                b = FakeBackend(scripted_actions=[frame_720, None])
            backends.append(b)
            return b

        engine = ScreenCaptureEngine(
            target_fps=50.0,
            backend_factory=factory,
            initial_backoff_seconds=0.01,
            max_backoff_seconds=0.05,
        )
        with engine:
            self.assertTrue(
                _wait_until(
                    lambda: (
                        len(backends) >= 3
                        and engine.get_status().empty_grabs >= 1
                    ),
                    timeout=2.0,
                )
            )
            status = engine.get_status()
            self.assertEqual(status.resolution_changes, 2)
            self.assertEqual(status.resolution, (1280, 720))
            self.assertEqual(status.consecutive_errors, 0)
            self.assertGreaterEqual(status.frames_captured, 3)

        self.assertGreaterEqual(backends[0].close_calls, 1)
        self.assertGreaterEqual(backends[1].close_calls, 1)
        self.assertGreaterEqual(backends[2].close_calls, 1)


class DesktopAgentRunnerTests(unittest.TestCase):
    def test_desktop_agent_lifecycle_and_cli_parser(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            ["--fps", "12.5", "--monitor", "1", "--backend", "dxcam", "--duration", "0.2"]
        )
        self.assertEqual(args.fps, 12.5)
        self.assertEqual(args.monitor, 1)
        self.assertEqual(args.backend, "dxcam")
        self.assertEqual(args.duration, 0.2)

        agent = DesktopAgent(
            fps=30.0,
            monitor_index=0,
            backend="fake",
            backend_factory=lambda: FakeBackend(),
        )
        agent.run_forever(duration=0.1, status_interval=0.05)
        status = agent.get_status()
        self.assertEqual(status.state, CaptureState.STOPPED)
        self.assertGreaterEqual(status.frames_captured, 1)


class LiveDXcamSmokeTests(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv("CARVY_LIVE_CAPTURE_TEST") == "1",
        "Set CARVY_LIVE_CAPTURE_TEST=1 to run live DXcam capture smoke test.",
    )
    def test_live_dxcam_engine_smoke(self) -> None:
        engine = ScreenCaptureEngine(
            target_fps=10.0,
            monitor_index=0,
            backend_name="dxcam",
        )
        with engine:
            self.assertTrue(
                _wait_until(
                    lambda: (
                        engine.get_status().frames_captured >= 1
                        or engine.get_status().empty_grabs >= 1
                    ),
                    timeout=3.0,
                )
            )
            status = engine.get_status()
            self.assertEqual(status.backend, "dxcam")
            self.assertEqual(status.state, CaptureState.RUNNING)
            self.assertEqual(status.consecutive_errors, 0)
            self.assertIsNotNone(status.resolution)
            frame = engine.get_latest_frame()
            if frame is not None:
                self.assertEqual(frame.image.ndim, 3)
                self.assertEqual(frame.image.shape[2], 3)

        self.assertEqual(engine.get_status().state, CaptureState.STOPPED)


if __name__ == "__main__":
    unittest.main()
