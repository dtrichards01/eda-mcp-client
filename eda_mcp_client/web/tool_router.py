"""Tool name normalization, JSON-in-text parsing, and query auto-routing."""
from __future__ import annotations

import json
import re
from typing import Any

from eda_mcp_client.web.cr_catalog import CR_BY_KEY, match_cr_from_query, resolve_cr
from eda_mcp_client.web.eql_views import match_eql_plans_from_query, resolve_view
from eda_mcp_client.web.knowledge_router import auto_knowledge_tool_calls
from eda_mcp_client.web.prompt_tools import plan_prompt_prefetch, plan_workflow_catalog_prefetch
from eda_mcp_client.web.query_resolver import _is_list_all_query, is_non_eda_query, plan_detail_query, plan_list_query, plan_services_overview

# Wrong names models often emit → real MCP / local tool names
TOOL_ALIASES: dict[str, str] = {
    "list_eda_resources": "list_eda_resources",
    "list-eda_resources": "list-eda-resources",
    "list-eda-resources": "list-eda-resources",
    "list_eda_toponodes": "list_eda_toponodes",
    "list-eda-toponodes": "list_eda_toponodes",
    "list_toponodes": "list_eda_toponodes",
    "list_eda_nodes": "list_eda_toponodes",
    "get_eda_resource": "get-eda-resource",
    "get-eda_resource": "get-eda-resource",
    "get_eda_cr": "get_eda_cr",
    "run_eql": "run_eda_eql",
    "run_eql_query": "run_eda_eql",
    "run-eql": "run_eda_eql",
    "eql": "run_eda_eql",
    "query_eda_view": "query_eda_view",
    "run_eda_eql": "run_eda_eql",
    "list_workflows": "list_eda_workflow_runs",
    "list-workflows": "list_eda_workflow_runs",
    "start_workflow": "start_workflow",
    "start-workflow": "start_workflow",
    "list_eda_workflow_runs": "list_eda_workflow_runs",
    "get_diagnostic_results_by_name": "get-diagnostic-results-by-name",
    "get-diagnostic-results-by-name": "get-diagnostic-results-by-name",
    "get_diagnostic_results": "get-diagnostic-results",
    "list_transactions": "list_eda_transactions",
    "get_transactions": "list_eda_transactions",
    "get-transactions": "list_eda_transactions",
}



def _fuzzy_tool_name(name: str) -> str:
    n = (name or "").strip()
    key = n.lower().replace("-", "_")
    if key in TOOL_ALIASES:
        return TOOL_ALIASES[key]
    if key in TOOL_ALIASES.values() or n in TOOL_ALIASES.values():
        return TOOL_ALIASES.get(key, n)
    low = n.lower()
    if "toponode" in low or (low.startswith("list") and "node" in low):
        return "list_eda_toponodes"
    if "list" in low and "resource" in low:
        return "list-eda-resources"
    if low in ("run eql", "eql") or low == "run-eql":
        return "eql"
    if low in ("list_eda_resources", "list eda resources"):
        return "list_eda_resources"
    if low in ("get_eda_cr", "get eda cr", "get_eda_resource"):
        return "get_eda_cr"
    if "workflow" in low and "definition" not in low:
        return "list_eda_workflow_runs"
    if low in ("query_eda_view", "query eda view"):
        return "query_eda_view"
    if low in ("run_eda_eql", "run eda eql", "run_eql"):
        return "run_eda_eql"
    if low in ("list_eda_workflow_runs", "list workflows", "list-workflows"):
        return "list_eda_workflow_runs"
    return n


def normalize_tool_call(name: str, arguments: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    args = dict(arguments or {})
    name = _fuzzy_tool_name(name)

    if name == "list_eda_toponodes":
        return "list_eda_toponodes", {}

    if name == "list_eda_resources":
        rt = args.get("resource_type") or args.get("kind") or args.get("type")
        cr = resolve_cr(str(rt) if rt else "")
        out = dict(args)
        if cr:
            out["resource_type"] = cr.key
        return "list_eda_resources", out

    if name == "get_eda_cr":
        rt = args.get("resource_type") or args.get("kind") or args.get("type")
        cr = resolve_cr(str(rt) if rt else "")
        out = dict(args)
        if cr:
            out["resource_type"] = cr.key
        return "get_eda_cr", out

    if name == "list-eda-resources":
        if not args.get("name"):
            args["name"] = "all"
        if not args.get("group") and not args.get("kind"):
            args.update({"group": "core_eda_nokia_com", "version": "v1", "kind": "toponode"})
        elif not args.get("group") or not args.get("version") or not args.get("kind"):
            cr = resolve_cr(str(args.get("kind") or ""))
            if cr:
                args.update(cr.list_args(args.get("name") or "all"))
        if not args.get("version"):
            args["version"] = "v1"
        return name, args

    if name == "get-eda-resource":
        if (not args.get("group") or not args.get("kind")) and args.get("resource_type"):
            cr = resolve_cr(str(args["resource_type"]))
            if cr:
                args.update({"group": cr.group, "version": cr.version, "kind": cr.kind})
        return name, args

    if name in {
        "trans-post-transaction",
        "trans-get-summary-result",
        "trans-get-result-execution-v3",
        "trans-get-result-intents-run",
        "get-custom-resource-schema",
        "rotate-node-certificate",
    }:
        from eda_mcp_client.web.workflow_tool_args import normalize_workflow_tool as _normalize_workflow
        _name, normalized, _notes = _normalize_workflow(name, args)
        return _name, normalized

    return name, args


def _parse_json_blob(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if not text.startswith("{"):
        # extract first JSON object from text
        m = re.search(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", text, re.S)
        if not m:
            return None
        text = m.group(0)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def parse_tool_calls_from_content(content: str) -> list[dict[str, Any]]:
    """Ollama often prints {\"name\":..., \"parameters\":...} as text instead of tool_calls."""
    if not content or "name" not in content:
        return []
    calls: list[dict[str, Any]] = []
    blob = _parse_json_blob(content)
    if blob:
        name = blob.get("name") or blob.get("tool")
        params = blob.get("parameters") or blob.get("arguments") or {}
        if name:
            n, a = normalize_tool_call(str(name), params if isinstance(params, dict) else {})
            calls.append({"id": "parsed-0", "name": n, "arguments": a})
    return calls


def is_workflow_runs_query(query: str) -> bool:
    """Executed workflow runs (not workflow definitions)."""
    q = (query or "").lower().strip()
    if q in ("workflow runs", "workflow run"):
        return True
    if "workflow" not in q:
        return False
    if "definition" in q or "definitions" in q:
        return False
    if any(x in q for x in ("execut", "run", "running", "completed", "failed", "started", "status")):
        return True
    if any(w in q for w in ("list", "show", "all", "table", "recent", "every")):
        return True
    return False


def auto_tool_calls_for_query(query: str) -> list[dict[str, Any]]:
    """Deterministic routing when the model fails to call tools."""
    from eda_mcp_client.web.prompt_tools import normalize_run_query

    query = normalize_run_query(query)
    q = (query or "").lower()
    svc_plan = plan_services_overview(query)
    if svc_plan and svc_plan.tool_calls:
        return svc_plan.tool_calls
    catalog_calls = plan_workflow_catalog_prefetch(query)
    if catalog_calls:
        return catalog_calls
    prompt_calls = plan_prompt_prefetch(query)
    if prompt_calls:
        return prompt_calls
    knowledge = auto_knowledge_tool_calls(query)
    if knowledge:
        return knowledge
    plans = match_eql_plans_from_query(query)
    if plans:
        return [
            {
                "id": f"auto-view-{p.view.key}",
                "name": "query_eda_view",
                "arguments": {"view": p.view.key, "filters": p.filters.to_dict()},
            }
            for p in plans
        ]
    q_strip = (query or "").strip()
    if q_strip.startswith(".namespace"):
        return [{"id": "auto-eql", "name": "run_eda_eql", "arguments": {"eql": q_strip}}]
    if is_workflow_runs_query(query):
        limit = 50
        return [{"id": "auto-workflow-runs", "name": "list_eda_workflow_runs", "arguments": {"limit": limit}}]
    from eda_mcp_client.web.cr_catalog import _is_list_query
    from eda_mcp_client.web.query_resolver import (
        _list_remainder,
        _looks_like_instance_name,
        _strip_list_all_prefix,
    )

    if _is_list_query(query):
        plan = plan_list_query(query)
        if plan and plan.tool_calls:
            remainder = _strip_list_all_prefix(_list_remainder(query) or "").strip()
            detail = plan_detail_query(query)
            if detail and detail.tool_calls and remainder and _looks_like_instance_name(remainder):
                return detail.tool_calls
            return plan.tool_calls
    detail = plan_detail_query(query)
    if detail and detail.tool_calls:
        return detail.tool_calls
    plan = plan_list_query(query)
    if plan:
        if plan.tool_calls:
            return plan.tool_calls
        if plan.suggestions:
            return [{"id": "suggestions", "name": "_suggestions", "arguments": {
                "suggestions": [{"resource_type": s.resource_type, "label": s.label, "hint": s.hint, "command": s.command} for s in plan.suggestions],
                "query": query,
            }}]
    if not plan and re.match(r"^\s*get\b", query or "", re.I):
        from eda_mcp_client.web.query_resolver import _plan_get_query
        plan = _plan_get_query(query)
        if plan:
            if plan.tool_calls:
                return plan.tool_calls
            if plan.suggestions:
                return [{"id": "suggestions", "name": "_suggestions", "arguments": {
                    "suggestions": [{"resource_type": s.resource_type, "label": s.label, "hint": s.hint, "command": s.command} for s in plan.suggestions],
                    "query": query,
                }}]
    if re.search(r"\btransaction(s)?\b", q) and re.search(r"\b(list|show|recent|failed|all)\b", q):
        return [{"id": "auto-txn", "name": "list_eda_transactions", "arguments": {"limit": 50}}]
    return []


def is_json_tool_stub(content: str) -> bool:
    """True if content looks like a tool call JSON, not a user answer."""
    if not content or not content.strip().startswith("{"):
        return False
    blob = _parse_json_blob(content)
    return bool(blob and (blob.get("name") or blob.get("tool")))


LOCAL_ONLY_TOOLS = {
    "read_eda_docs",
    "lookup_eda_crd",
    "list_eda_toponodes",
    "list_eda_resources",
    "get_eda_cr",
    "list_eda_transactions",
    "get_eda_transaction_detail",
    "list_eda_workflow_runs",
    "query_eda_view",
    "run_eda_eql",
    "list_eda_workflow_catalog",
    "list_eda_prompts",
    "run_eda_prompt",
    "run_eda_workflow_definition",
    "start_workflow",
    "start-workflow",
    "get_vnet_template_schema",
    "create_vnet_template",
    "list_alarm_workflow_mappings",
    "trigger_workflow_for_alarm",
    "run_diagnostic_workflow",
    "list_eda_workflow_wizard",
    "list_diagnostic_workflows",
    "web_search",
    "fetch_url",
}
