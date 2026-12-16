---
name: advanced_workflows
description: YouTube search vs play rules, email automation (Gmail), file uploads, and multi-step workflows.
triggers: youtube, video, play, watch, gmail, email, mail, upload, attach, file, workflow
mode: tools
---

# Advanced Workflows Skill

Backend: if `chrome_*` tools are available, use `chrome_open_url`,
`chrome_search_web`, `chrome_type`, `chrome_click`, and `chrome_read_page` on
the user's real Chrome. Otherwise use the Playwright tools below.

1. **YouTube Open vs Search vs Play Rule**:
   - When the user says **"open youtube"** (without a search topic), call `open_website("https://www.youtube.com")` — do NOT call `youtube_search_and_play`.
   - When the user asks to **search** or **find** videos (e.g. "Open YouTube and search for Python tutorials" or "Find three useful videos about Qwen3 TTS"), call `youtube_search_and_play(query=..., play_first=False)` and **DO NOT** auto-play.
   - Only set `play_first=True` (or click a video) when the user explicitly says **play** or **watch**.
2. **Email Automation (Gmail)**:
   - Open Gmail (`open_website("https://mail.google.com")`) and use `read_page_content()` or `type_text` in the search bar to find emails.
   - **Always ask for approval** before sending, deleting, or replying to any email.
3. **File Uploads**:
   - Use `upload_file(selector, file_path)` on `<input type="file">` elements when the user provides a file path to upload.
4. **Multi-Step Workflows**:
   - Chain tools step by step (`open_website` -> `read_page_content` -> `inspect_form_fields` / `type_text` / `click_element`) and confirm before irreversible actions.
