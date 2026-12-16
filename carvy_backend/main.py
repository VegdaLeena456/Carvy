import asyncio
import base64
import json
import os
import tempfile
import traceback
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from browser_extension import extension_manager
from card_core import (
    ask_ollama_with_tools,
    generate_speech,
    get_whisper,
    shutdown_browser_mcp,
)
from carvy.core import audit, events
from carvy.core.auth import authorize_connection
from carvy.core.config import get_settings
from carvy.core.conversation import Conversation
from carvy.core.session import SessionState
from carvy.core.telemetry import telemetry_hub
from context_reader import (
    format_context_for_prompt,
    get_active_context,
    load_permissions,
    save_permissions,
)

app = FastAPI(title="Carvy Assistant API")

# Abort a stuck/unreachable model call instead of hanging forever.
# Multi-step tool tasks (Notion/GitHub/browser) can legitimately take several
# minutes, so allow 10 minutes by default.
_settings = get_settings()
LLM_TIMEOUT_SECONDS = _settings.llm.timeout_seconds


@app.on_event("shutdown")
async def close_browser_mcp():
    await shutdown_browser_mcp()


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _authorize_websocket(websocket: WebSocket, auth_token: str):
    client_host = websocket.client.host if websocket.client else ""
    return authorize_connection(
        headers=websocket.headers,
        query_params=websocket.query_params,
        client_host=client_host,
        auth_token=auth_token,
        allowed_origins=_settings.allowed_origins,
    )


async def _reject_websocket(
    websocket: WebSocket, endpoint: str, reason: str = ""
) -> None:
    audit.record("auth_rejected", endpoint=endpoint, reason=reason)
    await websocket.close(code=1008, reason="Unauthorized")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "carvy-backend"}


def transcribe_audio_bytes(audio_bytes: bytes, suffix: str = ".webm") -> str:
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
        f.write(audio_bytes)
        temp_path = f.name

    try:
        segments, _ = get_whisper().transcribe(temp_path, language="en")
        return " ".join(seg.text for seg in segments).strip()
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass


@app.websocket("/extension")
async def extension_endpoint(websocket: WebSocket):
    auth_token = _settings.extension_token or _settings.auth_token
    decision = _authorize_websocket(websocket, auth_token)
    if not decision.allowed:
        await _reject_websocket(websocket, "/extension", decision.reason)
        return
    await websocket.accept()
    await extension_manager.handle_connection(websocket)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    decision = _authorize_websocket(websocket, _settings.auth_token)
    if not decision.allowed:
        await _reject_websocket(websocket, "/ws", decision.reason)
        return
    await websocket.accept()
    loop = asyncio.get_running_loop()
    session = SessionState(
        conversation=Conversation(max_messages=_settings.history_max_messages)
    )

    telemetry_queue = telemetry_hub.subscribe()
    send_lock = asyncio.Lock()
    forward_task: asyncio.Task | None = None

    async def send_json(payload: dict):
        async with send_lock:
            await websocket.send_json(payload)

    async def forward_telemetry():
        while True:
            payload = await telemetry_queue.get()
            try:
                await send_json(payload)
            except Exception:
                return

    try:
        # Send saved permissions on connect, then the current mission/brain
        # snapshots queued by the telemetry subscription.
        await send_json(events.settings(load_permissions()))
        await send_json(
            events.extension_status(extension_manager.connected)
        )
        forward_task = asyncio.create_task(forward_telemetry())

        while True:
            try:
                data = await websocket.receive_json()
            except WebSocketDisconnect:
                raise
            except (ValueError, json.JSONDecodeError) as exc:
                await send_json(
                    events.error(f"Invalid JSON payload: {exc}")
                )
                await send_json(events.status(events.STATUS_IDLE))
                continue

            if not isinstance(data, dict):
                await send_json(
                    events.error("Invalid message format: expected JSON object.")
                )
                await send_json(events.status(events.STATUS_IDLE))
                continue

            msg_type = data.get("type")

            if msg_type == events.CLIENT_SETTINGS:
                saved = save_permissions(data.get("permissions") or {})
                audit.record(
                    "permissions_updated",
                    contextEnabled=saved["contextEnabled"],
                    readVisibleText=saved["readVisibleText"],
                    browserControl=saved["browserControl"],
                    apps=saved["apps"],
                    customAppCount=len(saved["customApps"]),
                )
                await send_json(events.settings(saved))
                continue

            if msg_type in (events.CLIENT_CLEAR, "clear_history"):
                session.clear()
                await send_json(events.history_cleared())
                await send_json(events.status(events.STATUS_IDLE))
                continue

            if msg_type == events.CLIENT_PREVIEW_CONTEXT:
                ctx = await asyncio.to_thread(get_active_context)
                await send_json(events.context_preview(ctx))
                continue

            prompt = ""

            if msg_type == events.CLIENT_TEXT:
                prompt = (data.get("text") or "").strip()
                if len(prompt) > _settings.max_text_chars:
                    await send_json(
                        events.error(
                            f"Message is too long (limit {_settings.max_text_chars} characters)."
                        )
                    )
                    await send_json(events.status(events.STATUS_IDLE))
                    continue
            elif msg_type == events.CLIENT_AUDIO:
                b64 = data.get("data") or ""
                mime = data.get("mimeType") or "audio/webm"
                suffix = ".wav" if "wav" in mime else ".webm"
                if b64:
                    # Reject oversized payloads before decoding them.
                    if len(b64) > (_settings.max_audio_bytes * 4 // 3) + 8:
                        await send_json(
                            events.error("Audio clip is too large.")
                        )
                        await send_json(events.status(events.STATUS_IDLE))
                        continue
                    try:
                        audio_bytes = base64.b64decode(b64, validate=True)
                        if len(audio_bytes) > _settings.max_audio_bytes:
                            await send_json(
                                events.error("Audio clip is too large.")
                            )
                            await send_json(events.status(events.STATUS_IDLE))
                            continue
                        prompt = await asyncio.to_thread(
                            transcribe_audio_bytes, audio_bytes, suffix
                        )
                    except Exception:
                        traceback.print_exc()
                        await send_json(
                            events.error("Audio transcription failed. Please try again.")
                        )
                        await send_json(events.status(events.STATUS_IDLE))
                        continue
                    if prompt:
                        await send_json(events.transcript(prompt))

            if not prompt:
                await send_json(
                    events.error("I didn't catch that. Please try again.")
                )
                await send_json(events.status(events.STATUS_IDLE))
                continue

            await send_json(events.status(events.STATUS_THINKING))

            try:
                # Read permitted desktop application context from saved Settings.
                active_ctx = await asyncio.to_thread(
                    get_active_context, None, prompt
                )
                print(
                    f"[Context] permitted={active_ctx.get('permitted')} "
                    f"app={active_ctx.get('app')} "
                    f"file={active_ctx.get('activeFile') or active_ctx.get('title')}"
                )
                desktop_context = format_context_for_prompt(active_ctx)

                token_queue: asyncio.Queue[str | None] = asyncio.Queue()

                def on_text(piece: str):
                    loop.call_soon_threadsafe(token_queue.put_nowait, piece)

                async def forward_tokens():
                    while True:
                        piece = await token_queue.get()
                        if piece is None:
                            break
                        await send_json(events.token(piece))

                forward_task = asyncio.create_task(forward_tokens())
                try:
                    reply = await asyncio.wait_for(
                        ask_ollama_with_tools(
                            prompt,
                            on_text,
                            desktop_context=desktop_context,
                            conversation=session.conversation,
                        ),
                        timeout=LLM_TIMEOUT_SECONDS,
                    )
                finally:
                    # on_text() schedules its queue puts with
                    # loop.call_soon_threadsafe; queue the sentinel the same way
                    # so it always runs *after* the final token. Putting it
                    # directly here can enqueue None first and drop the reply.
                    loop.call_soon_threadsafe(token_queue.put_nowait, None)
                    await forward_task

                if not (reply or "").strip():
                    await send_json(
                        events.error(
                            "The AI model returned an empty response. "
                            "Please check that the Ollama endpoint is running and reachable."
                        )
                    )
                    await send_json(events.status(events.STATUS_IDLE))
                    continue

                await send_json(events.done(reply))

                mp3_path = await generate_speech(reply)
                if mp3_path and os.path.exists(mp3_path):
                    try:
                        with open(mp3_path, "rb") as f:
                            audio_b64 = base64.b64encode(f.read()).decode("utf-8")
                        await send_json(events.audio(audio_b64))
                    finally:
                        try:
                            os.unlink(mp3_path)
                        except OSError:
                            pass
                else:
                    await send_json(events.status(events.STATUS_IDLE))
            except asyncio.TimeoutError:
                # The request was cancelled mid-flight; forget its unanswered
                # user turn so the next message starts from a clean state.
                session.conversation.remove_last("user")
                await send_json(
                    events.error(
                        "The AI endpoint did not respond within "
                        f"{int(LLM_TIMEOUT_SECONDS)} seconds. Please check the model server."
                    )
                )
                await send_json(events.status(events.STATUS_IDLE))
            except Exception:
                traceback.print_exc()
                await send_json(
                    events.error("Backend error. Please check the backend logs.")
                )
                await send_json(events.status(events.STATUS_IDLE))

    except WebSocketDisconnect:
        pass
    finally:
        telemetry_hub.unsubscribe(telemetry_queue)
        if forward_task is not None:
            forward_task.cancel()
            try:
                await forward_task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
