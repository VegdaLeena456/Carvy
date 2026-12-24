"""In-memory frame buffering, resizing, JPEG encoding, and change detection.

This module implements Phase 3 of the Carvy Desktop Agent upgrade:
- Thread-safe ``CircularFrameBuffer`` storing independent frame copies with
  newest-frame prioritization and stale-frame drop tracking.
- ``ScreenChangeDetector`` using 64-bit perceptual difference hashing (dHash)
  plus normalized mean absolute difference (MAD) fallback.
- ``FrameProcessor`` for aspect-ratio-preserving downscaling and in-memory
  JPEG encoding via Pillow (never writes frames to disk).
- ``FramePipeline`` connecting ``ScreenCaptureEngine`` callbacks to non-blocking
  on-demand processing.
"""

from __future__ import annotations

import io
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
from PIL import Image

if TYPE_CHECKING:
    from .capture import CapturedFrame


@dataclass(frozen=True, slots=True)
class FrameProcessorConfig:
    """Configuration for frame buffering, change detection, and JPEG encoding."""

    buffer_size: int = 16
    max_width: int = 1280
    max_height: int = 720
    jpeg_quality: int = 75
    change_threshold: int = 4
    mad_threshold: float = 0.015
    force_emit_interval_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.buffer_size < 1:
            raise ValueError(f"buffer_size must be >= 1, got {self.buffer_size}")
        if self.max_width < 1:
            raise ValueError(f"max_width must be >= 1, got {self.max_width}")
        if self.max_height < 1:
            raise ValueError(f"max_height must be >= 1, got {self.max_height}")
        if not (1 <= self.jpeg_quality <= 95):
            raise ValueError(
                f"jpeg_quality must be in [1, 95], got {self.jpeg_quality}"
            )
        if not (0 <= self.change_threshold <= 64):
            raise ValueError(
                f"change_threshold must be in [0, 64], got {self.change_threshold}"
            )
        if not (0.0 <= self.mad_threshold <= 1.0):
            raise ValueError(
                f"mad_threshold must be in [0.0, 1.0], got {self.mad_threshold}"
            )
        if (
            self.force_emit_interval_seconds is not None
            and self.force_emit_interval_seconds < 0
        ):
            raise ValueError(
                "force_emit_interval_seconds must be >= 0 or None, "
                f"got {self.force_emit_interval_seconds}"
            )


@dataclass(frozen=True, slots=True)
class BufferedFrame:
    """Independent frame copy stored in :class:`CircularFrameBuffer`."""

    image: np.ndarray
    timestamp: float
    sequence: int
    width: int
    height: int
    monitor_index: int
    backend_name: str


@dataclass(frozen=True, slots=True)
class ProcessedFrame:
    """Processed JPEG frame ready for downstream consumers."""

    sequence: int
    timestamp: float
    width: int
    height: int
    original_width: int
    original_height: int
    jpeg_bytes: bytes
    phash: int
    changed: bool
    change_score: float
    monitor_index: int


@dataclass(frozen=True, slots=True)
class ProcessorStats:
    """Snapshot of buffer and frame-processing counters."""

    frames_received: int
    frames_processed: int
    frames_skipped_unchanged: int
    frames_dropped_stale: int
    buffer_size: int
    buffer_capacity: int
    last_change_score: float | None
    last_processed_timestamp: float | None
    last_jpeg_bytes: int


def _to_buffered_frame(frame: CapturedFrame | BufferedFrame) -> BufferedFrame:
    image_copy = np.array(frame.image, copy=True)
    height = int(image_copy.shape[0])
    width = int(image_copy.shape[1])
    return BufferedFrame(
        image=image_copy,
        timestamp=float(frame.timestamp),
        sequence=int(frame.sequence),
        width=width,
        height=height,
        monitor_index=int(frame.monitor_index),
        backend_name=str(frame.backend_name),
    )


def _clone_buffered_frame(frame: BufferedFrame) -> BufferedFrame:
    return BufferedFrame(
        image=frame.image.copy(),
        timestamp=frame.timestamp,
        sequence=frame.sequence,
        width=frame.width,
        height=frame.height,
        monitor_index=frame.monitor_index,
        backend_name=frame.backend_name,
    )


def _array_to_pil_rgb(image: np.ndarray) -> Image.Image:
    """Convert a 2D or 3D uint8 NumPy array to an RGB Pillow Image."""
    arr = image
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)

    if arr.ndim == 2:
        return Image.fromarray(arr, mode="L").convert("RGB")
    if arr.ndim == 3:
        channels = arr.shape[2]
        if channels == 1:
            return Image.fromarray(arr[:, :, 0], mode="L").convert("RGB")
        if channels == 3:
            return Image.fromarray(arr, mode="RGB")
        if channels == 4:
            return Image.fromarray(arr, mode="RGBA").convert("RGB")
    raise ValueError(f"Unsupported image shape for RGB conversion: {arr.shape}")


def compute_dhash(image: np.ndarray) -> int:
    """Compute a 64-bit perceptual difference hash (dHash) for ``image``."""
    pil_gray = _array_to_pil_rgb(image).convert("L").resize(
        (9, 8), resample=Image.Resampling.BILINEAR
    )
    pixels = np.asarray(pil_gray, dtype=np.int16)
    diff = pixels[:, 1:] > pixels[:, :-1]
    phash = 0
    for bit in diff.ravel():
        phash = (phash << 1) | int(bool(bit))
    return phash


def hamming_distance(hash_a: int, hash_b: int) -> int:
    """Return the Hamming distance between two 64-bit perceptual hashes."""
    return (hash_a ^ hash_b).bit_count()


def compute_scaled_dimensions(
    width: int,
    height: int,
    max_width: int,
    max_height: int,
) -> tuple[int, int]:
    """Compute aspect-ratio-preserving target size without upscaling."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Image dimensions must be positive, got {(width, height)}")
    if width <= max_width and height <= max_height:
        return width, height

    scale = min(max_width / width, max_height / height)
    target_width = max(1, int(round(width * scale)))
    target_height = max(1, int(round(height * scale)))
    return min(target_width, max_width), min(target_height, max_height)


class CircularFrameBuffer:
    """Thread-safe circular buffer that prioritizes the newest captured frame."""

    def __init__(self, capacity: int = 16) -> None:
        if capacity < 1:
            raise ValueError(f"capacity must be >= 1, got {capacity}")
        self._capacity = int(capacity)
        self._frames: deque[BufferedFrame] = deque(maxlen=self._capacity)
        self._lock = threading.Lock()
        self._frames_received = 0
        self._frames_dropped_stale = 0

    @property
    def capacity(self) -> int:
        return self._capacity

    @property
    def size(self) -> int:
        with self._lock:
            return len(self._frames)

    @property
    def frames_received(self) -> int:
        with self._lock:
            return self._frames_received

    @property
    def frames_dropped_stale(self) -> int:
        with self._lock:
            return self._frames_dropped_stale

    def push(self, frame: CapturedFrame | BufferedFrame) -> BufferedFrame:
        """Copy and append a frame, evicting the oldest if at capacity."""
        buffered = _to_buffered_frame(frame)
        with self._lock:
            self._frames_received += 1
            if len(self._frames) >= self._capacity:
                self._frames_dropped_stale += 1
            self._frames.append(buffered)
        return buffered

    def pop_latest(self) -> BufferedFrame | None:
        """Pop and return the newest frame, dropping any older unconsumed frames."""
        with self._lock:
            if not self._frames:
                return None
            newest = self._frames.pop()
            stale_count = len(self._frames)
            if stale_count > 0:
                self._frames_dropped_stale += stale_count
                self._frames.clear()
            return newest

    def get_latest(self) -> BufferedFrame | None:
        """Return an independent copy of the newest frame without removing it."""
        with self._lock:
            if not self._frames:
                return None
            return _clone_buffered_frame(self._frames[-1])

    def get_recent(self, count: int = 1) -> list[BufferedFrame]:
        """Return independent copies of up to ``count`` most recent frames."""
        if count <= 0:
            return []
        with self._lock:
            if not self._frames:
                return []
            selected = list(self._frames)[-count:]
            return [_clone_buffered_frame(item) for item in selected]

    def clear(self) -> None:
        """Remove all buffered frames."""
        with self._lock:
            self._frames.clear()


class ScreenChangeDetector:
    """Detect meaningful screen changes using 64-bit dHash and MAD fallback."""

    _THUMB_SIZE = (32, 18)

    def __init__(
        self,
        *,
        change_threshold: int = 4,
        mad_threshold: float = 0.015,
        force_emit_interval_seconds: float | None = None,
    ) -> None:
        if not (0 <= change_threshold <= 64):
            raise ValueError(
                f"change_threshold must be in [0, 64], got {change_threshold}"
            )
        if not (0.0 <= mad_threshold <= 1.0):
            raise ValueError(
                f"mad_threshold must be in [0.0, 1.0], got {mad_threshold}"
            )
        if force_emit_interval_seconds is not None and force_emit_interval_seconds < 0:
            raise ValueError("force_emit_interval_seconds must be >= 0 or None")

        self._change_threshold = int(change_threshold)
        self._mad_threshold = float(mad_threshold)
        self._force_emit_interval_seconds = force_emit_interval_seconds

        self._lock = threading.Lock()
        self._last_phash: int | None = None
        self._last_thumb: np.ndarray | None = None
        self._last_emit_timestamp: float | None = None

    @staticmethod
    def _compute_thumb(image: np.ndarray) -> np.ndarray:
        gray = _array_to_pil_rgb(image).convert("L").resize(
            ScreenChangeDetector._THUMB_SIZE,
            resample=Image.Resampling.BILINEAR,
        )
        return np.asarray(gray, dtype=np.float32) / 255.0

    def evaluate(
        self,
        image: np.ndarray,
        *,
        force: bool = False,
        timestamp: float | None = None,
    ) -> tuple[bool, int, float]:
        """Return ``(changed, phash, change_score)`` for ``image``."""
        now = time.time() if timestamp is None else float(timestamp)
        phash = compute_dhash(image)
        thumb = self._compute_thumb(image)

        with self._lock:
            if self._last_phash is None or self._last_thumb is None:
                self._last_phash = phash
                self._last_thumb = thumb
                self._last_emit_timestamp = now
                return True, phash, 1.0

            dist = hamming_distance(self._last_phash, phash)
            mad = float(np.mean(np.abs(self._last_thumb - thumb)))
            score = round(max(dist / 64.0, mad), 4)

            interval_elapsed = (
                self._force_emit_interval_seconds is not None
                and self._force_emit_interval_seconds > 0
                and self._last_emit_timestamp is not None
                and (now - self._last_emit_timestamp)
                >= self._force_emit_interval_seconds
            )
            changed = (
                force
                or interval_elapsed
                or dist >= self._change_threshold
                or mad >= self._mad_threshold
            )
            if changed:
                self._last_phash = phash
                self._last_thumb = thumb
                self._last_emit_timestamp = now

            return changed, phash, score

    def reset(self) -> None:
        """Clear stored reference hash/thumbnail."""
        with self._lock:
            self._last_phash = None
            self._last_thumb = None
            self._last_emit_timestamp = None


class FrameProcessor:
    """Resize and JPEG-encode changed frames purely in memory."""

    def __init__(self, config: FrameProcessorConfig | None = None) -> None:
        self._config = config or FrameProcessorConfig()
        self._detector = ScreenChangeDetector(
            change_threshold=self._config.change_threshold,
            mad_threshold=self._config.mad_threshold,
            force_emit_interval_seconds=self._config.force_emit_interval_seconds,
        )
        self._lock = threading.Lock()
        self._frames_processed = 0
        self._frames_skipped_unchanged = 0
        self._last_change_score: float | None = None
        self._last_processed_timestamp: float | None = None
        self._last_jpeg_bytes = 0

    @property
    def config(self) -> FrameProcessorConfig:
        return self._config

    def process(
        self,
        frame: CapturedFrame | BufferedFrame,
        *,
        force: bool = False,
    ) -> ProcessedFrame | None:
        """Detect change, resize if needed, and encode ``frame`` to JPEG bytes."""
        changed, phash, score = self._detector.evaluate(
            frame.image,
            force=force,
            timestamp=frame.timestamp,
        )
        if not changed:
            with self._lock:
                self._frames_skipped_unchanged += 1
                self._last_change_score = score
            return None

        pil_image = _array_to_pil_rgb(frame.image)
        orig_width, orig_height = pil_image.size
        target_width, target_height = compute_scaled_dimensions(
            orig_width,
            orig_height,
            self._config.max_width,
            self._config.max_height,
        )
        if (target_width, target_height) != (orig_width, orig_height):
            pil_image = pil_image.resize(
                (target_width, target_height),
                resample=Image.Resampling.LANCZOS,
            )

        buffer = io.BytesIO()
        pil_image.save(
            buffer,
            format="JPEG",
            quality=self._config.jpeg_quality,
            optimize=True,
        )
        jpeg_bytes = buffer.getvalue()

        with self._lock:
            self._frames_processed += 1
            self._last_change_score = score
            self._last_processed_timestamp = float(frame.timestamp)
            self._last_jpeg_bytes = len(jpeg_bytes)

        return ProcessedFrame(
            sequence=int(frame.sequence),
            timestamp=float(frame.timestamp),
            width=target_width,
            height=target_height,
            original_width=orig_width,
            original_height=orig_height,
            jpeg_bytes=jpeg_bytes,
            phash=phash,
            changed=True,
            change_score=score,
            monitor_index=int(frame.monitor_index),
        )

    def snapshot_counters(self) -> dict[str, object]:
        with self._lock:
            return {
                "frames_processed": self._frames_processed,
                "frames_skipped_unchanged": self._frames_skipped_unchanged,
                "last_change_score": self._last_change_score,
                "last_processed_timestamp": self._last_processed_timestamp,
                "last_jpeg_bytes": self._last_jpeg_bytes,
            }

    def reset(self) -> None:
        self._detector.reset()


class FramePipeline:
    """Connects capture callbacks to circular buffering and on-demand processing."""

    def __init__(self, config: FrameProcessorConfig | None = None) -> None:
        self._config = config or FrameProcessorConfig()
        self.buffer = CircularFrameBuffer(capacity=self._config.buffer_size)
        self.processor = FrameProcessor(config=self._config)
        self._lock = threading.Lock()
        self._latest_processed: ProcessedFrame | None = None

    @property
    def config(self) -> FrameProcessorConfig:
        return self._config

    def push_frame(self, frame: CapturedFrame | BufferedFrame) -> BufferedFrame:
        """Non-blocking capture callback target: copy frame into circular buffer."""
        return self.buffer.push(frame)

    def process_latest(self, *, force: bool = False) -> ProcessedFrame | None:
        """Pop the newest buffered frame and process it if changed (or forced)."""
        latest = self.buffer.pop_latest()
        if latest is None:
            return None
        processed = self.processor.process(latest, force=force)
        if processed is not None:
            with self._lock:
                self._latest_processed = processed
        return processed

    def get_latest_processed(self) -> ProcessedFrame | None:
        """Return the most recently produced :class:`ProcessedFrame`, if any."""
        with self._lock:
            return self._latest_processed

    def get_stats(self) -> ProcessorStats:
        """Return combined buffer + processor metrics."""
        counters = self.processor.snapshot_counters()
        return ProcessorStats(
            frames_received=self.buffer.frames_received,
            frames_processed=int(counters["frames_processed"]),
            frames_skipped_unchanged=int(counters["frames_skipped_unchanged"]),
            frames_dropped_stale=self.buffer.frames_dropped_stale,
            buffer_size=self.buffer.size,
            buffer_capacity=self.buffer.capacity,
            last_change_score=counters["last_change_score"],  # type: ignore[arg-type]
            last_processed_timestamp=counters["last_processed_timestamp"],  # type: ignore[arg-type]
            last_jpeg_bytes=int(counters["last_jpeg_bytes"]),
        )

    def clear(self) -> None:
        """Clear buffered frames and reset change-detection state."""
        self.buffer.clear()
        self.processor.reset()
        with self._lock:
            self._latest_processed = None
