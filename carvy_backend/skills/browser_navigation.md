---
name: browser_navigation
description: Open websites, navigate pages, switch/scroll tabs, and inspect browser content.
triggers: open, go to, navigate, website, url, page, browse, browser, back, scroll, linkedin, gmail, github, current tab, current page, this page, this tab, my chrome, chrome, read page
mode: tools
---

# Browser Navigation Skill

Two browser backends may be available:

- `chrome_*` tools (preferred when present): control the user's real Chrome,
  including tabs they are already logged into.
- Playwright tools (`open_website`, `read_page_content`, `click_element`,
  `go_back`, `scroll_page`, `press_key`): a separate controlled browser.

## Use the user's real Chrome when asked
- "this page", "current tab", "my Chrome", "what's on my screen" → call
  `chrome_get_active_tab`, then `chrome_read_page`. Do not guess the URL.
- Navigate/act with `chrome_open_url`, `chrome_search_web`, `chrome_click`,
  `chrome_type`, `chrome_press_key`, `chrome_scroll`, `chrome_go_back`,
  `chrome_switch_tab`, `chrome_list_tabs`, `chrome_extract_links`. Use
  `chrome_close_tab` only when the user explicitly asks to close a tab.
- Open new tabs by default (`new_tab=true`) unless the user says to use the
  current tab. This avoids destroying the page they are reading.
- After any action that changes the page, call `chrome_read_page` (or
  `chrome_get_active_tab`) to verify the result before reporting success.
- Only report URLs, titles, and content you directly observed from tool outputs.

## Fallback (Playwright)
- Use `open_website(url)` to open a site in the controlled browser.
- Keep the controlled browser open between requests. Use `close_browser()` only
  when the user explicitly asks to close it.
- Always call `read_page_content()` after navigating to inspect the title, URL,
  visible text, and interactive links/buttons.

If a `chrome_*` tool says the extension is not connected, tell the user to open
Chrome and enable the "Carvy Browser Bridge" extension. Do not pretend you read
their tab.
