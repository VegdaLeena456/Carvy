"""In-memory mission registry and live brain telemetry.

The hub is process-local on purpose: the current backend runs one assistant
process, and mission records must not be fabricated or persisted without an
explicit retention stage. Connected WebSocket clients receive a bounded
snapshot plus every subsequent event.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections import OrderedDict
from typing import Any

from carvy.brain.task_state import TaskState, TaskStep
from carvy.core import events

MAX_MISSIONS = 50
MAX_BRAIN_SIGNALS = 60
MAX_SUMMARY_CHARS = 240
SUBSCRIBER_QUEUE_SIZE = 256

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}


class MissionTracker:
    """One tracked mission bound to a TaskState observer."""

    def __init__(
        self,
        hub: "TelemetryHub",
        task: TaskState,
        *,
        domains: tuple[str, ...],
        reasons: tuple[str, ...],
    ) -> None:
        self.hub = hub
        self.task = task
        self.id = f"mission-{uuid.uuid4().hex[:12]}"
        self.domains = tuple(domains)
        self.reasons = tuple(reasons)
        task.observer = self._on_change
        self._publish("created", None)

    def _on_change(
        self, task: TaskState, change: str, step: TaskStep | None
    ) -> None:
        self._publish(change, step)

    def _snapshot(self) -> dict[str, Any]:
        snapshot = self.task.snapshot()
        snapshot["id"] = self.id
        snapshot["domains"] = list(self.domains)
        snapshot["intentReasons"] = list(self.reasons)
        snapshot["updatedAt"] = time.time()
        return snapshot

    def _publish(self, change: str, step: TaskStep | None) -> None:
        snapshot = self._snapshot()
        self.hub._remember_mission(snapshot)
        step_index = step.index if step is not None else None
        self.hub.publish(events.mission_event(snapshot, change, step_index))

        signal = _brain_signal_for(change, snapshot, step)
        if signal is not None:
            self.hub.signal(**signal, mission_id=self.id, step_index=step_index)


def _brain_signal_for(
    change: str, snapshot: dict[str, Any], step: TaskStep | None
) -> dict[str, str] | None:
    status = str(snapshot.get("status") or "")
    if change == "created":
        domains = ", ".join(snapshot.get("domains") or []) or "no domains"
        return {
            "region": "reasoning",
            "phase": "intent",
            "summary": f"Mission scoped: {snapshot.get('intent', 'action')} ({domains}).",
        }
    if change == "started":
        return None
    if change == "step_started" and step is not None:
        keys = ", ".join(step.argument_keys) or "no arguments"
        return {
            "region": "execution",
            "phase": "dispatch",
            "summary": f"Dispatching {step.tool} ({keys}).",
        }
    if change == "step_finished" and step is not None:
        if step.status.value == "failed":
            reason = step.error or "verification rejected the result"
            return {
                "region": "governance",
                "phase": "verify",
                "summary": f"{step.tool} rejected: {reason}",
            }
        return {
            "region": "execution",
            "phase": "result",
            "summary": f"{step.tool} completed with {step.result_chars} result characters.",
        }
    if change == "waiting_approval":
        tool = snapshot.get("pendingApprovalTool") or "a tool"
        return {
            "region": "governance",
            "phase": "approval",
            "summary": f"Awaiting user approval for {tool}.",
        }
    if change == "resumed":
        grants = int(snapshot.get("approvalGrants") or 0)
        return {
            "region": "governance",
            "phase": "approval",
            "summary": f"Approval resolved; mission resumed ({grants} granted).",
        }
    if change == "completed":
        count = len(snapshot.get("steps") or [])
        return {
            "region": "memory",
            "phase": "resolve",
            "summary": f"Mission completed after {count} recorded step(s).",
        }
    if change == "failed":
        reason = "unknown failure"
        if step is not None and step.error:
            reason = step.error
        return {
            "region": "governance",
            "phase": "recovery",
            "summary": f"Mission failed: {reason}",
        }
    if change == "cancelled":
        return {
            "region": "governance",
            "phase": "cancelled",
            "summary": f"Mission cancelled while {status or 'active'}.",
        }
    return None


class TelemetryHub:
    """Bounded, in-memory mission registry plus live event fan-out."""

    def __init__(
        self,
        *,
        max_missions: int = MAX_MISSIONS,
        max_signals: int = MAX_BRAIN_SIGNALS,
        queue_size: int = SUBSCRIBER_QUEUE_SIZE,
    ) -> None:
        self.max_missions = max(1, int(max_missions))
        self.max_signals = max(1, int(max_signals))
        self.queue_size = max(1, int(queue_size))
        self._missions: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._signals: list[dict[str, Any]] = []
        self._subscribers: set[asyncio.Queue] = set()

    def track(
        self,
        task: TaskState,
        *,
        domains: tuple[str, ...] = (),
        reasons: tuple[str, ...] = (),
    ) -> MissionTracker:
        return MissionTracker(
            self, task, domains=domains, reasons=reasons
        )

    def _remember_mission(self, snapshot: dict[str, Any]) -> None:
        mission_id = str(snapshot["id"])
        self._missions[mission_id] = snapshot
        self._missions.move_to_end(mission_id)
        while len(self._missions) > self.max_missions:
            self._missions.popitem(last=False)

    def snapshot_missions(self) -> list[dict[str, Any]]:
        missions = list(self._missions.values())
        return sorted(
            missions,
            key=lambda mission: float(mission.get("createdAt") or 0),
            reverse=True,
        )

    def snapshot_signals(self) -> list[dict[str, Any]]:
        return [dict(signal) for signal in self._signals]

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=self.queue_size)
        queue.put_nowait(events.mission_snapshot(self.snapshot_missions()))
        queue.put_nowait(events.brain_snapshot(self.snapshot_signals()))
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def publish(self, payload: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait(payload)
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    continue

    def signal(
        self,
        region: str,
        phase: str,
        summary: str,
        *,
        mission_id: str | None = None,
        step_index: int | None = None,
    ) -> dict[str, Any]:
        signal = {
            "id": f"signal-{uuid.uuid4().hex[:12]}",
            "region": str(region),
            "phase": str(phase),
            "summary": str(summary)[:MAX_SUMMARY_CHARS],
            "missionId": mission_id,
            "stepIndex": step_index,
            "receivedAt": time.time(),
        }
        self._signals.append(signal)
        if len(self._signals) > self.max_signals:
            del self._signals[: len(self._signals) - self.max_signals]
        self.publish(events.brain_event(signal))
        return signal

    def fail_if_active(self, task: TaskState, reason: str) -> None:
        if task.status.value not in TERMINAL_STATUSES:
            task.fail(reason)


telemetry_hub = TelemetryHub()
