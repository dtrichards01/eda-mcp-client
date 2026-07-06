import asyncio
import json
from eda_mcp_client.auth import load_auth_config
from eda_mcp_client.client import EdaMcpClient


async def main():
    cfg = load_auth_config()
    client = EdaMcpClient(cfg)
    async with client.connect():
        tools = await client.list_tools()
        for t in tools:
            if "trans" in t.name.lower():
                print("===", t.name, "===")
                print(json.dumps(t.inputSchema, indent=2)[:2000])


asyncio.run(main())
