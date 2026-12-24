"""Continuous Windows screen capture engine for the Carvy Desktop Agent.

This module implements Phase 2 of the Desktop Agent upgrade:
- A modular ``ScreenCaptureBackend`` abstraction so future backends (such as
  Windows Graphics Capture / WGC) can be added without altering the engine.
- ``DXcamCaptureBackend`` built on ``dxcam`` (DXGI Desktop Duplication API),
  using DXcam's compiled NumPy color processor by default so OpenCV is not
  required.
- ``ScreenCaptureEngine`` running continuously on a dedicated daemon thread
  with FPS pacing, pause/resume, independent frame snapshots, bounded error
  backoff with backend recreation, and display resolution-change handling.
"""

from __future__ import annotations

import ctypes
import gc
import logging
import math
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

import numpy as np

logger = logging.getLogger(__name__)

# DXGI HRESULTs (unsigned 32-bit) that indicate display mode / output changes
# or transient desktop duplication access loss requiring reinitialization.
_DXGI_MODE_CHANGE_HRESULTS: frozenset[int] = frozenset(
    {
        0x887A0005,  # DXGI_ERROR_DEVICE_REMOVED
        0x887A0007,  # DXGI_ERROR_DEVICE_RESET
        0x887A0025,  # DXGI_ERROR_MODE_CHANGE
        0x887A0026,  # DXGI_ERROR_ACCESS_LOST
        0x887A0028,  # DXGI_ERROR_SESSION_DISCONNECTED
        0x887A002B,  # DXGI_ERROR_ACCESS_DENIED
    }
)
_RPC_E_CHANGED_MODE = 0x80010106

_MODE_CHANGE_MARKERS: tuple[str, ...] = (
    "mode change",
    "mode_change",
    "access lost",
    "access_lost",
    "output change",
    "display mode",
    "resolution",
    "dimension",
    "stage surface",
    "device removed",
    "device reset",
)


class CaptureError(RuntimeError):
    """Base error raised for screen capture backend failures."""


class ResolutionChangeError(CaptureError):
    """Raised when the display mode, resolution, or DXGI output changes."""


class CaptureState(str, Enum):
    """Lifecycle state of :class:`ScreenCaptureEngine`."""

    STOPPED = "stopped"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class CapturedFrame:
    """Single captured screen frame with metadata."""

    image: np.ndarray
    timestamp: float
    sequence: int
    width: int
    height: int
    monitor_index: int
    backend_name: str


@dataclass(frozen=True, slots=True)
class CaptureStatus:
    """Point-in-time status snapshot of :class:`ScreenCaptureEngine`."""

    state: CaptureState
    backend: str
    monitor_index: int
    target_fps: float
    actual_fps: float
    resolution: tuple[int, int] | None
    frames_captured: int
    empty_grabs: int
    resolution_changes: int
    consecutive_errors: int
    last_error: str | None
    last_frame_timestamp: float | None


class ScreenCaptureBackend(ABC):
    """Abstract screen capture backend contract.

    Concrete backends (e.g. DXcam / DXGI, future WGC) encapsulate platform
    capture APIs and resource ownership behind ``open()``, ``grab()``, and
    ``close()``.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Short backend identifier (e.g. ``'dxcam'``, ``'wgc'``)."""

    @property
    @abstractmethod
    def monitor_index(self) -> int:
        """Zero-based monitor/output index targeted by this backend."""

    @property
    @abstractmethod
    def resolution(self) -> tuple[int, int] | None:
        """Current ``(width, height)`` resolution if known, else ``None``."""

    @property
    @abstractmethod
    def is_open(self) -> bool:
        """Whether the underlying capture resources are currently open."""

    @abstractmethod
    def open(self) -> None:
        """Allocate capture resources and prepare for :meth:`grab` calls."""

    @abstractmethod
    def grab(self) -> np.ndarray | None:
        """Capture one frame.

        Returns:
            A 2D or 3D ``numpy.ndarray`` image when a new frame is available,
            or ``None`` when the screen is unchanged/static.
        """

    @abstractmethod
    def close(self) -> None:
        """Release all capture resources. Must be idempotent."""

    def __enter__(self) -> "ScreenCaptureBackend":
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.close()
        return False


def _extract_hresult(exc: BaseException) -> int | None:
    """Best-effort extraction of an unsigned 32-bit HRESULT from an error."""
    hresult = getattr(exc, "hresult", None)
    if isinstance(hresult, int):
        return hresult & 0xFFFFFFFF
    args = getattr(exc, "args", ())
    if args and isinstance(args[0], int):
        return args[0] & 0xFFFFFFFF
    winerror = getattr(exc, "winerror", None)
    if isinstance(winerror, int):
        return winerror & 0xFFFFFFFF
    return None


def _is_mode_change_error(exc: BaseException) -> bool:
    """Return True if ``exc`` indicates a display mode or output transition."""
    hresult = _extract_hresult(exc)
    if hresult is not None and hresult in _DXGI_MODE_CHANGE_HRESULTS:
        return True
    message = str(exc).lower()
    return any(marker in message for marker in _MODE_CHANGE_MARKERS)


class DXcamCaptureBackend(ScreenCaptureBackend):
    """Windows DXGI Desktop Duplication backend powered by ``dxcam``.

    Uses ``processor_backend='numpy'`` by default so color conversion relies on
    DXcam's compiled NumPy/Cython kernels rather than requiring OpenCV.
    """

    def __init__(
        self,
        output_idx: int = 0,
        output_color: str = "RGB",
        device_idx: int = 0,
        processor_backend: str = "numpy",
        *,
        dxcam_module: Any | None = None,
        comtypes_module: Any | None = None,
    ) -> None:
        if output_idx < 0:
            raise ValueError(f"output_idx must be >= 0, got {output_idx}")
        if device_idx < 0:
            raise ValueError(f"device_idx must be >= 0, got {device_idx}")
        if not output_color or not isinstance(output_color, str):
            raise ValueError("output_color must be a non-empty string")

        self._output_idx = int(output_idx)
        self._output_color = output_color.strip().upper()
        self._device_idx = int(device_idx)
        self._processor_backend = processor_backend
        self._dxcam_module = dxcam_module
        self._comtypes_module = comtypes_module

        self._camera: Any | None = None
        self._resolution: tuple[int, int] | None = None
        self._com_initialized = False
        self._com_thread_id: int | None = None

    @property
    def name(self) -> str:
        return "dxcam"

    @property
    def monitor_index(self) -> int:
        return self._output_idx

    @property
    def resolution(self) -> tuple[int, int] | None:
        return self._resolution

    @property
    def is_open(self) -> bool:
        return self._camera is not None

    def _load_dxcam(self) -> Any:
        if self._dxcam_module is not None:
            return self._dxcam_module
        try:
            import dxcam  # type: ignore[import-not-found]
        except ImportError as exc:
            raise CaptureError(
                "dxcam is not installed in the active Python environment."
            ) from exc
        self._dxcam_module = dxcam
        return dxcam

    def _load_comtypes(self) -> Any | None:
        if self._comtypes_module is not None:
            return self._comtypes_module
        try:
            import comtypes  # type: ignore[import-not-found]
        except ImportError:
            return None
        self._comtypes_module = comtypes
        return comtypes

    def _init_com_for_current_thread(self) -> None:
        comtypes_mod = self._load_comtypes()
        if comtypes_mod is None:
            return
        coinit = getattr(comtypes_mod, "CoInitialize", None)
        if not callable(coinit):
            return
        try:
            coinit()
            self._com_initialized = True
            self._com_thread_id = threading.get_ident()
        except OSError as exc:
            if _extract_hresult(exc) == _RPC_E_CHANGED_MODE:
                # Thread already initialized COM in a different apartment mode.
                logger.debug(
                    "COM already initialized with a different mode on thread %s.",
                    threading.get_ident(),
                )
                self._com_initialized = False
                self._com_thread_id = None
                return
            raise CaptureError(f"Failed to initialize COM for DXcam: {exc}") from exc

    def _uninit_com_if_owned(self) -> None:
        if not self._com_initialized:
            return
        current_tid = threading.get_ident()
        if self._com_thread_id is not None and current_tid != self._com_thread_id:
            logger.debug(
                "Skipping CoUninitialize on thread %s (initialized on %s).",
                current_tid,
                self._com_thread_id,
            )
            return
        comtypes_mod = self._comtypes_module
        couninit = getattr(comtypes_mod, "CoUninitialize", None) if comtypes_mod else None
        if callable(couninit):
            try:
                couninit()
            except Exception:
                logger.debug("Ignoring CoUninitialize error during cleanup.", exc_info=True)
        self._com_initialized = False
        self._com_thread_id = None

    def open(self) -> None:
        if self._camera is not None:
            return

        self._init_com_for_current_thread()
        try:
            dxcam_mod = self._load_dxcam()
            camera = dxcam_mod.create(
                device_idx=self._device_idx,
                output_idx=self._output_idx,
                output_color=self._output_color,
                processor_backend=self._processor_backend,
            )
            if camera is None:
                raise CaptureError(
                    f"dxcam.create returned None for device={self._device_idx}, "
                    f"output={self._output_idx}."
                )
        except Exception as exc:
            self._uninit_com_if_owned()
            if isinstance(exc, CaptureError):
                raise
            if _is_mode_change_error(exc):
                raise ResolutionChangeError(
                    f"Display output unavailable during DXcam open: {exc}"
                ) from exc
            raise CaptureError(f"Failed to open DXcam capture: {exc}") from exc

        self._camera = camera
        width = getattr(camera, "width", None)
        height = getattr(camera, "height", None)
        if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
            self._resolution = (width, height)
        else:
            self._resolution = None

    def grab(self) -> np.ndarray | None:
        if self._camera is None:
            raise CaptureError("DXcamCaptureBackend is not open.")

        try:
            frame = self._camera.grab()
        except Exception as exc:
            if _is_mode_change_error(exc):
                raise ResolutionChangeError(
                    f"Display mode or DXGI output changed during grab: {exc}"
                ) from exc
            raise CaptureError(f"DXcam grab failed: {exc}") from exc

        if frame is None:
            return None

        array = frame if isinstance(frame, np.ndarray) else np.asarray(frame)
        if array.ndim < 2 or array.shape[0] <= 0 or array.shape[1] <= 0:
            raise CaptureError(f"Invalid frame shape returned by DXcam: {array.shape}")

        self._resolution = (int(array.shape[1]), int(array.shape[0]))
        return array

    @staticmethod
    def _clear_com_pointer(owner: Any, attr: str) -> None:
        ptr = getattr(owner, attr, None)
        if isinstance(ptr, ctypes.c_void_p):
            setattr(owner, attr, None)

    def close(self) -> None:
        camera = self._camera
        self._camera = None
        self._resolution = None

        if camera is not None:
            try:
                if getattr(camera, "is_capturing", False):
                    stop_fn = getattr(camera, "stop", None)
                    if callable(stop_fn):
                        stop_fn()
            except Exception:
                logger.debug("Ignoring error stopping DXCamera.", exc_info=True)

            # dxcam 0.3.0 calls .Release() manually on comtypes POINTER(...)
            # attributes before setting them to None, which causes comtypes'
            # _compointer_base.__del__ to call Release() a second time. Clearing
            # comtypes pointers first lets __del__ release each COM ref once.
            duplicator = getattr(camera, "_duplicator", None)
            if duplicator is not None:
                try:
                    release_frame_fn = getattr(duplicator, "release_frame", None)
                    if callable(release_frame_fn):
                        release_frame_fn()
                except Exception:
                    logger.debug("Ignoring error releasing DXGI frame.", exc_info=True)
                self._clear_com_pointer(duplicator, "duplicator")
                self._clear_com_pointer(duplicator, "texture")

            stagesurf = getattr(camera, "_stagesurf", None)
            if stagesurf is not None:
                self._clear_com_pointer(stagesurf, "interface")
                self._clear_com_pointer(stagesurf, "texture")

            try:
                release_fn = getattr(camera, "release", None)
                if callable(release_fn):
                    release_fn()
            except Exception:
                logger.debug("Ignoring error releasing DXCamera.", exc_info=True)
            del camera
            gc.collect()

        self._uninit_com_if_owned()


def create_capture_backend(
    name: str = "dxcam",
    *,
    monitor_index: int | None = None,
    **kwargs: Any,
) -> ScreenCaptureBackend:
    """Instantiate a :class:`ScreenCaptureBackend` by name.

    Args:
        name: Backend identifier. Currently supports ``'dxcam'``; ``'wgc'`` is
            reserved for a future Windows Graphics Capture implementation.
        monitor_index: Convenience alias for ``output_idx`` when creating
            monitor-indexed backends.
        **kwargs: Additional keyword arguments forwarded to the backend.
    """
    normalized = (name or "").strip().lower()
    if normalized == "dxcam":
        if monitor_index is not None and "output_idx" not in kwargs:
            kwargs["output_idx"] = monitor_index
        return DXcamCaptureBackend(**kwargs)
    if normalized == "wgc":
        raise NotImplementedError(
            "Windows Graphics Capture (WGC) backend is not implemented yet; "
            "use 'dxcam'."
        )
    raise ValueError(
        f"Unknown screen capture backend {name!r}. Supported: 'dxcam' (planned: 'wgc')."
    )


class ScreenCaptureEngine:
    """Continuous background screen capture loop with lifecycle controls.

    The engine owns a single dedicated daemon thread that opens, polls, recovers,
    and closes the configured :class:`ScreenCaptureBackend` without blocking
    the caller's main, agent, or voice loops.
    """

    def __init__(
        self,
        *,
        target_fps: float = 10.0,
        monitor_index: int = 0,
        backend_name: str = "dxcam",
        output_color: str = "RGB",
        backend_factory: Callable[..., ScreenCaptureBackend] | None = None,
        on_frame: Callable[[CapturedFrame], None] | None = None,
        initial_backoff_seconds: float = 0.05,
        max_backoff_seconds: float = 2.0,
        error_state_threshold: int = 3,
    ) -> None:
        self._target_fps = self._validate_fps(target_fps)
        if monitor_index < 0:
            raise ValueError(f"monitor_index must be >= 0, got {monitor_index}")
        if initial_backoff_seconds <= 0:
            raise ValueError("initial_backoff_seconds must be > 0")
        if max_backoff_seconds < initial_backoff_seconds:
            raise ValueError("max_backoff_seconds must be >= initial_backoff_seconds")
        if error_state_threshold < 1:
            raise ValueError("error_state_threshold must be >= 1")

        self._monitor_index = int(monitor_index)
        self._backend_name = (backend_name or "dxcam").strip().lower()
        self._output_color = output_color
        self._backend_factory = backend_factory
        self._on_frame = on_frame
        self._initial_backoff_seconds = float(initial_backoff_seconds)
        self._max_backoff_seconds = float(max_backoff_seconds)
        self._error_state_threshold = int(error_state_threshold)

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._unpaused_event = threading.Event()
        self._unpaused_event.set()
        self._wakeup_event = threading.Event()

        self._thread: threading.Thread | None = None
        self._state: CaptureState = CaptureState.STOPPED
        self._latest_frame: CapturedFrame | None = None
        self._resolution: tuple[int, int] | None = None
        self._frames_captured = 0
        self._empty_grabs = 0
        self._resolution_changes = 0
        self._consecutive_errors = 0
        self._last_error: str | None = None
        self._last_frame_timestamp: float | None = None
        self._frame_times: deque[float] = deque(maxlen=30)

    @staticmethod
    def _validate_fps(fps: float) -> float:
        value = float(fps)
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"target_fps must be a finite number > 0, got {fps!r}")
        return value

    def start(self) -> None:
        """Start background screen capture in a dedicated daemon thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return

            self._stop_event.clear()
            self._unpaused_event.set()
            self._wakeup_event.clear()
            self._state = CaptureState.RUNNING
            self._consecutive_errors = 0
            self._last_error = None
            self._frame_times.clear()

            thread = threading.Thread(
                target=self._run_loop,
                name=f"carvy-capture-{self._backend_name}-{self._monitor_index}",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the capture thread to stop, join it, and release resources."""
        if timeout < 0:
            raise ValueError(f"timeout must be >= 0, got {timeout}")

        with self._lock:
            thread = self._thread
            self._stop_event.set()
            self._unpaused_event.set()
            self._wakeup_event.set()

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=timeout)

        with self._lock:
            if thread is not None and thread.is_alive():
                logger.warning(
                    "ScreenCaptureEngine thread %s did not stop within %.2fs.",
                    thread.name,
                    timeout,
                )
            else:
                self._thread = None
            self._state = CaptureState.STOPPED
            self._frame_times.clear()

    def pause(self) -> None:
        """Pause frame grabbing without tearing down the capture thread."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return
            if self._state == CaptureState.STOPPED:
                return
            self._unpaused_event.clear()
            self._state = CaptureState.PAUSED
            self._frame_times.clear()
            self._wakeup_event.set()

    def resume(self) -> None:
        """Resume frame grabbing after :meth:`pause`."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return
            if self._state != CaptureState.PAUSED:
                return
            self._state = (
                CaptureState.ERROR
                if self._consecutive_errors >= self._error_state_threshold
                else CaptureState.RUNNING
            )
            self._unpaused_event.set()
            self._wakeup_event.set()

    def set_fps(self, fps: float) -> None:
        """Update the target capture rate dynamically."""
        validated = self._validate_fps(fps)
        with self._lock:
            self._target_fps = validated
            self._wakeup_event.set()

    def get_latest_frame(self) -> CapturedFrame | None:
        """Return a thread-safe independent copy of the latest captured frame."""
        with self._lock:
            frame = self._latest_frame
            if frame is None:
                return None
            return CapturedFrame(
                image=frame.image.copy(),
                timestamp=frame.timestamp,
                sequence=frame.sequence,
                width=frame.width,
                height=frame.height,
                monitor_index=frame.monitor_index,
                backend_name=frame.backend_name,
            )

    def get_status(self) -> CaptureStatus:
        """Return an immutable snapshot of engine state and capture metrics."""
        now = time.monotonic()
        with self._lock:
            actual_fps = self._compute_actual_fps_locked(now)
            return CaptureStatus(
                state=self._state,
                backend=self._backend_name,
                monitor_index=self._monitor_index,
                target_fps=self._target_fps,
                actual_fps=actual_fps,
                resolution=self._resolution,
                frames_captured=self._frames_captured,
                empty_grabs=self._empty_grabs,
                resolution_changes=self._resolution_changes,
                consecutive_errors=self._consecutive_errors,
                last_error=self._last_error,
                last_frame_timestamp=self._last_frame_timestamp,
            )

    def _compute_actual_fps_locked(self, now: float) -> float:
        if self._state != CaptureState.RUNNING or len(self._frame_times) < 2:
            return 0.0
        stale_cutoff = max(2.0, 3.0 / self._target_fps)
        if (now - self._frame_times[-1]) > stale_cutoff:
            return 0.0
        span = self._frame_times[-1] - self._frame_times[0]
        if span <= 0:
            return 0.0
        return round((len(self._frame_times) - 1) / span, 2)

    def _create_backend(self) -> ScreenCaptureBackend:
        if self._backend_factory is not None:
            return self._backend_factory()
        return create_capture_backend(
            self._backend_name,
            monitor_index=self._monitor_index,
            output_color=self._output_color,
        )

    @staticmethod
    def _close_backend_safely(backend: ScreenCaptureBackend | None) -> None:
        if backend is None:
            return
        try:
            backend.close()
        except Exception:
            logger.debug("Ignoring error closing capture backend.", exc_info=True)

    def _backoff_seconds(self, consecutive_errors: int) -> float:
        exponent = min(max(consecutive_errors - 1, 0), 10)
        return min(
            self._max_backoff_seconds,
            self._initial_backoff_seconds * (2**exponent),
        )

    def _record_error(self, exc: Exception) -> float:
        with self._lock:
            self._consecutive_errors += 1
            self._last_error = str(exc) or exc.__class__.__name__
            if (
                self._state != CaptureState.PAUSED
                and not self._stop_event.is_set()
                and self._consecutive_errors >= self._error_state_threshold
            ):
                self._state = CaptureState.ERROR
            delay = self._backoff_seconds(self._consecutive_errors)
            count = self._consecutive_errors
        logger.warning(
            "Screen capture error #%d (%s); retrying in %.3fs.",
            count,
            exc,
            delay,
        )
        return delay

    def _wait_interruptible(self, seconds: float) -> None:
        if seconds <= 0 or self._stop_event.is_set():
            return
        self._wakeup_event.wait(timeout=seconds)
        self._wakeup_event.clear()

    def _run_loop(self) -> None:
        backend: ScreenCaptureBackend | None = None
        last_resolution: tuple[int, int] | None = None

        try:
            while not self._stop_event.is_set():
                while (
                    not self._stop_event.is_set()
                    and not self._unpaused_event.is_set()
                ):
                    self._unpaused_event.wait(timeout=0.1)

                if self._stop_event.is_set():
                    break

                self._wakeup_event.clear()
                cycle_start = time.monotonic()

                if backend is None:
                    try:
                        backend = self._create_backend()
                        backend.open()
                        with self._lock:
                            self._consecutive_errors = 0
                            self._last_error = None
                            if (
                                self._unpaused_event.is_set()
                                and not self._stop_event.is_set()
                            ):
                                self._state = CaptureState.RUNNING
                            if backend.resolution is not None:
                                self._resolution = backend.resolution
                    except ResolutionChangeError as exc:
                        self._close_backend_safely(backend)
                        backend = None
                        with self._lock:
                            self._resolution_changes += 1
                        logger.info("Display transition during backend open: %s", exc)
                        self._wait_interruptible(self._initial_backoff_seconds)
                        continue
                    except Exception as exc:
                        self._close_backend_safely(backend)
                        backend = None
                        delay = self._record_error(exc)
                        self._wait_interruptible(delay)
                        continue

                try:
                    raw_frame = backend.grab()
                except ResolutionChangeError as exc:
                    logger.info("Display mode change detected by backend: %s", exc)
                    self._close_backend_safely(backend)
                    backend = None
                    with self._lock:
                        self._resolution_changes += 1
                    self._wait_interruptible(self._initial_backoff_seconds)
                    continue
                except Exception as exc:
                    self._close_backend_safely(backend)
                    backend = None
                    delay = self._record_error(exc)
                    self._wait_interruptible(delay)
                    continue

                if raw_frame is None:
                    with self._lock:
                        self._empty_grabs += 1
                        self._consecutive_errors = 0
                        self._last_error = None
                        if (
                            self._unpaused_event.is_set()
                            and not self._stop_event.is_set()
                        ):
                            self._state = CaptureState.RUNNING
                else:
                    captured_mono = time.monotonic()
                    captured_wall = time.time()
                    height = int(raw_frame.shape[0])
                    width = int(raw_frame.shape[1])
                    resolution = (width, height)
                    resolution_changed = (
                        last_resolution is not None and resolution != last_resolution
                    )
                    last_resolution = resolution

                    frame_copy = raw_frame.copy()
                    callback_frame: CapturedFrame | None = None

                    with self._lock:
                        self._frames_captured += 1
                        self._consecutive_errors = 0
                        self._last_error = None
                        self._resolution = resolution
                        self._last_frame_timestamp = captured_wall
                        self._frame_times.append(captured_mono)
                        if resolution_changed:
                            self._resolution_changes += 1
                        if (
                            self._unpaused_event.is_set()
                            and not self._stop_event.is_set()
                        ):
                            self._state = CaptureState.RUNNING

                        stored = CapturedFrame(
                            image=frame_copy,
                            timestamp=captured_wall,
                            sequence=self._frames_captured,
                            width=width,
                            height=height,
                            monitor_index=self._monitor_index,
                            backend_name=backend.name,
                        )
                        self._latest_frame = stored
                        if self._on_frame is not None:
                            callback_frame = CapturedFrame(
                                image=frame_copy.copy(),
                                timestamp=stored.timestamp,
                                sequence=stored.sequence,
                                width=stored.width,
                                height=stored.height,
                                monitor_index=stored.monitor_index,
                                backend_name=stored.backend_name,
                            )

                    if callback_frame is not None and self._on_frame is not None:
                        try:
                            self._on_frame(callback_frame)
                        except Exception:
                            logger.exception("Unhandled error in on_frame callback.")

                    if resolution_changed:
                        logger.info(
                            "Screen resolution changed to %dx%d; reinitializing backend.",
                            width,
                            height,
                        )
                        self._close_backend_safely(backend)
                        backend = None

                with self._lock:
                    interval = 1.0 / self._target_fps
                remaining = interval - (time.monotonic() - cycle_start)
                if remaining > 0:
                    self._wait_interruptible(remaining)
        finally:
            self._close_backend_safely(backend)
            with self._lock:
                self._state = CaptureState.STOPPED

    def __enter__(self) -> "ScreenCaptureEngine":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.stop()
        return False
