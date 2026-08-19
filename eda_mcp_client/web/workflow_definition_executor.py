"""Execute EDA WorkflowDefinition CRs by creating their input resource."""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Awaitable

from eda_mcp_client.web.workflow_definitions import resolve_workflow_definition_name
from eda_mcp_client.web.transaction_args import normalize_trans_post_transaction
from eda_mcp_client.web.workflow_cr import (
    CREATE_WORKFLOW_MCP_TOOL,
    build_workflow_cr,
    diagnostic_run_tool,
    start_diagnostic_workflow,
)
from eda_mcp_client.web.workflow_results import poll_workflow_execution_results
from eda_mcp_client.web.workflow_executor import (
    ExecuteFn,
    _err,
    _transaction_id,
    _transaction_detail_display,
    build_failure_chat_response,
)

_GROUP_RE = re.compile(r"[^a-zA-Z0-9]")


def _group_to_mcp(group: str) -> str:
    return _GROUP_RE.sub("_", (group or "").strip().lower())


def _rows(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    data = result.get("structuredContent") or result
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return [r for r in data["data"] if isinstance(r, dict)]
    return []


def _wf_def_name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "")


def _wf_def_namespace(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get(".namespace.name") or meta.get("namespace") or "eda-system")


async def fetch_workflow_definition(
    execute: ExecuteFn,
    client: Any,
    name: str,
    *,
    namespace: str | None = None,
) -> dict[str, Any] | None:
    from eda_mcp_client.alarm_monitor.diagnostics import resolve_diagnostic_definition_name

    rows = _rows(await execute(client, "list_eda_resources", {"resource_type": "workflowdefinition"}))
    want = (name or "").strip().lower()
    diag_resolved = resolve_diagnostic_definition_name(name, rows)
    if diag_resolved:
        for row in rows:
            if _wf_def_name(row).lower() == diag_resolved.lower():
                if namespace and _wf_def_namespace(row) != namespace:
                    continue
                return row
    for row in rows:
        if _wf_def_name(row).lower() == want:
            if namespace and _wf_def_namespace(row) != namespace:
                continue
            return row
    resolved = resolve_workflow_definition_name(name, rows)
    if resolved:
        for row in rows:
            if _wf_def_name(row).lower() == resolved.lower():
                return row
    return None


def build_workflow_input_cr(
    wf_def: dict[str, Any],
    user_args: dict[str, Any],
) -> dict[str, Any]:
    spec = wf_def.get("spec") if isinstance(wf_def.get("spec"), dict) else {}
    flow = spec.get("flowDefinitionResource") if isinstance(spec.get("flowDefinitionResource"), dict) else {}
    group = str(flow.get("group") or "")
    version = str(flow.get("version") or "v1")
    kind = str(flow.get("kind") or "")
    if not group or not kind:
        raise ValueError("WorkflowDefinition has no flowDefinitionResource")
    if "{{" in group or "{{" in kind or "{{" in version:
        raise ValueError(
            f"WorkflowDefinition flowDefinitionResource has unresolved template placeholders: "
            f"group={group!r} version={version!r} kind={kind!r}"
        )

    def_name = _wf_def_name(wf_def)
    ns_default = _wf_def_namespace(wf_def)
    namespaced = bool(spec.get("namespaced", True))

    meta_name = str(user_args.get("name") or user_args.get("metadata_name") or "").strip()
    if not meta_name:
        meta_name = f"{def_name}-{int(time.time())}"

    meta_ns = str(user_args.get("namespace") or user_args.get("fabric_namespace") or ns_default).strip()
    metadata: dict[str, Any] = {"name": meta_name}
    if namespaced:
        metadata["namespace"] = meta_ns

    cr_spec: dict[str, Any] = {}
    if isinstance(user_args.get("labels"), dict):
        metadata["labels"] = user_args["labels"]
    if isinstance(user_args.get("annotations"), dict):
        metadata["annotations"] = user_args["annotations"]
    skip = {"name", "metadata_name", "namespace", "fabric_namespace", "dryrun", "labels", "annotations"}
    for key, val in user_args.items():
        kl = str(key).lower()
        if kl in skip or val is None or val == "":
            continue
        cr_spec[str(key)] = val

    return {
        "apiVersion": f"{group}/{version}",
        "kind": kind,
        "metadata": metadata,
        "spec": cr_spec,
    }


async def start_workflow(
    execute: ExecuteFn,
    client: Any,
    *,
    definition_name: str,
    user_args: dict[str, Any] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Start an EDA WorkflowDefinition by creating its input CR via trans-post-transaction."""
    trace: list[dict[str, Any]] = []
    args = dict(user_args or {})

    wf_def = await fetch_workflow_definition(execute, client, definition_name, namespace=args.get("namespace"))
    if not wf_def:
        return {
            "ok": False,
            "error": f"WorkflowDefinition `{definition_name}` not found",
            "trace": trace,
        }

    from eda_mcp_client.alarm_monitor.diagnostics import resolve_diagnostic_key
    from eda_mcp_client.web.workflow_form_builder import (
        form_values_to_workflow_args,
        is_diagnostic_prompt,
        normalize_workflow_input_args,
        schema_fields_for_prompt,
    )
    flow = (wf_def.get("spec") or {}).get("flowDefinitionResource") or {}
    wf_key = resolve_diagnostic_key(definition_name) or str(flow.get("kind") or definition_name or "").lower()
    if is_diagnostic_prompt(wf_key):
        args = form_values_to_workflow_args(
            wf_key,
            args,
            form_schema=schema_fields_for_prompt(wf_key),
        )
    else:
        args = normalize_workflow_input_args(wf_key, args)
    resolved_name = _wf_def_name(wf_def) or definition_name
    kind = flow.get('kind') or 'resource'
    if is_diagnostic_prompt(wf_key):
        try:
            workflow_cr = build_workflow_cr(wf_def, args)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc), 'trace': trace}
        meta = workflow_cr.get('metadata') if isinstance(workflow_cr.get('metadata'), dict) else {}
        wf_ns = str(meta.get('namespace') or '-')
        wf_instance = str(meta.get('name') or '-')
        input_keys = list((workflow_cr.get('spec') or {}).get('input') or {})
        if dry_run:
            summary = (
                'Dry-run for workflow **' + resolved_name + '** (creates Workflow CR, not ' + kind + ' via transaction).'
                + '\n\nWorkflow instance: ' + wf_instance + ' in namespace ' + wf_ns + '.'
                + '\n\nspec.type: ' + resolved_name + '; spec.input keys: ' + str(input_keys) + '.'
                + '\n\nWorkflow input CRs cannot use trans-post-transaction on EDA. Reply **confirm** to run via ' + (diagnostic_run_tool(wf_key) or CREATE_WORKFLOW_MCP_TOOL) + ' (if installed) or kubectl apply of the Workflow CR.'
            )
            return {
                'ok': True,
                'dry_run': True,
                'workflow_definition': resolved_name,
                'workflow_cr': workflow_cr,
                'input_cr': workflow_cr,
                'summary': summary,
                'trace': trace,
                'workflow_create_tool': CREATE_WORKFLOW_MCP_TOOL,
            }
        outcome = await start_diagnostic_workflow(
            execute, client, workflow_key=wf_key, workflow_cr=workflow_cr,
        )
        trace.extend(outcome.get('trace') or [])
        if not outcome.get('ok'):
            return {
                'ok': False,
                'error': outcome.get('error') or 'Workflow CR create failed',
                'trace': trace,
                'workflow_definition': resolved_name,
                'workflow_cr': workflow_cr,
            }
        summary = 'Workflow **' + resolved_name + '** started (created Workflow CR ' + wf_instance + ' in ' + wf_ns + ').'
        return {
            'ok': True,
            'dry_run': False,
            'workflow_definition': resolved_name,
            'workflow_key': wf_key,
            'workflow_cr': workflow_cr,
            'input_cr': workflow_cr,
            'summary': summary,
            'trace': trace,
            'run_outcome': outcome,
            'workflow_create_tool': CREATE_WORKFLOW_MCP_TOOL,
        }

    try:
        input_cr = build_workflow_input_cr(wf_def, args)
    except ValueError as exc:
        return {'ok': False, 'error': str(exc), 'trace': trace}

    phase = 'dry-run' if dry_run else 'apply'
    desc = 'Start workflow ' + resolved_name + ' (' + kind + ') ' + phase
    tx_args, _ = normalize_trans_post_transaction({
        'description': desc,
        'dryRun': bool(dry_run),
        'crs': [{'type': {'create': {'value': input_cr}}}],
    })
    tx_result = await execute(client, 'trans-post-transaction', tx_args)
    trace.append({
        'name': 'trans-post-transaction',
        'arguments': tx_args,
        'phase': 'start-workflow',
        'result': tx_result,
        'error': _err(tx_result),
    })
    tx_err = _err(tx_result)
    if isinstance(tx_result, dict) and (tx_result.get('isError') or tx_err):
        return {
            'ok': False,
            'error': tx_err or 'trans-post-transaction failed',
            'trace': trace,
            'transaction_id': _transaction_id(tx_result),
            'input_cr': input_cr,
            'workflow_definition': resolved_name,
        }

    tx_id = _transaction_id(tx_result)
    if dry_run:
        summary = (
            'Dry-run submitted for workflow **' + resolved_name + '** (creates ' + kind + ').'
            + (' Transaction ID: **' + str(tx_id) + '**.' if tx_id else '')
            + '\n\nInput CR namespace: ' + str(input_cr.get('metadata', {}).get('namespace', '-')) + '.'
            + '\n\nReply **confirm** to apply or adjust args and start again.'
        )
    else:
        summary = (
            'Workflow **' + resolved_name + '** started (creates ' + kind + ').'
            + (' Transaction ID: **' + str(tx_id) + '**.' if tx_id else '')
        )
    return {
        'ok': True,
        'dry_run': dry_run,
        'workflow_definition': resolved_name,
        'input_cr': input_cr,
        'transaction_id': tx_id,
        'summary': summary,
        'trace': trace,
        'tx_args': tx_args,
    }


async def dry_run_workflow_definition(
    execute: ExecuteFn,
    client: Any,
    *,
    definition_name: str,
    user_args: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return await start_workflow(
        execute, client, definition_name=definition_name, user_args=user_args, dry_run=True,
    )


async def try_start_workflow(
    execute: ExecuteFn,
    client: Any,
    definition_name: str,
    user_args: dict[str, Any] | None = None,
    *,
    dry_run: bool = True,
) -> dict[str, Any] | None:
    """Return chat payload for start_workflow / start-workflow tool."""
    name = (definition_name or "").strip()
    if not name:
        return None

    outcome = await start_workflow(
        execute, client, definition_name=name, user_args=user_args or {}, dry_run=dry_run,
    )
    trace = outcome.get("trace") or []
    tool_label = "start_workflow"
    if not outcome.get("ok"):
        return await build_failure_chat_response(
            client,
            title=f"Could not start workflow `{name}`.",
            outcome=outcome,
            tools=[tool_label, "trans-post-transaction"],
            phase="start-workflow",
            reasoning=f"Start WorkflowDefinition {name}",
        )

    tx_display = await _transaction_detail_display(client, outcome.get("transaction_id"))
    reply = outcome["summary"]
    if tx_display and tx_display.get("summary"):
        reply += f"\n\n**Transaction detail:** {tx_display['summary']}"

    exec_displays: list[dict[str, Any]] = []
    if not outcome.get("dry_run"):
        polled = await poll_workflow_execution_results(execute, client, outcome=outcome)
        trace.extend(polled.get("trace") or [])
        exec_displays = list(polled.get("displays") or [])
        note = str(polled.get("summary_note") or "").strip()
        if note:
            reply += f"\n\n**Execution:** {note}"

    summary_line = reply.split("\n")[0].replace("*", "").strip()[:120]
    text_display = {
        "type": "text",
        "title": f"Workflow {outcome.get('workflow_definition', name)}",
        "summary": summary_line,
        "markdown": reply,
    }
    formatted: list[dict[str, Any]] = [text_display]
    if tx_display:
        formatted.insert(0, tx_display)
    formatted.extend(exec_displays)

    trace_out: list[dict[str, Any]] = [{
        "name": tool_label,
        "arguments": {"name": name, "dry_run": bool(outcome.get("dry_run"))},
        "phase": "start-workflow",
        "display": text_display,
    }]
    for entry in trace:
        e = dict(entry)
        if not e.get("display") and e.get("result") is not None:
            from eda_mcp_client.web.formatters import format_tool_display
            try:
                e["display"] = format_tool_display(str(e.get("name") or ""), e.get("result"))
            except Exception:  # noqa: BLE001
                pass
        trace_out.append(e)
    for disp in formatted:
        if not isinstance(disp, dict) or disp.get("type") in ("text", "error"):
            continue
        if any(
            isinstance(t.get("display"), dict)
            and t["display"].get("type") == disp.get("type")
            and t["display"].get("title") == disp.get("title")
            for t in trace_out
        ):
            continue
        trace_out.append({"name": "workflow-result", "phase": "workflow-result", "display": disp})

    payload: dict[str, Any] = {
        "reply": reply,
        "reply_raw": "",
        "tool_trace": trace_out,
        "reasoning_trace": [{"round": 0, "content": outcome["summary"], "tools": [tool_label]}],
        "agent_steps": [{"round": 0, "phase": "start-workflow", "reasoning": outcome["summary"], "tools_planned": [tool_label]}],
        "formatted_tables": formatted,
        "transaction_detail": tx_display,
        "executor": True,
    }
    wf_cr = outcome.get("workflow_cr") if isinstance(outcome.get("workflow_cr"), dict) else {}
    wf_meta = wf_cr.get("metadata") if isinstance(wf_cr.get("metadata"), dict) else {}
    wf_spec = wf_cr.get("spec") if isinstance(wf_cr.get("spec"), dict) else {}
    payload["workflow_run_context"] = {
        "workflow_name": str(wf_meta.get("name") or "").strip(),
        "workflow_key": str(outcome.get("workflow_key") or wf_spec.get("type") or "").strip(),
        "workflow_definition": str(outcome.get("workflow_definition") or name).strip(),
        "namespace": str(wf_meta.get("namespace") or "").strip() or None,
    }
    if outcome.get("dry_run"):
        payload["workflow_pending"] = {
            "prompt": f"workflow:{outcome.get('workflow_definition', name)}",
            "workflow_definition": outcome.get("workflow_definition", name),
            "tx_args": outcome.get("tx_args"),
            "workflow_cr": outcome.get("workflow_cr"),
            "workflow_create_tool": outcome.get("workflow_create_tool"),
        }
    return payload


async def try_run_workflow_definition(
    execute: ExecuteFn,
    client: Any,
    definition_name: str,
    user_args: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Backward-compatible alias for try_start_workflow."""
    return await try_start_workflow(execute, client, definition_name, user_args, dry_run=True)
