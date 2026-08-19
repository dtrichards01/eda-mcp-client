"""Apply VirtualNetwork template via trans-post-transaction."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.service_templates.virtualnetwork_template import (
    VirtualNetworkTemplateInput,
    build_virtualnetwork_cr,
    template_input_from_args,
    validate_vnet_template,
)
from eda_mcp_client.web.transaction_args import normalize_trans_post_transaction
from eda_mcp_client.web.workflow_executor import (
    ExecuteFn,
    _err,
    _transaction_id,
    _transaction_detail_display,
    build_failure_chat_response,
    trace_has_successful_dry_run,
)


async def dry_run_vnet_template(
    execute: ExecuteFn,
    client: Any,
    inp: VirtualNetworkTemplateInput,
) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    errors = validate_vnet_template(inp)
    if errors:
        return {"ok": False, "error": "; ".join(errors), "trace": trace}

    try:
        vnet_cr = build_virtualnetwork_cr(inp)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "trace": trace}

    existing = trace_has_successful_dry_run(trace)
    if existing:
        return {
            "ok": True,
            "dry_run": True,
            "vnet_cr": vnet_cr,
            "transaction_id": existing.get("transaction_id"),
            "summary": (
                f"Dry-run already submitted for VirtualNetwork **{inp.name}** in namespace **{inp.namespace}**."
                + (f" Transaction ID: **{existing.get('transaction_id')}**." if existing.get("transaction_id") else "")
                + "\n\nReply **confirm** to apply or adjust template args and run again."
            ),
            "trace": trace,
            "tx_args": existing.get("tx_args"),
            "deduplicated": True,
        }

    tx_args, _ = normalize_trans_post_transaction({
        "description": f"Create VirtualNetwork {inp.name} in {inp.namespace} (template dry-run)",
        "dryRun": True,
        "crs": [{"type": {"create": {"value": vnet_cr}}}],
    })
    tx_result = await execute(client, "trans-post-transaction", tx_args)
    trace.append({
        "name": "trans-post-transaction",
        "arguments": tx_args,
        "phase": "vnet-template",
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
            "vnet_cr": vnet_cr,
        }

    tx_id = _transaction_id(tx_result)
    summary = (
        f"Dry-run submitted for VirtualNetwork **{inp.name}** in namespace **{inp.namespace}**."
        + (f" Transaction ID: **{tx_id}**." if tx_id else "")
        + "\n\nReply **confirm** to apply or adjust template args and run again."
    )
    return {
        "ok": True,
        "dry_run": True,
        "vnet_cr": vnet_cr,
        "transaction_id": tx_id,
        "summary": summary,
        "trace": trace,
        "tx_args": tx_args,
    }


async def try_vnet_template_from_args(
    execute: ExecuteFn,
    client: Any,
    args: dict[str, Any],
) -> dict[str, Any]:
    inp = template_input_from_args(args)
    outcome = await dry_run_vnet_template(execute, client, inp)
    trace = outcome.get("trace") or []
    if not outcome.get("ok"):
        return await build_failure_chat_response(
            client,
            title="VirtualNetwork template failed.",
            outcome=outcome,
            tools=["vnet-template", "trans-post-transaction"],
            phase="vnet-template",
            reasoning="Build and dry-run VirtualNetwork from template",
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
        "reasoning_trace": [{"round": 0, "content": outcome["summary"], "tools": ["vnet-template"]}],
        "agent_steps": [{"round": 0, "phase": "vnet-template", "reasoning": "Template dry-run", "tools_planned": ["trans-post-transaction"]}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "workflow_pending": {
            "prompt": "vnet-template",
            "fabric_name": inp.name,
            "fabric_namespace": inp.namespace,
            "tx_args": outcome.get("tx_args"),
        },
        "executor": True,
    }
