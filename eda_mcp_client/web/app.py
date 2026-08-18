"""FastAPI web UI for the EDA MCP client."""

from __future__ import annotations

import asyncio
import contextlib
import json
import hashlib
import time
import os
import re

import httpx
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator

from eda_mcp_client.auth import load_auth_config
from eda_mcp_client.transactions import get_transaction_detail, list_transactions
from eda_mcp_client.web.chat import ChatConfig, format_error, run_chat, try_chat_meta_reply
from eda_mcp_client.web.workflow_executor import undo_transaction_by_id
from eda_mcp_client.web.session import with_client
from eda_mcp_client.web import auth_session
from eda_mcp_client.web.request_context import bind_request, reset_request

load_dotenv(override=True)  # project .env wins over stale shell exports

app = FastAPI(title="EDA MCP Client", version="0.1.0")

@app.middleware("http")
async def bind_http_request(request: Request, call_next):
    token = bind_request(request)
    try:
        if auth_session.web_auth_enabled() and request.url.path.startswith("/api/"):
            if not request.url.path.startswith("/api/auth/") and request.url.path != "/api/status":
                if auth_session.get_session(request) is None:
                    return JSONResponse(status_code=401, content={"detail": "Login required"})
        return await call_next(request)
    finally:
        reset_request(token)


from eda_mcp_client.paths import static_dir

STATIC_DIR = static_dir()
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class CallToolRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ReadResourceRequest(BaseModel):
    uri: str


class GetPromptRequest(BaseModel):
    name: str
    arguments: dict[str, str] = Field(default_factory=dict)


class FormatToolRequest(BaseModel):
    name: str
    result: dict[str, Any] = Field(default_factory=dict)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/status")
async def status(request: Request, response: Response) -> dict[str, Any]:
    from eda_mcp_client.web.auth_errors import is_session_expired, session_expired_detail

    config = load_auth_config()
    auth = auth_session.auth_config_payload(request)
    if auth.get("auth_enabled") and not auth.get("logged_in"):
        return {
            "connected": False,
            "host": config.host,
            "error": "Login required",
            "auth": auth,
        }
    try:
        tools = await with_client(lambda c: c.list_tools())
        return {
            "connected": True,
            "host": config.host,
            "user": (auth.get("user") or {}).get("username") or config.username or "(EDA_TOKEN)",
            "tool_count": len(tools),
            "auto_refresh": bool(config.client_id and config.username),
            "auth": auth,
        }
    except HTTPException as exc:
        if exc.status_code == 401 and exc.detail == "Login required":
            return {
                "connected": False,
                "host": config.host,
                "error": "Login required",
                "auth": auth_session.auth_config_payload(request),
            }
        expired = is_session_expired(exc)
        if expired:
            auth_session.clear_session_cookie(response, request)
        auth = auth_session.auth_config_payload(request)
        return {
            "connected": False,
            "host": config.host,
            "error": session_expired_detail(exc) if expired else str(exc.detail),
            "session_expired": expired,
            "auth": auth,
        }
    except Exception as exc:  # noqa: BLE001
        expired = is_session_expired(exc)
        if expired:
            auth_session.clear_session_cookie(response, request)
        auth = auth_session.auth_config_payload(request)
        return {
            "connected": False,
            "host": config.host,
            "error": session_expired_detail(exc) if expired else str(exc),
            "session_expired": expired,
            "auth": auth,
        }




@app.get("/api/nokia-docs/search")
async def api_nokia_docs_search(q: str = "", platform: str | None = None, limit: int = 8):
    from eda_mcp_client.web.nokia_docs import load_index, search_nokia_docs
    return {"version": load_index().get("version"), "query": q, "results": search_nokia_docs(q, limit=limit, platform=platform or None)}

@app.get("/api/nokia-docs/catalog")
async def api_nokia_docs_catalog():
    from eda_mcp_client.web.nokia_docs import load_index
    idx = load_index()
    return {"version": idx.get("version"), "focus": idx.get("focus"), "sources": idx.get("sources"), "count": len(idx.get("chapters") or []), "books": sorted({c.get("book") for c in idx.get("chapters") or [] if c.get("book")})}


class EqlAliasBody(BaseModel):
    id: str | None = None
    alias: str
    title: str | None = None
    description: str | None = None
    platform: str = "any"
    eql: str
    category: str | None = "general"
    enabled: bool = True
    cli_only: bool = False
    counter_only: bool = False
    note_only: bool = False


class EqlAliasUpdateBody(BaseModel):
    alias: str | None = None
    title: str | None = None
    description: str | None = None
    platform: str | None = None
    eql: str | None = None
    category: str | None = None
    enabled: bool | None = None
    cli_only: bool | None = None
    counter_only: bool | None = None
    note_only: bool | None = None


class CliToEqlRequest(BaseModel):
    cli: str
    platform: str | None = None
    live_validate: bool = False
    namespace: str | None = None


@app.get("/api/eql/aliases")
async def eql_aliases_list(
    platform: str | None = None,
    enabled_only: bool = False,
) -> dict[str, Any]:
    """List curated EQL aliases (durable JSON store with CRUD)."""
    from eda_mcp_client.web.eql_aliases import list_aliases, store_info

    items = list_aliases(platform=platform, enabled_only=enabled_only)
    return {"aliases": items, "store": store_info(), "platforms": ["normal", "srl", "sros", "any"]}


@app.post("/api/cli-to-eql")
async def cli_to_eql_api(body: CliToEqlRequest) -> dict[str, Any]:
    """Deterministic SRL/SROS CLI → EQL mapping (optional live validate)."""
    from eda_mcp_client.web.cli_eql_mapper import map_cli_to_eql
    from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace

    result = map_cli_to_eql(body.cli, platform_hint=body.platform)
    payload = result.to_dict()
    if body.live_validate and result.mappings:
        from eda_mcp_client.web.chat import execute_tool
        from eda_mcp_client.web.session import with_client

        eql = result.mappings[0].eql
        if body.namespace:
            eql = scope_eql_to_namespace(eql, body.namespace)
        try:
            raw = await with_client(lambda c: execute_tool(c, "run_eda_eql", {"eql": eql}))
            data = ((raw or {}).get("structuredContent") or {}).get("data") or []
            payload["validation"] = {
                "ok": True,
                "eql": eql,
                "rows": len(data) if isinstance(data, list) else 0,
                "columns": list(data[0].keys()) if isinstance(data, list) and data else [],
            }
        except Exception as exc:  # noqa: BLE001
            payload["validation"] = {"ok": False, "eql": eql, "error": str(exc)}
    return payload


@app.post("/api/eql/aliases")
async def eql_aliases_create(body: EqlAliasBody) -> dict[str, Any]:
    from eda_mcp_client.web.eql_aliases import create_alias

    try:
        entry = create_alias(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"alias": entry}


@app.put("/api/eql/aliases/{alias_id}")
async def eql_aliases_update(alias_id: str, body: EqlAliasUpdateBody) -> dict[str, Any]:
    from eda_mcp_client.web.eql_aliases import update_alias

    try:
        entry = update_alias(alias_id, body.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"alias not found: {alias_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"alias": entry}


@app.delete("/api/eql/aliases/{alias_id}")
async def eql_aliases_delete(alias_id: str) -> dict[str, Any]:
    """Soft-delete alias into trash (restorable)."""
    from eda_mcp_client.web.eql_aliases import delete_alias

    try:
        archived = delete_alias(alias_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"alias not found: {alias_id}") from exc
    return {"ok": True, "id": alias_id, "trashed": archived}


@app.get("/api/eql/aliases/trash")
async def eql_aliases_trash_list() -> dict[str, Any]:
    from eda_mcp_client.web.eql_aliases import list_trash

    items = list_trash()
    return {"aliases": items, "count": len(items)}


@app.post("/api/eql/aliases/trash/{alias_id}/restore")
async def eql_aliases_trash_restore(alias_id: str) -> dict[str, Any]:
    from eda_mcp_client.web.eql_aliases import restore_from_trash

    try:
        entry = restore_from_trash(alias_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"trash entry not found: {alias_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"alias": entry}


@app.delete("/api/eql/aliases/trash/{alias_id}")
async def eql_aliases_trash_purge(alias_id: str) -> dict[str, Any]:
    from eda_mcp_client.web.eql_aliases import purge_trash

    removed = purge_trash(alias_id)
    if not removed:
        raise HTTPException(status_code=404, detail=f"trash entry not found: {alias_id}")
    return {"ok": True, "id": alias_id, "removed": removed}


@app.post("/api/eql/aliases/reset")
async def eql_aliases_reset() -> dict[str, Any]:
    """Reset alias store to shipped seed (destructive)."""
    from eda_mcp_client.web.eql_aliases import reset_to_seed

    items = reset_to_seed()
    return {"aliases": items, "count": len(items)}


@app.get("/api/eql/nodes")
async def eql_managed_nodes(namespace: str | None = None) -> dict[str, Any]:
    """TopoNode inventory for compare multi-select (not hard-coded presets)."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace

    ns = (namespace or "").strip() or None
    eql = (
        ".namespace.resources.cr.core_eda_nokia_com.v1.toponode "
        "fields [name, .namespace.name, spec.operatingSystem, status.node-state]"
    )
    eql = scope_eql_to_namespace(eql, ns)
    try:
        result = await with_client(lambda c: execute_tool(c, "run_eda_eql", {"eql": eql}))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"failed to list TopoNodes: {exc}") from exc

    rows: list[Any] = []
    if isinstance(result, dict):
        sc = result.get("structuredContent") or {}
        if isinstance(sc, dict) and isinstance(sc.get("data"), list):
            rows = sc["data"]
        elif isinstance(result.get("data"), list):
            rows = result["data"]
        elif isinstance(result.get("rows"), list):
            rows = result["rows"]
        elif isinstance(result.get("result"), list):
            rows = result["result"]
        nested = result.get("result")
        if not rows and isinstance(nested, dict):
            nsc = nested.get("structuredContent") or {}
            if isinstance(nsc, dict) and isinstance(nsc.get("data"), list):
                rows = nsc["data"]
    elif isinstance(result, list):
        rows = result

    nodes = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = row.get("name") or row.get(".namespace.resources.cr.core_eda_nokia_com.v1.toponode.name")
        if not name or name in seen:
            continue
        seen.add(str(name))
        # EQL may return flat dotted keys OR nested objects:
        #   {"spec.operatingSystem": "srl"}  vs  {"spec": {"operatingSystem": "srl"}}
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        status = row.get("status") if isinstance(row.get("status"), dict) else {}
        os_val = (
            row.get("spec.operatingSystem")
            or row.get("status.operatingSystem")
            or row.get("operatingSystem")
            or row.get("os")
            or spec.get("operatingSystem")
            or status.get("operatingSystem")
            or ""
        )
        state_val = (
            row.get("status.node-state")
            or row.get("node-state")
            or status.get("node-state")
            or status.get("nodeState")
            or ""
        )
        nodes.append(
            {
                "name": str(name),
                "namespace": row.get(".namespace.name") or row.get("namespace") or ns,
                "os": str(os_val).strip(),
                "state": str(state_val).strip(),
            }
        )
    nodes.sort(key=lambda n: n["name"])
    return {"nodes": nodes, "count": len(nodes), "namespace": ns}


@app.get("/api/eql/platform-info")
async def eql_platform_info(eql: str, platform: str | None = None) -> dict[str, Any]:
    """Platform applicability + cross-platform equivalents for an EQL query.

    Drives Diff node gating (which nodes can possibly return rows) and the
    "use the SRL/SROS/normalized equivalent" suggestions.
    """
    from eda_mcp_client.web.platform_matrix import platform_info

    return platform_info(eql or "", platform)


@app.get("/api/eql/platform-matrix")
async def eql_platform_matrix() -> dict[str, Any]:
    """Normalized vs SRL vs SROS coverage matrix (audit reference)."""
    from eda_mcp_client.web.platform_matrix import matrix_rows

    rows = matrix_rows()
    return {"rows": rows, "count": len(rows)}


class IpPrefixCatalogBody(BaseModel):
    id: str | None = None
    title: str
    description: str | None = None
    platform: str | None = "normal"
    group: str | None = "general"
    eql: str
    view_key: str | None = None
    enabled: bool | None = True


class IpPrefixCatalogUpdateBody(BaseModel):
    title: str | None = None
    description: str | None = None
    platform: str | None = None
    group: str | None = None
    eql: str | None = None
    view_key: str | None = None
    enabled: bool | None = None


@app.get("/api/ip-prefix-catalog")
async def ip_prefix_catalog_list(
    platform: str | None = None,
    enabled_only: bool = False,
) -> dict[str, Any]:
    """List curated IP-prefix EQL catalog (durable JSON store with CRUD)."""
    from eda_mcp_client.web.ip_prefix_catalog import list_entries, store_info

    items = list_entries(platform=platform, enabled_only=enabled_only)
    return {"entries": items, "store": store_info(), "platforms": ["normal", "srl", "sros"]}


@app.post("/api/ip-prefix-catalog")
async def ip_prefix_catalog_create(body: IpPrefixCatalogBody) -> dict[str, Any]:
    from eda_mcp_client.web.ip_prefix_catalog import create_entry

    try:
        entry = create_entry(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"entry": entry}


@app.put("/api/ip-prefix-catalog/{entry_id}")
async def ip_prefix_catalog_update(entry_id: str, body: IpPrefixCatalogUpdateBody) -> dict[str, Any]:
    from eda_mcp_client.web.ip_prefix_catalog import update_entry

    try:
        entry = update_entry(entry_id, body.model_dump(exclude_unset=True))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"entry not found: {entry_id}") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"entry": entry}


@app.delete("/api/ip-prefix-catalog/{entry_id}")
async def ip_prefix_catalog_delete(entry_id: str) -> dict[str, Any]:
    from eda_mcp_client.web.ip_prefix_catalog import delete_entry

    try:
        delete_entry(entry_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"entry not found: {entry_id}") from exc
    return {"ok": True, "id": entry_id}


@app.post("/api/ip-prefix-catalog/reset")
async def ip_prefix_catalog_reset() -> dict[str, Any]:
    from eda_mcp_client.web.ip_prefix_catalog import reset_to_seed

    items = reset_to_seed()
    return {"entries": items, "count": len(items)}



@app.get("/api/eql-paths")
async def eql_paths_api() -> dict[str, Any]:
    """EQL surface map: cluster, namespace CRs, node state, alarms, allocations."""
    from eda_mcp_client.web.eql_path_registry import registry_catalog

    return registry_catalog()


@app.get("/api/eql/suggest")
async def eql_suggest_api(q: str = "", limit: int = 30, cursor: int | None = None) -> dict[str, Any]:
    """Autocomplete and NL suggestions for the EQL tab.

    Prefer native EDA autocomplete, fallback to local registry suggestions.
    """
    from eda_mcp_client.web.eql_path_registry import eql_suggest, _path_has_child_segments
    from eda_mcp_client.web.request_context import get_request

    async def _native() -> dict[str, Any] | None:
        if os.getenv("EDA_NATIVE_AUTOCOMPLETE", "true").lower() not in {"1", "true", "yes"}:
            return None
        prefix = (q or "")
        if cursor is not None and cursor >= 0:
            prefix = prefix[: min(cursor, len(prefix))]
        prefix = prefix.rstrip("\n")
        if not prefix.strip():
            return None

        request = get_request()
        if request is None and auth_session.web_auth_enabled():
            return None
        provider = await auth_session.resolve_token_provider(request)
        token = await provider.get_access_token()
        cfg = load_auth_config()
        url = f"{cfg.host.rstrip('/')}/core/query/v1/eql/autocomplete"

        try:
            async with httpx.AsyncClient(verify=cfg.verify_ssl, timeout=8.0) as client:
                resp = await client.get(
                    url,
                    params={"query": prefix},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
                if resp.status_code != 200:
                    return None
                body = resp.json()
        except Exception:
            return None

        raw_items = body.get("completions") or []
        if not raw_items:
            return None

        def build_eql(prefix_text: str, completion: str, native_token: str) -> str:
            delimiters = (" ", chr(10), chr(9), "(", ")", ",")
            i = len(prefix_text)
            while i > 0 and prefix_text[i - 1] not in delimiters:
                i -= 1
            head = prefix_text[:i]
            token_text = prefix_text[i:]
            comp = completion or ""
            # Native endpoint returns full dotted token path.
            if token_text.startswith(".") and native_token.startswith("."):
                return head + native_token
            if not token_text:
                return head + comp
            return head + comp


        suggestions: list[dict[str, Any]] = []
        seen: set[str] = set()
        max_items = min(max(limit, 1), 80)
        for item in raw_items:
            completion = str(item.get("completion") or "").strip("\n")
            token_text = str(item.get("token") or completion)
            if not completion:
                continue
            eql_full = build_eql(prefix, completion, token_text)
            eql_full = re.sub(r"\s+", " ", eql_full).rstrip()
            if not eql_full or eql_full in seen:
                continue
            seen.add(eql_full)
            low = completion.strip().lower()
            ctype = "segment"
            if low in {"where", "where ", "fields", "fields ", "order", "order ", "limit", "delta", "sample"}:
                ctype = "action"
            elif not (completion.startswith(".") or token_text.startswith(".")):
                ctype = "filter"
            suggestions.append(
                {
                    "key": f"native:{token_text}:{len(suggestions)}",
                    "label": token_text,
                    "description": "EDA native autocomplete",
                    "surface": "native",
                    "kind": "path",
                    "eql": eql_full,
                    "path": token_text,
                    "tool": "run_eda_eql",
                    "arguments": {"eql": eql_full},
                    "completion_type": ctype,
                    "cursor_after": len(eql_full),
                }
            )
            if len(suggestions) >= max_items:
                break

        if not suggestions:
            return None
        mode = "filter" if all(s.get("completion_type") in {"filter", "action"} for s in suggestions[:5]) else "path"
        return {"mode": mode, "suggestions": suggestions, "source": "native"}

    native = await _native()
    if native:
        native["source"] = "native"
        return native

    q_local = q
    if q_local and q_local.endswith("."):
        base = q_local.rstrip(".")
        if base.startswith(".") and not _path_has_child_segments(base):
            q_local = base
    local = eql_suggest(q_local, limit=min(limit, 50), cursor=cursor)
    local["source"] = "local"
    return local



class EqlRunRequest(BaseModel):
    eql: str | None = None
    tool: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    preserve_fields: bool = False


@app.post("/api/eql/run")
async def eql_run_api(body: EqlRunRequest) -> dict[str, Any]:
    """Execute EQL or a local view tool from the EQL tab / chat chips."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.eql_path_registry import _normalize_eql_path

    tool = (body.tool or "eql").strip()
    args = dict(body.arguments or {})
    if tool in ("eql", "run_eda_eql"):
        eql = _normalize_eql_path((body.eql or args.get("eql") or "").strip())
        if not eql:
            raise HTTPException(status_code=400, detail="eql is required")
        args = {"eql": eql, "preserve_fields": body.preserve_fields}
        tool = "run_eda_eql"
    try:
        result = await with_client(lambda c: execute_tool(c, tool, args))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return result


@app.websocket("/api/eql/stream")
async def eql_stream_ws(websocket: WebSocket) -> None:
    """Live EQL: native EDA `/events` stream, with polling fallback.

    Tokens stay server-side — the browser authenticates with its session cookie only.
    """
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.eql_filters import prepare_eql_for_execution
    from eda_mcp_client.web.eql_path_registry import _normalize_eql_path
    from eda_mcp_client.web.eql_stream import EqlLiveStream

    await websocket.accept()

    if auth_session.web_auth_enabled() and auth_session.get_session(websocket) is None:
        await websocket.send_json({"type": "error", "message": "Session expired. Please sign in again.", "auth": True})
        await websocket.close(code=4401)
        return

    stream: EqlLiveStream | None = None
    stream_task: asyncio.Task | None = None

    async def emit(payload: dict[str, Any]) -> None:
        await websocket.send_json(payload)

    async def stop_stream() -> None:
        nonlocal stream, stream_task
        if stream is not None:
            stream.stop()
        if stream_task is not None:
            stream_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await stream_task
        stream, stream_task = None, None

    try:
        while True:
            try:
                message = await websocket.receive_json()
            except (WebSocketDisconnect, RuntimeError):
                break
            except Exception:  # noqa: BLE001
                continue

            action = str((message or {}).get("action") or "").lower()

            if action == "stop":
                await stop_stream()
                await websocket.send_json({"type": "status", "state": "stopped", "detail": "stopped by user"})
                continue

            if action == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if action != "start":
                continue

            await stop_stream()

            eql = _normalize_eql_path(str((message or {}).get("eql") or "").strip())
            if not eql:
                await websocket.send_json({"type": "error", "message": "eql is required"})
                continue

            preserve_fields = bool((message or {}).get("preserve_fields"))
            prepared_eql = prepare_eql_for_execution(eql, preserve_fields=preserve_fields)

            try:
                provider = await auth_session.resolve_token_provider(websocket)
            except HTTPException as exc:
                await websocket.send_json(
                    {"type": "error", "message": str(exc.detail), "auth": exc.status_code == 401}
                )
                continue

            async def single_shot(query: str, _provider=provider, _preserve=preserve_fields) -> dict[str, Any]:
                from eda_mcp_client.client import EdaMcpClient

                client = EdaMcpClient(token_provider=_provider, shared_auth=False)
                async with client.connect():
                    return await execute_tool(
                        client,
                        "run_eda_eql",
                        {"eql": query, "preserve_fields": _preserve},
                    )

            mode = str((message or {}).get("mode") or "auto").lower()
            stream = EqlLiveStream(
                prepared_eql,
                provider=provider,
                emit=emit,
                mode=mode,
                poll_interval_ms=(message or {}).get("poll_interval_ms"),
                single_shot=single_shot,
            )

            # Pre-flight single-shot: validates the EQL, gives instant results, and
            # provides the row-count evidence used to detect a non-streamable path.
            try:
                baseline = await single_shot(prepared_eql)
                rows = (baseline.get("structuredContent") or {}).get("data") or []
                stream.set_baseline(len(rows))
                await websocket.send_json(
                    {
                        "type": "snapshot",
                        "reason": "initial",
                        "transport": "query",
                        "eql": eql,
                        "result": baseline,
                        "row_ids": [],
                        "row_flags": [],
                        "counts": {"added": 0, "changed": 0, "removed": 0},
                        "row_count": len(rows),
                        "synced": False,
                        "ts": time.time(),
                    }
                )
            except Exception as exc:  # noqa: BLE001
                await websocket.send_json({"type": "error", "message": format_error(exc)})
                stream = None
                continue

            stream_task = asyncio.create_task(stream.run())
    finally:
        await stop_stream()
        with contextlib.suppress(Exception):
            await websocket.close()


@app.get("/api/cr-catalog")
async def cr_catalog_api() -> dict[str, Any]:
    """All EDA custom resource types for tool form dropdowns."""
    from eda_mcp_client.web.cr_catalog import CR_CATALOG

    types = [
        {
            "key": cr.key,
            "label": cr.label,
            "group": cr.group,
            "version": cr.version,
            "kind": cr.kind,
            "category": cr.group.removesuffix("_eda_nokia_com").replace("_", " "),
        }
        for cr in CR_CATALOG
    ]
    return {"types": types, "count": len(types)}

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
    from eda_mcp_client.web.chat import execute_tool

    try:
        return await with_client(lambda c: execute_tool(c, body.name, body.arguments))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=format_error(exc)) from exc

def _tool_result_payload(result) -> dict[str, Any]:
    from eda_mcp_client.web.tool_results import tool_result_payload

    return tool_result_payload(result)




@app.post("/api/tools/format")
async def format_tool_result(body: FormatToolRequest) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import format_tool_display

    return format_tool_display(body.name, body.result)


@app.get("/api/namespaces")
async def list_namespaces_api() -> dict[str, Any]:
    """List EDA namespaces for EQL form dropdown."""
    from eda_mcp_client.web.eql_namespace import NAMESPACES_EQL
    from eda_mcp_client.web.tool_results import rows_from_tool_result

    try:
        result = await with_client(lambda c: c.call_tool("eql", {"eql": NAMESPACES_EQL}))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    payload = _tool_result_payload(result)
    rows = rows_from_tool_result(payload)
    names: list[str] = []
    seen: set[str] = set()
    for row in rows:
        name = str(row.get("name") or (row.get("metadata") or {}).get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    names.sort()
    return {"namespaces": names, "count": len(names)}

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




@app.get("/api/local-resources")
async def list_local_resources_api() -> dict[str, Any]:
    from eda_mcp_client.web.local_resources import list_local_resources

    items = list_local_resources()
    return {"resources": items, "count": len(items)}


def _verify_ssl_for_docs() -> bool:
    try:
        from eda_mcp_client.web.chat import ChatConfig

        cfg = ChatConfig.load()
        if cfg is not None:
            return cfg.verify_ssl
    except Exception:  # noqa: BLE001
        pass
    return True


async def _read_docs_topic(topic: str, *, uri: str | None = None) -> dict[str, Any]:
    from eda_mcp_client.web.eda_docs import (
        docs_url_for_topic,
        fetch_eda_docs_markdown,
        format_docs_result,
    )

    verify_ssl = _verify_ssl_for_docs()
    url = docs_url_for_topic(topic)
    text = await fetch_eda_docs_markdown(url, verify_ssl=verify_ssl)
    payload = format_docs_result(topic, url, text)
    return {
        "uri": uri or f"local://docs/{topic}",
        "title": payload["title"],
        "summary": payload["summary"],
        "markdown": payload["markdown"],
        "url": url,
        "topic": topic,
        "mimeType": "text/markdown",
        "contents": [{"uri": url, "mimeType": "text/markdown", "text": text}],
    }


async def _read_http_resource(url: str) -> dict[str, Any]:
    from eda_mcp_client.web.eda_docs import fetch_eda_docs_markdown, format_docs_result

    verify_ssl = _verify_ssl_for_docs()
    text = await fetch_eda_docs_markdown(url, verify_ssl=verify_ssl)
    topic = url.rstrip("/").split("/")[-1] or "page"
    payload = format_docs_result(topic, url, text)
    return {
        "uri": url,
        "title": payload["title"],
        "summary": payload["summary"],
        "markdown": payload["markdown"],
        "url": url,
        "mimeType": "text/markdown",
        "contents": [{"uri": url, "mimeType": "text/markdown", "text": text}],
    }


def _mcp_resource_payload(result, *, uri: str) -> dict[str, Any]:
    contents: list[dict[str, Any]] = []
    markdown: str | None = None
    for block in result.contents:
        if hasattr(block, "text"):
            entry = {
                "uri": str(block.uri),
                "mimeType": block.mimeType,
                "text": block.text,
            }
            contents.append(entry)
            mime = (block.mimeType or "").lower()
            if markdown is None and block.text:
                if "markdown" in mime:
                    markdown = block.text
                elif "html" in mime:
                    from eda_mcp_client.web.eda_docs import html_to_markdown

                    markdown = html_to_markdown(block.text)
                elif "text" in mime or not mime:
                    markdown = block.text
        elif hasattr(block, "blob"):
            contents.append({
                "uri": str(block.uri),
                "mimeType": block.mimeType,
                "blobLength": len(block.blob),
            })
    payload: dict[str, Any] = {"uri": uri, "contents": contents}
    if markdown:
        payload["markdown"] = markdown
        payload["mimeType"] = "text/markdown"
    return payload

@app.post("/api/resources/read")
async def read_resource(body: ReadResourceRequest) -> dict[str, Any]:
    from eda_mcp_client.web.local_resources import topic_from_uri

    uri = (body.uri or "").strip()
    if not uri:
        raise HTTPException(status_code=400, detail="URI required")

    if uri.startswith("http://") or uri.startswith("https://"):
        try:
            return await _read_http_resource(uri)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    topic = topic_from_uri(uri)
    if topic is not None:
        try:
            return await _read_docs_topic(topic, uri=uri)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        result = await with_client(lambda c: c.read_resource(uri))
    except Exception as exc:  # noqa: BLE001
        fallback = topic_from_uri(uri)
        if fallback:
            try:
                return await _read_docs_topic(fallback, uri=uri)
            except Exception:
                pass
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return _mcp_resource_payload(result, uri=uri)


class VnetTemplateBody(BaseModel):
    """VirtualNetwork template form payload."""

    model_config = ConfigDict(extra="allow")

    profile: str | None = None
    name: str | None = None
    namespace: str | None = None




@app.get("/api/templates/virtualnetwork/options")
async def vnet_template_options(kind: str, namespace: str = "") -> dict[str, Any]:
    """List Filter, IngressPolicy, or EgressPolicy CR names for VirtualNetwork template dropdowns."""
    from eda_mcp_client.web.cr_catalog import CR_CATALOG
    from eda_mcp_client.web.tool_results import rows_from_tool_result

    kind_l = (kind or "").strip().lower()
    if kind_l == "filter":
        cr = next(c for c in CR_CATALOG if c.key == "filter")
    elif kind_l in ("qos", "ingresspolicy", "ingress-policy"):
        cr = next(c for c in CR_CATALOG if c.key == "ingresspolicy")
    elif kind_l in ("egress_qos", "egresspolicy", "egress-policy"):
        cr = next(c for c in CR_CATALOG if c.key == "egresspolicy")
    else:
        raise HTTPException(status_code=400, detail="kind must be filter, qos, or egress_qos")

    ns = (namespace or "").strip()

    try:
        result = await with_client(lambda c: c.call_tool("list-eda-resources", cr.list_args("all")))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    payload = _tool_result_payload(result)
    rows = rows_from_tool_result(payload)
    names: list[str] = []
    seen: set[str] = set()
    for row in rows:
        row_ns = str(
            row.get(".namespace.name")
            or (row.get("metadata") or {}).get("namespace")
            or ""
        ).strip()
        if ns and row_ns and row_ns != ns:
            continue
        name = str(row.get("name") or (row.get("metadata") or {}).get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    names.sort()
    return {"kind": kind_l, "namespace": ns or None, "options": names, "count": len(names)}

@app.get("/api/templates/virtualnetwork")
async def api_vnet_template_schema(request: Request):
    from eda_mcp_client.web.field_policy import annotate_schema, get_request_groups
    from eda_mcp_client.web.service_templates.virtualnetwork_template import template_schema

    schema = template_schema()
    groups = get_request_groups(request)
    return annotate_schema("virtualnetwork", schema, groups)


@app.post("/api/templates/virtualnetwork/preview")
async def preview_vnet_template(request: Request, body: VnetTemplateBody) -> dict[str, Any]:
    from eda_mcp_client.web.service_templates.virtualnetwork_template import (
        build_virtualnetwork_cr,
        template_input_from_args,
        validate_vnet_template,
    )

    from eda_mcp_client.web.field_policy import enforce_writable_args_http, get_request_groups

    args = enforce_writable_args_http(
        "virtualnetwork",
        body.model_dump(exclude_none=True),
        get_request_groups(request),
    )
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
async def dry_run_vnet_template_api(request: Request, body: VnetTemplateBody) -> dict[str, Any]:
    from eda_mcp_client.web.chat import ChatConfig, execute_tool
    from eda_mcp_client.web.service_templates.vnet_template_executor import try_vnet_template_from_args

    config = ChatConfig.load()
    verify_ssl = config.verify_ssl if config else True
    from eda_mcp_client.web.field_policy import enforce_writable_args_http, get_request_groups

    args = enforce_writable_args_http(
        "virtualnetwork",
        body.model_dump(exclude_none=True),
        get_request_groups(request),
    )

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




@app.get("/api/prompts/form-schema")
async def prompt_form_schema(name: str) -> dict[str, Any]:
    """Form fields for a named MCP prompt (diagnostic workflows get full CR schema)."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.workflow_form_builder import schema_fields_for_prompt, is_diagnostic_prompt
    from eda_mcp_client.web.workflow_wizard import build_prompt_catalog, mcp_prompt_entries

    async def _fetch(client):
        prompts = await client.list_prompts()
        defs_result = await execute_tool(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        from eda_mcp_client.web.workflow_wizard import build_workflows_catalog

        catalog = build_prompt_catalog(prompts, definitions)
        for p in catalog.get("prompts") or []:
            if p.get("name") == name:
                return p
        wf_catalog = build_workflows_catalog(prompts, definitions)
        for p in wf_catalog.get("workflows") or []:
            if p.get("name") == name:
                return p
        if is_diagnostic_prompt(name):
            return {
                "name": name,
                "form_schema": schema_fields_for_prompt(name),
                "run_mode": "start_workflow",
            }
        for row in mcp_prompt_entries(prompts):
            if row.get("name") == name:
                return row
        raise HTTPException(status_code=404, detail=f"Prompt `{name}` not found")

    try:
        return await with_client(_fetch)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/prompts/options")
async def prompt_field_options(field: str, namespace: str = "eda") -> dict[str, Any]:
    """Dynamic dropdown options (namespaces, ISLs, ???) for prompt forms."""
    from eda_mcp_client.web.chat import execute_tool

    async def _fetch(client):
        f = (field or "").lower()
        if f in ("namespace", "namespaces"):
            ns_result = await execute_tool(
                client,
                "eql",
                {"eql": '.namespace.resources.cr.core_eda_nokia_com.v1.namespace fields [name]'},
            )
            names: list[str] = []
            if isinstance(ns_result, dict):
                sc = ns_result.get("structuredContent") or ns_result
                data = sc.get("data") if isinstance(sc, dict) else None
                if isinstance(data, list):
                    for row in data:
                        if isinstance(row, dict):
                            n = row.get("name") or (row.get("metadata") or {}).get("name")
                            if n:
                                names.append(str(n))
            return {"field": field, "options": sorted(set(names)) or ["eda"]}

        if f in ("node", "nodes", "toponode", "toponodes"):
            from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace

            eql = (
                ".namespace.resources.cr.core_eda_nokia_com.v1.toponode "
                "fields [name, spec.operatingSystem]"
            )
            eql = scope_eql_to_namespace(eql, namespace or None)
            node_result = await execute_tool(client, "run_eda_eql", {"eql": eql})
            options: list[dict[str, str]] = []
            rows: list[Any] = []
            if isinstance(node_result, dict):
                sc = node_result.get("structuredContent") or node_result
                if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                    rows = sc["data"]
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                nname = row.get("name") or ""
                if not nname:
                    continue
                os_val = row.get("spec.operatingSystem") or row.get("operatingSystem") or ""
                label = f"{nname} ({os_val})" if os_val else str(nname)
                options.append({"value": str(nname), "label": label})
            options.sort(key=lambda o: o["value"])
            return {"field": field, "namespace": namespace, "options": options}

        if f in ("fabric", "fabrics"):
            from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace

            eql = ".namespace.resources.cr.fabrics_eda_nokia_com.v1.fabric fields [name]"
            eql = scope_eql_to_namespace(eql, namespace or None)
            fab_result = await execute_tool(client, "run_eda_eql", {"eql": eql})
            options: list[dict[str, str]] = []
            rows: list[Any] = []
            if isinstance(fab_result, dict):
                sc = fab_result.get("structuredContent") or fab_result
                if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                    rows = sc["data"]
            for row in rows or []:
                if not isinstance(row, dict):
                    continue
                fname = row.get("name") or ""
                if fname:
                    options.append({"value": str(fname), "label": str(fname)})
            options.sort(key=lambda o: o["value"])
            return {"field": field, "namespace": namespace, "options": options}

        if f in ("isl", "isls", "interswitchlinks", "interswitchlink"):
            isl_result = await execute_tool(
                client,
                "list_eda_resources",
                {"resource_type": "isl", "namespace": namespace},
            )
            options: list[dict[str, str]] = []
            if isinstance(isl_result, dict):
                sc = isl_result.get("structuredContent") or isl_result
                data = sc.get("data") if isinstance(sc, dict) else None
                if isinstance(data, list):
                    for row in data:
                        if not isinstance(row, dict):
                            continue
                        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
                        iname = row.get("name") or meta.get("name") or ""
                        if iname:
                            options.append({"value": str(iname), "label": str(iname)})
            return {"field": field, "namespace": namespace, "options": options}

        return {"field": field, "options": []}

    try:
        return await with_client(_fetch)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc

@app.get("/api/workflow-wizard")
async def workflow_wizard_api() -> dict[str, Any]:
    """MCP prompts from cluster (prompts/list) with workflow form schemas."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.workflow_wizard import build_prompt_catalog

    async def _fetch(client):
        prompts = await client.list_prompts()
        defs_result = await execute_tool(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        return build_prompt_catalog(prompts, definitions)

    try:
        return await with_client(_fetch)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/diagnostic-workflows")
async def list_diagnostic_workflows_api() -> dict[str, Any]:
    """Diagnostic workflows for Workflows tab (start_workflow, dry-run default)."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.workflow_wizard import build_workflows_catalog

    async def _fetch(client):
        prompts = await client.list_prompts()
        defs_result = await execute_tool(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        return build_workflows_catalog(prompts, definitions)

    try:
        return await with_client(_fetch)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/prompts")
async def list_prompts() -> dict[str, Any]:
    """Real MCP prompts from server (same source as Prompts tab)."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.workflow_wizard import build_prompt_catalog

    async def _fetch(client):
        prompts = await client.list_prompts()
        defs_result = await execute_tool(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
        definitions = []
        if isinstance(defs_result, dict):
            sc = defs_result.get("structuredContent") or defs_result
            if isinstance(sc, dict) and isinstance(sc.get("data"), list):
                definitions = sc["data"]
        return build_prompt_catalog(prompts, definitions)

    try:
        return await with_client(_fetch)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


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
    from eda_mcp_client.launcher import load_env, run_web

    load_env()
    import os

    host = os.getenv("EDA_MCP_WEB_HOST", "0.0.0.0")
    port = int(os.getenv("EDA_MCP_WEB_PORT", "8080"))
    run_web(host, port)


if __name__ == "__main__":
    main()



# --- Human login (Keycloak via EDA httpproxy) ---


class LoginBody(BaseModel):
    username: str
    password: str


@app.get("/api/auth/config")
async def auth_config(request: Request) -> dict[str, Any]:
    return auth_session.auth_config_payload(request)


@app.get("/api/auth/whoami")
async def auth_whoami(request: Request) -> dict[str, Any]:
    auth = auth_session.auth_config_payload(request)
    session = auth_session.get_request_user(request)
    return {
        "auth_enabled": auth.get("auth_enabled", False),
        "logged_in": session is not None,
        "login_mode": auth.get("login_mode"),
        "user": auth_session.session_public_view(session),
        "host": auth.get("host"),
    }


@app.get("/api/auth/login")
async def auth_login() -> RedirectResponse:
    if auth_session.web_login_mode() != "oauth":
        return RedirectResponse("/", status_code=302)
    config = load_auth_config()
    return RedirectResponse(auth_session.build_authorize_url(config), status_code=302)


@app.get("/api/auth/callback")
async def auth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> RedirectResponse:
    if error:
        msg = error.replace("_", " ").replace(" ", "+")
        if error_description:
            desc = error_description.replace("_", " ").replace(" ", "+")
            return RedirectResponse(f"/?login_error=Keycloak+login+failed:+{msg}:+{desc}", status_code=302)
        return RedirectResponse(f"/?login_error=Keycloak+login+failed:+{msg}", status_code=302)
    if not code or not state:
        return RedirectResponse("/?login_error=Missing+code+or+state", status_code=302)
    if auth_session.web_login_mode() != "oauth":
        return RedirectResponse("/", status_code=302)
    config = load_auth_config()
    try:
        session = await auth_session.exchange_code(config, code, state)
    except HTTPException as exc:
        detail = str(exc.detail or "login failed").replace(" ", "+")
        return RedirectResponse(f"/?login_error={detail}", status_code=302)
    except Exception:
        # Avoid 500 loops on callback errors; return to app with hint.
        return RedirectResponse("/?login_error=OAuth+callback+failed", status_code=302)
    response = RedirectResponse("/", status_code=302)
    auth_session.attach_session_cookie(response, session)
    return response


@app.post("/api/auth/login")
async def auth_login_password(body: LoginBody, response: Response) -> dict[str, Any]:
    if auth_session.web_login_mode() != "password":
        raise HTTPException(
            status_code=404,
            detail="Password login disabled. Use Sign in with Keycloak.",
        )
    config = load_auth_config()
    session = await auth_session.login_with_password(config, body.username, body.password)
    auth_session.attach_session_cookie(response, session)
    return {"ok": True, "user": auth_session.session_public_view(session)}


@app.post("/api/auth/logout")
async def auth_logout(request: Request, response: Response) -> dict[str, Any]:
    auth_session.clear_session_cookie(response, request)
    return {"ok": True}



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



def _coerce_workflow_state(value: Any) -> dict[str, Any] | None:
    """localStorage may store workflowApplied=true (bool) — coerce for Pydantic."""
    if value is True or value is False or value is None:
        return None
    if isinstance(value, dict):
        return value
    return None


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    workflow_pending: dict[str, Any] | None = None
    workflow_applied: dict[str, Any] | None = None
    request_id: str | None = None

    @field_validator("workflow_pending", "workflow_applied", mode="before")
    @classmethod
    def validate_workflow_state(cls, value: Any) -> dict[str, Any] | None:
        return _coerce_workflow_state(value)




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




@app.post("/api/chat/cancel")
async def chat_cancel() -> dict[str, Any]:
    """Best-effort cancel of in-flight chat tasks (client disconnect / Cancel button)."""
    cancelled = 0
    async with _chat_inflight_lock:
        for fp, task in list(_chat_inflight.items()):
            if not task.done():
                task.cancel()
                cancelled += 1
        _chat_inflight.clear()
    return {"cancelled": cancelled}




@app.get("/api/alarm-monitor/status")
async def alarm_monitor_status():
  """Monitor store summary and recent workflow triggers."""
  from eda_mcp_client.alarm_monitor.config import load_monitor_config
  from eda_mcp_client.alarm_monitor.state import TriggerStore

  config = load_monitor_config()
  store = TriggerStore(config.state_path())
  return {
      "config": {
          "enabled": config.enabled,
          "poll_interval_seconds": config.poll_interval_seconds,
          "cooldown_seconds": config.cooldown_seconds,
          "dry_run": config.dry_run,
          "rules_count": len(config.rules),
      },
      "store": store.status_summary(),
      "recent_triggers": store.recent_triggers(25),
  }


@app.post("/api/alarm-monitor/poll-once")
async def alarm_monitor_poll_once():
  """Run a single alarm poll cycle (requires EDA auth)."""
  from eda_mcp_client.alarm_monitor.config import load_monitor_config
  from eda_mcp_client.alarm_monitor.monitor import AlarmMonitor
  from eda_mcp_client.web.chat import execute_tool

  config = load_monitor_config()

  async def _run(client):
      async def _exec(c, tool_name: str, tool_args: dict):
          return await execute_tool(c, tool_name, tool_args)

      monitor = AlarmMonitor(_exec, client, config=config)
      return await monitor.poll_once()

  return await with_client(_run)


class RetrieveWorkflowResultsRequest(BaseModel):
    workflow_name: str | None = None
    workflow_key: str | None = None
    workflow_definition: str | None = None
    namespace: str | None = None
    max_wait_sec: float = 0.0


@app.post("/api/workflows/retrieve-results")
async def retrieve_workflow_results(body: RetrieveWorkflowResultsRequest) -> dict[str, Any]:
    """Fetch or poll diagnostic workflow execution output (button in UI)."""
    from eda_mcp_client.web.chat import execute_tool
    from eda_mcp_client.web.workflow_results import poll_workflow_execution_results

    from eda_mcp_client.web.workflow_results import _normalize_workflow_key

    wf_key = (body.workflow_key or "").strip()
    if not wf_key and body.workflow_definition:
        wf_key = _normalize_workflow_key(body.workflow_definition)
    outcome: dict[str, Any] = {
        "workflow_definition": body.workflow_definition or body.workflow_key or "",
        "workflow_key": wf_key,
    }
    if body.workflow_name:
        wf_cr_meta: dict[str, Any] = {"name": body.workflow_name}
        if body.namespace:
            wf_cr_meta["namespace"] = body.namespace
        outcome["workflow_cr"] = {
            "metadata": wf_cr_meta,
            "spec": {"type": body.workflow_definition or wf_key or ""},
        }

    async def _run(client):
        async def _exec(c, tool_name: str, tool_args: dict[str, Any]):
            return await execute_tool(c, tool_name, tool_args)

        polled = await poll_workflow_execution_results(
            _exec,
            client,
            outcome=outcome,
            max_wait_sec=max(0.0, float(body.max_wait_sec or 0)),
            poll_interval_sec=2.0,
        )
        displays = polled.get("displays") or []
        trace = polled.get("trace") or []
        note = str(polled.get("summary_note") or "").strip()
        reply = "**Diagnostic results**"
        if note:
            reply += "\n\n" + note
        if not displays:
            reply += "\n\nNo execution output yet. Try again in a few seconds."
        return {
            "ok": bool(displays),
            "reply": reply,
            "formatted_tables": displays,
            "tool_trace": trace,
            "summary_note": note,
        }

    return await with_client(_run)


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
    last_user = ""
    for m in reversed(user_messages):
        if m.get("role") == "user" and m.get("content"):
            last_user = m["content"]
            break
    prior_messages = user_messages[:-1] if len(user_messages) > 1 else []

    meta = try_chat_meta_reply(config, last_user)
    if meta is not None:
        meta.setdefault("messages", user_messages)
        meta.setdefault("model", config.model)
        return meta

    from eda_mcp_client.web.query_resolver import should_route_general_chat

    async def _run_chat(client):
        async def with_mcp(fn):
            return await fn(client)

        return await run_chat(
            config,
            user_messages,
            [],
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
        if should_route_general_chat(last_user, prior_messages, [], workflow_agent=False):

            async def _with_mcp_no_eda(fn):
                return await fn(None)

            result = await run_chat(
                config,
                user_messages,
                [],
                _with_mcp_no_eda,
                body.workflow_pending,
                body.workflow_applied,
            )
        else:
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
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        from eda_mcp_client.web.auth_errors import is_keycloak_token_error, session_expired_detail

        if is_keycloak_token_error(exc):
            raise HTTPException(status_code=401, detail=session_expired_detail(exc)) from exc
        raise HTTPException(status_code=502, detail=format_error(exc)) from exc
    finally:
        async with _chat_inflight_lock:
            if _chat_inflight.get(fp) is task and task.done():
                del _chat_inflight[fp]

