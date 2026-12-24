import asyncio
import base64
import inspect
import json
import os
import tempfile
import traceback
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from browser_extension import extension_manager
from desktop_agent_bridge import desktop_agent_manager
from card_core import (
    ask_ollama_with_tools,
    generate_speech,
    get_whisper,
    reset_provider,
    shutdown_browser_mcp,
)
from carvy.core import audit, events, runtime
from carvy.core.approval import ApprovalService
from carvy.core.auth import authorize_connection
from carvy.core.commands import parse_desktop_control_command
from carvy.core.config import DEFAULT_EXTENSION_ALLOWED_ORIGINS, get_settings
from carvy.core.session import session_registry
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


def _broadcast_extension_status(connected: bool) -> None:
    telemetry_hub.publish(events.extension_status(connected))


def _broadcast_desktop_agent_status(status_payload: dict) -> None:
    telemetry_hub.publish(status_payload)


extension_manager.on_status_change = _broadcast_extension_status
desktop_agent_manager.on_status_change = _broadcast_desktop_agent_status


@app.on_event("shutdown")
async def close_browser_mcp():
    await desktop_agent_manager.close()
    await shutdown_browser_mcp()


app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_settings.allowed_origins),
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _authorize_websocket(
    websocket: WebSocket,
    auth_token: str,
    allowed_origins: tuple[str, ...] | None = None,
    *,
    allow_missing_origin: bool = False,
):
    client_host = websocket.client.host if websocket.client else ""
    return authorize_connection(
        headers=websocket.headers,
        query_params=websocket.query_params,
        client_host=client_host,
        auth_token=auth_token,
        allowed_origins=allowed_origins or _settings.allowed_origins,
        allow_missing_origin=allow_missing_origin,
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
    extension_origins = _settings.allowed_origins + DEFAULT_EXTENSION_ALLOWED_ORIGINS
    decision = _authorize_websocket(websocket, auth_token, extension_origins)
    if not decision.allowed:
        await _reject_websocket(websocket, "/extension", decision.reason)
        return
    await websocket.accept()
    await extension_manager.handle_connection(websocket)


@app.websocket("/desktop-agent")
async def desktop_agent_endpoint(websocket: WebSocket):
    auth_token = _settings.desktop_agent_token or _settings.auth_token
    decision = _authorize_websocket(
        websocket,
        auth_token,
        allow_missing_origin=True,
    )
    if not decision.allowed:
        await _reject_websocket(websocket, "/desktop-agent", decision.reason)
        return
    await websocket.accept()
    await desktop_agent_manager.handle_connection(websocket)


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    decision = _authorize_websocket(websocket, _settings.auth_token)
    if not decision.allowed:
        await _reject_websocket(websocket, "/ws", decision.reason)
        return
    await websocket.accept()
    loop = asyncio.get_running_loop()
    requested_session_id = websocket.query_params.get(
        "session_id"
    ) or websocket.query_params.get("sessionId")
    session = session_registry.get_or_create(
        requested_session_id,
        max_messages=_settings.history_max_messages,
    )

    telemetry_queue = telemetry_hub.subscribe()
    session_queue = session.subscribe()
    send_lock = asyncio.Lock()
    telemetry_task: asyncio.Task | None = None
    session_task: asyncio.Task | None = None
    token_task: asyncio.Task | None = None

    async def send_json(payload: dict):
        async with send_lock:
            await websocket.send_json(payload)

    async def send_shared(payload: dict):
        await send_json(payload)
        session.publish(payload, exclude=session_queue)

    async def forward_telemetry():
        while True:
            payload = await telemetry_queue.get()
            try:
                await send_json(payload)
            except Exception:
                return

    async def forward_session():
        while True:
            payload = await session_queue.get()
            try:
                await send_json(payload)
            except Exception:
                return

    try:
        # Send saved permissions on connect, then the current mission/brain
        # snapshots queued by the telemetry subscription.
        await send_json(
            events.settings(
                load_permissions(),
                session.session_id,
                runtime=runtime.runtime_payload(_settings),
            )
        )
        await send_json(
            events.extension_status(extension_manager.connected)
        )
        await send_json(desktop_agent_manager.status_event())
        history = [
            dict(message)
            for message in session.conversation.snapshot()
            if message.get("role") in ("user", "assistant")
        ]
        if history:
            await send_json(events.history_snapshot(history))
        telemetry_task = asyncio.create_task(forward_telemetry())
        session_task = asyncio.create_task(forward_session())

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
                has_runtime = "runtime" in data
                raw_runtime = data.get("runtime")
                raw_perms = data.get("permissions")
                if raw_runtime is not None and not isinstance(raw_runtime, dict):
                    await send_json(
                        events.error("Invalid runtime settings payload.")
                    )
                    continue
                if raw_perms is not None and not isinstance(raw_perms, dict):
                    await send_json(events.error("Invalid permissions payload."))
                    continue
                if raw_perms is not None and not _settings.allow_remote_settings:
                    audit.record("settings_rejected", reason="remote_settings_disabled")
                    await send_json(
                        events.error(
                            "Remote permission changes are disabled. Set CARVY_ALLOW_REMOTE_SETTINGS=1 or edit permissions.json locally."
                        )
                    )
                    continue
                if not has_runtime and raw_perms is None:
                    await send_json(events.error("Invalid settings payload."))
                    continue

                saved = (
                    save_permissions(raw_perms)
                    if raw_perms is not None
                    else load_permissions()
                )
                if raw_perms is not None:
                    audit.record(
                        "permissions_updated",
                        contextEnabled=saved["contextEnabled"],
                        readVisibleText=saved["readVisibleText"],
                        browserControl=saved["browserControl"],
                        apps=saved["apps"],
                        customAppCount=len(saved["customApps"]),
                    )
                if isinstance(raw_runtime, dict):
                    try:
                        saved_prefs = runtime.update_preferences(raw_runtime)
                    except ValueError as exc:
                        await send_json(
                            events.error(f"Invalid runtime settings: {exc}")
                        )
                        continue
                    reset_provider()
                    audit.record(
                        "runtime_settings_updated",
                        provider=saved_prefs.provider,
                        openrouterModel=saved_prefs.openrouter_model,
                        ollamaModel=saved_prefs.ollama_model,
                        voice=runtime.get_effective_voice(saved_prefs),
                    )
                payload = events.settings(
                    saved,
                    session.session_id,
                    runtime=runtime.runtime_payload(_settings),
                )
                await send_json(payload)
                session.publish(payload, exclude=session_queue)
                continue

            if msg_type in (events.CLIENT_CLEAR, "clear_history"):
                session.clear()
                await send_shared(events.history_cleared())
                await send_shared(events.status(events.STATUS_IDLE))
                continue

            if msg_type == events.CLIENT_PREVIEW_CONTEXT:
                ctx = await asyncio.to_thread(get_active_context)
                await send_json(events.context_preview(ctx))
                continue

            if msg_type == events.EMERGENCY_STOP:
                reason = str(data.get("reason") or "User emergency stop")
                audit.record("emergency_stop", sessionId=session.session_id, reason=reason)
                await desktop_agent_manager.emergency_stop(
                    reason=reason, session_id=session.session_id
                )
                await send_shared(
                    events.emergency_stop(reason=reason, session_id=session.session_id)
                )
                continue

            if msg_type == "pause":
                reason = str(data.get("reason") or "Paused by user")
                await desktop_agent_manager.pause(
                    reason=reason, session_id=session.session_id
                )
                continue

            if msg_type == "resume":
                reason = str(data.get("reason") or "Resumed by user")
                try:
                    await desktop_agent_manager.resume(
                        reason=reason, session_id=session.session_id
                    )
                except RuntimeError as exc:
                    await send_json(events.error(str(exc)))
                continue

            if msg_type in (
                events.SCREEN_CAPTURE_STARTED,
                events.SCREEN_CAPTURE_STOPPED,
                events.SCREEN_OBSERVATION_REQUEST,
            ):
                if not desktop_agent_manager.connected:
                    await send_json(events.error("Desktop Agent is not connected."))
                    continue
                try:
                    await desktop_agent_manager.send_command(msg_type, data)
                except Exception as exc:
                    await send_json(events.error(f"Desktop Agent command failed: {exc}"))
                continue

            if msg_type not in (events.CLIENT_TEXT, events.CLIENT_AUDIO):
                continue

            if session.busy:
                await send_json(
                    events.error(
                        "Another Carvy window is already processing a request "
                        "in this shared session. Wait for it to finish."
                    )
                )
                await send_json(events.status(events.STATUS_IDLE))
                continue

            session.busy = True
            session.touch()
            try:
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
                                events.error(
                                    "Audio transcription failed. Please try again."
                                )
                            )
                            await send_json(events.status(events.STATUS_IDLE))
                            continue
                        if prompt:
                            await send_shared(events.transcript(prompt))

                if not prompt:
                    await send_json(
                        events.error("I didn't catch that. Please try again.")
                    )
                    await send_json(events.status(events.STATUS_IDLE))
                    continue

                await send_shared(events.status(events.STATUS_THINKING))
                if msg_type == events.CLIENT_TEXT:
                    # The sender already echoed its message locally; other
                    # connected Carvy windows need the user turn.
                    session.publish(
                        events.transcript(prompt), exclude=session_queue
                    )

                desktop_cmd = parse_desktop_control_command(prompt)
                if desktop_cmd is not None:
                    if desktop_cmd.action == "emergency_stop":
                        audit.record(
                            "emergency_stop",
                            sessionId=session.session_id,
                            reason=desktop_cmd.reason,
                        )
                        await desktop_agent_manager.emergency_stop(
                            reason=desktop_cmd.reason,
                            session_id=session.session_id,
                        )
                        await send_shared(
                            events.emergency_stop(
                                reason=desktop_cmd.reason,
                                session_id=session.session_id,
                            )
                        )
                        cmd_reply = "Emergency stop activated. Desktop control and observation are paused."
                    elif desktop_cmd.action == "pause":
                        await desktop_agent_manager.pause(
                            reason=desktop_cmd.reason,
                            session_id=session.session_id,
                        )
                        cmd_reply = "Desktop observation and control are now paused."
                    else:
                        try:
                            await desktop_agent_manager.resume(
                                reason=desktop_cmd.reason,
                                session_id=session.session_id,
                            )
                            cmd_reply = "Desktop observation and control resumed."
                        except RuntimeError as exc:
                            cmd_reply = str(exc)

                    await send_shared(desktop_agent_manager.status_event())
                    await send_shared(events.done(cmd_reply))
                    mp3_path = await generate_speech(cmd_reply)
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
                        await send_shared(events.status(events.STATUS_IDLE))
                    continue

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
                            await send_shared(events.token(piece))

                    token_task = asyncio.create_task(forward_tokens())
                    approval_service = ApprovalService(sender=send_json)

                    async def run_ask_with_ws_reader() -> str:
                        ask_kwargs: dict[str, object] = {
                            "desktop_context": desktop_context,
                            "conversation": session.conversation,
                        }
                        target_fn = getattr(ask_ollama_with_tools, "side_effect", None)
                        sig_target = (
                            target_fn if callable(target_fn) else ask_ollama_with_tools
                        )
                        params = inspect.signature(sig_target).parameters
                        if "approval_service" in params or any(
                            p.kind == inspect.Parameter.VAR_KEYWORD
                            for p in params.values()
                        ):
                            ask_kwargs["approval_service"] = approval_service

                        ask_task = asyncio.create_task(
                            ask_ollama_with_tools(prompt, on_text, **ask_kwargs)
                        )
                        recv_task = asyncio.create_task(websocket.receive_json())
                        try:
                            while not ask_task.done():
                                done, _ = await asyncio.wait(
                                    {ask_task, recv_task},
                                    return_when=asyncio.FIRST_COMPLETED,
                                )
                                if recv_task in done:
                                    try:
                                        incoming = recv_task.result()
                                    except WebSocketDisconnect:
                                        ask_task.cancel()
                                        approval_service.cancel_all("Client disconnected.")
                                        raise
                                    except (ValueError, json.JSONDecodeError):
                                        incoming = None

                                    if isinstance(incoming, dict):
                                        in_type = incoming.get("type")
                                        if in_type == events.CLIENT_APPROVAL_RESPONSE:
                                            approval_service.resolve(
                                                str(incoming.get("requestId") or ""),
                                                incoming.get("approved") is True,
                                                str(incoming.get("reason") or ""),
                                            )
                                        elif in_type == events.CLIENT_TEXT:
                                            mid_cmd = parse_desktop_control_command(
                                                str(incoming.get("text") or "")
                                            )
                                            if (
                                                mid_cmd is not None
                                                and mid_cmd.action == "emergency_stop"
                                            ):
                                                audit.record(
                                                    "emergency_stop",
                                                    sessionId=session.session_id,
                                                    reason=mid_cmd.reason,
                                                )
                                                approval_service.cancel_all(
                                                    mid_cmd.reason
                                                )
                                                await desktop_agent_manager.emergency_stop(
                                                    reason=mid_cmd.reason,
                                                    session_id=session.session_id,
                                                )
                                                ask_task.cancel()
                                                await send_shared(
                                                    events.emergency_stop(
                                                        reason=mid_cmd.reason,
                                                        session_id=session.session_id,
                                                    )
                                                )
                                                raise asyncio.CancelledError(
                                                    mid_cmd.reason
                                                )
                                        elif in_type == events.EMERGENCY_STOP:
                                            reason = str(
                                                incoming.get("reason")
                                                or "User emergency stop"
                                            )
                                            audit.record(
                                                "emergency_stop",
                                                sessionId=session.session_id,
                                                reason=reason,
                                            )
                                            approval_service.cancel_all(reason)
                                            await desktop_agent_manager.emergency_stop(
                                                reason=reason,
                                                session_id=session.session_id,
                                            )
                                            ask_task.cancel()
                                            await send_shared(
                                                events.emergency_stop(
                                                    reason=reason,
                                                    session_id=session.session_id,
                                                )
                                            )
                                            raise asyncio.CancelledError(reason)
                                        elif in_type == "pause":
                                            await desktop_agent_manager.pause(
                                                reason=str(
                                                    incoming.get("reason")
                                                    or "Paused by user"
                                                ),
                                                session_id=session.session_id,
                                            )
                                        elif in_type == "resume":
                                            try:
                                                await desktop_agent_manager.resume(
                                                    reason=str(
                                                        incoming.get("reason")
                                                        or "Resumed by user"
                                                    ),
                                                    session_id=session.session_id,
                                                )
                                            except RuntimeError as exc:
                                                await send_json(
                                                    events.error(str(exc))
                                                )
                                    if not ask_task.done():
                                        recv_task = asyncio.create_task(
                                            websocket.receive_json()
                                        )
                            return await ask_task
                        finally:
                            approval_service.cancel_all("Turn finished.")
                            if not recv_task.done():
                                recv_task.cancel()
                                try:
                                    await recv_task
                                except (asyncio.CancelledError, WebSocketDisconnect, Exception):
                                    pass
                            if not ask_task.done():
                                ask_task.cancel()
                                try:
                                    await ask_task
                                except (asyncio.CancelledError, Exception):
                                    pass

                    try:
                        reply = await asyncio.wait_for(
                            run_ask_with_ws_reader(),
                            timeout=LLM_TIMEOUT_SECONDS,
                        )
                    finally:
                        # on_text() schedules its queue puts with
                        # loop.call_soon_threadsafe; queue the sentinel the same way
                        # so it always runs *after* the final token. Putting it
                        # directly here can enqueue None first and drop the reply.
                        loop.call_soon_threadsafe(token_queue.put_nowait, None)
                        await token_task
                        token_task = None

                    if not (reply or "").strip():
                        await send_shared(
                            events.error(
                                "The AI model returned an empty response. "
                                "Please check OpenRouter and that the local Ollama endpoint is running and reachable."
                            )
                        )
                        await send_shared(events.status(events.STATUS_IDLE))
                        continue

                    await send_shared(events.done(reply))

                    mp3_path = await generate_speech(reply)
                    if mp3_path and os.path.exists(mp3_path):
                        try:
                            with open(mp3_path, "rb") as f:
                                audio_b64 = base64.b64encode(f.read()).decode("utf-8")
                            # Only the requesting window plays speech; other
                            # connected windows still receive the text reply.
                            await send_json(events.audio(audio_b64))
                        finally:
                            try:
                                os.unlink(mp3_path)
                            except OSError:
                                pass
                    else:
                        await send_shared(events.status(events.STATUS_IDLE))
                except asyncio.CancelledError:
                    session.conversation.remove_last("user")
                    await send_shared(events.status(events.STATUS_IDLE))
                except asyncio.TimeoutError:
                    # The request was cancelled mid-flight; forget its unanswered
                    # user turn so the next message starts from a clean state.
                    session.conversation.remove_last("user")
                    await send_shared(
                        events.error(
                            "The AI endpoint did not respond within "
                            f"{int(LLM_TIMEOUT_SECONDS)} seconds. Please check the model server."
                        )
                    )
                    await send_shared(events.status(events.STATUS_IDLE))
                except Exception:
                    traceback.print_exc()
                    await send_shared(
                        events.error("Backend error. Please check the backend logs.")
                    )
                    await send_shared(events.status(events.STATUS_IDLE))
            finally:
                session.busy = False
                session.touch()

    except WebSocketDisconnect:
        pass
    finally:
        telemetry_hub.unsubscribe(telemetry_queue)
        session.unsubscribe(session_queue)
        for task in (token_task, telemetry_task, session_task):
            if task is None:
                continue
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
