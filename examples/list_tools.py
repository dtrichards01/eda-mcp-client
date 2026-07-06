"""Minimal programmatic example."""

import asyncio

from dotenv import load_dotenv

from eda_mcp_client import EdaMcpClient


async def main() -> None:
    load_dotenv()
    client = EdaMcpClient()
    async with client.connect():
        tools = await client.list_tools()
        for tool in tools:
            print(f"- {tool.name}: {tool.description or tool.title or ''}")


if __name__ == "__main__":
    asyncio.run(main())
