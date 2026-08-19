"""High-level client for Nokia EDA's built-in MCP server."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from pydantic import AnyUrl

from eda_mcp_client.auth import EdaAuthConfig, TokenProvider, create_http_client, get_shared_token_provider, load_auth_config


class EdaMcpClient:
    """Connect to the EDA MCP server at {host}/core/mcp."""

    def __init__(
        self,
        config: EdaAuthConfig | None = None,
        *,
        shared_auth: bool = True,
        token_provider: TokenProvider | None = None,
    ) -> None:
        self._config = config
        if token_provider is not None:
            self._token_provider = token_provider
        else:
            self._token_provider = (
                get_shared_token_provider(config) if shared_auth else TokenProvider(config)
            )
        self._http_client: httpx.AsyncClient | None = None
        self._session: ClientSession | None = None

    @property
    def mcp_url(self) -> str:
        config = self._config or load_auth_config()
        return f"{config.host}/core/mcp"

    @asynccontextmanager
    async def connect(self) -> AsyncIterator["EdaMcpClient"]:
        """Open a Streamable HTTP session to the EDA MCP server."""
        self._config = self._token_provider._config
        self._http_client = create_http_client(self._config, self._token_provider)

        async with streamable_http_client(
            self.mcp_url,
            http_client=self._http_client,
            terminate_on_close=False,
        ) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                self._session = session
                await session.initialize()
                try:
                    yield self
                finally:
                    self._session = None

        if self._http_client is not None:
            await self._http_client.aclose()
            self._http_client = None

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("Not connected. Use 'async with client.connect()'.")
        return self._session

    async def list_tools(self) -> list[types.Tool]:
        result = await self._require_session().list_tools()
        return list(result.tools)

    async def list_resources(self) -> list[types.Resource]:
        result = await self._require_session().list_resources()
        return list(result.resources)

    async def list_resource_templates(self) -> list[types.ResourceTemplate]:
        result = await self._require_session().list_resource_templates()
        return list(result.resourceTemplates)

    async def list_prompts(self) -> list[types.Prompt]:
        result = await self._require_session().list_prompts()
        return list(result.prompts)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> types.CallToolResult:
        session = self._require_session()
        try:
            return await session.call_tool(name, arguments=arguments or {})
        except RuntimeError as exc:
            if "structured content" in str(exc).lower():
                return await self.call_tool_unvalidated(name, arguments)
            raise

    async def call_tool_unvalidated(self, name: str, arguments: dict[str, Any] | None = None) -> types.CallToolResult:
        """Call a tool without output-schema validation (some EDA tools omit structuredContent)."""
        session = self._require_session()
        return await session.send_request(
            types.ClientRequest(
                types.CallToolRequest(
                    params=types.CallToolRequestParams(name=name, arguments=arguments or {}),
                )
            ),
            types.CallToolResult,
        )

    async def read_resource(self, uri: str) -> types.ReadResourceResult:
        return await self._require_session().read_resource(AnyUrl(uri))

    async def get_prompt(
        self,
        name: str,
        arguments: dict[str, str] | None = None,
    ) -> types.GetPromptResult:
        return await self._require_session().get_prompt(name, arguments=arguments or {})
