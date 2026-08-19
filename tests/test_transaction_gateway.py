import asyncio
from eda_mcp_client.web.transaction_gateway import clear_transaction_cache, post_transaction


class FakeClient:
    def __init__(self):
        self.calls = 0

    async def call_tool_unvalidated(self, name, arguments=None):
        self.calls += 1
        class R:
            isError = False
            content = []
            structuredContent = {"transactionId": 42, "success": True, "dryRun": True}
        return R()


async def _run():
    clear_transaction_cache()
    c = FakeClient()
    args = {"description": "t", "dryRun": True, "crs": [{"type": {"create": {"value": {"kind": "Fabric"}}}}]}
    r1 = await post_transaction(c, args)
    r2 = await post_transaction(c, args)
    assert c.calls == 1
    assert r2.get("_deduplicated")
    print("transaction gateway tests OK")


asyncio.run(_run())
