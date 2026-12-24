import sounddevice as sd
import numpy as np
from faster_whisper import WhisperModel
import asyncio
from contextlib import AsyncExitStack
import json
import os
import re
import sys
import tempfile
import threading
import time
from scipy.io.wavfile import write
import edge_tts

from browser_extension import extension_manager
from carvy.brain.executor import TaskExecutor
from carvy.brain.planner import build_task as build_task_state
from carvy.brain.screen_observer import (
    ScreenObserver,
    screen_observation_tool_specs,
)
from carvy.brain.task_state import TaskState
from carvy.core import audit, events, runtime
from carvy.core.approval import ApprovalService
from carvy.core.assistant import Assistant
from carvy.core.commands import parse_switch_command
from carvy.core.config import AppSettings, get_settings
from carvy.core.context import build_context
from carvy.core.conversation import DEFAULT_SYSTEM_PROMPT, Conversation
from carvy.core.telemetry import telemetry_hub
from carvy.core.planner import (
    BROWSER_INTENT_RE as _BROWSER_INTENT_RE,
    CURRENT_BROWSER_RE as _CURRENT_BROWSER_RE,
    GITHUB_INTENT_RE as _GITHUB_INTENT_RE,
    NOTION_INTENT_RE as _NOTION_INTENT_RE,
    build_plan,
)
from carvy.core.tool_loop import run_tool_loop
from carvy.llm.errors import (
    exception_text as _exception_text,
    is_context_error as _is_context_error,
    is_offline_error as _is_offline_error,
)
from carvy.llm.jev import JevDecisionClient
from carvy.llm.router import ProviderRouter, build_provider_router
from carvy.tools.base import ToolRegistry
from carvy.tools.desktop import desktop_tool_specs
from carvy.tools.extension import (
    EXTENSION_ACTIONS as _EXTENSION_ACTIONS,
    EXTENSION_TOOL_SPECS as _EXTENSION_TOOL_SPECS,
    call_extension_tool as _call_extension_tool,
    extension_tool_specs,
)
from carvy.tools.github_self import github_self_tool_specs
from carvy.tools.mcp import (
    get_browser_mcp,
    github_server_spec,
    mcp_tool_specs,
    notion_server_spec,
    open_mcp_session,
    shutdown_browser_mcp,
)
from carvy.tools.messages import (
    clean_tool_arguments,
    compact_tool_messages as _compact_tool_messages,
    extract_tool_text as _extract_tool_text,
    truncate_tool_text as _truncate_tool_text,
)
from context_reader import load_permissions
from carvy.tools.notion import (
    NOTION_MUTATION_TOOLS,
    NOTION_TOOL_ALLOWLIST,
    normalize_notion_arguments as _normalize_notion_arguments,
    verification_hint as _notion_verification_hint,
)
from desktop_agent_bridge import desktop_agent_manager

# Windows consoles often default to cp1252, which cannot encode characters such
# as the arrow glyphs printed below and would crash the backend at import time.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ====================== SETTINGS ======================
SAMPLE_RATE = 16000
RECORD_SECONDS = 6
WHISPER_MODEL_SIZE = "base"

_settings: AppSettings = get_settings()
OLLAMA_HOST = _settings.llm.host
OLLAMA_MODEL = _settings.llm.model
OLLAMA_RETRIES = _settings.llm.retries

# Context / tool limits.
# Large MCP tool schemas (Notion's 24 OpenAPI tools are ~20k tokens) plus big
# tool results can overflow num_ctx. When that happens Ollama truncates the
# oldest messages (including the user query) and the Qwen3.5 chat template
# raises "No user query found in messages". Give the model more room and cap
# how much of each tool result we echo back.
OLLAMA_NUM_CTX = _settings.llm.num_ctx
TOOL_RESULT_MAX_CHARS = _settings.llm.tool_result_max_chars

# The persistent browser MCP client now lives in carvy/tools/mcp.py.

# ===== edge-tts settings (ADD THESE) =====
VOICE = "en-GB-RyanNeural"     # Jarvis-style British male voice
TTS_MIN_CHARS = 60             # speak when we have at least this many characters
# ========================================

# Conversation Memory
# The CLI uses this default conversation. Each WebSocket client creates its own
# Conversation and passes it explicitly, so sessions never share history.
_default_conversation = Conversation(
    DEFAULT_SYSTEM_PROMPT, max_messages=_settings.history_max_messages
)


def clear_history():
    """Reset the CLI/default conversation while preserving the system prompt."""
    _default_conversation.clear()


def add_to_history(role: str, content: str):
    """Add one message to the default conversation."""
    _default_conversation.add(role, content)


def trim_history(max_messages=12):
    """Keep the system prompt + only the last N messages."""
    _default_conversation.trim(max_messages)


_whisper_model: WhisperModel | None = None
_whisper_lock = threading.Lock()
_provider: ProviderRouter | None = None
_screen_observer: ScreenObserver = ScreenObserver(desktop_agent_manager)


def get_screen_observer() -> ScreenObserver:
    """Return the process-wide screen observer bound to the Desktop Agent."""
    return _screen_observer


def get_whisper() -> WhisperModel:
    """Load the local STT model lazily so the API can start without it."""
    global _whisper_model
    if _whisper_model is None:
        with _whisper_lock:
            if _whisper_model is None:
                _whisper_model = WhisperModel(
                    WHISPER_MODEL_SIZE, device="cpu", compute_type="int8"
                )
    return _whisper_model


def _on_provider_active(
    provider: str, model: str, fallback: bool, reason: str
) -> None:
    runtime.set_active_provider(
        provider, model, fallback=fallback, reason=reason
    )
    telemetry_hub.publish(
        events.provider_status(
            provider, model, fallback=fallback, reason=reason
        )
    )


def get_provider() -> ProviderRouter:
    """Return the process-wide fallback router (rebuilt after settings changes)."""
    global _provider
    if _provider is None:
        _provider = build_provider_router(
            _settings,
            runtime.get_preferences(),
            on_active=_on_provider_active,
        )
    return _provider


def reset_provider() -> None:
    """Drop the cached router so new provider/model preferences take effect."""
    global _provider
    _provider = None
    runtime.clear_active_provider()

# ====================== TTS CONNECTION ======================

# tts_client = None       # the Gradio client, created once
# tts_api_name = None     # the endpoint we will call
# tts_n_inputs = 4        # how many inputs that endpoint takes


# def _find_tts_endpoint(client):
#     """Look at the Gradio app and pick the endpoint that generates speech."""
#     if TTS_API_NAME:
#         return TTS_API_NAME, 4

#     info = client.view_api(return_format="dict", print_info=False)
#     endpoints = info.get("named_endpoints", {})

#     # Prefer an endpoint that takes text + language + speaker (+ optional instruct)
#     for name, spec in endpoints.items():
#         params = [p.get("parameter_name", "").lower() for p in spec.get("parameters", [])]
#         if len(params) >= 3 and any("text" in p for p in params):
#             return name, len(params)

#     # Fallback: first endpoint with 3 or more inputs
#     for name, spec in endpoints.items():
#         if len(spec.get("parameters", [])) >= 3:
#             return name, len(spec["parameters"])

#     raise RuntimeError(f"No suitable endpoint found. Available: {list(endpoints)}")


# def init_tts():
#     """Connect to the local Gradio TTS demo. Returns True when ready."""
#     global tts_client, tts_api_name, tts_n_inputs
#     try:
#         tts_client = Client(TTS_URL, verbose=False)
#         tts_api_name, tts_n_inputs = _find_tts_endpoint(tts_client)
#         print(f"Qwen3-TTS connected! Using endpoint {tts_api_name} ({tts_n_inputs} inputs)")
#         return True
#     except Exception as e:
#         print("Warning: Could not connect to the Qwen3-TTS demo →", e)
#         print(f"         Is qwen-tts-demo running at {TTS_URL}?")
#         return False


def record_audio(duration=RECORD_SECONDS):
    print("Listening... (speak now)")
    audio = sd.rec(
        int(duration * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=1,
        dtype='float32'
    )
    sd.wait()
    return audio.flatten()


def transcribe(audio):
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        temp_path = f.name

    write(temp_path, SAMPLE_RATE, (audio * 32767).astype(np.int16))

    try:
        segments, _ = get_whisper().transcribe(temp_path, language="en")
        text = " ".join([seg.text for seg in segments]).strip()
    finally:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
    return text


# ====================== TEXT-TO-SPEECH(qwen tts) ======================

# def fetch_audio(text: str):
#     """Call the local Gradio demo. Returns (samples, sample_rate) or None."""
#     try:
#         args = [text, TTS_LANGUAGE, TTS_SPEAKER, ""][:tts_n_inputs]
#         result = tts_client.predict(*args, api_name=tts_api_name)

#         # Result is usually (audio, status). Audio may be a path or a dict.
#         audio = result[0] if isinstance(result, (list, tuple)) else result
#         if isinstance(audio, dict):
#             audio = audio.get("path") or audio.get("value")

#         if audio and os.path.exists(audio):
#             data, fs = sf.read(audio)
#             return data, fs

#         print("Qwen3-TTS returned no audio file:", result)
#         return None
#     except Exception as e:
#         print("Qwen3-TTS request failed:", e)
#         return None


# def play_audio(data, fs):
#     sd.play(data, fs)
#     sd.wait()


# def clean_for_speech(text: str) -> str:
#     """Remove things that sound strange when read aloud (markdown symbols, emojis)."""
#     text = re.sub(r'[*`#>~]+', '', text)
#     text = re.sub(r'[\U00010000-\U0010ffff]', '', text)   # emojis
#     text = re.sub(r'\s+', ' ', text)
#     return text.strip()

# ====================== TEXT-TO-SPEECH (edge-tts) ======================

def clean_for_speech(text: str) -> str:
    """Remove markdown and emojis so the voice sounds natural."""
    text = re.sub(r'[*`#>~]+', '', text)
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


async def generate_speech(text: str) -> str | None:
    """Generate an MP3 file with edge-tts and return the temporary path."""
    text = clean_for_speech(text)
    if not text:
        return None

    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        temp_path = f.name

    try:
        communicate = edge_tts.Communicate(text, runtime.get_effective_voice())
        await communicate.save(temp_path)
        return temp_path
    except Exception as e:
        print("edge-tts failed:", e)
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        return None


async def play_mp3(path: str):
    """Play an MP3 file using Windows MediaPlayer via PowerShell."""
    safe_path = path.replace("\\", "/")

    ps_command = f'''
    Add-Type -AssemblyName presentationCore
    $player = New-Object System.Windows.Media.MediaPlayer
    $player.Open([uri]"{safe_path}")
    $player.Play()
    Start-Sleep -Milliseconds 600
    while ($player.NaturalDuration.HasTimeSpan -eq $false) {{
        Start-Sleep -Milliseconds 150
    }}
    while ($player.Position -lt $player.NaturalDuration.TimeSpan) {{
        Start-Sleep -Milliseconds 150
    }}
    $player.Close()
    '''

    process = await asyncio.create_subprocess_exec(
        "powershell",
        "-Command",
        ps_command,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL
    )
    await process.wait()


_DONE = object()


class SpeechStreamer:
    """Speaks text while it is still being generated (sentence by sentence)."""

    def __init__(self):
        self.buffer = ""
        self.pending = ""
        self.text_queue = asyncio.Queue()
        self.audio_queue = asyncio.Queue()
        self.tasks = []

    def start(self):
        self.tasks = [
            asyncio.create_task(self._fetch_worker()),
            asyncio.create_task(self._play_worker()),
        ]

    def feed(self, piece: str):
        self.buffer += piece
        parts = re.split(r'(?<=[.!?])\s+|\n+', self.buffer)
        self.buffer = parts.pop()          # keep unfinished part
        for sentence in parts:
            self._add_sentence(sentence)

    def _add_sentence(self, sentence: str):
        sentence = clean_for_speech(sentence)
        if not sentence:
            return
        self.pending = f"{self.pending} {sentence}".strip()
        if len(self.pending) >= TTS_MIN_CHARS:
            self._send_pending()

    def _send_pending(self):
        if self.pending:
            self.text_queue.put_nowait(self.pending)
            self.pending = ""

    async def finish(self):
        self._add_sentence(self.buffer)
        self.buffer = ""
        self._send_pending()
        self.text_queue.put_nowait(_DONE)
        await asyncio.gather(*self.tasks)

    async def _fetch_worker(self):
        """text → edge-tts → audio path"""
        while True:
            text = await self.text_queue.get()
            if text is _DONE:
                await self.audio_queue.put(_DONE)
                return

            path = await generate_speech(text)
            await self.audio_queue.put((text, path))

    async def _play_worker(self):
        """Show text + play audio"""
        first = True
        while True:
            item = await self.audio_queue.get()
            if item is _DONE:
                return

            text, path = item
            prefix = "Carvy: " if first else ""
            print(f"{prefix}{text} ", end="", flush=True)
            first = False

            if path:
                try:
                    await play_mp3(path)
                finally:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass



# class SpeechStreamer:
#     """Speaks text WHILE it is still being written.

#     feed(piece) -> call for every piece of text the model produces
#     finish()    -> call once at the end; waits until everything is spoken
#     """

#     def __init__(self):
#         self.buffer = ""                      # received text; last sentence may be unfinished
#         self.pending = ""                     # finished sentences waiting to reach TTS_MIN_CHARS
#         self.text_queue = asyncio.Queue()     # text chunks waiting for the TTS server
#         self.audio_queue = asyncio.Queue()    # audio chunks waiting for the speakers
#         self.stats = []                       # debug lines, printed at the end
#         self.tasks = []

#     def start(self):
#         """Start the two background workers."""
#         self.tasks = [
#             asyncio.create_task(self._fetch_worker()),
#             asyncio.create_task(self._play_worker()),
#         ]

#     def feed(self, piece: str):
#         """Receive a piece of text and cut off every finished sentence."""
#         self.buffer += piece
#         parts = re.split(r'(?<=[.!?])\s+|\n+', self.buffer)
#         self.buffer = parts.pop()             # last part may be unfinished, keep it
#         for sentence in parts:
#             self._add_sentence(sentence)

#     def _add_sentence(self, sentence: str):
#         sentence = clean_for_speech(sentence)
#         if not sentence:
#             return
#         self.pending = f"{self.pending} {sentence}".strip()
#         if len(self.pending) >= TTS_MIN_CHARS:
#             self._send_pending()

#     def _send_pending(self):
#         if self.pending:
#             self.text_queue.put_nowait(self.pending)
#             self.pending = ""

#     async def finish(self):
#         """The model is done: flush leftover text, then wait until all audio has played."""
#         self._add_sentence(self.buffer)       # the last sentence has no space after it
#         self.buffer = ""
#         self._send_pending()
#         self.text_queue.put_nowait(_DONE)
#         await asyncio.gather(*self.tasks)
#         for line in self.stats:
#             print(line)

#     async def _fetch_worker(self):
#         """text_queue -> TTS server -> audio_queue"""
#         while True:
#             text = await self.text_queue.get()
#             if text is _DONE:
#                 await self.audio_queue.put(_DONE)
#                 return

#             audio = None
#             if tts_ready:
#                 started = time.time()
#                 audio = await asyncio.to_thread(fetch_audio, text)
#                 if audio is not None:
#                     data, fs = audio
#                     self.stats.append(
#                         f"[tts] {len(text)} chars: {time.time() - started:.1f}s to generate, "
#                         f"{len(data) / fs:.1f}s of audio"
#                     )
#             await self.audio_queue.put((text, audio))

#     async def _play_worker(self):
#         """audio_queue -> screen + speakers (text appears exactly when its voice starts)"""
#         first = True
#         while True:
#             item = await self.audio_queue.get()
#             if item is _DONE:
#                 return
#             text, audio = item

#             # show the text now, right as its audio begins
#             prefix = "Carvy: " if first else ""
#             print(f"{prefix}{text} ", end="", flush=True)
#             first = False

#             if audio is None:
#                 continue                      # no audio for this chunk, text was still shown
#             data, fs = audio
#             try:
#                 await asyncio.to_thread(play_audio, data, fs)
#             except Exception as e:
#                 print("\nAudio playback failed:", e)


async def speak(text: str):
    """Speak a short fixed message (e.g. Goodbye)."""
    streamer = SpeechStreamer()
    streamer.start()
    streamer.feed(text)
    await streamer.finish()
    print()

_DONE = object()   # a unique "no more items" marker for the queues


# ====================== TOOLS + LLM ======================

# Argument cleaning, MCP text extraction, and truncation live in
# carvy/tools/messages.py and are imported above for compatibility.


# Notion allowlists and argument repair live in carvy/tools/notion.py.

# Chrome extension schemas and adapters live in carvy/tools/extension.py.

# Compatibility aliases for callers that imported these helpers from card_core.
_get_browser_mcp = get_browser_mcp
_EXTENSION_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": parameters,
        },
    }
    for name, description, parameters in _EXTENSION_TOOL_SPECS
]


def _browser_control_enabled() -> bool:
    """Browser tools stay off unless Settings explicitly grants control."""
    try:
        return load_permissions().get("browserControl") is True
    except Exception:
        return False


def _desktop_control_enabled() -> bool:
    """Desktop control tools stay off unless permissions explicitly allow them."""
    try:
        return load_permissions().get("desktopControlEnabled") is True
    except Exception:
        return False


def _screen_observation_enabled() -> bool:
    """Screen observation stays on unless permissions explicitly disable it."""
    try:
        return load_permissions().get("screenObservationEnabled") is not False
    except Exception:
        return True


def _audit_tool_call(
    name: str, arguments: dict, source: str
) -> None:
    audit.record(
        "tool_call",
        tool=name,
        source=source,
        argumentKeys=sorted(arguments),
    )


async def chat_with_retry(messages: list, tools=None):
    """Non-streaming chat; the provider owns retries and error mapping."""
    return await get_provider().chat(messages, tools=tools)


async def stream_reply(messages: list, on_text) -> str:
    """Ask the model for an answer and receive it piece by piece."""
    return await get_provider().stream(messages, on_text=on_text)


async def ask_with_tools(
    on_text,
    desktop_context: str | None = None,
    include_github: bool = False,
    include_notion: bool = False,
    include_browser: bool = True,
    skill_context: str | None = None,
    conversation: Conversation | None = None,
    context_max_chars: int | None = None,
    task: TaskState | None = None,
    approval_service: ApprovalService | None = None,
    force_screen_observation: bool = False,
) -> str:
    """Tool path: expose only the requested tools, then run the shared loop."""
    if include_browser and not _browser_control_enabled():
        include_browser = False

    server_specs = []
    github_token = ""
    if include_github:
        github_token = (os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN") or "").strip()
        if github_token:
            server_specs.append(github_server_spec(github_token))
    if include_notion:
        token = os.getenv("NOTION_TOKEN") or os.getenv("NOTION_API_KEY")
        if token:
            server_specs.append(notion_server_spec(token))

    async with AsyncExitStack() as stack:
        def _on_approval(
            phase: str, tool_name: str, approved: bool | None = None
        ) -> None:
            if task is None:
                return
            if phase == "requested":
                task.await_approval(tool_name)
            else:
                task.resume(approved)

        registry = ToolRegistry(
            audit_callback=_audit_tool_call,
            approval_service=approval_service,
            approval_observer=_on_approval if task is not None else None,
        )
        observer = get_screen_observer()
        screen_obs_enabled = _screen_observation_enabled()
        if desktop_agent_manager.connected:
            if screen_obs_enabled:
                registry.extend(screen_observation_tool_specs(observer))
            if (
                _desktop_control_enabled()
                and not desktop_agent_manager.paused
                and not desktop_agent_manager.emergency_stopped
            ):
                registry.extend(
                    desktop_tool_specs(desktop_agent_manager, observer)
                )
        if github_token:
            registry.extend(github_self_tool_specs(github_token))

        use_extension = bool(include_browser and extension_manager.connected)
        if use_extension:
            print("→ Browser backend: Chrome extension")
            registry.extend(extension_tool_specs())
        elif include_browser:
            print("→ Browser backend: Playwright")
            browser_session, browser_tools = await get_browser_mcp()
            registry.extend(
                mcp_tool_specs(
                    browser_session,
                    browser_tools,
                    exclude={"shutdown_browser"},
                )
            )

        for server_name, params in server_specs:
            session, tools = await open_mcp_session(stack, params)
            if server_name == "notion":
                print("\n========== ALL NOTION MCP TOOLS ==========")

                for tool in tools:
                    print(f"\nTool: {tool.name}")
                    print(f"Description: {tool.description}")
                    print("Schema:")

                    schema = (
                        getattr(tool, "input_schema", None)
                        or getattr(tool, "inputSchema", None)
                    )

                    print(json.dumps(schema, indent=2))

                print("\n==========================================")

            allowlist = NOTION_TOOL_ALLOWLIST if server_name == "notion" else None
            registry.extend(mcp_tool_specs(session, tools, allowlist=allowlist))

        print("Tools found:", registry.names)

        conv = conversation or _default_conversation
        messages = conv.snapshot()
        extra_context = build_context(
            skill_context,
            desktop_context,
            max_chars=context_max_chars or _settings.context_max_chars,
        )
        if extra_context and messages:
            messages[0]["content"] = messages[0]["content"] + "\n\n" + extra_context

        if desktop_agent_manager.connected and screen_obs_enabled:
            observation = await observer.get_observation(
                force=force_screen_observation,
                reason="desktop_observe" if force_screen_observation else "tool_turn",
            )
            if observation is not None:
                messages = observer.build_transient_messages(messages, observation)

        executor = TaskExecutor(registry, task) if task is not None else None
        try:
            return await run_tool_loop(
                get_provider(),
                registry,
                messages,
                on_text,
                max_tool_result_chars=TOOL_RESULT_MAX_CHARS,
                result_hint=_notion_verification_hint,
                executor=executor,
            )
        except asyncio.CancelledError:
            if task is not None:
                task.cancel("Cancelled")
            raise



def _broadcast_runtime_settings() -> None:
    try:
        permissions = load_permissions()
    except Exception:
        permissions = {}
    telemetry_hub.publish(
        events.settings(
            permissions, runtime=runtime.runtime_payload(_settings)
        )
    )


def _handle_switch_command(prompt: str) -> str | None:
    """Apply explicit 'switch to local/openrouter/model' commands inline."""
    command = parse_switch_command(
        prompt, openrouter_models=_settings.llm.openrouter_models
    )
    if command is None:
        return None

    if command.provider == runtime.PROVIDER_OPENROUTER:
        if not _settings.llm.openrouter_api_key:
            return (
                "OpenRouter is not configured. Add OPENROUTER_API_KEY to the "
                "backend .env file, then try again."
            )
        if not (_settings.llm.openrouter_models or command.model):
            return "No OpenRouter models are configured in OPENROUTER_MODELS."

    patch: dict[str, str] = {}
    if command.provider == runtime.PROVIDER_AUTO:
        patch["provider"] = runtime.PROVIDER_AUTO
    elif command.provider == runtime.PROVIDER_OPENROUTER:
        patch["provider"] = runtime.PROVIDER_OPENROUTER
        if command.model:
            patch["openrouterModel"] = command.model
    elif command.provider == runtime.PROVIDER_OLLAMA:
        patch["provider"] = runtime.PROVIDER_OLLAMA
        if command.model:
            patch["ollamaModel"] = command.model

    try:
        updated = runtime.update_preferences(patch)
    except ValueError as exc:
        return f"Could not switch provider: {exc}"

    reset_provider()
    _broadcast_runtime_settings()

    if updated.provider == runtime.PROVIDER_AUTO:
        order = " -> ".join(_settings.llm.provider_order)
        return f"Provider mode set to automatic fallback ({order})."
    if updated.provider == runtime.PROVIDER_OPENROUTER:
        if command.model:
            return (
                f"Switched to OpenRouter using model {command.model}. "
                "Other OpenRouter models and local Ollama remain as fallback."
            )
        models = ", ".join(_settings.llm.openrouter_models)
        return (
            "Switched to OpenRouter. Model order: "
            f"{models} (then local Ollama fallback)."
        )
    local_model = updated.ollama_model or _settings.llm.model
    return f"Switched to local Ollama using model {local_model}."


async def ask_ollama_with_tools(
    prompt: str,
    on_text,
    desktop_context: str | None = None,
    conversation: Conversation | None = None,
    approval_service: ApprovalService | None = None,
) -> str:
    """Main brain: plan the turn, then use plain chat or the tool path."""
    conv = conversation or _default_conversation

    switch_reply = _handle_switch_command(prompt)
    if switch_reply is not None:
        on_text(switch_reply)
        return switch_reply

    route_override = None
    if _settings.jev_api_key:
        try:
            jev = JevDecisionClient(
                _settings.jev_api_key,
                base_url=_settings.jev_base_url,
                timeout_seconds=_settings.jev_timeout,
            )
            route_override = await jev.classify_route(prompt)
        except Exception:
            route_override = None

    plan = build_plan(
        prompt,
        browser_control_enabled=_browser_control_enabled(),
        extension_connected=extension_manager.connected,
        github_token=os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN"),
        notion_token=os.getenv("NOTION_TOKEN") or os.getenv("NOTION_API_KEY"),
        skill_context_max_chars=_settings.skill_context_max_chars,
        route_override=route_override,
    )

    if plan.early_message:
        on_text(plan.early_message)
        return plan.early_message
    if not plan.prompt:
        return ""

    if plan.desktop_observe and not (
        plan.include_browser or plan.include_github or plan.include_notion
    ):
        if not _screen_observation_enabled():
            msg = (
                "Screen observation is turned off in Settings. "
                "Please enable screen sharing or screen observation to let me see your screen."
            )
            on_text(msg)
            return msg
        if not desktop_agent_manager.connected:
            msg = (
                "The Desktop Agent is not connected right now, so I cannot see your screen. "
                "Please connect the Desktop Agent and enable screen sharing, then try again."
            )
            on_text(msg)
            return msg
        if desktop_agent_manager.emergency_stopped:
            msg = (
                "Desktop observation is stopped because emergency stop is active. "
                "Resume the Desktop Agent when you are ready."
            )
            on_text(msg)
            return msg

    if plan.skills:
        print("-> Selected skills:", [skill.name for skill in plan.skills])

    mission_task: TaskState | None = None

    try:
        if plan.use_tools:
            mission_task, intent = build_task_state(
                plan.prompt,
                use_tools=True,
                include_browser=plan.include_browser,
                include_github=plan.include_github,
                include_notion=plan.include_notion,
                include_desktop_observe=plan.desktop_observe,
                include_desktop_control=plan.desktop_control,
            )
            telemetry_hub.track(
                mission_task,
                domains=intent.domains,
                reasons=intent.reasons,
            )
            conv.add("user", plan.prompt)
            reply = await ask_with_tools(
                on_text,
                desktop_context=desktop_context,
                include_github=plan.include_github,
                include_notion=plan.include_notion,
                include_browser=plan.include_browser,
                skill_context=plan.skill_context,
                conversation=conv,
                context_max_chars=_settings.context_max_chars,
                task=mission_task,
                approval_service=approval_service,
                force_screen_observation=plan.desktop_observe,
            )
            if (reply or "").strip():
                conv.add_assistant(reply)
                conv.trim()
            else:
                conv.remove_last("user")
        else:
            domains = "none"
            telemetry_hub.signal(
                "reasoning",
                "intent",
                f"Intent chat; tool domains: {domains}.",
            )
            # Plain chat: no MCP servers at all, so it starts much faster.
            plain_context = build_context(
                plan.skill_context,
                desktop_context,
                max_chars=_settings.context_max_chars,
            )
            observer = get_screen_observer()
            observation = (
                await observer.get_observation(
                    force=plan.desktop_observe,
                    reason="desktop_observe" if plan.desktop_observe else "chat_turn",
                )
                if desktop_agent_manager.connected and _screen_observation_enabled()
                else None
            )
            if observation is not None:
                conv.add_user(plan.prompt)
                chat_messages = conv.snapshot()
                if plain_context:
                    if chat_messages and chat_messages[0].get("role") == "system":
                        chat_messages[0]["content"] = (
                            str(chat_messages[0].get("content", ""))
                            + "\n\n"
                            + plain_context
                        )
                    else:
                        chat_messages.insert(
                            0, {"role": "system", "content": plain_context}
                        )
                transient_messages = observer.build_transient_messages(
                    chat_messages, observation
                )
                reply = (
                    await get_provider().stream(
                        transient_messages, on_text=on_text
                    )
                    or ""
                )
                if reply.strip():
                    conv.add_assistant(reply)
                    conv.trim()
                else:
                    conv.remove_last("user")
            else:
                reply = await Assistant(get_provider(), conv).respond(
                    plan.prompt, on_text=on_text, extra_context=plain_context
                )
            if (reply or "").strip():
                telemetry_hub.signal(
                    "memory",
                    "record",
                    "Session history updated with the assistant reply.",
                )

    except asyncio.CancelledError:
        if mission_task is not None:
            mission_task.cancel("request cancelled")
        raise
    except Exception as exc:
        import traceback

        print("\n=== FULL ERROR ===")
        traceback.print_exc()
        print("==================\n")

        # Assistant already rolled back its own user message; this cleans up a
        # failed tool request and is a no-op otherwise.
        conv.remove_last("user")
        if mission_task is not None:
            telemetry_hub.fail_if_active(mission_task, "request failed")
        else:
            telemetry_hub.signal(
                "governance",
                "recovery",
                f"Chat request failed: {type(exc).__name__}.",
            )
        if _is_offline_error(exc):
            message = (
                "All configured AI providers are offline or unreachable. "
                "Check the OpenRouter connection and the local Ollama host in OLLAMA_HOST."
            )
        elif _is_context_error(exc):
            message = (
                "That request returned too much content for the model's context. "
                "Try asking for something more specific (e.g. a single section or a short summary)."
            )
        else:
            message = "Sorry, I had a problem answering that."
        on_text(message)
        return message

    return reply or ""



async def main():
    while True:
        try:
            # input() blocks, so run it in a thread to keep asyncio healthy
            user_input = (await asyncio.to_thread(input, "You: ")).strip()

            if user_input.lower() in ["exit", "quit", "goodbye", "stop"]:
                await speak("Goodbye!")
                break

            if user_input == "":
                audio = await asyncio.to_thread(record_audio)
                text = await asyncio.to_thread(transcribe, audio)
                print(f"You said: {text}")
            else:
                text = user_input

            if not text:
                await speak("I didn't catch that. Please try again.")
                continue

            # One SpeechStreamer per reply: it speaks while the text streams in
            streamer = SpeechStreamer()
            streamer.start()

            def on_text(piece: str):
                streamer.feed(piece)               # text is shown later, together with its voice

            print("Carvy is thinking...")
            try:
                await ask_ollama_with_tools(text, on_text)
            finally:
                await streamer.finish()            # prints text + plays voice, chunk by chunk
                print()                            # newline after the reply

        except KeyboardInterrupt:
            print("\nStopped by user.")
            break
        except Exception as e:
            print(f"\nError occurred: {e}")
            print("Please try again.\n")


if __name__ == "__main__":
    asyncio.run(main())
