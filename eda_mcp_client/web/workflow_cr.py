from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from typing import Any, Awaitable, Callable

import httpx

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


def _eda_api_host(config: Any | None = None) -> str | None:
    from eda_mcp_client.auth import EdaAuthConfig, load_auth_config

    cfg = config if isinstance(config, EdaAuthConfig) else load_auth_config()
    host = (cfg.host or os.environ.get("EDA_URL") or "").strip()
    return host.rstrip("/") if host else None


def _workflows_v1_path(namespace: str, name: str, *, artifacts: bool = False) -> str:
    suffix = "/_artifacts" if artifacts else ""
    return (
        f"/workflows/v1/{WORKFLOW_CR_API_VERSION}/namespaces/{namespace.strip()}"
        f"/workflows/{name.strip()}{suffix}"
    )


async def _resolve_bearer_token(token: str | None = None) -> str | None:
    if token:
        return token
    try:
        from eda_mcp_client.web.auth_session import resolve_token_provider
        from eda_mcp_client.web.request_context import get_request

        provider = await resolve_token_provider(get_request())
        return await provider.get_access_token()
    except Exception:  # noqa: BLE001
        pass
    try:
        from eda_mcp_client.auth import get_shared_token_provider

        provider = get_shared_token_provider()
        return await provider.get_access_token()
    except Exception:  # noqa: BLE001
        return None


def _merge_workflow_artifacts(workflow: dict[str, Any], artifacts: Any) -> dict[str, Any]:
    """Attach artifact output when status.output.details is missing."""
    status = workflow.get("status") if isinstance(workflow.get("status"), dict) else {}
    output = status.get("output") if isinstance(status.get("output"), dict) else {}
    details = output.get("details")
    if isinstance(details, list) and details:
        return workflow

    artifact_details: list[Any] | None = None
    if isinstance(artifacts, list):
        for item in artifacts:
            if not isinstance(item, dict):
                continue
            item_output = item.get("output") if isinstance(item.get("output"), dict) else {}
            item_details = item_output.get("details")
            if isinstance(item_details, list) and item_details:
                artifact_details = item_details
                break
            if isinstance(item.get("details"), list) and item.get("details"):
                artifact_details = item["details"]
                break
    elif isinstance(artifacts, dict):
        item_output = artifacts.get("output") if isinstance(artifacts.get("output"), dict) else {}
        item_details = item_output.get("details")
        if isinstance(item_details, list) and item_details:
            artifact_details = item_details

    if not artifact_details:
        return workflow

    merged = dict(workflow)
    merged_status = dict(status)
    merged_output = dict(output)
    merged_output["details"] = artifact_details
    merged_status["output"] = merged_output
    merged["status"] = merged_status
    return merged


async def fetch_workflow_via_workflows_v1_api(
    name: str,
    namespace: str,
    *,
    token: str | None = None,
    include_artifacts: bool = True,
) -> dict[str, Any] | None:
    """Read Workflow CR status.output via EDA workflows/v1 REST (UI API)."""
    wf_name = (name or "").strip()
    wf_ns = (namespace or "").strip()
    if not wf_name or not wf_ns:
        return None

    from eda_mcp_client.auth import load_auth_config

    cfg = load_auth_config()
    host = _eda_api_host(cfg)
    if not host:
        return None

    bearer = await _resolve_bearer_token(token)
    if not bearer:
        return None

    headers = {"Authorization": f"Bearer {bearer}", "Accept": "application/json"}
    path = _workflows_v1_path(wf_ns, wf_name)
    url = f"{host}{path}"
    try:
        async with httpx.AsyncClient(verify=cfg.verify_ssl, timeout=30.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                logger.debug("workflows/v1 GET %s -> %s", path, resp.status_code)
                return None
            obj = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.debug("workflows/v1 GET %s failed: %s", path, exc)
        return None

    if not isinstance(obj, dict):
        return None

    if include_artifacts and not _row_has_workflow_output(obj):
        artifacts = await fetch_workflow_artifacts_via_workflows_v1_api(
            wf_name, wf_ns, token=bearer,
        )
        if artifacts is not None:
            obj = _merge_workflow_artifacts(obj, artifacts)
    return obj


def _row_has_workflow_output(row: dict[str, Any]) -> bool:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    output = status.get("output") if isinstance(status.get("output"), dict) else {}
    details = output.get("details")
    return isinstance(details, list) and bool(details)


async def fetch_workflow_artifacts_via_workflows_v1_api(
    name: str,
    namespace: str,
    *,
    token: str | None = None,
) -> Any | None:
    """Fetch workflow _artifacts collection from workflows/v1 API."""
    wf_name = (name or "").strip()
    wf_ns = (namespace or "").strip()
    if not wf_name or not wf_ns:
        return None

    from eda_mcp_client.auth import load_auth_config

    cfg = load_auth_config()
    host = _eda_api_host(cfg)
    if not host:
        return None

    bearer = await _resolve_bearer_token(token)
    if not bearer:
        return None

    headers = {"Authorization": f"Bearer {bearer}", "Accept": "application/json"}
    path = _workflows_v1_path(wf_ns, wf_name, artifacts=True)
    url = f"{host}{path}"
    try:
        async with httpx.AsyncClient(verify=cfg.verify_ssl, timeout=30.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                logger.debug("workflows/v1 GET %s -> %s", path, resp.status_code)
                return None
            return resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.debug("workflows/v1 GET %s failed: %s", path, exc)
        return None


async def fetch_workflow_cr_via_kubectl(
    name: str,
    namespace: str,
) -> dict[str, Any] | None:
    """Read a Workflow CR with status.output via kubectl (MCP get-eda-resource returns empty for Workflow)."""
    wf_name = (name or "").strip()
    wf_ns = (namespace or "").strip()
    if not wf_name or not wf_ns:
        return None
    kubectl = shutil.which("kubectl")
    if not kubectl:
        return None
    proc = await asyncio.create_subprocess_exec(
        kubectl,
        "get",
        "workflow",
        wf_name,
        "-n",
        wf_ns,
        "-o",
        "json",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode:
        logger.debug(
            "kubectl get workflow %s -n %s failed: %s",
            wf_name,
            wf_ns,
            stderr.decode(errors="replace").strip(),
        )
        return None
    try:
        obj = json.loads(stdout.decode(errors="replace"))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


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
    from eda_mcp_client.web.tool_results import to_plain_dict

    trace: list[dict[str, Any]] = []
    if not await mcp_tool_available(client, tool_name):
        return {
            "ok": False,
            "error": f"MCP tool {tool_name} is not available on the EDA server",
            "trace": trace,
            "workflow_cr": workflow_cr,
        }
    cr_payload = to_plain_dict(workflow_cr)
    result = await execute(client, tool_name, cr_payload)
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
