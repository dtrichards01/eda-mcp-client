import asyncio
import json

from dotenv import load_dotenv

load_dotenv()

from eda_mcp_client.web.chat import ChatConfig, format_error, run_chat
from eda_mcp_client.web.session import with_client


async def main() -> None:
    config = ChatConfig.load()
    if not config:
        print("No CHAT_API_KEY")
        return
    print("verify_ssl", config.verify_ssl)

    async def with_mcp(fn):
        return await with_client(fn)

    async def load_tools(client):
        tools = await client.list_tools()
        return [
            {"name": t.name, "title": t.title, "description": t.description, "inputSchema": t.inputSchema}
            for t in tools
        ]

    try:
        mcp_tools = await with_mcp(load_tools)
        r = await run_chat(config, [{"role": "user", "content": "hello"}], mcp_tools, with_mcp)
        print("OK", json.dumps({"reply": r.get("reply", "")[:200]}))
    except Exception as e:
        print("ERR", format_error(e))


if __name__ == "__main__":
    asyncio.run(main())
