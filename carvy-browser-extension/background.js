const DEFAULT_BACKEND = "ws://127.0.0.1:8001/extension";
const KEEPALIVE_ALARM = "carvy-keepalive";

let BACKEND_URL = DEFAULT_BACKEND;
let AUTH_TOKEN = "";
let ws = null;
let reconnectDelay = 1000;
let reconnectTimer = null;
let pingTimer = null;
let manualClose = false;

function setBadge(on) {
  try {
    chrome.action.setBadgeText({ text: on ? "ON" : "OFF" });
    chrome.action.setBadgeBackgroundColor({ color: on ? "#1a7f37" : "#b42318" });
  } catch (e) {
    /* action may be unavailable in some contexts */
  }
}

function send(payload) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
  }
}

function startPing() {
  stopPing();
  pingTimer = setInterval(() => send({ id: "ping", action: "ping", params: {} }), 20000);
}

function stopPing() {
  if (pingTimer) clearInterval(pingTimer);
  pingTimer = null;
}

function scheduleReconnect() {
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(connect, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, 15000);
}

function focusWindow(windowId) {
  if (windowId === undefined || windowId === null) return Promise.resolve();
  return chrome.windows.update(windowId, { focused: true }).catch(() => {});
}

function waitForLoad(tabId, timeoutMs = 10000) {
  return new Promise((resolve) => {
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      try {
        chrome.tabs.onUpdated.removeListener(listener);
      } catch (e) {
        /* ignore */
      }
      resolve();
    };
    const listener = (id, info) => {
      if (id === tabId && info && info.status === "complete") finish();
    };
    chrome.tabs.onUpdated.addListener(listener);
    setTimeout(finish, timeoutMs);
    chrome.tabs
      .get(tabId)
      .then((tab) => {
        if (tab && tab.status === "complete") finish();
      })
      .catch(() => {});
  });
}

function tabInfo(tab) {
  return {
    id: tab.id,
    windowId: tab.windowId,
    title: tab.title || "",
    url: tab.url || "",
    active: !!tab.active,
  };
}

async function activeTab() {
  let tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  let tab = tabs && tabs[0];
  if (!tab) {
    tabs = await chrome.tabs.query({ active: true });
    tab = tabs && tabs[0];
  }
  if (!tab || tab.id === undefined) throw new Error("No active Chrome tab found.");
  return tab;
}

async function runInTab(tabId, func, args) {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      func,
      args: args || [],
    });
    const first = results && results[0];
    return first ? first.result : null;
  } catch (e) {
    throw new Error(
      "Can't access this page (" +
        (e && e.message ? e.message : e) +
        "). Chrome blocks extensions on chrome:// pages and the Web Store."
    );
  }
}

async function ping() {
  return { pong: true, at: Date.now() };
}

async function getActiveTab() {
  return tabInfo(await activeTab());
}

async function listTabs() {
  const tabs = await chrome.tabs.query({});
  return tabs.map(tabInfo);
}

async function switchTab({ tab_id }) {
  const id = Number(tab_id);
  if (!Number.isFinite(id)) throw new Error("tab_id is required.");
  const tab = await chrome.tabs.update(id, { active: true });
  if (tab) await focusWindow(tab.windowId);
  return tabInfo(tab);
}

function isBlockedHost(hostname) {
  const raw = String(hostname || "").trim().toLowerCase().replace(/^\[|\]$/g, "");
  if (!raw) return true;
  if (raw === "localhost" || raw.endsWith(".localhost")) return true;
  if (raw === "::1" || raw === "::" || raw === "0:0:0:0:0:0:0:1" || raw === "0:0:0:0:0:0:0:0") {
    return true;
  }
  if (raw.startsWith("fe80:") || raw.startsWith("fc") || raw.startsWith("fd")) return true;

  const ipv4Match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(raw);
  if (ipv4Match) {
    const a = Number(ipv4Match[1]);
    const b = Number(ipv4Match[2]);
    const c = Number(ipv4Match[3]);
    const d = Number(ipv4Match[4]);
    if (a > 255 || b > 255 || c > 255 || d > 255) return true;
    if (a === 127 || a === 0 || a === 10) return true;
    if (a === 169 && b === 254) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    if (a === 192 && b === 168) return true;
  }
  return false;
}

function validatePublicHttpUrl(rawUrl) {
  let target = String(rawUrl || "").trim();
  if (!target) throw new Error("A url is required.");
  if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target)) target = "https://" + target;
  let parsed;
  try {
    parsed = new URL(target);
  } catch (e) {
    throw new Error("Invalid URL.");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("Only http:// and https:// URLs are allowed.");
  }
  if (isBlockedHost(parsed.hostname)) {
    throw new Error("Blocked private, loopback, or link-local URL.");
  }
  return parsed.toString();
}

async function openUrl({ url, new_tab }) {
  if (!url) throw new Error("A url is required.");
  const target = validatePublicHttpUrl(url);
  if (new_tab === false) {
    const tab = await activeTab();
    const updated = await chrome.tabs.update(tab.id, { url: target, active: true });
    await waitForLoad(tab.id);
    const fresh = await chrome.tabs.get(tab.id).catch(() => null);
    return tabInfo(fresh || updated);
  }
  const created = await chrome.tabs.create({ url: target, active: true });
  await focusWindow(created.windowId);
  await waitForLoad(created.id);
  const fresh = await chrome.tabs.get(created.id).catch(() => null);
  return tabInfo(fresh || created);
}

async function searchWeb({ query, new_tab }) {
  if (!query) throw new Error("A search query is required.");
  return openUrl({
    url: "https://www.google.com/search?q=" + encodeURIComponent(query),
    new_tab,
  });
}

async function readPage({ max_chars }) {
  const tab = await activeTab();
  const limit = Math.max(500, Math.min(Number(max_chars) || 12000, 40000));
  const data = await runInTab(tab.id, () => {
    const body = document.body;
    return {
      url: location.href,
      title: document.title,
      text: body ? body.innerText || body.textContent || "" : "",
    };
  });
  const text = (data && data.text) || "";
  return {
    url: (data && data.url) || tab.url,
    title: (data && data.title) || tab.title,
    text: text.slice(0, limit),
    length: text.length,
    truncated: text.length > limit,
  };
}

async function extractLinks({ limit }) {
  const tab = await activeTab();
  const max = Math.max(1, Math.min(Number(limit) || 30, 100));
  const links = await runInTab(
    tab.id,
    (cap) => {
      const out = [];
      const seen = new Set();
      for (const a of document.querySelectorAll("a[href]")) {
        const href = a.href;
        if (!href || seen.has(href)) continue;
        const text = (a.innerText || a.textContent || "").replace(/\s+/g, " ").trim();
        if (!text) continue;
        const rect = a.getBoundingClientRect();
        const style = getComputedStyle(a);
        if (rect.width === 0 && rect.height === 0) continue;
        if (style.visibility === "hidden" || style.display === "none") continue;
        seen.add(href);
        out.push({ text: text.slice(0, 140), href });
        if (out.length >= cap) break;
      }
      return out;
    },
    [max]
  );
  return { url: tab.url, count: (links || []).length, links: links || [] };
}

async function clickElement({ selector, text, index }) {
  const tab = await activeTab();
  const result = await runInTab(
    tab.id,
    (selector, text, index) => {
      const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return (
          (r.width > 0 || r.height > 0) &&
          s.visibility !== "hidden" &&
          s.display !== "none"
        );
      };
      let matches = [];
      if (selector) {
        try {
          const el = document.querySelector(selector);
          if (el) matches = [el];
        } catch (e) {
          /* invalid selector */
        }
      }
      if (!matches.length && text) {
        const target = norm(text);
        const candidates = Array.from(
          document.querySelectorAll(
            'a, button, [role="button"], input[type="submit"], input[type="button"], summary, label, [onclick]'
          )
        ).filter(visible);
        matches = candidates.filter(
          (el) =>
            norm(
              el.innerText ||
                el.value ||
                el.getAttribute("aria-label") ||
                el.getAttribute("title")
            ) === target
        );
        if (!matches.length) {
          matches = candidates.filter((el) =>
            norm(el.innerText || el.value || "").includes(target)
          );
        }
      }
      if (!matches.length) return { clicked: false, error: "No matching element found." };
      const el = matches[Math.min(Math.max(index | 0, 0), matches.length - 1)];
      el.scrollIntoView({ block: "center", inline: "center" });
      try {
        el.focus();
      } catch (e) {
        /* ignore */
      }
      el.click();
      return {
        clicked: true,
        tag: el.tagName,
        text: (el.innerText || el.value || "").replace(/\s+/g, " ").trim().slice(0, 140),
        href: el.href || null,
        matches: matches.length,
      };
    },
    [selector || "", text || "", Number(index) || 0]
  );
  return { url: tab.url, ...(result || { clicked: false, error: "No result." }) };
}

async function typeInto({ selector, text, submit, clear }) {
  const tab = await activeTab();
  const value = String(text === undefined || text === null ? "" : text);
  const result = await runInTab(
    tab.id,
    (selector, value, submit, clear) => {
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return (
          (r.width > 0 || r.height > 0) &&
          s.visibility !== "hidden" &&
          s.display !== "none"
        );
      };
      let el = null;
      if (selector) {
        try {
          el = document.querySelector(selector);
        } catch (e) {
          /* invalid selector */
        }
      }
      if (!el) {
        const candidates = Array.from(
          document.querySelectorAll(
            'input:not([type="hidden"]), textarea, [contenteditable="true"], [contenteditable=""]'
          )
        ).filter(visible);
        el = candidates[0] || null;
      }
      if (!el) return { typed: false, error: "No input field found." };
      el.scrollIntoView({ block: "center" });
      try {
        el.focus();
      } catch (e) {
        /* ignore */
      }
      if (el.isContentEditable) {
        if (clear) el.textContent = "";
        el.textContent = (el.textContent || "") + value;
        el.dispatchEvent(
          new InputEvent("input", { bubbles: true, inputType: "insertText", data: value })
        );
      } else {
        const proto =
          el instanceof HTMLTextAreaElement
            ? HTMLTextAreaElement.prototype
            : HTMLInputElement.prototype;
        const desc = Object.getOwnPropertyDescriptor(proto, "value");
        const next = clear ? value : (el.value || "") + value;
        if (desc && desc.set) desc.set.call(el, next);
        else el.value = next;
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
      }
      let submitted = false;
      if (submit) {
        const form = el.closest ? el.closest("form") : null;
        if (form && typeof form.requestSubmit === "function") {
          form.requestSubmit();
        } else {
          for (const type of ["keydown", "keypress", "keyup"]) {
            el.dispatchEvent(
              new KeyboardEvent(type, {
                key: "Enter",
                code: "Enter",
                keyCode: 13,
                which: 13,
                bubbles: true,
                cancelable: true,
              })
            );
          }
        }
        submitted = true;
      }
      return { typed: true, submitted, tag: el.tagName, valueLength: value.length };
    },
    [selector || "", value, !!submit, clear !== false]
  );
  return { url: tab.url, ...(result || { typed: false, error: "No result." }) };
}

async function pressKey({ key }) {
  const tab = await activeTab();
  const result = await runInTab(
    tab.id,
    (key) => {
      const codes = {
        Enter: 13,
        Escape: 27,
        Tab: 9,
        Backspace: 8,
        " ": 32,
        ArrowUp: 38,
        ArrowDown: 40,
        ArrowLeft: 37,
        ArrowRight: 39,
        PageUp: 33,
        PageDown: 34,
        Home: 36,
        End: 35,
      };
      const el = document.activeElement || document.body;
      for (const type of ["keydown", "keypress", "keyup"]) {
        el.dispatchEvent(
          new KeyboardEvent(type, {
            key,
            code: key,
            keyCode: codes[key] || 0,
            which: codes[key] || 0,
            bubbles: true,
            cancelable: true,
          })
        );
      }
      if (key === "Enter" && el.closest) {
        const form = el.closest("form");
        if (form && typeof form.requestSubmit === "function") form.requestSubmit();
      }
      return { pressed: key };
    },
    [String(key || "")]
  );
  return { url: tab.url, ...(result || { pressed: key }) };
}

async function scrollPage({ direction, amount }) {
  const tab = await activeTab();
  const dir = String(direction || "down").toLowerCase();
  const screens = Math.max(1, Math.min(Number(amount) || 1, 10));
  const result = await runInTab(
    tab.id,
    (dir, screens) => {
      const step = Math.max(
        200,
        Math.round((window.innerHeight || 800) * 0.85 * screens)
      );
      if (dir === "top") window.scrollTo({ top: 0, behavior: "smooth" });
      else if (dir === "bottom")
        window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" });
      else window.scrollBy({ top: dir === "up" ? -step : step, behavior: "smooth" });
      return {
        direction: dir,
        scrollY: Math.round(window.scrollY),
        scrollHeight: document.documentElement.scrollHeight,
      };
    },
    [dir, screens]
  );
  return { url: tab.url, ...(result || { direction: dir }) };
}

async function goBack() {
  const tab = await activeTab();
  const result = await runInTab(tab.id, () => {
    history.back();
    return { ok: true };
  });
  return { url: tab.url, ...(result || { ok: true }) };
}

async function closeTab({ tab_id }) {
  let id = Number(tab_id);
  if (!Number.isFinite(id)) {
    const tab = await activeTab();
    id = tab.id;
  }
  await chrome.tabs.remove(id);
  return { closed: true, tab_id: id };
}

const handlers = {
  ping,
  get_active_tab: getActiveTab,
  list_tabs: listTabs,
  switch_tab: switchTab,
  open_url: openUrl,
  search_web: searchWeb,
  read_page: readPage,
  extract_links: extractLinks,
  click: clickElement,
  type: typeInto,
  press_key: pressKey,
  scroll: scrollPage,
  go_back: goBack,
  close_tab: closeTab,
};

async function handleMessage(event) {
  let message;
  try {
    message = JSON.parse(event.data);
  } catch (e) {
    return;
  }
  if (!message || !message.action) return;
  const { id, action, params } = message;
  try {
    const handler = handlers[action];
    if (!handler) throw new Error("Unknown action: " + action);
    const result = await handler(params || {});
    send({ id, ok: true, result });
  } catch (e) {
    send({ id, ok: false, error: e && e.message ? e.message : String(e) });
  }
}

function backendUrlWithToken() {
  if (!AUTH_TOKEN) return BACKEND_URL;
  try {
    const url = new URL(BACKEND_URL);
    url.searchParams.set("token", AUTH_TOKEN);
    return url.toString();
  } catch (e) {
    return BACKEND_URL;
  }
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  let socket;
  try {
    socket = new WebSocket(backendUrlWithToken());
  } catch (e) {
    scheduleReconnect();
    return;
  }
  ws = socket;
  socket.onopen = () => {
    if (ws !== socket) return;
    reconnectDelay = 1000;
    setBadge(true);
    startPing();
  };
  socket.onmessage = handleMessage;
  socket.onerror = () => {
    try {
      socket.close();
    } catch (e) {
      /* ignore */
    }
  };
  socket.onclose = (event) => {
    if (ws !== socket) return;
    ws = null;
    setBadge(false);
    stopPing();
    if (manualClose) {
      manualClose = false;
      return;
    }
    if (event && event.code === 1008) {
      return;
    }
    scheduleReconnect();
  };
}

chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create(KEEPALIVE_ALARM, { periodInMinutes: 0.5 });
  connect();
});
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === KEEPALIVE_ALARM) connect();
});
chrome.action.onClicked.addListener(() => {
  if (ws && ws.readyState === WebSocket.OPEN) {
    manualClose = true;
    try {
      ws.close();
    } catch (e) {
      /* ignore */
    }
  } else {
    manualClose = false;
    reconnectDelay = 1000;
    connect();
  }
});

chrome.storage.onChanged.addListener((changes) => {
  if (!changes.backendUrl && !changes.authToken) return;
  if (changes.backendUrl) {
    BACKEND_URL = changes.backendUrl.newValue || DEFAULT_BACKEND;
  }
  if (changes.authToken) {
    AUTH_TOKEN = changes.authToken.newValue || "";
  }
  manualClose = false;
  try {
    if (ws) ws.close();
  } catch (e) {
    /* ignore */
  }
  ws = null;
  reconnectDelay = 1000;
  connect();
});

setBadge(false);
chrome.storage.local.get(
  { backendUrl: DEFAULT_BACKEND, authToken: "" },
  (items) => {
    if (items && items.backendUrl) BACKEND_URL = items.backendUrl;
    if (items && items.authToken) AUTH_TOKEN = items.authToken;
    connect();
  }
);
