"""MCP prompt catalog: server prompts/list enriched with workflow form schemas."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.workflow_form_builder import (
    enrich_prompt_entry,
    form_values_to_workflow_args,
    is_diagnostic_prompt,
    schema_fields_for_prompt,
)
from eda_mcp_client.web.workflow_definitions import _flow, _meta_name
from eda_mcp_client.alarm_monitor.diagnostics import DIAGNOSTIC_WORKFLOWS
from eda_mcp_client.web.workflow_prompt_catalog import SUPPORTED_WORKFLOW_KEYS

DIAGNOSTIC_KINDS: frozenset[str] = frozenset(
    wf.kind for key, wf in DIAGNOSTIC_WORKFLOWS.items() if key in SUPPORTED_WORKFLOW_KEYS
)


def _prompt_arg(a: Any) -> dict[str, Any]:
    if isinstance(a, dict):
        return {
            "name": str(a.get("name") or ""),
            "title": str(a.get("title") or ""),
            "description": str(a.get("description") or ""),
            "required": bool(a.get("required")),
        }
    return {
        "name": str(getattr(a, "name", "") or ""),
        "title": str(getattr(a, "title", "") or ""),
        "description": str(getattr(a, "description", "") or ""),
        "required": bool(getattr(a, "required", False)),
    }


def mcp_prompt_entries(prompts: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in prompts:
        if isinstance(p, dict):
            name = str(p.get("name") or "")
            args_raw = p.get("arguments") or []
            title = str(p.get("title") or name)
            desc = str(p.get("description") or "")
        else:
            name = str(getattr(p, "name", "") or "")
            args_raw = getattr(p, "arguments", None) or []
            title = str(getattr(p, "title", None) or name)
            desc = str(getattr(p, "description", None) or "")
        if not name:
            continue
        arguments = [_prompt_arg(a) for a in args_raw if _prompt_arg(a)["name"]]
        rows.append({
            "source": "mcp-prompt",
            "name": name,
            "title": title,
            "description": desc,
            "arguments": arguments,
            "required_inputs": [a["name"] for a in arguments if a.get("required")],
            "optional_inputs": [a["name"] for a in arguments if not a.get("required")],
        })
    return rows




def build_workflows_catalog(
    mcp_prompts: list[Any],
    definitions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Workflows tab: diagnostic MCP prompts executed via start_workflow."""
    workflows = [
        enrich_prompt_entry(row, definitions)
        for row in mcp_prompt_entries(mcp_prompts)
        if is_diagnostic_prompt(str(row.get("name") or ""))
    ]
    workflows.sort(key=lambda r: (r.get("title") or r.get("name") or "").lower())
    return {"workflows": workflows, "count": len(workflows)}


def build_prompt_catalog(
    mcp_prompts: list[Any],
    definitions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Prompts tab source: real MCP prompts from server, enriched with form schemas."""
    prompts = [
        enrich_prompt_entry(row, definitions)
        for row in mcp_prompt_entries(mcp_prompts)
        if not is_diagnostic_prompt(str(row.get("name") or ""))
    ]
    prompts.sort(key=lambda r: (r.get("title") or r.get("name") or "").lower())
    return {"prompts": prompts, "count": len(prompts)}


# Backward-compatible alias
def build_wizard_catalog(mcp_prompts: list[Any], definitions: list[dict[str, Any]]) -> dict[str, Any]:
    cat = build_prompt_catalog(mcp_prompts, definitions)
    cat["mcp_prompts"] = cat["prompts"]
    cat["diagnostic_workflows"] = []
    return cat


def diagnostic_workflow_entries(definitions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Legacy helper ??? prefer registered MCPPromptTemplate CRs on cluster."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in definitions:
        if not isinstance(row, dict):
            continue
        flow = _flow(row)
        kind = str(flow.get("kind") or "")
        if kind not in DIAGNOSTIC_KINDS:
            continue
        def_name = _meta_name(row)
        if not def_name or def_name in seen:
            continue
        seen.add(def_name)
        for key, wf in DIAGNOSTIC_WORKFLOWS.items():
            if wf.kind == kind and key in SUPPORTED_WORKFLOW_KEYS:
                rows.append({
                    "source": "workflow-definition",
                    "name": def_name,
                    "key": key,
                    "kind": kind,
                    "title": wf.title,
                    "description": wf.description,
                    "form_schema": schema_fields_for_prompt(key),
                    "workflow_definition": def_name,
                    "run_mode": "start_workflow",
                })
                break
    return rows


def format_prompt_catalog_display(payload: dict[str, Any]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _markdown_table

    prompts = payload.get("prompts") or payload.get("mcp_prompts") or []
    if not prompts:
        md = "_No MCP prompts registered on cluster._\n\nApply `artifacts/mcp-prompts/*.yaml` via transaction."
    else:
        rows = [
            [
                p.get("name", ""),
                p.get("title", ""),
                p.get("run_mode", "run_eda_prompt"),
                p.get("workflow_definition") or "???",
                ", ".join(
                    f["name"] for f in (p.get("form_schema") or [])
                    if f.get("required")
                ) or "???",
            ]
            for p in prompts
        ]
        md = _markdown_table(
            ["Prompt", "Title", "Run mode", "WorkflowDefinition", "Required fields"],
            rows,
        )
    md += (
        "\n\n**Run:** Prompts tab ??? fill form ??? **Run prompt**"
        "\n**Chat:** `run islping namespace=eda fabric=pod-1` or `edgeping leaf-1`"
    )
    return {
        "type": "table",
        "title": "EDA MCP Prompts",
        "summary": f"{len(prompts)} MCP prompt(s) from cluster",
        "markdown": md,
        "prompts": prompts,
    }


format_wizard_catalog_display = format_prompt_catalog_display
