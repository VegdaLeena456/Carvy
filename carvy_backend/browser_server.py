import asyncio
import ipaddress
import json
import os
import socket
import subprocess
import time
from urllib.parse import quote_plus, urlparse
from urllib.request import urlopen

from mcp.server import MCPServer
from playwright.async_api import async_playwright

from carvy.core.audit import record as audit_record
from carvy.core.config import get_settings
from carvy.core.uploads import resolve_upload_path

mcp = MCPServer("Browser Tools")

CDP_PORT_START = 9222
CDP_PORT_END = 9232
PERMISSIONS_FILE = os.path.join(os.path.dirname(__file__), "permissions.json")
PROFILE_DIR = os.path.join(os.path.dirname(__file__), ".carvy_browser_profile")

BROWSER_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


_last_active_url: str | None = None


def _is_blank_url(url: str | None) -> bool:
    """True when a tab is an untouched new-tab/blank page we can safely reuse."""
    if not url:
        return True
    return url.startswith(
        (
            "about:blank",
            "chrome://newtab",
            "chrome://new-tab-page",
            "chrome-search://",
            "edge://newtab",
            "edge://new-tab-page",
            "brave://newtab",
            "brave://new-tab-page",
        )
    )


def _is_browser_control_permitted() -> bool:
    if not os.path.exists(PERMISSIONS_FILE):
        return False
    try:
        with open(PERMISSIONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("browserControl") is True
    except Exception:
        return False


def _is_cdp_up(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.6) as resp:
            if resp.status != 200:
                return False
            info = json.loads(resp.read().decode("utf-8", errors="replace"))
            return "webSocketDebuggerUrl" in info or "Browser" in info
    except Exception:
        return False


def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _find_existing_cdp_port() -> int | None:
    for port in range(CDP_PORT_START, CDP_PORT_END + 1):
        if _is_cdp_up(port):
            return port
    return None


def _pick_free_port() -> int:
    for port in range(CDP_PORT_START, CDP_PORT_END + 1):
        if _is_port_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _ensure_browser_running() -> str:
    existing = _find_existing_cdp_port()
    if existing is not None:
        return f"http://127.0.0.1:{existing}"

    exe = next((p for p in BROWSER_PATHS if os.path.exists(p)), None)
    if not exe:
        raise RuntimeError("Neither Google Chrome nor Microsoft Edge was found.")

    port = _pick_free_port()
    os.makedirs(PROFILE_DIR, exist_ok=True)
    popen_kwargs: dict = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        )

    subprocess.Popen(
        [
            exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        **popen_kwargs,
    )

    for _ in range(30):
        if _is_cdp_up(port):
            return f"http://127.0.0.1:{port}"
        time.sleep(0.2)
    raise RuntimeError("Timed out waiting for browser remote debugging port.")


async def _pick_active_page(pages):
    """Return the tab that is actually in the foreground.

    Playwright's ``ctx.pages`` order is not guaranteed to follow the most
    recently opened/focused tab, so relying on ``pages[-1]`` can return a
    stale tab (e.g. chrome://new-tab-page/). We prefer the tab the browser
    reports as visible, then fall back to the URL we last acted on.
    """
    visible: list = []
    for page in pages:
        try:
            if await page.evaluate("document.visibilityState") == "visible":
                visible.append(page)
        except Exception:
            continue

    if _last_active_url:
        for page in visible:
            try:
                if page.url == _last_active_url:
                    return page
            except Exception:
                continue
    if visible:
        return visible[-1]

    if _last_active_url:
        for page in reversed(pages):
            try:
                if page.url == _last_active_url:
                    return page
            except Exception:
                continue
    return pages[-1]


def _remember_page(page) -> None:
    """Track the page a tool worked with so later calls target the same tab."""
    global _last_active_url
    try:
        if page is not None and not _is_blank_url(page.url):
            _last_active_url = page.url
    except Exception:
        pass


async def _get_active_page(pw, new_tab: bool = False):
    cdp_url = _ensure_browser_running()
    browser = await pw.chromium.connect_over_cdp(cdp_url)
    contexts = browser.contexts
    if not contexts:
        ctx = await browser.new_context(no_viewport=True)
        page = await ctx.new_page()
        _remember_page(page)
        return browser, page
    ctx = contexts[0]
    pages = ctx.pages
    if not pages:
        page = await ctx.new_page()
        _remember_page(page)
        return browser, page

    active = await _pick_active_page(pages)
    if new_tab and not _is_blank_url(active.url):
        page = await ctx.new_page()
        await page.bring_to_front()
        _remember_page(page)
        return browser, page

    await active.bring_to_front()
    _remember_page(active)
    return browser, active


@mcp.tool()
async def open_search(query: str) -> str:
    """Search Google for the given query in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    search_url = f"https://www.google.com/search?q={quote_plus(query)}"
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=True)
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)
        title = await page.title()
        return f"Searched Google for '{query}'. Page title: {title} ({page.url})"


_BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain"}
_DISALLOWED_SCHEMES = (
    "javascript:",
    "data:",
    "vbscript:",
    "file:",
    "about:",
    "chrome:",
    "edge:",
    "brave:",
)


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_multicast
        or ip.is_reserved
    )


def validate_navigation_url(
    url: str, *, allow_local: bool | None = None
) -> tuple[bool, str]:
    """Validate and normalize a URL for browser navigation, blocking SSRF targets."""
    raw = (url or "").strip()
    if not raw:
        return False, "No URL was provided."

    lowered = raw.lower()
    if "://" in raw:
        scheme = raw.split("://", 1)[0].lower()
        if scheme not in {"http", "https"}:
            return False, f"URL scheme '{scheme}' is not allowed; use http or https."
        normalized = raw
    elif lowered.startswith(_DISALLOWED_SCHEMES):
        scheme = lowered.split(":", 1)[0]
        return False, f"URL scheme '{scheme}' is not allowed; use http or https."
    else:
        normalized = "https://" + raw

    parsed = urlparse(normalized)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return False, "Invalid URL."

    if allow_local is None:
        allow_local = os.getenv("CARVY_ALLOW_LOCAL_URLS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    if allow_local:
        return True, normalized

    hostname = parsed.hostname.strip().rstrip(".").lower()
    if (
        hostname in _BLOCKED_HOSTNAMES
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
    ):
        return False, f"Local or internal host '{hostname}' is blocked."

    ip_candidate = hostname.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(ip_candidate)
    except ValueError:
        ip = None

    if ip is not None:
        if _is_disallowed_ip(ip):
            return False, f"Private, loopback, or link-local IP '{hostname}' is blocked."
        return True, normalized

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return True, normalized

    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if _is_disallowed_ip(resolved_ip):
            return (
                False,
                f"Host '{hostname}' resolves to blocked internal IP '{addr}'.",
            )

    return True, normalized


@mcp.tool()
async def open_website(url: str) -> str:
    """Open a website URL in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    ok, result = validate_navigation_url(url)
    if not ok:
        audit_record("url_blocked", reason=result)
        return f"URL blocked: {result}"
    url = result

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=True)
        await page.goto(url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)
        title = await page.title()
        return f"Opened {page.url} — Title: {title}"


@mcp.tool()
async def close_browser() -> str:
    """Close the controlled Chrome or Edge browser only when explicitly requested."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    return await _close_controlled_browser()


async def _close_controlled_browser() -> str:
    port = _find_existing_cdp_port()
    if port is None:
        return "No controlled browser is currently open."

    async with async_playwright() as pw:
        browser = await pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        await browser.close()
    return "Closed the controlled browser."


@mcp.tool()
async def shutdown_browser() -> str:
    """Internal cleanup used when Carvy shuts down."""
    return await _close_controlled_browser()


@mcp.tool()
async def youtube_search_and_play(query: str, play_first: bool = False) -> str:
    """Search YouTube for a query. Only set play_first=True when the user explicitly asks to play or watch a video."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw, new_tab=True)
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.bring_to_front()
        _remember_page(page)

        try:
            await page.wait_for_selector("ytd-video-renderer a#video-title", timeout=8000)
        except Exception:
            return f"Opened YouTube search for '{query}', but no video results loaded yet."

        first_video = page.locator("ytd-video-renderer a#video-title").first
        video_title = (await first_video.inner_text()).strip()

        if play_first:
            await first_video.click()
            await asyncio.sleep(1.5)
            _remember_page(page)
            return f"Searched YouTube for '{query}' and opened video: {video_title} ({page.url})"

        return f"Searched YouTube for '{query}'. Top video: {video_title}"


@mcp.tool()
async def click_element(target: str) -> str:
    """Click a button, link, or element on the current page by visible text or CSS selector."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.bring_to_front()

        # Try exact/partial text first, then CSS selector
        try:
            loc = page.get_by_text(target, exact=False).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click(timeout=5000)
                await asyncio.sleep(0.8)
                _remember_page(page)
                return f"Clicked element matching text '{target}'. Current URL: {page.url}"
        except Exception:
            pass

        try:
            loc = page.locator(target).first
            await loc.click(timeout=5000)
            await asyncio.sleep(0.8)
            _remember_page(page)
            return f"Clicked selector '{target}'. Current URL: {page.url}"
        except Exception as e:
            return f"Could not click '{target}': {e}"


@mcp.tool()
async def type_text(selector: str, text: str, press_enter: bool = True) -> str:
    """Type text into an input/search box (by CSS selector or placeholder/label) on the current page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.bring_to_front()

        locator = None
        for candidate in (
            page.locator(selector).first,
            page.get_by_placeholder(selector, exact=False).first,
            page.get_by_label(selector, exact=False).first,
            page.locator("input[type='search'], input[name='search_query'], input[name='q'], textarea").first,
        ):
            try:
                if await candidate.count() > 0 and await candidate.is_visible():
                    locator = candidate
                    break
            except Exception:
                continue

        if locator is None:
            return f"Could not find input matching '{selector}' on {page.url}"

        await locator.click(timeout=4000)
        await locator.fill(text)
        if press_enter:
            await locator.press("Enter")
            await asyncio.sleep(1.0)
        _remember_page(page)
        return f"Typed '{text}' into '{selector}'. Current URL: {page.url}"


@mcp.tool()
async def scroll_page(direction: str = "down", amount: int = 600) -> str:
    """Scroll the current browser page up or down."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    delta = -abs(amount) if direction.lower() == "up" else abs(amount)
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.mouse.wheel(0, delta)
        return f"Scrolled {direction} by {abs(delta)}px on {page.url}"


@mcp.tool()
async def go_back() -> str:
    """Navigate back to the previous page in the controlled browser."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.go_back(wait_until="domcontentloaded")
        _remember_page(page)
        return f"Navigated back to {page.url} — Title: {await page.title()}"


@mcp.tool()
async def press_key(key: str = "Enter") -> str:
    """Press a keyboard key (e.g. Enter, Escape, Tab, PageDown) on the active browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        await page.keyboard.press(key)
        await asyncio.sleep(0.5)
        return f"Pressed '{key}' on {page.url}"


@mcp.tool()
async def read_page_content(max_chars: int = 4500) -> str:
    """Read the current browser page URL, title, visible text, and top interactive links/buttons."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        title = await page.title()
        data = await page.evaluate(
            """(limit) => {
                const text = (document.body ? document.body.innerText : '').slice(0, limit);
                const links = [];
                const seen = new Set();
                for (const el of document.querySelectorAll('a[href], button')) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                    const href = el.tagName === 'A' ? el.href : '';
                    if (!label || label.length > 100) continue;
                    const key = label + '|' + href;
                    if (seen.has(key)) continue;
                    seen.add(key);
                    links.push(href ? `- ${label} -> ${href}` : `- [Button] ${label}`);
                    if (links.length >= 25) break;
                }
                return { text, links: links.join('\\n') };
            }""",
            max_chars,
        )
        return (
            f"URL: {page.url}\n"
            f"Title: {title}\n\n"
            f"Visible Text:\n{data['text'].strip()}\n\n"
            f"Interactive Links & Buttons:\n{data['links']}"
        )


@mcp.tool()
async def inspect_form_fields() -> str:
    """List all visible form fields (inputs, textareas, selects, and submit buttons) on the current page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        fields = await page.evaluate(
            """() => {
                const items = [];
                const els = document.querySelectorAll('input, textarea, select, button[type="submit"], button');
                for (const el of els) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) continue;
                    const tag = el.tagName.toLowerCase();
                    const type = el.getAttribute('type') || (tag === 'textarea' ? 'textarea' : tag);
                    const name = el.getAttribute('name') || '';
                    const id = el.getAttribute('id') || '';
                    const placeholder = el.getAttribute('placeholder') || '';
                    const aria = el.getAttribute('aria-label') || '';
                    let labelText = '';
                    if (id) {
                        const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                        if (lbl) labelText = lbl.innerText.trim();
                    }
                    const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (tag === 'button' && !text && !aria) continue;
                    items.push({
                        tag,
                        type,
                        label: labelText || aria || placeholder || text || name || id || '(unlabeled)',
                        selector: id ? `#${id}` : (name ? `${tag}[name="${name}"]` : ''),
                    });
                    if (items.length >= 40) break;
                }
                return items;
            }"""
        )
        if not fields:
            return f"No visible form fields found on {page.url}"
        lines = [f"Form fields on {page.url}:"]
        for f in fields:
            sel = f" (selector: {f['selector']})" if f["selector"] else ""
            lines.append(f"- [{f['type']}] {f['label']}{sel}")
        return "\n".join(lines)


@mcp.tool()
async def extract_structured_data(kind: str = "all") -> str:
    """Extract structured data (headings, tables, lists, or links) from the current browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    kind_l = (kind or "all").lower()
    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        result = await page.evaluate(
            """(mode) => {
                const out = {};
                if (mode === 'all' || mode === 'headings') {
                    out.headings = Array.from(document.querySelectorAll('h1, h2, h3'))
                        .map(h => h.innerText.replace(/\\s+/g, ' ').trim())
                        .filter(Boolean)
                        .slice(0, 20);
                }
                if (mode === 'all' || mode === 'tables') {
                    out.tables = Array.from(document.querySelectorAll('table')).slice(0, 3).map(tbl =>
                        Array.from(tbl.querySelectorAll('tr')).slice(0, 15).map(tr =>
                            Array.from(tr.querySelectorAll('th, td')).map(td => td.innerText.replace(/\\s+/g, ' ').trim())
                        )
                    );
                }
                if (mode === 'all' || mode === 'lists') {
                    out.lists = Array.from(document.querySelectorAll('ul, ol')).slice(0, 5).map(lst =>
                        Array.from(lst.querySelectorAll('li')).slice(0, 10).map(li => li.innerText.replace(/\\s+/g, ' ').trim()).filter(Boolean)
                    ).filter(l => l.length > 0);
                }
                if (mode === 'all' || mode === 'links') {
                    const seen = new Set();
                    out.links = [];
                    for (const el of document.querySelectorAll('a[href]')) {
                        const rect = el.getBoundingClientRect();
                        if (rect.width === 0 || rect.height === 0) continue;
                        const label = (el.innerText || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                        const href = el.href;
                        if (!label || label.length > 100 || !href || seen.has(href)) continue;
                        seen.add(href);
                        out.links.push(`${label} -> ${href}`);
                        if (out.links.length >= 30) break;
                    }
                }
                return out;
            }""",
            kind_l,
        )
        return f"Structured data from {page.url}:\n{json.dumps(result, indent=2, ensure_ascii=False)[:4500]}"


@mcp.tool()
async def upload_file(selector: str, file_path: str) -> str:
    """Upload a local file to a file input element on the current browser page."""
    if not _is_browser_control_permitted():
        return "Browser control is disabled in Carvy Settings. Enable 'Browser Control & Automation' first."

    settings = get_settings()
    decision = resolve_upload_path(
        file_path, settings.upload_roots, settings.max_upload_bytes
    )
    if not decision.allowed:
        audit_record("upload_denied", reason=decision.reason)
        return f"Upload blocked: {decision.reason}"

    async with async_playwright() as pw:
        browser, page = await _get_active_page(pw)
        locator = page.locator(selector).first
        await locator.set_input_files(str(decision.path), timeout=5000)
        audit_record(
            "upload_allowed",
            file=decision.path.name,
            size=decision.size,
        )
        return (
            f"Uploaded '{decision.path.name}' to '{selector}' on {page.url}"
        )


if __name__ == "__main__":
    mcp.run()
