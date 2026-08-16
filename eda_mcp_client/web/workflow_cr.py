from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from typing import Any, Awaitable, Callable

ExecuteFn = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]

logger = logging.getLogger(__name__)

CREATE_WORKFLOW_MCP_TOOL = "create-core-eda-nokia-com-v1-workflows"
WORKFLOW_CR_API_VERSION = "core.eda.nokia.com/v1"
WORKFLOW_CR_KIND = "Workflow"

# EDA MCPToolDefinition run-* tools (workflowRef provider) — see mcp-diagnostic-tools-v0.1.yaml
DIAGNOSTIC_RUN_TOOLS: dict[str, str] = {
    "islping": "run-isl-ping",
    "ping": "run-oam-ping",
    "edgeping": "run-edge-ping",
    "systemping": "run-system-ping",
}


def _wf_def_name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "")


def _wf_def_namespace(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get(".namespace.name") or meta.get("namespace") or "eda-system")


def diagnostic_run_tool(workflow_key: str) -> str | None:
    return DIAGNOSTIC_RUN_TOOLS.get((workflow_key or "").strip().lower())


def build_workflow_cr(wf_def: dict[str, Any], user_args: dict[str, Any]) -> dict[str, Any]:
    def_name = _wf_def_name(wf_def)
    if not def_name:
        raise ValueError("WorkflowDefinition has no metadata.name")

    ns_default = _wf_def_namespace(wf_def)
    namespaced = bool((wf_def.get("spec") or {}).get("namespaced", True))

    meta_name = str(user_args.get("name") or user_args.get("metadata_name") or "").strip()
    if not meta_name:
        meta_name = f"{def_name}-{int(time.time())}"

    meta_ns = str(user_args.get("namespace") or user_args.get("fabric_namespace") or ns_default).strip()
    metadata: dict[str, Any] = {"name": meta_name}
    if namespaced:
        metadata["namespace"] = meta_ns

    if isinstance(user_args.get("labels"), dict):
        metadata["labels"] = user_args["labels"]
    if isinstance(user_args.get("annotations"), dict):
        metadata["annotations"] = user_args["annotations"]

    skip = {"name", "metadata_name", "namespace", "fabric_namespace", "dryrun", "labels", "annotations"}
    input_spec: dict[str, Any] = {}
    for key, val in user_args.items():
        kl = str(key).lower()
        if kl in skip or val is None or val == "":
            continue
        input_spec[str(key)] = val

    return {
        "apiVersion": WORKFLOW_CR_API_VERSION,
        "kind": WORKFLOW_CR_KIND,
        "metadata": metadata,
        "spec": {"type": def_name, "input": input_spec},
    }


def workflow_input_from_cr(workflow_cr: dict[str, Any]) -> dict[str, Any]:
    spec = workflow_cr.get("spec") if isinstance(workflow_cr.get("spec"), dict) else {}
    inp = spec.get("input")
    return dict(inp) if isinstance(inp, dict) else {}


def _mcp_tool_error(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    if result.get("isError"):
        sc = result.get("structuredContent")
        if isinstance(sc, dict):
            return str(sc.get("message") or sc.get("type") or "MCP tool failed")
        for block in result.get("content") or []:
            if isinstance(block, dict) and block.get("text"):
                return str(block["text"])[:500]
        return "MCP tool failed"
    return None


async def mcp_tool_available(client: Any, tool_name: str) -> bool:
    try:
        tools = await client.list_tools()
        names = {t.name for t in tools}
        return tool_name in names
    except Exception:  # noqa: BLE001
        return False


async def create_workflow_cr_via_kubectl(workflow_cr: dict[str, Any]) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    kubectl = shutil.which("kubectl")
    if not kubectl:
        return {
            "ok": False,
            "error": "kubectl not found; install run-* MCPToolDefinitions or create-core-eda-nokia-com-v1-workflows on the EDA MCP server",
            "trace": trace,
            "workflow_cr": workflow_cr,
        }
    payload = json.dumps(workflow_cr)
    proc = await asyncio.create_subprocess_exec(
        kubectl,
        "apply",
        "-f",
        "-",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate(payload.encode())
    out = stdout.decode(errors="replace").strip()
    err = stderr.decode(errors="replace").strip()
    trace.append({
        "name": "kubectl-apply",
        "arguments": workflow_cr,
        "phase": "create-workflow-cr",
        "result": {"exit_code": proc.returncode, "stdout": out, "stderr": err},
        "error": err if proc.returncode else None,
    })
    if proc.returncode:
        return {
            "ok": False,
            "error": err or out or f"kubectl apply failed (exit {proc.returncode})",
            "trace": trace,
            "workflow_cr": workflow_cr,
        }
    summary = out or "Workflow CR applied via kubectl"
    return {"ok": True, "trace": trace, "workflow_cr": workflow_cr, "summary": summary}


async def run_diagnostic_workflow_via_mcp(
    execute: ExecuteFn,
    client: Any,
    *,
    workflow_key: str,
    workflow_cr: dict[str, Any],
) -> dict[str, Any]:
    tool_name = diagnostic_run_tool(workflow_key)
    if not tool_name:
        return {"ok": False, "error": f"No run-* MCP tool mapped for {workflow_key}"}
    if not await mcp_tool_available(client, tool_name):
        return {"ok": False, "error": f"MCP tool {tool_name} is not installed on the EDA server"}
    args = workflow_input_from_cr(workflow_cr)
    trace: list[dict[str, Any]] = []
    result = await execute(client, tool_name, args)
    trace.append({
        "name": tool_name,
        "arguments": args,
        "phase": "run-diagnostic-workflow",
        "result": result,
        "error": _mcp_tool_error(result),
    })
    err = _mcp_tool_error(result)
    if err:
        return {"ok": False, "error": err, "trace": trace, "workflow_cr": workflow_cr}
    return {"ok": True, "trace": trace, "workflow_cr": workflow_cr, "result": result, "run_tool": tool_name}


async def create_workflow_cr_via_mcp(
    execute: ExecuteFn,
    client: Any,
    workflow_cr: dict[str, Any],
    *,
    tool_name: str = CREATE_WORKFLOW_MCP_TOOL,
) -> dict[str, Any]:
    trace: list[dict[str, Any]] = []
    if not await mcp_tool_available(client, tool_name):
        return {
            "ok": False,
            "error": f"MCP tool {tool_name} is not available on the EDA server",
            "trace": trace,
            "workflow_cr": workflow_cr,
        }
    result = await execute(client, tool_name, dict(workflow_cr))
    trace.append({
        "name": tool_name,
        "arguments": workflow_cr,
        "phase": "create-workflow-cr",
        "result": result,
        "error": _mcp_tool_error(result),
    })
    err = _mcp_tool_error(result)
    if err:
        return {"ok": False, "error": err, "trace": trace, "workflow_cr": workflow_cr}
    return {"ok": True, "trace": trace, "workflow_cr": workflow_cr, "result": result}


async def start_diagnostic_workflow(
    execute: ExecuteFn,
    client: Any,
    *,
    workflow_key: str,
    workflow_cr: dict[str, Any],
) -> dict[str, Any]:
    """Apply a diagnostic workflow: run-* MCP tool, create Workflow CR, or kubectl fallback."""
    run_out = await run_diagnostic_workflow_via_mcp(
        execute, client, workflow_key=workflow_key, workflow_cr=workflow_cr,
    )
    if run_out.get("ok"):
        return run_out

    create_out = await create_workflow_cr_via_mcp(execute, client, workflow_cr)
    if create_out.get("ok"):
        return create_out

    kubectl_out = await create_workflow_cr_via_kubectl(workflow_cr)
    if kubectl_out.get("ok"):
        kubectl_out["trace"] = (run_out.get("trace") or []) + (create_out.get("trace") or []) + (kubectl_out.get("trace") or [])
        return kubectl_out

    errors = [run_out.get("error"), create_out.get("error"), kubectl_out.get("error")]
    msg = "; ".join(e for e in errors if e) or "Failed to start diagnostic workflow"
    return {
        "ok": False,
        "error": msg,
        "trace": (run_out.get("trace") or []) + (create_out.get("trace") or []) + (kubectl_out.get("trace") or []),
        "workflow_cr": workflow_cr,
    }
