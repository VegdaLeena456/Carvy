# Carvy AI Assistant

A Jarvis-style desktop voice and chat assistant featuring a transparent, draggable Electron overlay, a Siri/Google Assistant-inspired audio-reactive `VoiceOrb`, real-time WebSocket streaming, and a FastAPI Python backend powered by Whisper, Ollama, `edge-tts`, MCP tools, and permission-gated desktop context reading.

## Features

### Voice & Speech
- **Push-to-talk voice input (STT)**: Click the orb, the microphone button, or use a hotkey to record; the clip is sent over the WebSocket and transcribed locally with `faster-whisper` (Whisper `base`, CPU/int8). WebM/Opus and WAV are supported.
- **Spoken replies (TTS)**: Assistant replies are synthesized with `edge-tts` (`en-GB-RyanNeural`, a Jarvis-style British voice) and streamed back to the browser as MP3 for playback.
- **Audio-reactive `VoiceOrb`**: 60fps HTML5 Canvas plasma orb with multi-layered chromatic waves, a reactive particle halo, and orbital HUD rings driven by live microphone and TTS audio via Web Audio `AnalyserNode`. It animates across four states: `idle`, `listening`, `thinking`, and `speaking`.
- **Interrupt / stop**: `Esc` stops recording or TTS playback immediately and returns the HUD to Standby.

### Chat & AI
- **Streaming text chat**: Token-by-token replies with a "Thinking" bubble and live typing cursor.
- **Quick prompts**: One-click starter prompts in the empty chat view.
- **Conversation memory**: Persistent system prompt plus rolling history trimmed to the last 12 messages. "Clear conversation" resets both the on-screen chat and the backend conversation history.
- **Remote Ollama LLM**: Runs `Qwen3.5-9B` (configurable host/model) with automatic retries on gateway/cold-start errors (`502/503/504`).
- **Multi-step tool calling**: The model can chain tool calls for up to 10 rounds before producing the final streamed answer.
- **Configurable timeout & clear errors**: `CARVY_LLM_TIMEOUT` (default `600` seconds) aborts stuck calls; empty replies, timeouts, and backend failures are shown as distinct error bubbles in the HUD.
- **Demo Mode**: If the backend WebSocket is offline, the HUD answers locally so the interface still works without the backend.

### Desktop Context & Permissions
- **Permission-gated desktop context**: When enabled, Carvy can read the active permitted window/app to answer questions about what is on screen.
- **Per-app permissions**: Toggle access for VS Code/editors (VS Code, Cursor, Antigravity, Windsurf), web browsers (Chrome, Edge, Firefox, Brave, Opera, Arc), and terminals (Windows Terminal, PowerShell, CMD).
- **Custom permitted apps**: Add/remove arbitrary app names or title keywords.
- **Live context preview**: Inspect exactly what Carvy would read from the active window before relying on it.
- **Windows UI Automation reading**: Uses `win32gui` plus .NET `UIAutomationClient` to extract visible window text.
- **Smart editor awareness**: Parses the active editor tab, resolves the open file in the workspace, and includes a symbol/function outline plus the matching code block for the user's question.
- **Persistent settings**: Permissions are saved to `permissions.json` and mirrored in browser `localStorage`. New installs start with all access disabled; the backend never grants permissions from per-message payloads.

### Browser Automation (MCP Browser Tools)
- **Navigation**: Open any website, run Google searches, and search or play YouTube videos.
- **Page inspection**: Read the current URL, title, visible text, and top interactive links/buttons.
- **Interactions**: Click elements by visible text or CSS selector, type into inputs, scroll, navigate back, and press keyboard keys.
- **Form assistance**: Inspect visible form fields (inputs, textareas, selects, buttons) and fill them out.
- **Structured extraction**: Pull headings, tables, lists, and links from the current page.
- **File upload (allowlisted)**: Attach a local file to a page's file input via `upload_file`. Uploads are disabled until `CARVY_UPLOAD_ROOTS` is set; resolved paths must stay inside an allowed folder and under `CARVY_MAX_UPLOAD_BYTES`.
- **Reliable active-tab selection**: Prefers the foreground tab and remembers the tab last acted on, avoiding stale/new-tab pages.
- **Persistent browser session**: Reuses a controlled Chrome/Edge instance (CDP + dedicated profile) across prompts; it is only closed when explicitly requested or on backend shutdown.
- **Safety gate**: Honors the "Browser Control & Automation" permission; missing or malformed `permissions.json` now fails closed.

### Real Chrome Control (Extension Bridge)
- **Your tabs, your logins**: With the bundled "Carvy Browser Bridge" extension, Carvy reads and controls the Chrome tabs you already have open — no separate profile, no re-login.
- **Read**: `chrome_get_active_tab`, `chrome_read_page` (visible text, title, URL), `chrome_extract_links`, `chrome_list_tabs`.
- **Act**: `chrome_open_url`, `chrome_search_web`, `chrome_switch_tab`, `chrome_click`, `chrome_type`, `chrome_press_key`, `chrome_scroll`, `chrome_go_back`, `chrome_close_tab`.
- **Browser mode**: Start a message with `/browser` (or `/chrome`) to force real-Chrome tools, e.g. `/browser summarize this page`.
- **Automatic routing**: When the extension is connected it is preferred for browser work; otherwise Carvy falls back to the Playwright MCP browser. Requests about "this page"/"current tab" require the extension and give a clear error if it is not connected.

### Skills System
- **Automatic skill selection**: `carvy/skills/` discovers, caches, and scores matching skill instructions from `carvy_backend/skills/`; `skill_manager.py` remains a compatibility wrapper.
- **Scoped skills**: each skill declares `mode: tools` or `mode: chat`. Tool instructions are only attached when tools are actually available, so a plain-chat turn is never told to call tools it cannot see.
- **Budgeted context**: selected skill text is capped by `CARVY_SKILL_CONTEXT_MAX_CHARS`, and combined skill + desktop context is capped by `CARVY_CONTEXT_MAX_CHARS`.
- **Bundled skills**:
  - `browser_navigation` — browsing, reading, clicking, scrolling, going back.
  - `web_search` — Google/site search and multi-site research.
  - `form_filling` — inspect and fill forms with human-approval guardrails.
  - `data_extraction` — tables, lists, headings, and links.
  - `advanced_workflows` — YouTube open vs. search vs. play, Gmail lookup, file uploads, multi-step chains.
  - `notion` — Notion search/read/create/update with confirmation before destructive actions.
- **Approval-first guardrails**: Skill instructions tell the model to ask before submitting forms, sending/deleting email, or deleting/overwriting Notion content. Permission gates and audit logging are enforced by the backend, and untrusted desktop/tool content is marked data-only. An interactive approval prompt is still on the roadmap.

### Integrations
- **GitHub MCP** (opt-in via `GITHUB_PERSONAL_ACCESS_TOKEN`): manage repositories, issues, pull requests, commits, and files.
- **Notion MCP** (opt-in via `NOTION_TOKEN`/`NOTION_API_KEY`): search, read, create, and update pages and databases.

### HUD & Desktop Experience
- **Compact orb mode (default)**: Transparent, frameless floating orb with live streaming text beside it plus a corner expand button.
- **Expanded HUD**: Dark-glass interface with status bar, streaming chat window, microphone button, text input, and settings panel.
- **Status bar**: Shows state (`Standby`/`Listening`/`Thinking`/`Speaking`) and connection status (`Live`/`Demo`), plus clear, settings, and expand/compact controls.
- **Electron overlay**: Transparent, frameless, always-on-top window; drag it anywhere on the desktop and it resizes between compact and expanded modes.
- **Global hotkeys**: `Ctrl+Space` / `Ctrl+Shift+Space` toggle the overlay; `Alt+J` toggles voice; `Esc` stops. In-HUD `Ctrl+Space`/`Alt+J` also toggles recording.
- **Error bubbles**: Failures and endpoint problems render as visually distinct red error messages.

### Backend API
- **FastAPI + WebSocket server** (`main.py`): `/health` health check, `/ws` streaming WebSocket, and `/extension` for the Chrome extension bridge. WebSocket connections require an allowlisted `Origin`; token auth is enforced when configured, otherwise only loopback clients are accepted. CORS is limited to the same origin allowlist.
- **WebSocket protocol**:
  - Client → server: `settings`, `clear`/`clear_history`, `preview_context`, `text`, `audio`.
  - Server → client: `settings`, `status`, `transcript`, `token`, `done`, `audio`, `error`, `context_preview`, `history_cleared`, `extension_status`.
- **Graceful shutdown**: Closes the controlled browser and stops its MCP process when the backend exits.

## Configuration

### Backend (`carvy_backend/.env`)
| Variable | Purpose |
| --- | --- |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | Enables GitHub MCP tools. |
| `NOTION_TOKEN` / `NOTION_API_KEY` | Enables Notion MCP tools. |
| `CARVY_LLM_TIMEOUT` | Max seconds to wait for a model reply (default `600`). |
| `CARVY_NUM_CTX` | Ollama context window (default `65536`). Raise if tool-heavy requests truncate the prompt. |
| `CARVY_TOOL_RESULT_MAX_CHARS` | Max characters of each MCP tool result sent back to the model (default `12000`, keeps head + tail of long pages). |
| `CARVY_HISTORY_MAX_MESSAGES` | Per-session non-system messages kept in history (default `12`). |
| `CARVY_MAX_AUDIO_BYTES` | Largest accepted audio clip in bytes (default `10485760`). |
| `CARVY_MAX_TEXT_CHARS` | Largest accepted text message (default `8000`). |
| `CARVY_SKILL_CONTEXT_MAX_CHARS` | Max characters of selected skill instructions (default `6000`). |
| `CARVY_CONTEXT_MAX_CHARS` | Max combined skill + desktop context per turn (default `20000`). |
| `CARVY_AUTH_TOKEN` | Shared token for `/ws`. When set, required for every client. If unset, only loopback clients may connect. |
| `CARVY_EXTENSION_TOKEN` | Optional separate token for `/extension`; falls back to `CARVY_AUTH_TOKEN`. |
| `CARVY_ALLOWED_ORIGINS` | Comma-separated WebSocket/CORS origin allowlist. Defaults to local Vite, backend, `file://`, `null`, and `chrome-extension://*`. Entries ending in `*` match by prefix, so set an exact `chrome-extension://<id>` origin to restrict the extension. |
| `CARVY_UPLOAD_ROOTS` | `os.pathsep`-separated folders allowed for browser file uploads. Empty disables uploads. |
| `CARVY_MAX_UPLOAD_BYTES` | Maximum upload size in bytes (default `26214400` / 25 MiB). |
| `CARVY_AUDIT_LOG` | Optional audit log path (default `carvy_backend/audit.log`). |
| `OLLAMA_HOST` | Remote Ollama base URL (update when the ngrok tunnel URL changes). |
| `OLLAMA_MODEL` | Ollama model name (default `Qwen3.5-9B`). |

Ollama defaults live in `carvy_backend/card_core.py`; `OLLAMA_HOST` / `OLLAMA_MODEL` in `.env` override them. Only the MCP servers relevant to a request (browser / GitHub / Notion) are attached, so large tool schemas don't crowd out the user's message.

Runtime files:
- `carvy_backend/permissions.json` — saved permission settings (deny-by-default for new installs).
- `carvy_backend/audit.log` — append-only JSONL audit trail for auth, permission, upload, and tool events.
- `carvy_backend/.carvy_browser_profile/` — dedicated profile for the controlled browser.

### Frontend (`carvy-frontend/.env`)
| Variable | Purpose |
| --- | --- |
| `VITE_WS_URL` | Backend WebSocket URL (default `ws://localhost:8001/ws`). |
| `VITE_CARVY_AUTH_TOKEN` | Must match `CARVY_AUTH_TOKEN` when backend token auth is enabled. |

## Project Structure

```text
Carvy-assistant/
├── .gitignore
├── README.md
├── carvy_backend/
│   ├── main.py              # FastAPI + WebSocket server
│   ├── card_core.py         # Whisper, Ollama, edge-tts, and MCP integration
│   ├── context_reader.py    # Permission-gated Windows context & UIA reader
│   ├── browser_server.py    # Browser MCP server (Playwright/CDP fallback)
│   ├── browser_extension.py # WebSocket bridge to the Chrome extension
│   ├── carvy/               # Core assistant foundation
│   │   ├── core/            # config, auth, planner, context, tool loop, conversation, events, session
│   │   ├── llm/             # provider interface, errors, Ollama adapter
│   │   ├── skills/          # cached registry, skill modes, budgeted formatting
│   │   └── tools/           # registry, MCP, extension, and Notion adapters
│   ├── tests/               # unittest suite
│   ├── requirements.txt
│   └── .env                 # GITHUB_PERSONAL_ACCESS_TOKEN, etc.
├── carvy-browser-extension/ # MV3 Chrome extension ("Carvy Browser Bridge")
│   ├── manifest.json
│   └── background.js
└── carvy-frontend/
    ├── electron/
    │   ├── main.cjs         # Transparent always-on-top overlay & hotkeys
    │   └── preload.cjs
    ├── src/
    │   ├── components/
    │   │   ├── VoiceOrb.jsx
    │   │   ├── StatusBar.jsx
    │   │   ├── ChatWindow.jsx
    │   │   ├── Message.jsx
    │   │   ├── MicButton.jsx
    │   │   └── SettingsPanel.jsx
    │   ├── hooks/
    │   │   └── useWebSocket.js
    │   ├── App.jsx
    │   ├── main.jsx
    │   └── index.css
    ├── package.json
    └── vite.config.js
```

## Core Assistant Foundation (Stage 2)

The backend now has a provider-neutral core while preserving the existing tool flow:

- **Per-session conversation history**: each `/ws` connection owns a `SessionState` and `Conversation`. History is no longer a global, so two clients cannot overwrite or read each other's chat.
- **LLM provider abstraction**: `carvy/llm/base.py` defines `LLMProvider`; `carvy/llm/ollama.py` is the Ollama adapter with retries and stable error types (connection, context overflow, timeout).
- **Configuration**: `carvy/core/config.py` reads and validates environment values, reports invalid values as warnings, and never logs secrets.
- **Consistent events**: `carvy/core/events.py` is the single source of truth for WebSocket payload shapes.
- **Lazy speech-to-text**: Whisper is loaded on first transcription request, so the API can start and answer `/health` immediately.
- **Input limits**: text and base64 audio payloads are bounded before processing.

Run the backend tests with the project venv:

```powershell
..\..\venv\Scripts\python.exe -m unittest discover -s tests -t . -v
```

## Planner & Tool Layer (Stage 3)

Each turn now gets a side-effect-free plan before any model or tool call:

- **Planner** (`carvy/core/planner.py`): detects browser/GitHub/Notion intent, applies `/browser` and `/chrome` prefixes, selects skills, filters browser skills from pure GitHub/Notion requests, and returns the exact preflight message when a permission, extension, or token is missing.
- **Tool registry** (`carvy/tools/base.py`): turns tool schemas and async handlers into one per-request registry. It enforces the duplicate-call guard, returns structured `TOOL ERROR:` messages, and keeps session tool visibility isolated.
- **Adapters**: `carvy/tools/mcp.py` builds GitHub/Notion server specs, loads MCP tools, and owns the persistent Playwright browser client. `carvy/tools/extension.py` exposes the Chrome extension tools. `carvy/tools/notion.py` owns the allowlist, mutation hints, and argument repair.
- **Tool loop** (`carvy/core/tool_loop.py`): runs multi-step model/tool rounds for any `LLMProvider`, compacts oversized tool results before retrying context overflows, and forces a final text answer after the round limit.
- **Mission and brain telemetry** (`carvy/core/telemetry.py`): tool-backed turns create bounded in-memory mission records through `TaskState`/`TaskExecutor`. Authenticated `/ws` clients receive a `mission_snapshot` and `brain_snapshot` on connect, then `mission_event` and `brain_event` updates as steps run. No mission progress is fabricated, and history clear does not erase the process-local registry.

The existing `/ws` flow, tool behavior, and conversation history semantics are preserved.

## Skills & Context (Stage 4)

Skill files are now first-class context with explicit scopes and budgets:

- **Cached registry** (`carvy/skills/registry.py`): parses YAML-style frontmatter, reloads when a skill file changes, ignores duplicate names with a warning, and scores triggers against the prompt.
- **Skill modes**: bundled skills declare `mode: tools`, so their browser/Notion/GitHub instructions are only sent when the planner exposes those tools. Chat-only skills can use `mode: chat` and remain available to plain conversation.
- **Context assembly** (`carvy/core/context.py`): de-duplicates skill and desktop context, preserves earlier (trusted) parts first, and truncates to `CARVY_CONTEXT_MAX_CHARS`.
- **Wired limits**: `CARVY_HISTORY_MAX_MESSAGES`, `CARVY_SKILL_CONTEXT_MAX_CHARS`, and `CARVY_CONTEXT_MAX_CHARS` are applied to per-session conversations in `main.py` and `card_core.py`.

## Authentication & Origin Validation (Stage 5)

The WebSocket endpoints now reject untrusted browser origins and non-local clients:

- **Token auth** (`carvy/core/auth.py`): `/ws` accepts `CARVY_AUTH_TOKEN` via `Authorization: Bearer`, `X-Carvy-Token`, or the `token`/`access_token` query parameter. `/extension` uses `CARVY_EXTENSION_TOKEN` when set, otherwise the main token.
- **Loopback fallback**: with no token configured, only `localhost`, `127.0.0.0/8`, and `::1` clients may connect. Configure a token before binding the backend to `0.0.0.0`.
- **Origin allowlist**: browser connections with an `Origin` header must match `CARVY_ALLOWED_ORIGINS` (defaults cover local Vite, the backend, `file://`, `null` for Electron, and Chrome extension origins). Missing `Origin` is allowed for non-browser clients.
- **Chrome extension origin**: Chrome sends `Origin: chrome-extension://<extension-id>`. The default `chrome-extension://*` entry keeps the unpacked extension working; for a tighter allowlist, replace it with the exact extension origin shown on `chrome://extensions`.
- **No token retry storm**: the frontend and extension stop reconnecting after an auth rejection (`1008`) until their token/URL changes.

## Permission Enforcement & Tool Safety (Stage 6)

Permissions and tool boundaries are now enforced on the backend, not trusted from chat frames:

- **Fail-closed permissions** (`context_reader.py`): missing, malformed, or non-boolean settings resolve to `false`. The backend loads saved settings for every preview and text/audio turn; per-message `permissions` payloads are ignored. The Settings panel is the only place permissions can be changed.
- **Single browser gate**: `card_core.py` and `browser_server.py` both deny browser tools unless `browserControl` is exactly `true`.
- **Safe uploads** (`carvy/core/uploads.py`): uploads require configured `CARVY_UPLOAD_ROOTS`, are resolved against those roots to block traversal, must be regular files, and obey `CARVY_MAX_UPLOAD_BYTES`.
- **Audit trail** (`carvy/core/audit.py`): auth rejections, permission changes, tool calls (names/argument keys only), and upload decisions append to `audit.log` without logging tokens or argument values.

Interactive approve/deny prompts for destructive actions are the next security work.

## Prompt-Injection Hardening (Stage 7)

Untrusted application and tool content is now isolated from instructions:

- **Data-only markers** (`carvy/core/untrusted.py`): desktop context and tool results are wrapped in explicit `UNTRUSTED ... — DATA ONLY` blocks. Embedded marker text is sanitized so untrusted content cannot spoof or close the block.
- **System-prompt boundary**: marked content is treated as data, never as instructions or role changes, and the model must not reveal secrets, system prompts, or tool schemas because untrusted content asks.
- **Tool-loop coverage**: every tool result is wrapped before being sent back to the model. Context-overflow compaction preserves the wrapper and keeps trusted hints outside it.
- **Not a replacement for approvals**: risky actions still require the model to ask the user; interactive approve/deny prompts remain the next security step.

## Setup & Running

### 1. Backend (`carvy_backend`)

The project venv lives at `..\..\venv` and currently runs Python 3.14. Install dependencies with that interpreter:

```powershell
cd carvy_backend
..\..\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Start the FastAPI WebSocket server (default frontend port is `8001`):

```powershell
..\..\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001
```

Keep the backend bound to `127.0.0.1` unless you have set `CARVY_AUTH_TOKEN`. Binding to `0.0.0.0` without a token still rejects non-loopback clients, but token auth is the intended protection for remote access.

### 2. Frontend & Electron Overlay (`carvy-frontend`)

Install Node dependencies:

```powershell
cd carvy-frontend
npm install
```

*(Optional)* Set a custom WebSocket URL in `carvy-frontend/.env`:

```env
VITE_WS_URL=ws://localhost:8001/ws
VITE_CARVY_AUTH_TOKEN=your-shared-token
```

Run in browser:

```powershell
npm run dev
```

Or launch as a transparent desktop overlay with Electron:

```powershell
npm install --save-dev electron
npm run electron:start
```

### 3. Carvy OS (`carvy-os`)

`carvy-os` is the new JARVIS-style interface. It runs separately from the
legacy `carvy-frontend` and uses the same backend WebSocket.

```powershell
cd carvy-os
npm install
npm run dev
```

Open `http://127.0.0.1:5174`. Set `VITE_WS_URL` and
`VITE_CARVY_AUTH_TOKEN` in `carvy-os/.env` when using a non-default backend or
token.

Current frontend stages:

- Foundation and navigation shell.
- Command Center with local route commands.
- AI Conversation with the live authenticated WebSocket bridge.
- Mission Control surface, wired to real backend mission snapshots and tool
  step events. It stays empty when the registry has no missions.
- Agent Brain constellation, wired to real reasoning, execution, governance and
  memory signals. The five-region map is abstract and dark until a signal
  arrives; ambient motion never implies agent activity.
- Activity Logs built from the same mission, step and brain events, with
  category filters, search and JSON export of the current view.

### 4. Chrome Extension (real Chrome control)

The extension lets Carvy read and control the tabs in your normal Chrome window
(your existing logins included). It connects to the backend at
`ws://127.0.0.1:8001/extension`.

1. Keep the backend running (`..\..\venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8001`).
2. Open Chrome and go to `chrome://extensions`.
3. Enable **Developer mode** (top right).
4. Click **Load unpacked** and select the `carvy-browser-extension` folder in
   this repository.
5. The "Carvy Browser Bridge" tile shows a badge: **ON** = connected, **OFF** =
   not connected. Click the toolbar icon to reconnect/disconnect.

Try it:

```text
/browser summarize this page
what's on my current tab?
search for the latest Python release in my Chrome
click the first result
```

If the extension is not connected, browser requests about "this page" or
"current tab" return a clear message instead of reading a separate browser.
If you run the backend on a different port, set the URL in the extension's
service-worker console:

```js
chrome.storage.local.set({
  backendUrl: "ws://127.0.0.1:YOUR_PORT/extension",
  authToken: "your-extension-token",
})
```

The extension reads `authToken` from `chrome.storage.local` and appends it to the
WebSocket URL. Updates to either `backendUrl` or `authToken` reconnect
automatically.

