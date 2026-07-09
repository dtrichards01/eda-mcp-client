"""Tests for revert/restore chat routing and undo helpers."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from eda_mcp_client.web.query_resolver import plan_detail_with_context, resolve_prefetch_calls
from eda_mcp_client.web.workflow_executor import (
    _transaction_id,
    assistant_has_applied_workflow,
    build_applied_from_transaction_id,
    find_applied_workflow_from_messages,
    is_workflow_revert_query,
    is_workflow_restore_query,
    parse_transaction_undo_command,
    try_undo_workflow_applied,
)

PRIOR_APPLIED = [
    {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
    {
        "role": "assistant",
        "content": (
            "**Applied** `create-fabric` for fabric **test** in namespace **eda**. "
            "Transaction ID: **123**.\n\n"
            "Reply **revert** to undo this transaction."
        ),
    },
]


def test_revert_restore_query_detection():
    assert is_workflow_revert_query("revert")
    assert is_workflow_revert_query("undo")
    assert is_workflow_revert_query("rollback")
    assert is_workflow_restore_query("restore")


def test_parse_transaction_undo_command():
    assert parse_transaction_undo_command("revert 4087") == {
        "action": "revert",
        "transaction_id": 4087,
    }
    assert parse_transaction_undo_command("restore transaction 99") == {
        "action": "restore",
        "transaction_id": 99,
    }
    assert parse_transaction_undo_command("undo txn 12") == {
        "action": "revert",
        "transaction_id": 12,
    }
    assert parse_transaction_undo_command("revert") is None


def test_find_applied_workflow_from_messages():
    found = find_applied_workflow_from_messages(PRIOR_APPLIED)
    assert found is not None
    assert found["transaction_id"] == 123

    without_hint = [
        {
            "role": "assistant",
            "content": "**Applied** fabric **x** in namespace **eda**. Transaction ID: **456**.",
        }
    ]
    assert find_applied_workflow_from_messages(without_hint)["transaction_id"] == 456

    reverted_only = [
        {
            "role": "assistant",
            "content": "**Reverted** transaction **123**. New transaction ID: **456**.",
        }
    ]
    assert find_applied_workflow_from_messages(reverted_only) is None


def test_assistant_has_applied_workflow_excludes_reverted():
    assert assistant_has_applied_workflow(
        "**Applied** fabric **x** in namespace **eda**. Transaction ID: **1**."
    )
    assert not assistant_has_applied_workflow(
        "**Reverted** transaction **1**. New transaction ID: **2**."
    )


def test_revert_routing_skips_prefetch_and_detail_plans():
    assert plan_detail_with_context("revert", PRIOR_APPLIED) is None
    assert resolve_prefetch_calls("revert", PRIOR_APPLIED) == []
    assert resolve_prefetch_calls("revert 4087", []) == []


def test_build_applied_from_transaction_id():
    applied = build_applied_from_transaction_id(99)
    assert applied["transaction_id"] == 99
    assert applied["revert_supported"] is True


def test_transaction_id_nested_extraction():
    assert _transaction_id({"structuredContent": {"results": {"transactionId": 77}}}) == 77
    assert _transaction_id({"structuredContent": {"newTransactionId": 88}}) == 88


def test_try_undo_without_context_returns_failure_not_none():
    async def _run():
        client = object()
        messages = [{"role": "user", "content": "revert"}]
        result = await try_undo_workflow_applied(client, messages, workflow_applied=None)
        assert result is not None
        assert "Could not revert transaction" in result["reply"]
        assert "No applied transaction" in result["reply"]

    asyncio.run(_run())


def test_try_undo_with_workflow_applied_calls_api():
    async def _run():
        client = object()
        messages = [{"role": "user", "content": "revert"}]
        workflow_applied = {
            "transaction_id": 123,
            "prompt": "create-fabric",
            "revert_supported": True,
        }

        mock_undo = AsyncMock(
            return_value={
                "ok": True,
                "action": "revert",
                "transaction_id": 999,
                "original_transaction_id": 123,
                "summary": "**Reverted** transaction **123**. New transaction ID: **999**.",
                "trace": [],
            }
        )

        with patch(
            "eda_mcp_client.web.workflow_executor.undo_transaction_by_id",
            mock_undo,
        ):
            result = await try_undo_workflow_applied(
                client, messages, workflow_applied=workflow_applied
            )

        assert result is not None
        assert "Reverted" in result["reply"]
        mock_undo.assert_awaited_once_with(
            client, 123, restore=False, applied=workflow_applied
        )

    asyncio.run(_run())


def test_try_undo_from_message_history():
    async def _run():
        client = object()
        messages = PRIOR_APPLIED + [{"role": "user", "content": "revert"}]
        mock_undo = AsyncMock(
            return_value={
                "ok": True,
                "action": "revert",
                "transaction_id": 999,
                "original_transaction_id": 123,
                "summary": "**Reverted** transaction **123**.",
                "trace": [],
            }
        )

        with patch(
            "eda_mcp_client.web.workflow_executor.undo_transaction_by_id",
            mock_undo,
        ):
            result = await try_undo_workflow_applied(client, messages)

        assert result is not None
        mock_undo.assert_awaited_once()
        assert mock_undo.await_args.args[1] == 123

    asyncio.run(_run())


def test_try_undo_explicit_id():
    async def _run():
        client = object()
        messages = [{"role": "user", "content": "restore 4087"}]
        mock_undo = AsyncMock(
            return_value={
                "ok": True,
                "action": "restore",
                "transaction_id": 5000,
                "original_transaction_id": 4087,
                "summary": "**Restored** transaction **4087**.",
                "trace": [],
            }
        )

        with patch(
            "eda_mcp_client.web.workflow_executor.undo_transaction_by_id",
            mock_undo,
        ):
            result = await try_undo_workflow_applied(client, messages)

        assert result is not None
        mock_undo.assert_awaited_once()
        assert mock_undo.await_args.kwargs.get("restore") is True

    asyncio.run(_run())


if __name__ == "__main__":
    test_try_undo_without_context_returns_failure_not_none()
    print("revert routing tests OK")
