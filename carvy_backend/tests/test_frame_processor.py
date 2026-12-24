from __future__ import annotations

import io
import time
import unittest

import numpy as np
from PIL import Image

from carvy.desktop_agent import (
    CapturedFrame,
    CircularFrameBuffer,
    FramePipeline,
    FrameProcessor,
    FrameProcessorConfig,
    ScreenCaptureBackend,
    ScreenCaptureEngine,
    ScreenChangeDetector,
    compute_dhash,
    compute_scaled_dimensions,
    hamming_distance,
)
from desktop_agent import DesktopAgent, build_parser


def _make_captured_frame(
    image: np.ndarray,
    *,
    sequence: int = 1,
    timestamp: float | None = None,
    monitor_index: int = 0,
) -> CapturedFrame:
    return CapturedFrame(
        image=image,
        timestamp=time.time() if timestamp is None else timestamp,
        sequence=sequence,
        width=int(image.shape[1]),
        height=int(image.shape[0]),
        monitor_index=monitor_index,
        backend_name="fake",
    )


def _make_gradient_frame(
    width: int,
    height: int,
    *,
    offset: int = 0,
) -> np.ndarray:
    x = np.linspace(0, 255, width, dtype=np.int32)
    y = np.linspace(0, 255, height, dtype=np.int32)[:, None]
    r = (x[None, :] + offset) % 256
    g = (y + offset) % 256
    b = ((x[None, :] // 2 + y // 2) + offset) % 256
    r, g, b = np.broadcast_arrays(r, g, b)
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


class _StaticFakeBackend(ScreenCaptureBackend):
    def __init__(self, frames: list[np.ndarray | None]) -> None:
        self._frames = list(frames)
        self._is_open = False
        self._resolution: tuple[int, int] | None = None

    @property
    def name(self) -> str:
        return "fake"

    @property
    def monitor_index(self) -> int:
        return 0

    @property
    def resolution(self) -> tuple[int, int] | None:
        return self._resolution

    @property
    def is_open(self) -> bool:
        return self._is_open

    def open(self) -> None:
        self._is_open = True

    def grab(self) -> np.ndarray | None:
        if self._frames:
            frame = self._frames.pop(0)
            if frame is not None:
                self._resolution = (int(frame.shape[1]), int(frame.shape[0]))
            return frame
        return None

    def close(self) -> None:
        self._is_open = False


class FrameProcessorConfigTests(unittest.TestCase):
    def test_invalid_config_values_raise_value_error(self) -> None:
        with self.assertRaises(ValueError):
            FrameProcessorConfig(buffer_size=0)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(max_width=0)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(max_height=0)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(jpeg_quality=0)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(jpeg_quality=96)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(change_threshold=-1)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(change_threshold=65)
        with self.assertRaises(ValueError):
            FrameProcessorConfig(force_emit_interval_seconds=-0.5)


class CircularFrameBufferTests(unittest.TestCase):
    def test_capacity_overwrite_and_independent_copies(self) -> None:
        buf = CircularFrameBuffer(capacity=3)
        src1 = np.full((10, 12, 3), 10, dtype=np.uint8)
        src2 = np.full((10, 12, 3), 20, dtype=np.uint8)
        src3 = np.full((10, 12, 3), 30, dtype=np.uint8)
        src4 = np.full((10, 12, 3), 40, dtype=np.uint8)

        buf.push(_make_captured_frame(src1, sequence=1))
        # Mutate source array after pushing; buffer must remain unaffected.
        src1[:] = 255
        buf.push(_make_captured_frame(src2, sequence=2))
        buf.push(_make_captured_frame(src3, sequence=3))
        buf.push(_make_captured_frame(src4, sequence=4))

        self.assertEqual(buf.size, 3)
        self.assertEqual(buf.frames_received, 4)
        self.assertEqual(buf.frames_dropped_stale, 1)

        recent = buf.get_recent(3)
        self.assertEqual([item.sequence for item in recent], [2, 3, 4])

        latest = buf.get_latest()
        self.assertIsNotNone(latest)
        self.assertEqual(latest.sequence, 4)
        latest.image[:] = 0
        self.assertTrue(np.all(buf.get_latest().image == 40))

    def test_pop_latest_prioritizes_newest_and_drops_stale(self) -> None:
        buf = CircularFrameBuffer(capacity=8)
        for seq in range(1, 6):
            buf.push(
                _make_captured_frame(
                    np.full((8, 8, 3), seq, dtype=np.uint8),
                    sequence=seq,
                )
            )

        newest = buf.pop_latest()
        self.assertIsNotNone(newest)
        self.assertEqual(newest.sequence, 5)
        self.assertEqual(buf.size, 0)
        self.assertEqual(buf.frames_dropped_stale, 4)
        self.assertIsNone(buf.pop_latest())


class ResizeAndJpegEncodingTests(unittest.TestCase):
    def test_compute_scaled_dimensions_preserves_aspect_and_never_upscales(self) -> None:
        # Landscape 1920x1080 -> 1280x720
        self.assertEqual(compute_scaled_dimensions(1920, 1080, 1280, 720), (1280, 720))
        # Ultrawide 2560x1080 -> width-limited
        self.assertEqual(compute_scaled_dimensions(2560, 1080, 1280, 720), (1280, 540))
        # Portrait 1080x1920 -> height-limited
        self.assertEqual(compute_scaled_dimensions(1080, 1920, 1280, 720), (405, 720))
        # Smaller than max -> no upscale
        self.assertEqual(compute_scaled_dimensions(640, 480, 1280, 720), (640, 480))

    def test_valid_jpeg_output_and_quality_effect(self) -> None:
        image = _make_gradient_frame(1920, 1080)
        # Add high-frequency detail so JPEG quality visibly affects byte size.
        rng = np.random.default_rng(seed=7)
        noisy = np.clip(
            image.astype(np.int16) + rng.integers(-25, 26, size=image.shape),
            0,
            255,
        ).astype(np.uint8)
        frame = _make_captured_frame(noisy, sequence=1)

        low_proc = FrameProcessor(
            FrameProcessorConfig(max_width=1280, max_height=720, jpeg_quality=25)
        )
        high_proc = FrameProcessor(
            FrameProcessorConfig(max_width=1280, max_height=720, jpeg_quality=90)
        )

        low_res = low_proc.process(frame)
        high_res = high_proc.process(frame)

        self.assertIsNotNone(low_res)
        self.assertIsNotNone(high_res)
        self.assertEqual((low_res.width, low_res.height), (1280, 720))
        self.assertEqual((low_res.original_width, low_res.original_height), (1920, 1080))
        self.assertLess(len(low_res.jpeg_bytes), len(high_res.jpeg_bytes))

        decoded = Image.open(io.BytesIO(high_res.jpeg_bytes))
        self.assertEqual(decoded.format, "JPEG")
        self.assertEqual(decoded.size, (1280, 720))


class ChangeDetectionTests(unittest.TestCase):
    def test_dhash_identical_skip_meaningful_change_and_force(self) -> None:
        img_a = _make_gradient_frame(320, 180, offset=0)
        # Subtle 1-pixel cursor-like dot should stay below change threshold.
        img_jitter = img_a.copy()
        img_jitter[90:92, 160:162] = 255

        # Significant UI change: large bright panel in top-left quadrant.
        img_b = img_a.copy()
        img_b[:90, :160] = 240

        self.assertEqual(hamming_distance(compute_dhash(img_a), compute_dhash(img_a)), 0)

        proc = FrameProcessor(
            FrameProcessorConfig(
                max_width=1280,
                max_height=720,
                jpeg_quality=75,
                change_threshold=4,
                mad_threshold=0.015,
            )
        )

        first = proc.process(_make_captured_frame(img_a, sequence=1, timestamp=10.0))
        self.assertIsNotNone(first)
        self.assertTrue(first.changed)

        # Identical frame -> skipped
        dup = proc.process(_make_captured_frame(img_a.copy(), sequence=2, timestamp=10.1))
        self.assertIsNone(dup)

        # Tiny cursor jitter -> skipped
        jitter = proc.process(_make_captured_frame(img_jitter, sequence=3, timestamp=10.2))
        self.assertIsNone(jitter)

        # Force=True bypasses skip even on identical frame
        forced = proc.process(
            _make_captured_frame(img_a.copy(), sequence=4, timestamp=10.3),
            force=True,
        )
        self.assertIsNotNone(forced)

        # Meaningful change -> detected and processed
        changed = proc.process(_make_captured_frame(img_b, sequence=5, timestamp=10.4))
        self.assertIsNotNone(changed)
        self.assertTrue(changed.changed)

        counters = proc.snapshot_counters()
        self.assertEqual(counters["frames_processed"], 3)
        self.assertEqual(counters["frames_skipped_unchanged"], 2)

    def test_force_emit_interval_triggers_periodic_refresh(self) -> None:
        detector = ScreenChangeDetector(
            change_threshold=4,
            mad_threshold=0.015,
            force_emit_interval_seconds=1.0,
        )
        img = _make_gradient_frame(160, 90)
        changed1, _, _ = detector.evaluate(img, timestamp=100.0)
        changed2, _, _ = detector.evaluate(img, timestamp=100.5)
        changed3, _, _ = detector.evaluate(img, timestamp=101.1)

        self.assertTrue(changed1)
        self.assertFalse(changed2)
        self.assertTrue(changed3)


class FramePipelineIntegrationTests(unittest.TestCase):
    def test_pipeline_with_capture_engine_and_desktop_agent(self) -> None:
        frame1 = _make_gradient_frame(1600, 900, offset=0)
        frame2 = frame1.copy()
        frame3 = frame1.copy()
        frame3[:450, :800] = 250  # Meaningful change

        backend = _StaticFakeBackend([frame1, frame2, frame3])
        agent = DesktopAgent(
            fps=40.0,
            backend="fake",
            backend_factory=lambda: backend,
            processor_config=FrameProcessorConfig(
                buffer_size=4,
                max_width=1280,
                max_height=720,
                jpeg_quality=80,
            ),
        )

        parser = build_parser()
        args = parser.parse_args(
            [
                "--max-width",
                "1280",
                "--max-height",
                "720",
                "--jpeg-quality",
                "80",
                "--buffer-size",
                "4",
                "--change-threshold",
                "4",
            ]
        )
        self.assertEqual(args.max_width, 1280)
        self.assertEqual(args.jpeg_quality, 80)

        with agent:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if agent.get_status().frames_captured >= 3:
                    break
                time.sleep(0.01)

            processed = agent.process_latest_frame()
            self.assertIsNotNone(processed)
            self.assertEqual((processed.width, processed.height), (1280, 720))

            stats = agent.get_processor_stats()
            self.assertEqual(stats.frames_received, 3)
            self.assertEqual(stats.frames_processed, 1)
            self.assertEqual(stats.frames_dropped_stale, 2)
            self.assertEqual(stats.buffer_size, 0)

    def test_capture_engine_never_blocks_on_slow_consumer(self) -> None:
        pipeline = FramePipeline(FrameProcessorConfig(buffer_size=2))
        frame = _make_gradient_frame(320, 180)
        backend = _StaticFakeBackend([frame, frame, frame, frame])
        engine = ScreenCaptureEngine(
            target_fps=50.0,
            backend_factory=lambda: backend,
            on_frame=pipeline.push_frame,
        )
        t0 = time.monotonic()
        with engine:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if pipeline.get_stats().frames_received >= 4:
                    break
                time.sleep(0.01)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.5)
        self.assertGreaterEqual(pipeline.get_stats().frames_dropped_stale, 2)


if __name__ == "__main__":
    unittest.main()
