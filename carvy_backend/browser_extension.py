"""Bridge between the Carvy backend and the Carvy Chrome extension.

The extension connects over WebSocket (`/extension`), sends a small JSON
protocol, and executes browser commands in the user's real Chrome window. The
backend exposes async tools that send a command and await its result.
"""

import asyncio
import json
import uuid
from typing import Any


class ExtensionManager:
    def __init__(self) -> None:
        self._ws = None
        self._pending: dict[str, asyncio.Future] = {}
        self._send_lock = asyncio.Lock()
        self.last_error: str | None = None
        self.on_status_change = None

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def status(self) -> dict[str, Any]:
        return {"connected": self.connected, "pending": len(self._pending)}

    def _notify_status(self) -> None:
        cb = self.on_status_change
        if callable(cb):
            try:
                cb(self.connected)
            except Exception:
                pass

    async def handle_connection(self, ws) -> None:
        self._ws = ws
        self.last_error = None
        print("Chrome extension connected")
        self._notify_status()
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    message = json.loads(raw)
                except Exception:
                    continue
                if isinstance(message, dict):
                    self._resolve(message)
        except Exception:
            pass
        finally:
            if self._ws is ws:
                self._ws = None
                for future in self._pending.values():
                    if not future.done():
                        future.set_exception(
                            RuntimeError("Chrome extension disconnected.")
                        )
                self._pending.clear()
                print("Chrome extension disconnected")
                self._notify_status()

    def _resolve(self, message: dict) -> None:
        command_id = message.get("id")
        future = self._pending.get(command_id)
        if future is None or future.done():
            return
        if message.get("ok"):
            future.set_result(message.get("result"))
        else:
            future.set_exception(
                RuntimeError(message.get("error") or "Extension command failed.")
            )

    async def command(
        self, action: str, params: dict | None = None, timeout: float = 45.0
    ) -> Any:
        ws = self._ws
        if ws is None:
            raise RuntimeError(
                "The Carvy Chrome extension is not connected. Open Chrome with the "
                "'Carvy Browser Bridge' extension enabled, then try again."
            )
        command_id = uuid.uuid4().hex
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[command_id] = future
        try:
            async with self._send_lock:
                await ws.send_json(
                    {"id": command_id, "action": action, "params": params or {}}
                )
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(command_id, None)


extension_manager = ExtensionManager()
