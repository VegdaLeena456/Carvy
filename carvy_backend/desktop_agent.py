"""Carvy Desktop Agent standalone lifecycle runner (Phases 2-4).

Owns the continuous :class:`~carvy.desktop_agent.capture.ScreenCaptureEngine`,
:class:`~carvy.desktop_agent.processor.FramePipeline`, and optional
:class:`~carvy.desktop_agent.ws_client.DesktopAgentWSClient`, and provides a CLI
entry point for standalone local smoke runs or connected WebSocket streaming
with clean signal / Ctrl+C shutdown.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from typing import Any, Callable, Sequence

from carvy.desktop_agent.capture import (
    CaptureStatus,
    CapturedFrame,
    ScreenCaptureBackend,
    ScreenCaptureEngine,
)
from carvy.desktop_agent.controller import DesktopController
from carvy.desktop_agent.processor import (
    FramePipeline,
    FrameProcessorConfig,
    ProcessedFrame,
    ProcessorStats,
)
from carvy.desktop_agent.ws_client import (
    DEFAULT_WS_URL,
    DesktopAgentWSClient,
    TOKEN_ENV_VAR,
    WSClientStats,
)

logger = logging.getLogger(__name__)


class DesktopAgent:
    """Desktop Agent lifecycle wrapper owning capture, processing, and WS client."""

    def __init__(
        self,
        *,
        fps: float = 10.0,
        monitor_index: int = 0,
        backend: str = "dxcam",
        output_color: str = "RGB",
        backend_factory: Callable[..., ScreenCaptureBackend] | None = None,
        on_frame: Callable[[CapturedFrame], None] | None = None,
        processor_config: FrameProcessorConfig | None = None,
        connect: bool = False,
        ws_url: str = DEFAULT_WS_URL,
        token: str | None = None,
        session_id: str | None = None,
        allow_control: bool = False,
    ) -> None:
        self.pipeline = FramePipeline(config=processor_config)
        self._user_on_frame = on_frame
        self.controller = DesktopController(observe_only=not allow_control)
        self.engine = ScreenCaptureEngine(
            target_fps=fps,
            monitor_index=monitor_index,
            backend_name=backend,
            output_color=output_color,
            backend_factory=backend_factory,
            on_frame=self._handle_captured_frame,
        )
        self.ws_client: DesktopAgentWSClient | None = (
            DesktopAgentWSClient(
                ws_url=ws_url,
                token=token,
                session_id=session_id,
                engine=self.engine,
                pipeline=self.pipeline,
                controller=self.controller,
            )
            if connect
            else None
        )

    def _handle_captured_frame(self, frame: CapturedFrame) -> None:
        self.pipeline.push_frame(frame)
        if self._user_on_frame is not None:
            self._user_on_frame(frame)

    def start(self) -> None:
        """Start capture engine and optional WebSocket client."""
        if self.ws_client is not None:
            self.ws_client.start()
        self.engine.start()
        if self.ws_client is not None:
            self.ws_client.notify_capture_started()

    def stop(self, timeout: float = 5.0) -> None:
        """Stop capture engine and optional WebSocket client."""
        if self.ws_client is not None:
            self.ws_client.notify_capture_stopped()
        self.engine.stop(timeout=timeout)
        if self.ws_client is not None:
            self.ws_client.stop(timeout=timeout)

    def pause(self) -> None:
        """Pause continuous capture."""
        self.engine.pause()

    def resume(self) -> None:
        """Resume continuous capture."""
        self.engine.resume()

    def get_latest_frame(self) -> CapturedFrame | None:
        """Return an independent copy of the latest captured frame."""
        return self.engine.get_latest_frame()

    def process_latest_frame(self, *, force: bool = False) -> ProcessedFrame | None:
        """Process the newest buffered frame into JPEG bytes if changed."""
        return self.pipeline.process_latest(force=force)

    def get_status(self) -> CaptureStatus:
        """Return current engine status snapshot."""
        return self.engine.get_status()

    def get_processor_stats(self) -> ProcessorStats:
        """Return current buffer and frame-processing statistics."""
        return self.pipeline.get_stats()

    def get_ws_stats(self) -> WSClientStats | None:
        """Return current WebSocket client stats when connected mode is enabled."""
        return self.ws_client.get_stats() if self.ws_client is not None else None

    def run_forever(
        self,
        *,
        stop_event: threading.Event | None = None,
        duration: float | None = None,
        status_interval: float = 2.0,
    ) -> None:
        """Run capture, processing, and optional WS streaming until stopped."""
        if duration is not None and duration < 0:
            raise ValueError(f"duration must be >= 0, got {duration}")
        if status_interval <= 0:
            raise ValueError(f"status_interval must be > 0, got {status_interval}")

        internal_stop = stop_event or threading.Event()
        previous_handlers: dict[int, Any] = {}

        def _handle_signal(signum: int, _frame: Any) -> None:
            logger.info("Received signal %s; shutting down DesktopAgent.", signum)
            internal_stop.set()

        if threading.current_thread() is threading.main_thread():
            for sig_name in ("SIGINT", "SIGTERM"):
                sig = getattr(signal, sig_name, None)
                if sig is None:
                    continue
                try:
                    previous_handlers[sig] = signal.getsignal(sig)
                    signal.signal(sig, _handle_signal)
                except (ValueError, OSError):
                    pass

        self.start()
        deadline = (
            time.monotonic() + duration if duration is not None else None
        )
        poll_interval = min(0.1, status_interval)
        next_status_log = time.monotonic() + status_interval
        try:
            while not internal_stop.is_set():
                now = time.monotonic()
                wait_seconds = poll_interval
                if deadline is not None:
                    remaining = deadline - now
                    if remaining <= 0:
                        break
                    wait_seconds = min(wait_seconds, remaining)
                if internal_stop.wait(timeout=wait_seconds):
                    break

                processed = self.process_latest_frame()
                if processed is not None and self.ws_client is not None:
                    self.ws_client.enqueue_frame(processed)

                if time.monotonic() >= next_status_log:
                    next_status_log = time.monotonic() + status_interval
                    status = self.get_status()
                    stats = self.get_processor_stats()
                    ws_stats = self.get_ws_stats()
                    ws_summary = (
                        f" | ws_conn={ws_stats.connected} sent={ws_stats.frames_sent} "
                        f"ws_drop={ws_stats.frames_dropped_ws}"
                        if ws_stats is not None
                        else ""
                    )
                    logger.info(
                        "Capture status: state=%s backend=%s monitor=%d "
                        "fps=%.2f/%.2f frames=%d empty=%d res=%s res_changes=%d "
                        "errors=%d | proc=%d skipped=%d dropped=%d jpeg=%dB%s",
                        status.state.value,
                        status.backend,
                        status.monitor_index,
                        status.actual_fps,
                        status.target_fps,
                        status.frames_captured,
                        status.empty_grabs,
                        status.resolution,
                        status.resolution_changes,
                        status.consecutive_errors,
                        stats.frames_processed,
                        stats.frames_skipped_unchanged,
                        stats.frames_dropped_stale,
                        stats.last_jpeg_bytes,
                        ws_summary,
                    )
        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt received; shutting down DesktopAgent.")
        finally:
            self.stop()
            for sig, handler in previous_handlers.items():
                try:
                    signal.signal(sig, handler)
                except (ValueError, OSError):
                    pass

    def __enter__(self) -> "DesktopAgent":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.stop()
        return False


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for the Desktop Agent runner."""
    parser = argparse.ArgumentParser(
        description="Carvy Desktop Agent continuous screen capture runner"
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=10.0,
        help="Target capture frames per second (default: 10.0)",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=0,
        help="Zero-based monitor/output index (default: 0)",
    )
    parser.add_argument(
        "--backend",
        type=str,
        default="dxcam",
        help="Capture backend name (default: dxcam)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=None,
        help="Optional run duration in seconds before clean shutdown",
    )
    parser.add_argument(
        "--status-interval",
        type=float,
        default=2.0,
        help="Seconds between status log lines (default: 2.0)",
    )
    parser.add_argument(
        "--max-width",
        type=int,
        default=1280,
        help="Maximum processed frame width in pixels (default: 1280)",
    )
    parser.add_argument(
        "--max-height",
        type=int,
        default=720,
        help="Maximum processed frame height in pixels (default: 720)",
    )
    parser.add_argument(
        "--jpeg-quality",
        type=int,
        default=75,
        help="JPEG encoding quality 1..95 (default: 75)",
    )
    parser.add_argument(
        "--buffer-size",
        type=int,
        default=16,
        help="Circular frame buffer capacity (default: 16)",
    )
    parser.add_argument(
        "--change-threshold",
        type=int,
        default=4,
        help="Perceptual hash Hamming distance threshold 0..64 (default: 4)",
    )
    parser.add_argument(
        "--connect",
        action="store_true",
        help="Connect to the Carvy FastAPI backend WebSocket (/desktop-agent)",
    )
    parser.add_argument(
        "--ws-url",
        type=str,
        default=DEFAULT_WS_URL,
        help=f"Backend WebSocket URL (default: {DEFAULT_WS_URL})",
    )
    parser.add_argument(
        "--token",
        type=str,
        default=None,
        help=f"Auth token (defaults to {TOKEN_ENV_VAR} env var if set)",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default=None,
        help="Optional session ID included in WS protocol messages",
    )
    parser.add_argument(
        "--allow-control",
        action="store_true",
        help="Enable supervised desktop actuation (defaults to observe-only)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for running the Desktop Agent."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    processor_config = FrameProcessorConfig(
        buffer_size=args.buffer_size,
        max_width=args.max_width,
        max_height=args.max_height,
        jpeg_quality=args.jpeg_quality,
        change_threshold=args.change_threshold,
    )
    resolved_token = args.token if args.token is not None else os.getenv(TOKEN_ENV_VAR)
    agent = DesktopAgent(
        fps=args.fps,
        monitor_index=args.monitor,
        backend=args.backend,
        processor_config=processor_config,
        connect=args.connect,
        ws_url=args.ws_url,
        token=resolved_token,
        session_id=args.session_id,
        allow_control=args.allow_control,
    )
    agent.run_forever(
        duration=args.duration,
        status_interval=args.status_interval,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
