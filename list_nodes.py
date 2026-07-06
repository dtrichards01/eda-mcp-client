import asyncio
import json
from dotenv import load_dotenv
load_dotenv()
from eda_mcp_client.client import EdaMcpClient

async def main():
    async with EdaMcpClient().connect() as c:
        args = {"group": "core_eda_nokia_com", "version": "v1", "kind": "toponode", "name": "all"}
        r = await c.call_tool("list-eda-resources", args)
        print("isError", r.isError)
        print("structured", r.structuredContent)
        for b in r.content:
            print("block", type(b).__name__, getattr(b, "text", str(b))[:8000])

asyncio.run(main())
