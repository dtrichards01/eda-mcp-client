import asyncio

from eda_mcp_client.web.transaction_gateway import clear_transaction_cache, post_transaction


class StructuredContentFailClient:
    """Simulates EdaMcpClient when MCP SDK validates output and raises after server executed."""

    def __init__(self):
        self.posts = 0

    async def call_tool(self, name, arguments=None):
        self.posts += 1
        raise RuntimeError("structured content validation failed")

    async def call_tool_unvalidated(self, name, arguments=None):
        self.posts += 1

        class R:
            isError = False
            content = []
            structuredContent = {"transactionId": 1, "success": True, "dryRun": True}

        return R()


async def test_post_transaction_single_mcp_call_on_structured_content_error():
    clear_transaction_cache()
    client = StructuredContentFailClient()
    args = {
        "description": "Create fabric test dry-run",
        "dryRun": True,
        "crs": [{"type": {"create": {"value": {"kind": "Fabric"}}}}],
    }
    result = await post_transaction(client, args)
    assert client.posts == 1, f"expected 1 EDA post, got {client.posts}"
    assert result.get("structuredContent", {}).get("transactionId") == 1


if __name__ == "__main__":
    asyncio.run(test_post_transaction_single_mcp_call_on_structured_content_error())
    print("double-post regression OK")
