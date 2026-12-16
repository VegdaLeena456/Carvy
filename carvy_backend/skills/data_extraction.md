---
name: data_extraction
description: Extract structured information such as tables, lists, headings, prices, and links from websites.
triggers: extract, summarize, summary, table, list, links, headings, structured, scrape, data from
mode: tools
---

# Data Extraction Skill

Backend: if `chrome_*` tools are available, use `chrome_read_page` and
`chrome_extract_links` on the user's real Chrome; otherwise use the Playwright
tools below.

1. Navigate to the target page if not already open.
2. Call `extract_structured_data(kind="all")` (or `"tables"`, `"lists"`, `"links"`, `"headings"`) and/or `read_page_content()` to capture structured page content.
3. Present the extracted information cleanly (bullet points or Markdown table) using only data directly observed from the page.
