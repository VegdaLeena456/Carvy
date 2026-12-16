---
name: notion
description: Search, read, create, and update pages, databases, and notes in Notion via the Notion MCP server.
triggers: notion, notion page, notion database, workspace, notes, wiki
mode: tools
---

# Notion Workspace Skill

Follow this workflow exactly and do not give up before verifying the result.

1. **Find the page** with `API-post-search` (one search is enough). Copy the exact page `id` it returns.
2. **Read it** with `API-retrieve-page-markdown`. This shows the current headings and content. If you must insert *after a specific heading*, also call `API-get-block-children` and find the block whose `rich_text` matches that heading text; use that block's `id`.
3. **Inserting content under a heading** — call `API-patch-block-children` with:
   - `block_id`: the page `id` (parent)
   - `after`: the heading block `id` (so the new block lands right below the heading)
   - `children`: a list of block objects, e.g. a code block:
     ```json
     [{"object":"block","type":"code","code":{"rich_text":[{"type":"text","text":{"content":"<exact file text>"}}],"language":"json"}}]
     ```
     or paragraphs: `{"object":"block","type":"paragraph","paragraph":{"rich_text":[{"type":"text","text":{"content":"..."}}]}}`
   - Before inserting, check what is already under that heading. If the same content is already present, do **not** insert it again — report that it is already there.
4. **If the heading does not exist yet**, create it with `API-patch-block-children` (append at end), then re-read to get its new block `id`, then insert the content with `after` set to that id. Do not create duplicate headings.
5. **Use the ACTIVE DESKTOP CONTEXT for file contents.** If the user references an open file (e.g. `permissions.json`), copy its text verbatim from the context block. Pass it exactly as-is (do not JSON-encode or quote it; the backend repairs IDs and block shape automatically). Do not guess, summarise, or re-read it from somewhere else.
6. **Never invent or alter IDs.** Use the exact ids returned by tools. Never prefix an id (no `HSI-...`) and never remove its hyphens.
7. **Verify before answering**: after writing, call `API-retrieve-page-markdown` (or `API-get-block-children`) and confirm the heading and the new content are present. Only then report success, including what you changed. If verification fails, fix it and try again.
8. **Do not loop.** Never repeat the same tool call/query more than twice. If a call fails, read the error, correct the arguments, and retry once.
9. Never say you cannot do it before attempting the workflow and verifying. Only report failure with the exact blocker if a tool truly cannot complete it.
