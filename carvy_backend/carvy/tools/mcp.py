"""MCP server specs, session loading, and the persistent browser client."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .base import ToolSpec
from .messages import extract_tool_text

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def github_server_spec(token: str) -> tuple[str, StdioServerParameters]:
    return (
        "github",
        StdioServerParameters(
            command="npx",
            args=["-y", "@modelcontextprotocol/server-github"],
            env={**os.environ, "GITHUB_PERSONAL_ACCESS_TOKEN": token},
        ),
    )


def notion_server_spec(token: str) -> tuple[str, StdioServerParameters]:
    notion_headers = json.dumps(
        {
            "Authorization": f"Bearer {token}",
            "Notion-Version": "2022-06-28",
        }
    )
    return (
        "notion",
        StdioServerParameters(
            command="npx",
            args=["-y", "@notionhq/notion-mcp-server"],
            env={
                **os.environ,
                "NOTION_TOKEN": token,
                "OPENAPI_MCP_HEADERS": notion_headers,
            },
        ),
    )


async def open_mcp_session(
    stack: AsyncExitStack, params: StdioServerParameters
) -> tuple[ClientSession, list[Any]]:
    read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
    session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
    await session.initialize()
    tools = list((await session.list_tools()).tools)
    return session, tools


def _make_handler(session: ClientSession, tool_name: str):
    async def handler(arguments: dict[str, Any]) -> str:
        result = await session.call_tool(tool_name, arguments)
        return extract_tool_text(result)

    return handler


def mcp_tool_specs(
    session: ClientSession,
    tools: list[Any],
    *,
    allowlist: set[str] | None = None,
    exclude: set[str] | None = None,
) -> list[ToolSpec]:
    specs: list[ToolSpec] = []
    exclude = exclude or set()
    for tool in tools:
        name = getattr(tool, "name", "")
        if not name or name in exclude:
            continue
        if allowlist is not None and name not in allowlist:
            continue
        schema = (
            getattr(tool, "input_schema", None)
            or getattr(tool, "inputSchema", None)
            or {"type": "object", "properties": {}}
        )
        specs.append(
            ToolSpec(
                name=name,
                description=getattr(tool, "description", "") or "",
                parameters=schema,
                handler=_make_handler(session, name),
                source="mcp",
            )
        )
    return specs


class BrowserMCPManager:
    """Keep the Playwright MCP process alive across user requests."""

    def __init__(self, script_path: str | None = None) -> None:
        self.script_path = script_path or str(BACKEND_ROOT / "browser_server.py")
        self._lock = asyncio.Lock()
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self._tools: list[Any] = []

    async def get(self) -> tuple[ClientSession, list[Any]]:
        async with self._lock:
            if self._session is not None:
                return self._session, self._tools

            stack = AsyncExitStack()
            await stack.__aenter__()
            try:
                read_stream, write_stream = await stack.enter_async_context(
                    stdio_client(
                        StdioServerParameters(
                            command=sys.executable, args=[self.script_path]
                        )
                    )
                )
                session = await stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()
                tools = list((await session.list_tools()).tools)
            except Exception:
                await stack.aclose()
                raise

            self._stack = stack
            self._session = session
            self._tools = tools
            return session, tools

    async def shutdown(self) -> None:
        async with self._lock:
            stack = self._stack
            session = self._session
            tools = self._tools
            self._stack = None
            self._session = None
            self._tools = []

        if stack is None:
            return

        try:
            if session is not None and any(
                tool.name == "shutdown_browser" for tool in tools
            ):
                await session.call_tool("shutdown_browser", {})
        finally:
            await stack.aclose()


browser_manager = BrowserMCPManager()


async def get_browser_mcp() -> tuple[ClientSession, list[Any]]:
    return await browser_manager.get()


async def shutdown_browser_mcp() -> None:
    await browser_manager.shutdown()
