"""FastAPI web UI for the EDA MCP client."""

from __future__ import annotations

import asyncio
import json
import hashlib
import time
import os

import httpx
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from eda_mcp_client.auth import load_auth_config
from eda_mcp_client.transactions import get_transaction_detail, list_transactions
from eda_mcp_client.web.chat import ChatConfig, format_error, run_chat
from eda_mcp_client.web.workflow_executor import undo_transaction_by_id
from eda_mcp_client.web.session import with_client

load_dotenv()

app = FastAPI(title="EDA MCP Client", version="0.1.0")
STATIC_DIR = __import__("pathlib").Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CallToolRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ReadResourceRequest(BaseModel):
    uri: str


class GetPromptRequest(BaseModel):
    name: str
    arguments: dict[str, str] = Field(default_factory=dict)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
async def status() -> dict[str, Any]:
    config = load_auth_config()
    try:
        tools = await with_client(lambda c: c.list_tools())
        return {
            "connected": True,
            "host": config.host,
            "user": config.username or "(EDA_TOKEN)",
            "tool_count": len(tools),
            "auto_refresh": bool(config.client_id and config.username),
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "connected": False,
            "host": config.host,
            "error": str(exc),
        }


@app.get("/api/tools")
async def list_tools() -> list[dict[str, Any]]:
    tools = await with_client(lambda c: c.list_tools())
    return [
        {
            "name": t.name,
            "title": t.title,
            "description": t.description,
            "inputSchema": t.inputSchema,
        }
        for t in tools
    ]


@app.post("/api/tools/call")
async def call_tool(body: CallToolRequest) -> dict[str, Any]:
    try:
        result = await with_client(lambda c: c.call_tool(body.name, body.arguments))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _tool_result_payload(result)

def _tool_result_payload(result) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for block in result.content:
        if hasattr(block, "text"):
            content.append({"type": "text", "text": block.text})
        else:
            content.append({"type": type(block).__name__, "value": str(block)})

    structured = result.structuredContent
    if structured is None and content:
        for block in content:
            if block.get("type") == "text":
                try:
                    structured = json.loads(block["text"])
                    break
                except json.JSONDecodeError:
                    pass

    return {
        "isError": result.isError,
        "content": content,
        "structuredContent": structured,
    }


@app.get("/api/transactions")
async def list_transactions_api() -> dict[str, Any]:
    try:
        rows, source = await with_client(list_transactions)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"transactions": rows, "count": len(rows), "source": source}


@app.get("/api/transactions/{transaction_id}")
async def get_transaction_api(transaction_id: int) -> dict[str, Any]:
    try:
        return await with_client(lambda c: get_transaction_detail(c, transaction_id))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/transactions/{transaction_id}/summary")
async def get_transaction_summary_api(transaction_id: int) -> dict[str, Any]:
    try:
        rows, _ = await with_client(list_transactions)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    match = next((r for r in rows if str(r.get("transactionId")) == str(transaction_id)), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Transaction {transaction_id} not found")
    return match




@app.post("/api/transactions/{transaction_id}/revert")
async def revert_transaction_api(transaction_id: int) -> dict[str, Any]:
    try:
        outcome = await with_client(
            lambda c: undo_transaction_by_id(c, transaction_id, restore=False)
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not outcome.get("ok"):
        raise HTTPException(status_code=400, detail=outcome.get("error") or "Revert failed")
    return outcome


@app.post("/api/transactions/{transaction_id}/restore")
async def restore_transaction_api(transaction_id: int) -> dict[str, Any]:
    try:
        outcome = await with_client(
            lambda c: undo_transaction_by_id(c, transaction_id, restore=True)
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if not outcome.get("ok"):
        raise HTTPException(status_code=400, detail=outcome.get("error") or "Restore failed")
    return outcome


@app.get("/api/resources")
async def list_resources() -> dict[str, Any]:
    async def fetch(client):
        resources = await client.list_resources()
        templates = await client.list_resource_templates()
        return resources, templates

    resources, templates = await with_client(fetch)
    return {
        "resources": [
            {
                "uri": str(r.uri),
                "name": r.name,
                "title": r.title,
                "description": r.description,
                "mimeType": r.mimeType,
            }
            for r in resources
        ],
        "templates": [
            {
                "uriTemplate": t.uriTemplate,
                "name": t.name,
                "title": t.title,
                "description": t.description,
                "mimeType": t.mimeType,
            }
            for t in templates
        ],
    }


@app.post("/api/resources/read")
async def read_resource(body: ReadResourceRequest) -> dict[str, Any]:
    try:
        result = await with_client(lambda c: c.read_resource(body.uri))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    contents: list[dict[str, Any]] = []
    for block in result.contents:
        if hasattr(block, "text"):
            contents.append({
                "uri": str(block.uri),
                "mimeType": block.mimeType,
                "text": block.text,
            })
        elif hasattr(block, "blob"):
            contents.append({
                "uri": str(block.uri),
                "mimeType": block.mimeType,
                "blobLength": len(block.blob),
            })
    return {"contents": contents}


class VnetTemplateBody(BaseModel):
    """VirtualNetwork template form payload."""

    model_config = ConfigDict(extra="allow")

    profile: str | None = None
    name: str | None = None
    namespace: str | None = None


@app.get("/api/templates/virtualnetwork")
async def api_vnet_template_schema():
    from eda_mcp_client.web.service_templates.virtualnetwork_template import template_schema
    return template_schema()


@app.post("/api/templates/virtualnetwork/preview")
async def preview_vnet_template(body: VnetTemplateBody) -> dict[str, Any]:
    from eda_mcp_client.web.service_templates.virtualnetwork_template import (
        build_virtualnetwork_cr,
        template_input_from_args,
        validate_vnet_template,
    )

    args = body.model_dump(exclude_none=True)
    inp = template_input_from_args(args)
    errors = validate_vnet_template(inp)
    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))
    try:
        cr = build_virtualnetwork_cr(inp)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "cr": cr, "profile": inp.profile}


@app.post("/api/templates/virtualnetwork/dry-run")
async def dry_run_vnet_template_api(body: VnetTemplateBody) -> dict[str, Any]:
    from eda_mcp_client.web.chat import ChatConfig, execute_tool
    from eda_mcp_client.web.service_templates.vnet_template_executor import try_vnet_template_from_args

    config = ChatConfig.load()
    verify_ssl = config.verify_ssl if config else True
    args = body.model_dump(exclude_none=True)

    async def _run(client):
        async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        return await try_vnet_template_from_args(_exec, client, args)

    try:
        return await with_client(_run)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=format_error(exc)) from exc


class VnetConfirmBody(BaseModel):
    workflow_pending: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/templates/virtualnetwork/confirm")
async def confirm_vnet_template_api(body: VnetConfirmBody) -> dict[str, Any]:
    from eda_mcp_client.web.chat import ChatConfig, execute_tool
    from eda_mcp_client.web.workflow_executor import apply_workflow_confirm

    config = ChatConfig.load()
    verify_ssl = config.verify_ssl if config else True
    pending = body.workflow_pending or {}
    if not isinstance(pending.get("tx_args"), dict):
        raise HTTPException(
            status_code=400,
            detail="No pending dry-run (workflow_pending.tx_args required). Run dry-run first.",
        )

    async def _run(client):
        async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args, verify_ssl=verify_ssl)

        outcome = await apply_workflow_confirm(_exec, client, pending)
        if not outcome.get("ok"):
            raise HTTPException(status_code=502, detail=outcome.get("error") or "Apply failed")
        tx_display = outcome.get("transaction_detail")
        reply = outcome.get("summary") or "Applied."
        if tx_display and tx_display.get("summary"):
            reply += f"\n\n**Transaction detail:** {tx_display['summary']}"
        return {
            "reply": reply,
            "summary": outcome.get("summary"),
            "tool_trace": outcome.get("trace") or [],
            "formatted_tables": [tx_display] if tx_display else [],
            "transaction_detail": tx_display,
            "workflow_pending": None,
            "applied": True,
            "transaction_id": outcome.get("transaction_id"),
        }

    try:
        return await with_client(_run)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=format_error(exc)) from exc



@app.get("/api/workflows")
async def list_workflows() -> dict[str, Any]:
    """MCP prompts plus WorkflowDefinition CRs for chat autocomplete."""
    from eda_mcp_client.web.chat import execute_tool

    async def _fetch(client):
        prompts_result = await client.list_prompts()
        prompts = [
            {
                "name": p.name,
                "description": p.description or "",
                "source": "mcp-prompt",
                "arguments": [
                    {
                        "name": a.name,
                        "required": a.required,
                        "description": a.description or "",
                    }
                    for a in (p.arguments or [])
                ],
            }
            for p in prompts_result
        ]
        defs_result = await execute_tool(
            client, "list_eda_resources", {"resource_type": "workflowdefinition"}
        )
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        return {"prompts": prompts, "definitions": definitions}

    try:
        return await with_client(_fetch)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/prompts")
async def list_prompts() -> list[dict[str, Any]]:
    prompts = await with_client(lambda c: c.list_prompts())
    return [
        {
            "name": p.name,
            "title": p.title,
            "description": p.description,
            "arguments": [
                {
                    "name": a.name,
                    "title": a.title,
                    "description": a.description,
                    "required": a.required,
                }
                for a in (p.arguments or [])
            ],
        }
        for p in prompts
    ]


@app.post("/api/prompts/get")
async def get_prompt(body: GetPromptRequest) -> dict[str, Any]:
    try:
        result = await with_client(lambda c: c.get_prompt(body.name, body.arguments))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    messages = []
    for message in result.messages:
        content = message.content
        if hasattr(content, "text"):
            messages.append({"role": message.role, "text": content.text})
        else:
            messages.append({"role": message.role, "content": str(content)})
    return {"description": result.description, "messages": messages}


def main() -> None:
  import uvicorn
  uvicorn.run("eda_mcp_client.web.app:app", host="0.0.0.0", port=8080, reload=False)


if __name__ == "__main__":
    main()

class ChatMessage(BaseModel):
    role: str
    content: str




_CHAT_DEDUP_TTL = 10.0
_chat_dedup_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_chat_inflight: dict[str, asyncio.Task] = {}
_chat_inflight_lock = asyncio.Lock()


def _chat_request_fingerprint(body: "ChatRequest") -> str:
    """Dedup key from last user message + workflow state (NOT request_id)."""
    last_user = ""
    for m in reversed(body.messages):
        if (m.role or "").strip().lower() == "user" and (m.content or "").strip():
            last_user = m.content.strip()
            break
    parts = [f"user:{last_user}", f"n:{len(body.messages)}"]
    if body.workflow_pending:
        parts.append("pending:" + json.dumps(body.workflow_pending, sort_keys=True, default=str))
    if body.workflow_applied:
        parts.append("applied:" + json.dumps(body.workflow_applied, sort_keys=True, default=str))
    blob = "\n".join(parts)
    return hashlib.sha256(blob.encode()).hexdigest()


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    workflow_pending: dict[str, Any] | None = None
    workflow_applied: dict[str, Any] | None = None
    request_id: str | None = None




def _ollama_reachable(config: ChatConfig | None) -> bool | None:
    if config is None or os.getenv("CHAT_PROVIDER", "ollama").lower() != "ollama":
        return None
    base = config.api_base.removesuffix("/v1")
    try:
        r = httpx.get(f"{base}/api/tags", timeout=2.0)
        return r.status_code == 200
    except Exception:
        return False

@app.get("/api/chat/status")
async def chat_status() -> dict[str, Any]:
    config = ChatConfig.load()
    return {
        "configured": config is not None,
        "model": config.model if config else None,
        "web_enabled": config.enable_web if config else False,
        "verify_ssl": config.verify_ssl if config else False,
        "provider": config.api_base if config else None,
        "backend": os.getenv("CHAT_PROVIDER", "ollama") if config else None,
        "ollama_reachable": _ollama_reachable(config),
        "agent_mode": config.agent_mode if config else "prefetch",
    }


@app.post("/api/chat")
async def chat(body: ChatRequest) -> dict[str, Any]:
    config = ChatConfig.load()
    if config is None:
        raise HTTPException(
            status_code=503,
            detail="Chat not configured. For OpenAI set CHAT_PROVIDER=openai and CHAT_API_KEY. For Ollama set CHAT_PROVIDER=ollama (default) and run ollama serve.",
        )
    if not body.messages:
        raise HTTPException(status_code=400, detail="messages required")
    user_messages = [{"role": m.role, "content": m.content} for m in body.messages if m.content.strip()]

    async def _run_chat(client):
        tools_raw = await client.list_tools()
        mcp_tools = [
            {
                "name": t.name,
                "title": t.title,
                "description": t.description,
                "inputSchema": t.inputSchema,
            }
            for t in tools_raw
        ]

        async def with_mcp(fn):
            return await fn(client)

        return await run_chat(
            config,
            user_messages,
            mcp_tools,
            with_mcp,
            body.workflow_pending,
            body.workflow_applied,
        )

    fp = _chat_request_fingerprint(body)
    now = time.monotonic()
    hit = _chat_dedup_cache.get(fp)
    if hit and (now - hit[0]) < _CHAT_DEDUP_TTL:
        cached = dict(hit[1])
        cached["_deduplicated_request"] = True
        return cached

    async def _execute_chat() -> dict[str, Any]:
        result = await with_client(_run_chat)
        _chat_dedup_cache[fp] = (time.monotonic(), result)
        return result

    async with _chat_inflight_lock:
        existing = _chat_inflight.get(fp)
        if existing is not None:
            task = existing
            is_waiter = True
        else:
            task = asyncio.create_task(_execute_chat())
            _chat_inflight[fp] = task
            is_waiter = False

    try:
        result = await task
        if is_waiter:
            out = dict(result)
            out["_deduplicated_request"] = True
            return out
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=format_error(exc)) from exc
    finally:
        async with _chat_inflight_lock:
            if _chat_inflight.get(fp) is task and task.done():
                del _chat_inflight[fp]

