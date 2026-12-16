"""Notion tool metadata and argument repair.

The full Notion MCP schema is too large for the local model, and the server
re-parses JSON-looking strings. Keep the allowlist and the small, predictable
argument fixes here so the tool loop stays generic.
"""

from __future__ import annotations

import json
import re
from typing import Any

# Notion tools we expose to the model. The full MCP set is ~24 tools / ~20k
# tokens of OpenAPI schema, which overwhelms a 9B model and causes it to pick
# the wrong tool. Keep the read/write page + content + database essentials.
NOTION_TOOL_ALLOWLIST = {
    "API-post-search",
    "API-retrieve-page-markdown",
    "API-update-page-markdown",
    "API-get-block-children",
    "API-patch-block-children",
    "API-retrieve-a-page",
    "API-post-page",
    "API-retrieve-a-block",
    "API-update-a-block",
    "API-delete-a-block",
    "API-patch-page",
    "API-query-data-source",
    "API-retrieve-a-database",
    # "API-create-a-comment",
    # "API-retrieve-a-comment",
}

# Tools that change Notion; after these the model must re-read and verify.
NOTION_MUTATION_TOOLS = {
    "API-patch-block-children",
    "API-update-page-markdown",
    "API-post-page",
    "API-update-a-block",
    "API-delete-a-block",
    "API-patch-page",
}

NOTION_VERIFICATION_HINT = (
    "\n\n[Hint: re-read the page with API-retrieve-page-markdown "
    "and confirm the change is present before reporting success.]"
)

_UUID_WITH_DASHES_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_UUID_BARE_RE = re.compile(r"[0-9a-fA-F]{32}")
_BLOCK_TYPE_KEYS = (
    "paragraph",
    "heading_1",
    "heading_2",
    "heading_3",
    "bulleted_list_item",
    "numbered_list_item",
    "to_do",
    "toggle",
    "quote",
    "callout",
    "code",
    "divider",
    "image",
    "video",
    "file",
    "pdf",
    "bookmark",
    "equation",
    "table",
    "table_row",
    "column_list",
    "column",
    "synced_block",
    "template",
    "link_preview",
    "link_to_page",
    "table_of_contents",
    "breadcrumb",
    "child_page",
    "child_database",
    "embed",
    "audio",
)


def is_mutation_tool(tool_name: str) -> bool:
    return tool_name in NOTION_MUTATION_TOOLS


def verification_hint(tool_name: str) -> str | None:
    if is_mutation_tool(tool_name):
        return NOTION_VERIFICATION_HINT
    return None


def normalize_uuid(value: Any) -> Any:
    """Extract/normalise a Notion UUID (handles 'HSI-<32hex>' and bare 32-hex)."""
    if not isinstance(value, str):
        return value
    match = _UUID_WITH_DASHES_RE.search(value)
    if match:
        return match.group(0).lower()
    match = _UUID_BARE_RE.search(value)
    if match:
        h = match.group(0).lower()
        return f"{h[0:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"
    return value


def _json_safe_chunks(content: Any) -> list[Any]:
    """Split JSON-looking strings so Notion does not parse them into objects."""
    if not isinstance(content, str) or not content:
        return [content]
    try:
        parsed = json.loads(content.strip())
    except Exception:
        return [content]
    if isinstance(parsed, str):
        return [content]
    if len(content) >= 2:
        split_at = content.find("\n")
        if split_at <= 0 or split_at >= len(content) - 1:
            split_at = max(1, len(content) // 2)
        return [content[:split_at], content[split_at:]]
    return ["\u200b" + content]


def _chunk_text(content: Any, size: int = 1800) -> list[Any]:
    if not isinstance(content, str):
        return [content]
    if len(content) <= size:
        return [content]
    return [content[i : i + size] for i in range(0, len(content), size)]


def _rich_text_out(content: Any, link: Any = None) -> list[dict[str, Any]]:
    items = []
    for chunk in _chunk_text(content):
        for piece in _json_safe_chunks(chunk):
            payload = {"content": piece}
            if link:
                payload["link"] = link
            items.append({"type": "text", "text": payload})
    return items


def _normalize_rich_text(items: Any) -> Any:
    if isinstance(items, str):
        return _rich_text_out(items)
    if not isinstance(items, list):
        return items
    out = []
    for item in items:
        if isinstance(item, str):
            out.extend(_rich_text_out(item))
        elif isinstance(item, dict):
            text = item.get("text")
            if isinstance(text, dict):
                link = text.get("link")
                out.extend(_rich_text_out(text.get("content", ""), link))
            elif isinstance(text, str):
                out.extend(_rich_text_out(text))
            elif "content" in item:
                out.extend(_rich_text_out(str(item["content"])))
    return out


def _normalize_block(block: Any) -> Any:
    if not isinstance(block, dict):
        return block
    b = dict(block)
    b["object"] = "block"
    block_type = b.get("type")
    if block_type not in _BLOCK_TYPE_KEYS or block_type not in b:
        block_type = next((k for k in b if k in _BLOCK_TYPE_KEYS), None)
    if not block_type:
        return b
    b["type"] = block_type
    for key in list(b.keys()):
        if key in _BLOCK_TYPE_KEYS and key != block_type:
            b.pop(key, None)
    payload = b.get(block_type)
    if isinstance(payload, dict):
        payload = dict(payload)
        if "rich_text" in payload:
            payload["rich_text"] = _normalize_rich_text(payload["rich_text"])
        b[block_type] = payload
    elif block_type != "divider":
        b[block_type] = {"rich_text": []}
    return b


def normalize_notion_arguments(tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Repair the small, predictable mistakes models make with Notion arguments."""
    if not isinstance(args, dict):
        return args
    fixed = dict(args)

    id_keys = {"block_id", "page_id", "database_id", "data_source_id", "comment_id"}
    for key in id_keys:
        if key in fixed:
            fixed[key] = normalize_uuid(fixed[key])

    if "children" in fixed and isinstance(fixed["children"], list):
        fixed["children"] = [
            _normalize_block(child) if isinstance(child, dict) else child
            for child in fixed["children"]
        ]

    if tool_name == "API-patch-block-children" and "after" in fixed:
        fixed["after"] = normalize_uuid(fixed["after"])

    return fixed
