"""Reusable helpers for EDA transaction list and detail."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
from mcp import types

from eda_mcp_client.client import EdaMcpClient


def _payload_from_result(result: types.CallToolResult) -> dict[str, Any]:
    structured = result.structuredContent
    if structured is None:
        for block in result.content:
            if isinstance(block, types.TextContent):
                try:
                    structured = json.loads(block.text)
                    break
                except json.JSONDecodeError:
                    pass
    return {
        "isError": result.isError,
        "structuredContent": structured,
        "content": [
            block.text if isinstance(block, types.TextContent) else str(block)
            for block in result.content
        ],
    }


def summarize_transaction(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize REST summary rows and MCP/EQL rows to a common shape."""
    transaction_id = row.get("transactionId", row.get("id", ""))
    return {
        "transactionId": str(transaction_id),
        "state": row.get("state"),
        "success": row.get("success"),
        "description": row.get("description"),
        "username": row.get("username"),
        "completionTime": row.get("completionTime", row.get("lastChangeTimestamp")),
        "dryRun": row.get("dryRun"),
        "commitHash": row.get("commitHash"),
        "detailLevel": row.get("detailLevel"),
        "inputResourceCounts": row.get("inputResourceCounts"),
        "totalResourceCounts": row.get("totalResourceCounts"),
    }


async def _eda_get(client: EdaMcpClient, path: str) -> dict[str, Any]:
    config = client._token_provider._config
    token = await client._token_provider.get_access_token()
    url = f"{config.host}{path}"
    async with httpx.AsyncClient(verify=config.verify_ssl, timeout=120.0) as http:
        response = await http.get(url, headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        return response.json()


async def _list_transactions_rest(client: EdaMcpClient) -> list[dict[str, Any]]:
    """Full transaction log from the EDA Core API (matches the UI transaction log)."""
    payload = await _eda_get(client, "/core/transaction/v2/result/summary")
    rows = payload.get("results", [])
    if not isinstance(rows, list):
        return []
    summary = [summarize_transaction(row) for row in rows if isinstance(row, dict)]
    summary.sort(
        key=lambda r: int(r["transactionId"]) if str(r["transactionId"]).isdigit() else 0,
        reverse=True,
    )
    return summary


async def _list_transactions_mcp(client: EdaMcpClient) -> list[dict[str, Any]]:
    """Fallback: MCP get-transactions (EQL .cluster.config-engine.v1.transaction)."""
    result = await client.call_tool("get-transactions", {})
    payload = _payload_from_result(result)
    rows = payload.get("structuredContent") or {}
    if isinstance(rows, dict):
        rows = rows.get("data", [])
    if not isinstance(rows, list):
        rows = []
    summary = [summarize_transaction(row) for row in rows if isinstance(row, dict)]
    summary.sort(
        key=lambda r: int(r["transactionId"]) if str(r["transactionId"]).isdigit() else 0,
        reverse=True,
    )
    return summary


async def list_transactions(client: EdaMcpClient) -> tuple[list[dict[str, Any]], str]:
    """Return all transactions (newest first) and the data source used."""
    try:
        rows = await _list_transactions_rest(client)
        if rows:
            return rows, "rest:/core/transaction/v2/result/summary"
    except httpx.HTTPError:
        pass
    return await _list_transactions_mcp(client), "mcp:get-transactions"


async def get_transaction_detail(client: EdaMcpClient, transaction_id: int) -> dict[str, Any]:
    """Return full execution detail for a transaction ID."""
    try:
        data = await _eda_get(client, f"/core/transaction/v3/result/execution/{transaction_id}")
        return {"isError": False, "structuredContent": data, "content": []}
    except httpx.HTTPError:
        pass

    result = await client.call_tool_unvalidated(
        "trans-get-result-execution-v3",
        {"transactionId": transaction_id},
    )
    payload = _payload_from_result(result)
    structured = payload.get("structuredContent")
    if isinstance(structured, dict) and structured.get("type") == "PathParamNotUnsignedInteger":
        rows, _ = await list_transactions(client)
        summary = next(
            (row for row in rows if str(row.get("transactionId")) == str(transaction_id)),
            None,
        )
        if summary:
            return {
                "isError": False,
                "structuredContent": {
                    "summary": summary,
                    "note": "Execution API unavailable; showing list summary only.",
                },
                "content": [],
            }
    return payload




_IN_PROGRESS_STATES = frozenset({"queued", "running", "pending", "inprogress", "in_progress", "processing"})
_TERMINAL_STATES = frozenset({"complete", "completed", "failed", "error", "cancelled", "canceled", "aborted"})


def _state_key(state: Any) -> str:
    return str(state or "").strip().lower()


def is_transaction_terminal(summary: dict[str, Any] | None) -> bool:
    if not summary:
        return False
    state = _state_key(summary.get("state"))
    if state in _TERMINAL_STATES:
        return True
    if state and state not in _IN_PROGRESS_STATES:
        return True
    return False


async def wait_for_transaction_summary(
    client: EdaMcpClient,
    transaction_id: int,
    *,
    timeout_s: float = 45.0,
    poll_interval_s: float = 0.75,
) -> dict[str, Any] | None:
    """Poll transaction list until the row leaves queued/running or timeout."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        last = await get_transaction_summary(client, transaction_id)
        if last and is_transaction_terminal(last):
            return last
        await asyncio.sleep(poll_interval_s)
    return last


async def get_transaction_summary(client: EdaMcpClient, transaction_id: int) -> dict[str, Any] | None:
    rows, _ = await list_transactions(client)
    return next((r for r in rows if str(r.get("transactionId")) == str(transaction_id)), None)


async def _eda_post(client: EdaMcpClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    config = client._token_provider._config
    token = await client._token_provider.get_access_token()
    url = f"{config.host}{path}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(verify=config.verify_ssl, timeout=120.0) as http:
        response = await http.post(url, headers=headers, json=body)
        response.raise_for_status()
        return response.json()


def _http_error_payload(exc: httpx.HTTPStatusError) -> dict[str, Any]:
    body: Any = None
    msg = str(exc)
    try:
        body = exc.response.json()
        if isinstance(body, dict):
            msg = str(body.get("message") or body.get("type") or body.get("error") or msg)
    except Exception:  # noqa: BLE001
        pass
    return {
        "isError": True,
        "structuredContent": body if isinstance(body, dict) else {"message": msg},
        "content": [{"type": "text", "text": msg}],
    }


async def _try_mcp_revert_restore(
    client: EdaMcpClient,
    action: str,
    transaction_id: int,
    *,
    dry_run: bool = False,
) -> dict[str, Any] | None:
    """Optional MCP tool fallback when REST is unavailable."""
    tool_names = {
        "revert": ("trans-revert-transaction", "trans-revert"),
        "restore": ("trans-restore-transaction", "trans-restore"),
    }.get(action, ())
    args = {"transactionId": int(transaction_id), "dryRun": bool(dry_run)}
    for name in tool_names:
        try:
            result = await client.call_tool_unvalidated(name, args)
            return _payload_from_result(result)
        except Exception:  # noqa: BLE001
            continue
    return None


async def revert_transaction(
    client: EdaMcpClient,
    transaction_id: int,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Revert a committed transaction (POST /core/transaction/v2/revert/{transactionId})."""
    tid = int(transaction_id)
    body = {"dryRun": bool(dry_run), "detailLevel": "standard"}
    try:
        data = await _eda_post(client, f"/core/transaction/v2/revert/{tid}", body)
        return {"isError": False, "structuredContent": data, "content": []}
    except httpx.HTTPStatusError as exc:
        mcp = await _try_mcp_revert_restore(client, "revert", tid, dry_run=dry_run)
        if mcp and not mcp.get("isError"):
            return mcp
        return _http_error_payload(exc)


async def restore_transaction(
    client: EdaMcpClient,
    transaction_id: int,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Restore cluster state to a past transaction (POST /core/transaction/v2/restore/{transactionId})."""
    tid = int(transaction_id)
    body = {"dryRun": bool(dry_run), "detailLevel": "standard"}
    try:
        data = await _eda_post(client, f"/core/transaction/v2/restore/{tid}", body)
        return {"isError": False, "structuredContent": data, "content": []}
    except httpx.HTTPStatusError as exc:
        mcp = await _try_mcp_revert_restore(client, "restore", tid, dry_run=dry_run)
        if mcp and not mcp.get("isError"):
            return mcp
        return _http_error_payload(exc)
