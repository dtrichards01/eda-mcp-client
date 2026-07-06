"""Shared MCP session helper for the web UI."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from eda_mcp_client.client import EdaMcpClient

T = TypeVar("T")


async def with_client(fn: Callable[[EdaMcpClient], Awaitable[T]]) -> T:
    """Run an operation with a short-lived MCP connection."""
    client = EdaMcpClient()
    async with client.connect():
        return await fn(client)
