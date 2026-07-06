import asyncio

from eda_mcp_client.web.app import ChatMessage, ChatRequest, _chat_request_fingerprint
from eda_mcp_client.web.transaction_gateway import clear_transaction_cache, post_transaction


class SlowClient:
    def __init__(self):
        self.calls = 0

    async def call_tool_unvalidated(self, name, arguments=None):
        self.calls += 1
        await asyncio.sleep(0.05)

        class R:
            isError = False
            content = []
            structuredContent = {"transactionId": 99, "success": True, "dryRun": True}

        return R()


async def test_concurrent_post_transaction_dedup():
    clear_transaction_cache()
    client = SlowClient()
    args = {
        "description": "t",
        "dryRun": True,
        "crs": [{"type": {"create": {"value": {"kind": "Fabric"}}}}],
    }
    r1, r2 = await asyncio.gather(
        post_transaction(client, args),
        post_transaction(client, args),
    )
    assert client.calls == 1, f"expected 1 MCP call, got {client.calls}"
    assert r1.get("structuredContent", {}).get("transactionId") == 99
    assert r2.get("structuredContent", {}).get("transactionId") == 99


def test_chat_fingerprint_ignores_request_id():
    body_a = ChatRequest(
        messages=[ChatMessage(role="user", content="run create-fabric")],
        request_id="req-a",
    )
    body_b = ChatRequest(
        messages=[ChatMessage(role="user", content="run create-fabric")],
        request_id="req-b",
    )
    assert _chat_request_fingerprint(body_a) == _chat_request_fingerprint(body_b)


async def _run():
    await test_concurrent_post_transaction_dedup()
    test_chat_fingerprint_ignores_request_id()
    print("concurrent dedup tests OK")


if __name__ == "__main__":
    asyncio.run(_run())
