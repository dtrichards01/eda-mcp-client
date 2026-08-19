"""Shared MCP session helper for the web UI."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar

import os

from eda_mcp_client.client import EdaMcpClient
from eda_mcp_client.web.auth_session import resolve_token_provider
from eda_mcp_client.web.request_context import get_request

T = TypeVar("T")

import time

_MCP_TOOLS_CACHE: tuple[float, list] | None = None
_MCP_TOOLS_CACHE_TTL = float(os.getenv("EDA_MCP_TOOLS_CACHE_TTL", "120"))


async def list_mcp_tools(client: EdaMcpClient) -> list:
    """List MCP tools with a short process-level cache (avoids repeated list_tools per chat)."""
    global _MCP_TOOLS_CACHE
    now = time.monotonic()
    if _MCP_TOOLS_CACHE and (now - _MCP_TOOLS_CACHE[0]) < _MCP_TOOLS_CACHE_TTL:
        return _MCP_TOOLS_CACHE[1]
    tools = await client.list_tools()
    _MCP_TOOLS_CACHE = (now, tools)
    return tools


async def with_client(fn: Callable[[EdaMcpClient], Awaitable[T]]) -> T:
    """Run an operation with a short-lived MCP connection."""
    provider = await resolve_token_provider(get_request())
    client = EdaMcpClient(token_provider=provider, shared_auth=False)
    async with client.connect():
        return await fn(client)
