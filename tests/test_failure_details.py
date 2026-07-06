"""Tests for rich transaction failure chat responses."""
import asyncio

from eda_mcp_client.web.formatters import format_error_detail_display
from eda_mcp_client.web.workflow_executor import (
    _annotate_trace_errors,
    _transaction_id_from_trace,
    _trace_result_structured,
    build_sync_failure_chat_response,
    build_failure_chat_response,
)


def test_format_error_detail_display_with_causes():
    structured = {
        "type": "ValidationError",
        "state": "failed",
        "success": False,
        "causeIndexedCollection": [
            {"type": "FieldError", "message": "namespace missing", "field": "metadata.namespace"},
        ],
    }
    display = format_error_detail_display(
        "Transaction validation failed",
        transaction_id=42,
        tool_name="trans-post-transaction",
        structured=structured,
    )
    assert display["title"] == "Error details"
    assert "42" in display["markdown"]
    assert "trans-post-transaction" in display["markdown"]
    assert "namespace missing" in display["markdown"]
    assert "ValidationError" in display["markdown"]


def test_trace_helpers_extract_transaction_and_structured():
    trace = [
        {
            "name": "trans-post-transaction",
            "arguments": {"dryRun": True},
            "result": {
                "structuredContent": {
                    "transactionId": 99,
                    "type": "error",
                    "message": "pool not found",
                }
            },
        }
    ]
    annotated = _annotate_trace_errors(trace)
    assert annotated[0]["error"] == "pool not found"
    assert annotated[0]["error_detail"] is not None
    assert _transaction_id_from_trace(trace) == 99
    sc = _trace_result_structured(trace)
    assert sc and sc.get("message") == "pool not found"


def test_build_sync_failure_chat_response():
    trace = [
        {
            "name": "rest:/core/transaction/v2/revert",
            "arguments": {"transactionId": 123},
            "result": {
                "isError": True,
                "structuredContent": {
                    "type": "error",
                    "message": "revert blocked",
                    "causeIndexedCollection": [{"message": "cluster locked"}],
                },
            },
        }
    ]
    resp = build_sync_failure_chat_response(
        title="Could not revert transaction.",
        error="revert blocked",
        tools=["rest:/core/transaction/v2/revert"],
        phase="revert",
        trace=trace,
    )
    assert "Could not revert transaction." in resp["reply"]
    assert "revert blocked" in resp["reply"]
    assert "### Error details" in resp["reply"]
    assert "cluster locked" in resp["reply"]
    assert resp["formatted_tables"]
    assert resp["tool_trace"][0]["error"] == "revert blocked"
    assert resp["executor"] is True


def test_build_failure_chat_response_async():
    async def _run():
        class FakeClient:
            pass

        async def fake_tx_display(client, tx_id, *, wait=True):
            return {
                "type": "text",
                "title": f"Transaction {tx_id}",
                "summary": "failed — validation failed",
                "markdown": f"### Transaction {tx_id}",
                "report": True,
            }

        import eda_mcp_client.web.workflow_executor as we

        orig = we._transaction_detail_display
        we._transaction_detail_display = fake_tx_display
        try:
            outcome = {
                "ok": False,
                "error": "apply failed",
                "transaction_id": 55,
                "trace": [
                    {
                        "name": "trans-post-transaction",
                        "result": {
                            "structuredContent": {
                                "transactionId": 55,
                                "message": "apply failed",
                                "type": "error",
                            }
                        },
                    }
                ],
            }
            resp = await build_failure_chat_response(
                FakeClient(),
                title="Could not apply pending workflow.",
                outcome=outcome,
                tools=["trans-post-transaction"],
                phase="apply",
            )
            assert "Could not apply pending workflow." in resp["reply"]
            assert "apply failed" in resp["reply"]
            assert "validation failed" in resp["reply"]
            assert len(resp["formatted_tables"]) == 2
            assert resp["transaction_detail"]["summary"] == "failed — validation failed"
        finally:
            we._transaction_detail_display = orig

    asyncio.run(_run())


if __name__ == "__main__":
    test_format_error_detail_display_with_causes()
    test_trace_helpers_extract_transaction_and_structured()
    test_build_sync_failure_chat_response()
    test_build_failure_chat_response_async()
    print("failure detail tests OK")
