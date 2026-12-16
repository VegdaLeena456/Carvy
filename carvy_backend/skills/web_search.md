---
name: web_search
description: Search Google or specific websites and retrieve, compare, and synthesize results across tabs.
triggers: search, google, find, lookup, look up, latest, news, compare, across multiple, websites, research
mode: tools
---

# Web Search Skill

Backend: if `chrome_*` tools are available, prefer `chrome_search_web`,
`chrome_open_url`, `chrome_read_page`, and `chrome_extract_links` (the user's
real Chrome). Otherwise use the Playwright tools below.

1. Use `open_search(query)` for Google searches, or open the target website and use `type_text(selector, query, press_enter=True)` on its search bar.
2. Call `read_page_content()` to inspect search results and `Interactive Links & Buttons`.
3. For multi-website research, open top result URLs with `open_website(url)`, read each page with `read_page_content()`, and synthesize an accurate answer citing the pages you visited.
4. If a site presents a CAPTCHA or "verify you are human" gate, stop and ask the user to complete it in the visible browser window.
