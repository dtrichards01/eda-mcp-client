"""MCP prompt listing, execution, and chat prefetch routing."""
from __future__ import annotations

import re
from typing import Any

from eda_mcp_client.web.workflow_form_builder import (
    DIAGNOSTIC_PROMPT_NAMES,
    form_values_to_workflow_args,
    is_diagnostic_prompt,
)

RUN_PROMPT_RE = re.compile(
    r"\b(?:run|render|execute|use)\s*(?:the\s+)?(?:mcp\s+)?(?:prompt\s+)?"
    r"|\brun(?=(?:create-fabric|deploy-fabric|rotate-node-certificate)\b)",
    re.I,
)


def normalize_run_query(query: str) -> str:
    """Insert missing space: runcreate-fabric -> run create-fabric."""
    if not query:
        return query
    q = query
    for pname in PROMPT_NAMES:
        q = re.sub(rf"\brun(?={re.escape(pname)}\b)", "run ", q, flags=re.I)
    return q


DEPLOY_PROMPT_NAMES = (
    "create-fabric",
    "deploy-fabric",
    "rotate-node-certificate",
)

PROMPT_NAMES = (
    "create-fabric",
    "deploy-fabric",
    "rotate-node-certificate",
    *tuple(sorted(DIAGNOSTIC_PROMPT_NAMES)),
)

MCP_PROMPT_NAMES = frozenset(PROMPT_NAMES)




def _diagnostic_start_workflow_call(prompt_name: str, query: str) -> list[dict[str, Any]]:
    from eda_mcp_client.web.workflow_prompt_catalog import plan_diagnostic_workflow_prefetch

    calls = plan_diagnostic_workflow_prefetch(query)
    if calls:
        return calls
    args = form_values_to_workflow_args(prompt_name, _parse_prompt_arguments(query))
    return [{
        "id": f"auto-start-wf-{prompt_name}",
        "name": "start_workflow",
        "arguments": {"name": prompt_name, "arguments": args, "dry_run": True},
        "_reason": f"Start diagnostic workflow {prompt_name} (dry-run)",
    }]

def _parse_prompt_arguments(query: str) -> dict[str, str]:
    args: dict[str, str] = {}
    for m in re.finditer(
        r"\b([a-zA-Z][a-zA-Z0-9_-]*)\s*[=:]\s*"
        r"[\"\']?([^\"\'\s,]+)[\"\']?",
        query,
    ):
        key = m.group(1).lower()
        if key in ("run", "prompt", "workflow", "the", "and", "or"):
            continue
        args[key] = m.group(2)
    return args

def _workflow_tool_arguments(query: str, definition_name: str) -> dict[str, Any]:
    args = _parse_prompt_arguments(query)
    dry = args.pop("dryrun", None)
    payload: dict[str, Any] = {"name": definition_name, "arguments": args}
    if dry is not None:
        payload["dry_run"] = str(dry).lower() not in ("false", "0", "no")
    return payload


def plan_prompt_prefetch(query: str) -> list[dict[str, Any]] | None:
    """Route list/run prompt queries without LLM tool calls."""
    if not query:
        return None
    query = normalize_run_query(query)
    ql = query.lower().strip()

    from eda_mcp_client.web.workflow_prompt_catalog import plan_diagnostic_workflow_prefetch

    diagnostic = plan_diagnostic_workflow_prefetch(query)
    if diagnostic:
        return diagnostic

    vnet = plan_vnet_template_prefetch(query)
    if vnet:
        return vnet
    catalog = plan_workflow_catalog_prefetch(query)
    if catalog:
        return catalog

    if re.search(r"\b(list|show)\s+(all\s+)?(mcp\s+)?prompts?\b", ql):
        return [{"id": "auto-list-prompts", "name": "list_eda_prompts", "arguments": {}}]

    m = re.search(
        r"\b(?:run|render|execute|use)\s+(?:the\s+)?(?:mcp\s+)?prompt\s+[\"']?([a-z][a-z0-9-]*)[\"']?",
        ql,
    )
    if m:
        name = m.group(1)
        if is_diagnostic_prompt(name):
            return _diagnostic_start_workflow_call(name, query)
        return [{
            "id": f"auto-prompt-{name}",
            "name": "run_eda_prompt",
            "arguments": {"name": name, "arguments": _parse_prompt_arguments(query)},
        }]

    m_start = re.search(r"\bstart-workflow\s+([a-z][a-z0-9-]*)", ql)
    if m_start:
        wname = m_start.group(1)
        return [{
            "id": f"auto-start-wf-{wname}",
            "name": "start_workflow",
            "arguments": _workflow_tool_arguments(query, wname),
        }]

    m_wf = re.search(
        r"\b(?:run|execute|start)\s+(?:workflow(?:-definition)?|wfdef)\s+([a-z][a-z0-9-]*)",
        ql,
    )
    if m_wf:
        wname = m_wf.group(1)
        return [{
            "id": f"auto-wfdef-{wname}",
            "name": "start_workflow",
            "arguments": _workflow_tool_arguments(query, wname),
        }]

    m2 = re.search(r"\b(?:run|execute|start)\s+([a-z][a-z0-9-]*)\b", ql)
    if m2:
        name = m2.group(1)
        if name not in ("prompt", "workflow", "workflows", "the", "wfdef"):
            diag = plan_diagnostic_workflow_prefetch(query)
            if diag:
                return diag
            if is_diagnostic_prompt(name):
                return _diagnostic_start_workflow_call(name, query)
            tool = "run_eda_prompt" if name in DEPLOY_PROMPT_NAMES else "start_workflow"
            return [{
                "id": f"auto-run-{name}",
                "name": tool,
                "arguments": {"name": name, "arguments": _parse_prompt_arguments(query)},
            }]

    for pname in PROMPT_NAMES:
        if re.search(rf"\b(?:run|render|execute|use)\s*{re.escape(pname)}\b", ql):
            if is_diagnostic_prompt(pname):
                return _diagnostic_start_workflow_call(pname, query)
            return [{
                "id": f"auto-prompt-{pname}",
                "name": "run_eda_prompt",
                "arguments": {"name": pname, "arguments": _parse_prompt_arguments(query)},
            }]
        if pname.replace("-", " ") in ql and any(
            w in ql for w in ("run", "render", "execute", "use", "prompt")
        ):
            if is_diagnostic_prompt(pname):
                return _diagnostic_start_workflow_call(pname, query)
            return [{
                "id": f"auto-prompt-{pname}",
                "name": "run_eda_prompt",
                "arguments": {"name": pname, "arguments": _parse_prompt_arguments(query)},
            }]

    return None


def plan_vnet_template_prefetch(query: str) -> list[dict[str, Any]] | None:
    """Route VirtualNetwork template create/preview commands."""
    if not query:
        return None
    ql = query.lower().strip()
    if ql in ("vnet template", "vnet template schema", "virtualnetwork template", "vnet templates", "list vnet templates"):
        return [{"id": "auto-vnet-schema", "name": "get_vnet_template_schema", "arguments": {}}]
    if re.search(r"\b(?:create|build|preview)\s+(?:(?:vnet|virtualnetwork|virtual-network)|virtual\s+network)\b", ql):
        from eda_mcp_client.web.service_templates.virtualnetwork_template import parse_vnet_template_args
        return [{
            "id": "auto-create-vnet",
            "name": "create_vnet_template",
            "arguments": parse_vnet_template_args(query),
        }]
    return None


def plan_workflow_catalog_prefetch(query: str) -> list[dict[str, Any]] | None:
    """Route unified workflow catalog queries (MCP prompts + definitions)."""
    if not query:
        return None
    ql = query.lower().strip()
    if ql in ("run", "run workflow", "run workflows", "workflows help", "workflow help", "workflows", "workflow"):
        return [{"id": "auto-workflow-catalog", "name": "list_eda_workflow_catalog", "arguments": {}}]
    if re.search(r"\b(list|show)\s+(all\s+)?(runnable\s+)?workflows?\b", ql):
        if "definition" in ql or "definitions" in ql or "template" in ql:
            return [{"id": "auto-wf-defs", "name": "list_eda_resources", "arguments": {"resource_type": "workflowdefinition"}}]
        if any(x in ql for x in ("run", "execut", "started", "completed", "failed", "history")):
            return None  # let tool_router handle executed runs
        return [{"id": "auto-workflow-catalog", "name": "list_eda_workflow_catalog", "arguments": {}}]
    if re.search(r"\b(list|show)\s+(all\s+)?(mcp\s+)?workflow\s+prompts?\b", ql):
        return [{"id": "auto-list-prompts", "name": "list_eda_prompts", "arguments": {}}]
    return None


def format_workflow_catalog_display(payload: dict[str, Any]) -> dict[str, Any]:
    """Combined MCP prompts + WorkflowDefinition table (EDA UI columns)."""
    from eda_mcp_client.web.formatters import _markdown_table
    from eda_mcp_client.web.workflow_definitions import (
        WORKFLOW_DEFINITION_HEADERS,
        workflow_definition_row,
    )

    prompts = payload.get("prompts") or []
    definitions = payload.get("definitions") or []

    md_parts: list[str] = []
    if prompts:
        p_headers = ["Prompt", "Description", "Arguments"]
        p_rows: list[list[str]] = []
        for p in prompts:
            arg_bits = []
            for a in p.get("arguments") or []:
                req = "*" if a.get("required") else ""
                arg_bits.append(f"{a.get('name', '')}{req}")
            p_rows.append([
                str(p.get("name") or ""),
                str(p.get("description") or "")[:70],
                ", ".join(arg_bits) or "—",
            ])
        md_parts.append("### MCP prompts\n\n" + _markdown_table(p_headers, p_rows))

    if definitions:
        def_rows = sorted(
            [workflow_definition_row(d) for d in definitions if isinstance(d, dict)],
            key=lambda r: (r[0], r[2]),
        )
        md_parts.append(
            "### Workflow definitions\n\n"
            + _markdown_table(WORKFLOW_DEFINITION_HEADERS, def_rows)
        )

    md = "\n\n".join(md_parts) if md_parts else "_No workflows found._"
    md += (
        "\n\n**Run MCP prompt:** `run create-fabric fabric_name=X fabric_namespace=Y`"
        "\n**Start workflow:** `start workflow oam-ping-gvk name=ping1 namespace=eda`"
        "\n**List executed runs:** `list workflow runs`"
    )
    def_rows_only = [workflow_definition_row(d) for d in definitions if isinstance(d, dict)]
    return {
        "type": "table",
        "title": "EDA Workflows",
        "headers": WORKFLOW_DEFINITION_HEADERS,
        "rows": def_rows_only,
        "summary": f"{len(prompts)} prompt(s), {len(definitions)} definition(s)",
        "markdown": md,
    }


def prompt_messages_to_markdown(payload: dict[str, Any]) -> str:
    lines = [f"# MCP Prompt: `{payload.get('name', 'prompt')}`", ""]
    if payload.get("description"):
        lines.append(str(payload["description"]))
        lines.append("")
    if payload.get("arguments"):
        lines.append("**Arguments:**")
        for key, val in payload["arguments"].items():
            lines.append(f"- `{key}` = `{val}`")
        lines.append("")
    for msg in payload.get("messages") or []:
        role = str(msg.get("role") or "message").title()
        text = str(msg.get("text") or msg.get("content") or "").strip()
        if not text:
            continue
        lines.append(f"## {role}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip()


def format_prompt_list_display(result: dict[str, Any]) -> dict[str, Any]:
    prompts = result.get("prompts") or []
    if not prompts:
        return {
            "type": "text",
            "title": "MCP Prompts",
            "summary": "No prompts available",
            "markdown": "_No MCP prompts found._",
        }
    headers = ["Prompt", "Description", "Arguments"]
    rows: list[list[str]] = []
    for p in prompts:
        arg_bits = []
        for a in p.get("arguments") or []:
            req = "*" if a.get("required") else ""
            arg_bits.append(f"{a.get('name', '')}{req}")
        rows.append([
            str(p.get("name") or ""),
            str(p.get("description") or "")[:80],
            ", ".join(arg_bits) or "—",
        ])
    from eda_mcp_client.web.formatters import _markdown_table

    md = _markdown_table(headers, rows)
    md += "\n_Run with:_ `run prompt <name>` or `run deploy-fabric fabric_name=pod-1 fabric_namespace=my-ns`"
    return {
        "type": "table",
        "title": "MCP Prompts",
        "headers": headers,
        "rows": rows,
        "summary": f"{len(prompts)} prompt(s)",
        "markdown": md,
    }


def format_prompt_run_display(result: dict[str, Any]) -> dict[str, Any]:
    name = str(result.get("name") or "prompt")
    md = prompt_messages_to_markdown(result)
    return {
        "type": "text",
        "title": f"Prompt — {name}",
        "summary": f"Rendered {len(result.get('messages') or [])} message(s)",
        "markdown": md,
        "report": True,
    }
