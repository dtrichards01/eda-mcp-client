"""Shared MCP session helper for the web UI."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar

from eda_mcp_client.client import EdaMcpClient
from eda_mcp_client.web.auth_session import resolve_token_provider
from eda_mcp_client.web.request_context import get_request

T = TypeVar("T")


async def with_client(fn: Callable[[EdaMcpClient], Awaitable[T]]) -> T:
    """Run an operation with a short-lived MCP connection."""
    provider = await resolve_token_provider(get_request())
    client = EdaMcpClient(token_provider=provider, shared_auth=False)
    async with client.connect():
        return await fn(client)
