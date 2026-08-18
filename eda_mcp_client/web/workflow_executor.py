"""Run MCP workflows deterministically when prompt args are sufficient."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Awaitable

from eda_mcp_client.web.transaction_args import coerce_dry_run, normalize_trans_post_transaction
from eda_mcp_client.transactions import (
    get_transaction_detail,
    get_transaction_summary,
    restore_transaction,
    revert_transaction,
    wait_for_transaction_summary,
)
from eda_mcp_client.web.formatters import format_error_detail_display, format_transaction_detail_display

ExecuteFn = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]


def _rows(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    data = result.get("structuredContent") or result
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return [r for r in data["data"] if isinstance(r, dict)]
    return []


def _ns(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get(".namespace.name") or meta.get("namespace") or "")


def _name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "")


def _labels(row: dict[str, Any]) -> dict[str, str]:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    labels = meta.get("labels") or {}
    return {str(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}


def _first_pool(rows: list[dict[str, Any]], namespace: str) -> str | None:
    for row in rows:
        if _ns(row) == namespace:
            nm = _name(row)
            if nm:
                return nm
    for row in rows:
        nm = _name(row)
        if nm:
            return nm
    return None


def _protocol_block(protocol: str) -> tuple[dict[str, Any], dict[str, Any]]:
    p = (protocol or "ebgp").strip().lower()
    if p == "ibgp":
        return {"protocol": "IBGP"}, {"protocols": ["IBGP"]}
    if p == "ospf":
        return {"protocol": "OSPF"}, {"protocols": ["OSPF"]}
    return {"protocol": "EBGP"}, {"protocols": ["EBGP"]}


def build_fabric_cr(
    *,
    fabric_name: str,
    fabric_namespace: str,
    underlay_protocol: str = "ebgp",
    overlay_protocol: str = "ebgp",
    system_pool: str | None = None,
    isl_pool_ipv4: str | None = None,
    asn_pool: str | None = None,
) -> dict[str, Any]:
    overlay, _ = _protocol_block(overlay_protocol)
    _, underlay_spec = _protocol_block(underlay_protocol)
    spec: dict[str, Any] = {
        "leafs": {
            "leafNodeSelectors": [
                f"eda.nokia.com/role=leaf,eda.nokia.com/fabric={fabric_name}",
            ],
        },
        "spines": {
            "spineNodeSelectors": ["eda.nokia.com/role=spine"],
        },
        "interSwitchLinks": {
            "linkSelectors": ["eda.nokia.com/role=interSwitch"],
        },
        "overlayProtocol": overlay,
        "underlayProtocol": underlay_spec,
    }
    if system_pool:
        spec["systemPoolIPv4"] = system_pool
    if isl_pool_ipv4:
        spec["interSwitchLinks"]["poolIPv4"] = isl_pool_ipv4
    if asn_pool:
        # ASN pool belongs under underlayProtocol.bgp, not top-level spec.asnPool.
        underlay = spec["underlayProtocol"]
        protos = underlay.get("protocols") or []
        if protos and protos[0] in ("EBGP", "IBGP"):
            underlay.setdefault("bgp", {})["asnPool"] = asn_pool
    return {
        "apiVersion": "fabrics.eda.nokia.com/v1",
        "kind": "Fabric",
        "metadata": {"name": fabric_name, "namespace": fabric_namespace},
        "spec": spec,
    }


async def dry_run_create_fabric(
    execute: ExecuteFn,
    client: Any,
    *,
    fabric_name: str,
    fabric_namespace: str,
    underlay_protocol: str = "ebgp",
    overlay_protocol: str = "ebgp",
) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    ip_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "ipallocationpool"}))
    subnet_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "subnetallocationpool"}))
    asn_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "indexallocationpool"}))
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "ipallocationpool"}, "phase": "executor"})
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "subnetallocationpool"}, "phase": "executor"})
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "indexallocationpool"}, "phase": "executor"})

    system_pool = _first_pool(ip_rows, fabric_namespace)
    isl_pool = _first_pool(subnet_rows, fabric_namespace)
    asn_pool = _first_pool(asn_rows, fabric_namespace)
    missing = [n for n, v in [
        ("systemPool (IPAllocationPool)", system_pool),
        ("interSwitchLinks.poolIPv4 (SubnetAllocationPool)", isl_pool),
        ("asnPool (IndexAllocationPool)", asn_pool),
    ] if not v]
    if missing:
        return {
            "ok": False,
            "error": f"Could not find pools in namespace `{fabric_namespace}`: {', '.join(missing)}",
            "trace": trace,
        }

    fabric_cr = build_fabric_cr(
        fabric_name=fabric_name,
        fabric_namespace=fabric_namespace,
        underlay_protocol=underlay_protocol,
        overlay_protocol=overlay_protocol,
        system_pool=system_pool,
        isl_pool_ipv4=isl_pool,
        asn_pool=asn_pool,
    )
    tx_args, _ = normalize_trans_post_transaction({
        "description": f"Create fabric {fabric_name} in {fabric_namespace} (dry-run)",
        "dryRun": True,
        "crs": [{"type": {"create": {"value": fabric_cr}}}],
    })
    tx_result = await execute(client, "trans-post-transaction", tx_args)
    trace.append({
        "name": "trans-post-transaction",
        "arguments": tx_args,
        "phase": "executor",
        "result": tx_result,
        "error": _err(tx_result),
    })
    tx_err = _err(tx_result)
    if isinstance(tx_result, dict) and (tx_result.get("isError") or tx_err):
        return {
            "ok": False,
            "error": tx_err or "trans-post-transaction failed",
            "trace": trace,
            "fabric_cr": fabric_cr,
            "transaction_id": _transaction_id(tx_result),
        }

    tx_id = _transaction_id(tx_result)
    summary = (
        f"Dry-run submitted for fabric **{fabric_name}** in namespace **{fabric_namespace}**."
        + (f" Transaction ID: **{tx_id}**." if tx_id else "")
        + f"\n\nPools: system={system_pool}, ISL IPv4={isl_pool}, ASN={asn_pool}."
        + "\n\nReply **confirm** to apply (dryRun=false) or adjust args and run again."
    )
    return {
        "ok": True,
        "dry_run": True,
        "fabric_cr": fabric_cr,
        "transaction_id": tx_id,
        "summary": summary,
        "trace": trace,
        "tx_args": tx_args,
    }


def _err(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    if result.get("isError"):
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("text"):
                return str(block["text"])[:2000]
            if isinstance(block, str) and block.strip():
                return block.strip()[:2000]
        sc = result.get("structuredContent")
        if isinstance(sc, dict):
            msg = sc.get("message") or sc.get("type") or sc.get("error")
            if msg:
                return str(msg)[:2000]
        return "Request failed (see tool trace)"
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        if sc.get("success") is True:
            return None
        state = str(sc.get("state") or "").lower()
        if state in ("complete", "completed", "success", "validated"):
            return None
        err_type = sc.get("type")
        if err_type and str(err_type).lower() not in (
            "success", "ok", "transactionid", "transaction", "dryrun", "validation",
        ):
            msg = sc.get("message") or sc.get("error") or err_type
            causes = sc.get("causeIndexedCollection") or sc.get("causes") or []
            if isinstance(causes, list) and causes:
                bits = []
                for c in causes[:3]:
                    if isinstance(c, dict):
                        bits.append(c.get("message") or c.get("type") or str(c))
                if bits:
                    msg = f"{msg} — {'; '.join(bits)}"
            return str(msg)[:2000]
        if sc.get("transactionId") is not None or sc.get("id") is not None:
            return None
    return None


def _transaction_id_from_trace(trace: list[dict[str, Any]]) -> int | None:
    for entry in reversed(trace or []):
        tid = _transaction_id(entry.get("result"))
        if tid:
            return tid
        args = entry.get("arguments") or {}
        if args.get("transactionId") is not None:
            try:
                return int(args["transactionId"])
            except (TypeError, ValueError):
                pass
    return None


def _trace_result_structured(trace: list[dict[str, Any]]) -> dict[str, Any] | None:
    for entry in reversed(trace or []):
        result = entry.get("result")
        if isinstance(result, dict):
            sc = result.get("structuredContent")
            if isinstance(sc, dict) and sc:
                return sc
    return None


def _annotate_trace_errors(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entry in trace or []:
        e = dict(entry)
        err = e.get("error") or _err(e.get("result"))
        if err:
            e["error"] = err
            result = e.get("result")
            if isinstance(result, dict):
                e["error_detail"] = result
        out.append(e)
    return out


def _failure_chat_payload(
    *,
    title: str,
    error: str,
    trace: list[dict[str, Any]],
    tools: list[str],
    phase: str,
    reasoning: str | None,
    tx_display: dict[str, Any] | None,
    tx_id: int | None,
) -> dict[str, Any]:
    err_display = format_error_detail_display(
        str(error),
        transaction_id=tx_id,
        tool_name=tools[0] if tools else None,
        structured=_trace_result_structured(trace),
    )
    formatted = [d for d in (tx_display, err_display) if d]
    reply = f"**{title}** {error}"
    if tx_display and tx_display.get("summary"):
        reply += f"\n\n**Transaction:** {tx_display['summary']}"
    if err_display.get("markdown"):
        reply += f"\n\n{err_display['markdown']}"
    return {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace,
        "reasoning_trace": [{"round": 0, "content": reasoning or title, "tools": tools}],
        "agent_steps": [{"round": 0, "phase": phase, "reasoning": str(error), "tools_planned": tools}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "executor": True,
    }


async def build_failure_chat_response(
    client: Any,
    *,
    title: str,
    outcome: dict[str, Any],
    tools: list[str],
    phase: str,
    reasoning: str | None = None,
) -> dict[str, Any]:
    """Build a chat payload for a failed workflow/transaction with rich error detail."""
    trace = _annotate_trace_errors(outcome.get("trace") or [])
    err = outcome.get("error") or "Unknown error"
    tx_id = outcome.get("transaction_id") or _transaction_id_from_trace(trace)
    tx_display = None
    if tx_id:
        tx_display = await _transaction_detail_display(client, tx_id, wait=True)
    return _failure_chat_payload(
        title=title,
        error=str(err),
        trace=trace,
        tools=tools,
        phase=phase,
        reasoning=reasoning,
        tx_display=tx_display,
        tx_id=tx_id,
    )


def build_sync_failure_chat_response(
    *,
    title: str,
    error: str,
    tools: list[str],
    phase: str,
    reasoning: str | None = None,
    trace: list[dict[str, Any]] | None = None,
    transaction_id: int | None = None,
) -> dict[str, Any]:
    """Sync failure payload (e.g. chat exception handlers without MCP client)."""
    trace = _annotate_trace_errors(trace or [])
    tx_id = transaction_id or _transaction_id_from_trace(trace)
    err_display = format_error_detail_display(
        str(error),
        transaction_id=tx_id,
        tool_name=tools[0] if tools else None,
        structured=_trace_result_structured(trace),
    )
    reply = f"**{title}** {error}"
    if err_display.get("markdown"):
        reply += f"\n\n{err_display['markdown']}"
    return {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace,
        "reasoning_trace": [{"round": 0, "content": reasoning or title, "tools": tools}],
        "agent_steps": [{"round": 0, "phase": phase, "reasoning": str(error), "tools_planned": tools}],
        "formatted_tables": [err_display],
        "executor": True,
    }







def trans_post_transaction_succeeded(result: Any, *, dry_run: bool | None = None) -> bool:
    """True when MCP/EDA reports a successful transaction (dry-run or apply)."""
    if not isinstance(result, dict) or result.get("isError"):
        return False
    if _err(result):
        return False
    sc = result.get("structuredContent") or result
    if not isinstance(sc, dict):
        return False
    if sc.get("success") is False:
        return False
    state = str(sc.get("state") or "").lower()
    if state in ("failed", "error", "rejected", "cancelled"):
        return False
    if dry_run is not None:
        if coerce_dry_run(sc.get("dryRun")) != dry_run:
            # Some responses omit dryRun; infer from request when tx id present
            if sc.get("dryRun") is not None:
                return False
    if sc.get("success") is True:
        return True
    if _transaction_id(result) is not None:
        return True
    if state in ("complete", "completed", "success", "validated"):
        return True
    return False


def trans_post_dry_run_succeeded(entry: dict[str, Any]) -> bool:
    """True when trace entry is a successful trans-post dry-run (even without transaction id)."""
    if entry.get("name") != "trans-post-transaction":
        return False
    args = entry.get("arguments") or {}
    if not coerce_dry_run(args.get("dryRun")):
        return False
    if entry.get("error"):
        return False
    result = entry.get("result") or {}
    return trans_post_transaction_succeeded(result, dry_run=True)


def trace_has_successful_dry_run(trace: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Return tx_args + optional transaction_id if a dry-run post already succeeded in trace."""
    for entry in reversed(trace or []):
        if trans_post_dry_run_succeeded(entry):
            args = entry.get("arguments") or {}
            return {"tx_args": args, "transaction_id": _transaction_id(entry.get("result"))}
        if entry.get("name") != "create_vnet_template":
            continue
        result = entry.get("result") or {}
        sc = result.get("structuredContent") if isinstance(result, dict) else result
        if not isinstance(sc, dict):
            continue
        for te in reversed(sc.get("tool_trace") or []):
            if trans_post_dry_run_succeeded(te):
                return {
                    "tx_args": te.get("arguments") or {},
                    "transaction_id": _transaction_id(te.get("result")),
                }
        pending = sc.get("workflow_pending") or {}
        tx_args = pending.get("tx_args")
        if isinstance(tx_args, dict) and coerce_dry_run(tx_args.get("dryRun")):
            return {
                "tx_args": tx_args,
                "transaction_id": _transaction_id(entry.get("result")),
            }
    return None


def _transaction_id(result: Any) -> int | None:
    if not isinstance(result, dict):
        return None

    def _extract(obj: Any) -> int | None:
        if not isinstance(obj, dict):
            return None
        for key in ("transactionId", "id", "transaction_id", "newTransactionId"):
            val = obj.get(key)
            if val is not None:
                try:
                    return int(val)
                except (TypeError, ValueError):
                    pass
        for nested_key in ("data", "results", "result"):
            nested = obj.get(nested_key)
            if isinstance(nested, dict):
                tid = _extract(nested)
                if tid is not None:
                    return tid
            elif isinstance(nested, list):
                for item in nested:
                    tid = _extract(item)
                    if tid is not None:
                        return tid
        return None

    sc = result.get("structuredContent") or result
    return _extract(sc) if isinstance(sc, dict) else None




async def _transaction_detail_display(
    client: Any,
    tx_id: int | None,
    *,
    wait: bool = True,
) -> dict[str, Any] | None:
    if not tx_id:
        return None
    try:
        summary = None
        if wait:
            summary = await wait_for_transaction_summary(client, int(tx_id))
        if not summary:
            summary = await get_transaction_summary(client, int(tx_id))
        detail = await get_transaction_detail(client, int(tx_id))
        return format_transaction_detail_display(detail, int(tx_id), summary=summary)
    except Exception:  # noqa: BLE001
        if summary := await get_transaction_summary(client, int(tx_id)):
            return format_transaction_detail_display({}, int(tx_id), summary=summary)
        return None




async def apply_pending_workflow_cr(
    execute: ExecuteFn,
    client: Any,
    pending: dict[str, Any],
) -> dict[str, Any]:
    from eda_mcp_client.web.workflow_cr import CREATE_WORKFLOW_MCP_TOOL, start_diagnostic_workflow

    workflow_cr = pending.get('workflow_cr')
    if not isinstance(workflow_cr, dict):
        return {'ok': False, 'error': 'No pending Workflow CR to apply.'}
    tool = str(pending.get('workflow_create_tool') or CREATE_WORKFLOW_MCP_TOOL)
    from eda_mcp_client.alarm_monitor.diagnostics import resolve_diagnostic_key
    wf_key = resolve_diagnostic_key(str(pending.get('workflow_definition') or '')) or ''
    outcome = await start_diagnostic_workflow(
        execute, client, workflow_key=wf_key, workflow_cr=workflow_cr,
    )
    trace = outcome.get('trace') or []
    if not outcome.get('ok'):
        return {'ok': False, 'error': outcome.get('error') or 'Workflow CR create failed', 'trace': trace}
    def_name = str(pending.get('workflow_definition') or (workflow_cr.get('spec') or {}).get('type') or 'workflow')
    meta = workflow_cr.get('metadata') if isinstance(workflow_cr.get('metadata'), dict) else {}
    summary = '**Applied** workflow **' + def_name + '** (Workflow CR ' + str(meta.get('name', '-')) + ' in ' + str(meta.get('namespace', '-')) + ').'
    return {'ok': True, 'applied': True, 'summary': summary, 'trace': trace, 'workflow_cr': workflow_cr}

async def apply_workflow_confirm(
    execute: ExecuteFn,
    client: Any,
    pending: dict[str, Any],
) -> dict[str, Any]:
    """Apply a pending dry-run transaction (dryRun=false) using stored tx_args."""
    tx_args = dict(pending.get("tx_args") or {})
    if not tx_args:
        return {"ok": False, "error": "No pending transaction to apply."}
    tx_args["dryRun"] = False
    desc = str(tx_args.get("description") or "Apply fabric workflow")
    tx_args["description"] = desc.replace("(dry-run)", "(apply)").replace("Dry-run", "Apply")
    tx_args, _ = normalize_trans_post_transaction(tx_args, dry_run_default=False)
    trace: list[dict[str, Any]] = []
    tx_result = await execute(client, "trans-post-transaction", tx_args)
    trace.append({
        "name": "trans-post-transaction",
        "arguments": tx_args,
        "phase": "confirm",
        "result": tx_result,
        "error": _err(tx_result),
    })
    tx_err = _err(tx_result)
    if isinstance(tx_result, dict) and (tx_result.get("isError") or tx_err):
        return {
            "ok": False,
            "error": tx_err or "trans-post-transaction apply failed",
            "trace": trace,
            "transaction_id": _transaction_id(tx_result),
        }
    tx_id = _transaction_id(tx_result)
    pname = str(pending.get("prompt") or "workflow")
    fabric_name = str(pending.get("fabric_name") or "")
    fabric_namespace = str(pending.get("fabric_namespace") or "")
    if pname == "vnet-template":
        summary = (
            f"**Applied** VirtualNetwork **{fabric_name}** in namespace **{fabric_namespace}**."
            + (f" Transaction ID: **{tx_id}**." if tx_id else "")
        )
    else:
        summary = (
            f"**Applied** `{pname}` for fabric **{fabric_name}** in namespace **{fabric_namespace}**."
            + (f" Transaction ID: **{tx_id}**." if tx_id else "")
        )
    tx_display = await _transaction_detail_display(client, tx_id)
    return {
        "ok": True,
        "applied": True,
        "transaction_id": tx_id,
        "summary": summary,
        "trace": trace,
        "transaction_detail": tx_display,
    }



CONFIRM_QUERY_RE = re.compile(
    r"^(confirm|yes|apply|ok|proceed|go\s+ahead)$",
    re.I,
)

DRY_RUN_PENDING_RE = re.compile(
    r"Reply\s+\*\*confirm\*\*\s+to\s+apply|dryRun\s*=\s*false",
    re.I,
)

FABRIC_DRY_RUN_RE = re.compile(
    r"Dry-run submitted for fabric\s+\*\*([^*]+)\*\*\s+in namespace\s+\*\*([^*]+)\*\*",
    re.I,
)

VNET_DRY_RUN_RE = re.compile(
    r"Dry-run submitted for VirtualNetwork\s+\*\*([^*]+)\*\*\s+in namespace\s+\*\*([^*]+)\*\*",
    re.I,
)


REVERT_QUERY_RE = re.compile(
    r"^(revert|undo|rollback)$",
    re.I,
)

RESTORE_QUERY_RE = re.compile(
    r"^(restore)$",
    re.I,
)

APPLIED_TX_RE = re.compile(
    r"Transaction ID:\s*\*\*(\d+)\*\*",
    re.I,
)

APPLIED_MARK_RE = re.compile(
    r"\*\*Applied\*\*|Applied fabric|\*\*Reverted\*\*|\*\*Restored\*\*",
    re.I,
)

APPLY_MARK_RE = re.compile(r"\*\*Applied\*\*|Applied fabric", re.I)

REVERT_HINT_RE = re.compile(r"Reply\s+\*\*revert\*\*", re.I)

FABRIC_APPLIED_RE = re.compile(
    r"fabric\s+\*\*([^*]+)\*\*\s+in namespace\s+\*\*([^*]+)\*\*",
    re.I,
)


def is_workflow_confirm_query(query: str) -> bool:
    return bool(CONFIRM_QUERY_RE.match((query or "").strip()))


def is_workflow_revert_query(query: str) -> bool:
    return bool(REVERT_QUERY_RE.match((query or "").strip()))


def is_workflow_restore_query(query: str) -> bool:
    return bool(RESTORE_QUERY_RE.match((query or "").strip()))


def is_workflow_undo_query(query: str) -> bool:
    return is_workflow_revert_query(query) or is_workflow_restore_query(query)


TX_UNDO_CMD_RE = re.compile(
    r"^(?:revert|undo|rollback|restore)(?:\s+(?:transaction|txn|tx))?\s+(\d+)\s*$",
    re.I,
)


def parse_transaction_undo_command(query: str) -> dict[str, Any] | None:
    """Parse `revert 4087` / `restore transaction 4087` style commands."""
    m = TX_UNDO_CMD_RE.match((query or "").strip())
    if not m:
        return None
    q = (query or "").strip().lower()
    action = "restore" if q.startswith("restore") else "revert"
    return {"action": action, "transaction_id": int(m.group(1))}


def build_applied_from_transaction_id(transaction_id: int) -> dict[str, Any]:
    return {"transaction_id": int(transaction_id), "action": "manual", "revert_supported": True}



def assistant_has_pending_dry_run(content: str) -> bool:
    return bool(DRY_RUN_PENDING_RE.search(content or ""))


def assistant_has_applied_workflow(content: str) -> bool:
    text = content or ""
    return bool(APPLY_MARK_RE.search(text) and APPLIED_TX_RE.search(text))


def find_pending_workflow_from_messages(
    user_messages: list[dict[str, str]],
) -> dict[str, Any] | None:
    """Recover fabric workflow pending state from prior chat messages."""
    if not user_messages:
        return None

    pending_assistant: str | None = None
    for msg in reversed(user_messages):
        if msg.get("role") == "assistant" and assistant_has_pending_dry_run(msg.get("content") or ""):
            pending_assistant = msg.get("content") or ""
            break
    if not pending_assistant:
        return None

    fabric_name = ""
    fabric_namespace = ""
    m = FABRIC_DRY_RUN_RE.search(pending_assistant)
    if m:
        fabric_name = m.group(1).strip()
        fabric_namespace = m.group(2).strip()

    mv = VNET_DRY_RUN_RE.search(pending_assistant)
    if mv:
        return {
            "prompt": "vnet-template",
            "fabric_name": mv.group(1).strip(),
            "fabric_namespace": mv.group(2).strip(),
        }

    prompt = "create-fabric"
    underlay = "ebgp"
    overlay = "ebgp"

    from eda_mcp_client.web.prompt_tools import _parse_prompt_arguments, normalize_run_query

    for msg in reversed(user_messages):
        if msg.get("role") != "user":
            continue
        user_q = normalize_run_query(msg.get("content") or "")
        ql = user_q.lower()
        if "deploy-fabric" in ql:
            prompt = "deploy-fabric"
        elif "create-fabric" in ql:
            prompt = "create-fabric"
        else:
            continue
        args = _parse_prompt_arguments(user_q)
        fabric_name = fabric_name or str(args.get("fabric_name") or "").strip()
        fabric_namespace = fabric_namespace or str(args.get("fabric_namespace") or "").strip()
        underlay = str(args.get("underlay_protocol") or underlay)
        overlay = str(args.get("overlay_protocol") or overlay)
        if fabric_name and fabric_namespace:
            break

    if not fabric_name or not fabric_namespace:
        return None

    return {
        "prompt": prompt,
        "fabric_name": fabric_name,
        "fabric_namespace": fabric_namespace,
        "underlay_protocol": underlay,
        "overlay_protocol": overlay,
    }




async def _workflow_applied_commit_hash(client: Any, tx_id: int | None) -> str | None:
    if not tx_id:
        return None
    summary = await get_transaction_summary(client, int(tx_id))
    if summary and summary.get("commitHash"):
        return str(summary["commitHash"])
    return None


def build_workflow_applied_state(
    outcome: dict[str, Any],
    pending: dict[str, Any] | None = None,
    *,
    commit_hash: str | None = None,
) -> dict[str, Any] | None:
    tx_id = outcome.get("transaction_id")
    if not tx_id:
        return None
    state: dict[str, Any] = {
        "transaction_id": int(tx_id),
        "action": "apply",
        "revert_supported": True,
    }
    if commit_hash:
        state["commitHash"] = commit_hash
    if pending:
        for key in ("prompt", "fabric_name", "fabric_namespace", "tx_args"):
            if pending.get(key) is not None:
                state[key] = pending[key]
    return state


def find_applied_workflow_from_messages(
    user_messages: list[dict[str, str]],
) -> dict[str, Any] | None:
    """Recover applied workflow state from prior assistant apply message."""
    if not user_messages:
        return None
    applied_assistant: str | None = None
    for msg in reversed(user_messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content") or ""
        if assistant_has_applied_workflow(content):
            applied_assistant = content
            break
    if not applied_assistant:
        return None
    m = APPLIED_TX_RE.search(applied_assistant)
    if not m:
        return None
    tx_id = int(m.group(1))
    fabric_name = ""
    fabric_namespace = ""
    fm = FABRIC_APPLIED_RE.search(applied_assistant)
    if fm:
        fabric_name = fm.group(1).strip()
        fabric_namespace = fm.group(2).strip()
    prompt = "create-fabric"
    from eda_mcp_client.web.prompt_tools import _parse_prompt_arguments, normalize_run_query
    for msg in reversed(user_messages):
        if msg.get("role") != "user":
            continue
        user_q = normalize_run_query(msg.get("content") or "")
        ql = user_q.lower()
        if "deploy-fabric" in ql:
            prompt = "deploy-fabric"
        elif "create-fabric" in ql:
            prompt = "create-fabric"
        else:
            continue
        args = _parse_prompt_arguments(user_q)
        fabric_name = fabric_name or str(args.get("fabric_name") or "").strip()
        fabric_namespace = fabric_namespace or str(args.get("fabric_namespace") or "").strip()
        if fabric_name and fabric_namespace:
            break
    state: dict[str, Any] = {
        "transaction_id": tx_id,
        "action": "apply",
        "revert_supported": True,
        "prompt": prompt,
    }
    if fabric_name:
        state["fabric_name"] = fabric_name
    if fabric_namespace:
        state["fabric_namespace"] = fabric_namespace
    return state




def _fabric_cr_from_applied(applied: dict[str, Any]) -> dict[str, Any] | None:
    tx_args = applied.get("tx_args")
    if isinstance(tx_args, dict):
        for cr in tx_args.get("crs") or []:
            if not isinstance(cr, dict):
                continue
            val = ((cr.get("type") or {}).get("create") or {}).get("value")
            if isinstance(val, dict) and str(val.get("kind") or "").lower() == "fabric":
                return val
    name = str(applied.get("fabric_name") or "").strip()
    ns = str(applied.get("fabric_namespace") or "").strip()
    if name and ns:
        return {
            "apiVersion": "fabrics.eda.nokia.com/v1",
            "kind": "Fabric",
            "metadata": {"name": name, "namespace": ns},
        }
    return None


async def _revert_create_fabric_via_delete(client: Any, applied: dict[str, Any]) -> dict[str, Any]:
    """Fallback when EDA revert REST API is unavailable: delete the Fabric CR."""
    fabric_cr = _fabric_cr_from_applied(applied)
    if not fabric_cr:
        return {"ok": False, "error": "No fabric context for delete fallback."}
    meta = fabric_cr.get("metadata") if isinstance(fabric_cr.get("metadata"), dict) else {}
    name = str(meta.get("name") or applied.get("fabric_name") or "")
    ns = str(meta.get("namespace") or applied.get("fabric_namespace") or "")
    delete_ref = {
        "apiVersion": str(fabric_cr.get("apiVersion") or "fabrics.eda.nokia.com/v1"),
        "kind": str(fabric_cr.get("kind") or "Fabric"),
        "metadata": {"name": name, "namespace": ns},
    }
    tx_args, _ = normalize_trans_post_transaction({
        "description": f"Revert create-fabric {name} in {ns} (delete Fabric CR)",
        "dryRun": False,
        "crs": [{"type": {"delete": {"value": delete_ref}}}],
    })
    raw = await client.call_tool_unvalidated("trans-post-transaction", tx_args)
    tx_result = _payload_from_result(raw)
    trace_item = {
        "name": "trans-post-transaction",
        "arguments": tx_args,
        "phase": "revert-fallback",
        "result": tx_result,
        "error": _err(tx_result),
    }
    tx_err = _err(tx_result)
    if isinstance(tx_result, dict) and (tx_result.get("isError") or tx_err):
        return {"ok": False, "error": tx_err or "Fabric delete fallback failed", "trace": [trace_item]}
    new_tx_id = _transaction_id(tx_result)
    summary = (
        f"**Reverted** `create-fabric` by deleting fabric **{name}** in namespace **{ns}**."
        + (f" Transaction ID: **{new_tx_id}**." if new_tx_id else "") + "\n\n_(EDA revert API unavailable — used Fabric CR delete instead.)_"
    )
    tx_display = await _transaction_detail_display(client, new_tx_id)
    return {
        "ok": True,
        "action": "revert",
        "transaction_id": new_tx_id,
        "summary": summary,
        "trace": [trace_item],
        "transaction_detail": tx_display,
    }


async def undo_transaction_by_id(
    client: Any,
    transaction_id: int,
    *,
    restore: bool = False,
    applied: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Revert or restore any committed transaction by ID."""
    orig_tx_id = int(transaction_id)
    action = "restore" if restore else "revert"
    api_label = f"rest:/core/transaction/v2/{action}"
    fn = restore_transaction if restore else revert_transaction
    trace: list[dict[str, Any]] = []
    tx_result = await fn(client, orig_tx_id, dry_run=False)
    trace.append({
        "name": api_label,
        "arguments": {"transactionId": orig_tx_id, "dryRun": False},
        "phase": action,
        "result": tx_result,
        "error": _err(tx_result),
    })
    tx_err = _err(tx_result) if tx_result.get("isError") else None
    ctx = applied or {}
    if isinstance(tx_result, dict) and (tx_result.get("isError") or tx_err):
        if (
            not restore
            and str(ctx.get("prompt") or "") == "create-fabric"
            and (ctx.get("fabric_name") or ctx.get("tx_args"))
        ):
            fallback = await _revert_create_fabric_via_delete(client, ctx)
            if fallback.get("ok"):
                return fallback
        return {
            "ok": False,
            "error": tx_err or f"Transaction {action} failed",
            "trace": trace,
            "action": action,
            "transaction_id": orig_tx_id,
        }
    new_tx_id = _transaction_id(tx_result)
    pname = str(ctx.get("prompt") or "transaction")
    fabric_name = str(ctx.get("fabric_name") or "")
    fabric_namespace = str(ctx.get("fabric_namespace") or "")
    verb = "Restored" if restore else "Reverted"
    if pname == "transaction" or pname == "manual":
        summary = (
            f"**{verb}** transaction **{orig_tx_id}**."
            + (f" New transaction ID: **{new_tx_id}**." if new_tx_id else "")
        )
    else:
        summary = (
            f"**{verb}** `{pname}`"
            + (f" for fabric **{fabric_name}** in namespace **{fabric_namespace}**" if fabric_name else "")
            + f" (original transaction **{orig_tx_id}**)."
            + (f" New transaction ID: **{new_tx_id}**." if new_tx_id else "")
        )
    tx_display = await _transaction_detail_display(client, new_tx_id)
    return {
        "ok": True,
        "action": action,
        "transaction_id": new_tx_id,
        "original_transaction_id": orig_tx_id,
        "summary": summary,
        "trace": trace,
        "transaction_detail": tx_display,
    }


async def undo_applied_workflow(
    client: Any,
    applied: dict[str, Any],
    *,
    restore: bool = False,
) -> dict[str, Any]:
    """Revert or restore a committed workflow transaction via EDA Core REST."""
    orig_tx_id = applied.get("transaction_id")
    if not orig_tx_id:
        return {"ok": False, "error": "No applied transaction to undo."}
    return await undo_transaction_by_id(client, int(orig_tx_id), restore=restore, applied=applied)


async def try_undo_workflow_applied(
    client: Any,
    user_messages: list[dict[str, str]],
    workflow_applied: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Handle revert/restore/undo/rollback (workflow context or explicit transaction ID)."""
    last_user = ""
    for m in reversed(user_messages):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            last_user = m["content"]
            break
    parsed = parse_transaction_undo_command(last_user)
    if parsed:
        restore = parsed["action"] == "restore"
        applied = workflow_applied or build_applied_from_transaction_id(parsed["transaction_id"])
        outcome = await undo_transaction_by_id(
            client, parsed["transaction_id"], restore=restore, applied=applied
        )
    else:
        restore = is_workflow_restore_query(last_user)
        if not restore and not is_workflow_revert_query(last_user):
            return None
        prior = user_messages[:-1] if len(user_messages) > 1 else []
        applied = workflow_applied or find_applied_workflow_from_messages(prior)
        if not applied:
            action = "restore" if restore else "revert"
            return await build_failure_chat_response(
                client,
                title=f"Could not {action} transaction.",
                outcome={
                    "ok": False,
                    "error": (
                        "No applied transaction in this chat session. "
                        "Run a workflow and confirm it first, or specify an ID "
                        "(e.g. `revert 4087` or `restore 4087`)."
                    ),
                    "trace": [],
                    "action": action,
                },
                tools=[f"rest:/core/transaction/v2/{action}"],
                phase=action,
                reasoning=f"Undo workflow ({action})",
            )
        outcome = await undo_applied_workflow(client, applied, restore=restore)
    trace = outcome.get("trace") or []
    action = outcome.get("action") or ("restore" if restore else "revert")
    api_label = f"rest:/core/transaction/v2/{action}"
    if not outcome.get("ok"):
        return await build_failure_chat_response(
            client,
            title=f"Could not {action} transaction.",
            outcome=outcome,
            tools=[api_label],
            phase=action,
            reasoning=f"Undo workflow ({action})",
        )
    tx_display = outcome.get("transaction_detail")
    formatted = [tx_display] if tx_display else []
    reply = outcome["summary"]
    if tx_display and tx_display.get("summary"):
        reply += f"\n\n**Transaction detail:** {tx_display['summary']}"
    return {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace,
        "reasoning_trace": [{"round": 0, "content": outcome["summary"], "tools": [api_label]}],
        "agent_steps": [{"round": 0, "phase": action, "reasoning": f"Undid applied workflow via {action}", "tools_planned": [api_label]}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "workflow_pending": None,
        "workflow_applied": None,
        "executor": True,
    }


async def apply_pending_fabric_workflow(
    execute: ExecuteFn,
    client: Any,
    pending: dict[str, Any],
) -> dict[str, Any]:
    """Apply a prior fabric dry-run (trans-post-transaction with dryRun=false)."""
    fabric_name = str(pending.get("fabric_name") or "").strip()
    fabric_namespace = str(pending.get("fabric_namespace") or "").strip()
    underlay = str(pending.get("underlay_protocol") or "ebgp")
    overlay = str(pending.get("overlay_protocol") or "ebgp")

    trace: list[dict[str, Any]] = []
    ip_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "ipallocationpool"}))
    subnet_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "subnetallocationpool"}))
    asn_rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "indexallocationpool"}))
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "ipallocationpool"}, "phase": "apply"})
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "subnetallocationpool"}, "phase": "apply"})
    trace.append({"name": "list_eda_resources", "arguments": {"resource_type": "indexallocationpool"}, "phase": "apply"})

    system_pool = _first_pool(ip_rows, fabric_namespace)
    isl_pool = _first_pool(subnet_rows, fabric_namespace)
    asn_pool = _first_pool(asn_rows, fabric_namespace)
    missing = [n for n, v in [
        ("systemPool (IPAllocationPool)", system_pool),
        ("interSwitchLinks.poolIPv4 (SubnetAllocationPool)", isl_pool),
        ("asnPool (IndexAllocationPool)", asn_pool),
    ] if not v]
    if missing:
        return {
            "ok": False,
            "error": f"Could not find pools in namespace `{fabric_namespace}`: {', '.join(missing)}",
            "trace": trace,
        }

    stored_tx = pending.get("tx_args") if isinstance(pending.get("tx_args"), dict) else None
    if stored_tx:
        tx_args = dict(stored_tx)
        tx_args["dryRun"] = False
        desc = str(tx_args.get("description") or "")
        tx_args["description"] = (
            desc.replace("(dry-run)", "apply").replace("dry-run", "apply").strip()
            or f"Apply fabric {fabric_name} in {fabric_namespace}"
        )
    else:
        fabric_cr = build_fabric_cr(
            fabric_name=fabric_name,
            fabric_namespace=fabric_namespace,
            underlay_protocol=underlay,
            overlay_protocol=overlay,
            system_pool=system_pool,
            isl_pool_ipv4=isl_pool,
            asn_pool=asn_pool,
        )
        tx_args, _ = normalize_trans_post_transaction({
            "description": f"Create fabric {fabric_name} in {fabric_namespace}",
            "dryRun": False,
            "crs": [{"type": {"create": {"value": fabric_cr}}}],
        })

    tx_result = await execute(client, "trans-post-transaction", tx_args)
    trace.append({
        "name": "trans-post-transaction",
        "arguments": tx_args,
        "phase": "apply",
        "result": tx_result,
        "error": _err(tx_result),
    })
    tx_err = _err(tx_result)
    if isinstance(tx_result, dict) and (tx_result.get("isError") or tx_err):
        return {
            "ok": False,
            "error": tx_err or "trans-post-transaction failed",
            "trace": trace,
            "transaction_id": _transaction_id(tx_result),
        }

    tx_id = _transaction_id(tx_result)
    summary = (
        f"**Applied** fabric **{fabric_name}** in namespace **{fabric_namespace}**."
        + (f" Transaction ID: **{tx_id}**." if tx_id else "")
    )
    tx_display = await _transaction_detail_display(client, tx_id)
    return {
        "ok": True,
        "summary": summary,
        "transaction_id": tx_id,
        "trace": trace,
        "transaction_detail": tx_display,
    }


async def try_apply_workflow_confirm(
    execute: ExecuteFn,
    client: Any,
    user_messages: list[dict[str, str]],
    workflow_pending: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Handle confirm/yes/apply after a fabric workflow dry-run."""
    last_user = ""
    for m in reversed(user_messages):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            last_user = m["content"]
            break
    if not is_workflow_confirm_query(last_user):
        return None

    prior = user_messages[:-1] if len(user_messages) > 1 else []
    pending = workflow_pending or find_pending_workflow_from_messages(prior)
    if not pending:
        return None

    prompt = str(pending.get("prompt") or "")
    has_tx = isinstance(pending.get("tx_args"), dict)
    has_wf_cr = isinstance(pending.get("workflow_cr"), dict)
    if prompt == "vnet-template" and not has_tx:
        return await build_failure_chat_response(
            client,
            title="Could not apply pending VirtualNetwork.",
            outcome={"ok": False, "error": "No pending vnet transaction (tx_args). Re-run the template dry-run.", "trace": []},
            tools=["create_vnet_template", "trans-post-transaction"],
            phase="apply",
            reasoning="Apply pending vnet template",
        )
    if has_wf_cr:
        outcome = await apply_pending_workflow_cr(execute, client, pending)
    elif has_tx:
        outcome = await apply_workflow_confirm(execute, client, pending)
    else:
        outcome = await apply_pending_fabric_workflow(execute, client, pending)
    trace = outcome.get("trace") or []
    if not outcome.get("ok"):
        return await build_failure_chat_response(
            client,
            title="Could not apply pending workflow.",
            outcome=outcome,
            tools=["trans-post-transaction"],
            phase="apply",
            reasoning="Apply pending fabric workflow",
        )

    tx_display = outcome.get("transaction_detail")
    formatted = [tx_display] if tx_display else []
    reply = outcome["summary"]
    if tx_display and tx_display.get("summary"):
        reply += f"\n\n**Transaction detail:** {tx_display['summary']}"
    commit_hash = await _workflow_applied_commit_hash(client, outcome.get("transaction_id"))
    workflow_applied = build_workflow_applied_state(outcome, pending, commit_hash=commit_hash)
    if workflow_applied:
        reply += "\n\nReply **revert** to undo this transaction (or **restore** to restore cluster state to this commit)."
    return {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace,
        "reasoning_trace": [{"round": 0, "content": outcome["summary"], "tools": ["trans-post-transaction"]}],
        "agent_steps": [{"round": 0, "phase": "apply", "reasoning": "Applied pending dry-run transaction", "tools_planned": ["trans-post-transaction"]}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "workflow_pending": None,
        "workflow_applied": workflow_applied,
        "executor": True,
    }



async def try_deterministic_workflow(
    execute: ExecuteFn,
    client: Any,
    prompt_name: str,
    prompt_args: dict[str, Any],
) -> dict[str, Any] | None:
    """Return a chat response payload when handled, else None for agent fallback."""
    if prompt_name not in ("create-fabric", "deploy-fabric"):
        return None
    fabric_name = str(prompt_args.get("fabric_name") or "").strip()
    fabric_namespace = str(prompt_args.get("fabric_namespace") or "").strip()
    if not fabric_name or not fabric_namespace:
        return None

    underlay = str(prompt_args.get("underlay_protocol") or "ebgp")
    overlay = str(prompt_args.get("overlay_protocol") or "ebgp")
    outcome = await dry_run_create_fabric(
        execute,
        client,
        fabric_name=fabric_name,
        fabric_namespace=fabric_namespace,
        underlay_protocol=underlay,
        overlay_protocol=overlay,
    )
    trace = outcome.get("trace") or []
    if not outcome.get("ok"):
        return await build_failure_chat_response(
            client,
            title=f"Workflow `{prompt_name}` failed.",
            outcome=outcome,
            tools=["trans-post-transaction"],
            phase="executor",
            reasoning="Deterministic fabric workflow",
        )
    tx_display = await _transaction_detail_display(client, outcome.get("transaction_id"))
    formatted = [tx_display] if tx_display else []
    reply = outcome["summary"]
    if tx_display and tx_display.get("summary"):
        reply += f"\n\n**Transaction detail:** {tx_display['summary']}"
    return {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace,
        "reasoning_trace": [{"round": 0, "content": outcome["summary"], "tools": ["trans-post-transaction"]}],
        "agent_steps": [{"round": 0, "phase": "executor", "reasoning": "Deterministic dry-run completed", "tools_planned": ["trans-post-transaction"]}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "workflow_pending": {
            "prompt": prompt_name,
            "fabric_name": fabric_name,
            "fabric_namespace": fabric_namespace,
            "tx_args": outcome.get("tx_args"),
        },
        "executor": True,
    }
