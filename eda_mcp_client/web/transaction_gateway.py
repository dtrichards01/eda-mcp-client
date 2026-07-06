"""Single entry point for EDA trans-post-transaction (deduplicated)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any

from eda_mcp_client.web.transaction_args import normalize_trans_post_transaction

logger = logging.getLogger(__name__)

_DEDUP_TTL_SEC = 60.0
_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_inflight: dict[str, asyncio.Task] = {}
_inflight_lock = asyncio.Lock()
_post_count = 0
_dedup_count = 0


def transaction_stats() -> dict[str, int]:
    return {"posts": _post_count, "deduplicated": _dedup_count, "cache_size": len(_cache)}


def _fingerprint(tx_args: dict[str, Any]) -> str:
    normalized, _ = normalize_trans_post_transaction(dict(tx_args))
    blob = json.dumps(normalized, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def mcp_result_to_dict(result: Any) -> dict[str, Any]:
    """Convert MCP CallToolResult to the dict shape used in tool traces."""
    content: list[dict[str, Any]] = []
    for block in getattr(result, "content", None) or []:
        if hasattr(block, "text"):
            content.append({"type": "text", "text": block.text})
        else:
            content.append({"type": type(block).__name__, "value": str(block)})
    structured = getattr(result, "structuredContent", None)
    if structured is None and content:
        for block in content:
            if block.get("type") == "text":
                try:
                    structured = json.loads(block["text"])
                    break
                except json.JSONDecodeError:
                    pass
    return {
        "isError": bool(getattr(result, "isError", False)),
        "content": content,
        "structuredContent": structured,
    }


def clear_transaction_cache() -> None:
    _cache.clear()
    _inflight.clear()


async def _post_transaction_once(client: Any, args: dict[str, Any], key: str) -> dict[str, Any]:
    global _post_count
    _post_count += 1
    logger.info("trans-post-transaction posting (fingerprint=%s? dryRun=%s)", key[:12], args.get("dryRun"))
    # Use unvalidated only: call_tool retries on structured-content schema errors after the
    # server has already executed the transaction, which creates duplicate EDA transactions.
    raw = await client.call_tool_unvalidated("trans-post-transaction", args)
    payload = mcp_result_to_dict(raw)
    now = time.monotonic()
    _cache[key] = (now, payload)
    return payload


async def post_transaction(client: Any, tx_args: dict[str, Any]) -> dict[str, Any]:
    """
    Post exactly one EDA transaction per unique tx_args within TTL.
    All workflow/template/agent paths must use this (via execute_tool).
    """
    global _dedup_count
    args, _ = normalize_trans_post_transaction(dict(tx_args))
    key = _fingerprint(args)
    now = time.monotonic()
    cached = _cache.get(key)
    if cached and (now - cached[0]) < _DEDUP_TTL_SEC:
        _dedup_count += 1
        logger.info("trans-post-transaction deduplicated (fingerprint=%s?)", key[:12])
        out = dict(cached[1])
        out["_deduplicated"] = True
        return out

    async with _inflight_lock:
        existing = _inflight.get(key)
        if existing is not None:
            task = existing
        else:
            task = asyncio.create_task(_post_transaction_once(client, args, key))
            _inflight[key] = task

    try:
        return await task
    finally:
        async with _inflight_lock:
            if _inflight.get(key) is task and task.done():
                del _inflight[key]

