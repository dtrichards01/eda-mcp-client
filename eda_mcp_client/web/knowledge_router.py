"""Knowledge query routing: EDA docs + CRD lookups."""
from __future__ import annotations

import re
from typing import Any

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.eda_crd import extract_resource_type_from_query, is_crd_query
from eda_mcp_client.web.eda_docs import is_docs_query, match_docs_topic


def is_knowledge_query(query: str) -> bool:
    return is_crd_query(query) or is_docs_query(query)


def _operational_query_plan(query: str) -> dict[str, Any] | None:
    """Prefer live EQL/view queries over generic docs for operational asks."""
    from eda_mcp_client.web.eql_path_registry import is_eql_guidance_query, match_registry, registry_tool_plan
    from eda_mcp_client.web.eql_views import is_allocations_query, match_eql_plans_from_query

    if is_allocations_query(query) or match_eql_plans_from_query(query):
        plan = registry_tool_plan(query)
        if plan:
            plan.pop("_reason", None)
            return plan
    match = match_registry(query, min_score=10)
    if match and (match.entry.view_key or match.entry.kind in {"operational", "state"}):
        if not re.search(r"\b(?:documentation|docs page|user guide|manual)\b", query, re.I):
            plan = registry_tool_plan(query)
            if plan:
                plan.pop("_reason", None)
                return plan
    return None


def _nokia_docs_plan(query: str) -> dict[str, Any] | None:
    from eda_mcp_client.web.nokia_docs import is_nokia_docs_query, resolve_chapter, search_nokia_docs

    if not is_nokia_docs_query(query):
        return None
    ch = resolve_chapter(query)
    if ch and ch.get("format") != "pdf":
        return {
            "id": f"auto-nokia-{ch.get('id', 'doc')}",
            "name": "read_nokia_docs",
            "arguments": {"topic": ch.get("id") or ch.get("slug")},
        }
    hits = search_nokia_docs(query, limit=1)
    if hits and hits[0].get("score", 0) >= 10:
        h = hits[0]
        return {
            "id": f"auto-nokia-{h.get('id', 'doc')}",
            "name": "read_nokia_docs",
            "arguments": {"topic": h.get("id") or h.get("slug")},
        }
    return None


def auto_knowledge_tool_calls(query: str) -> list[dict[str, Any]]:
    """Deterministic prefetch for docs/CRD schema questions."""
    if not query or not is_knowledge_query(query):
        return []

    operational = _operational_query_plan(query)
    if operational:
        return [operational]

    nokia = _nokia_docs_plan(query)
    if nokia:
        return [nokia]

    topic = match_docs_topic(query)
    docs_first = topic and is_docs_query(query) and not re.search(
        r"\b(crd|schema|spec\s+fields?|status\s+fields?|what\s+fields?)\b",
        query,
        re.I,
    )
    if docs_first:
        return [{
            "id": f"auto-docs-{topic.replace('/', '-')}",
            "name": "read_eda_docs",
            "arguments": {"topic": topic},
        }]

    # CRD/schema questions when a resource type is identifiable
    if is_crd_query(query):
        rtype = extract_resource_type_from_query(query)
        if rtype:
            return [{
                "id": f"auto-crd-{rtype}",
                "name": "lookup_eda_crd",
                "arguments": {"resource_type": rtype},
            }]

    # generic docs ask with no topic — user guide
    if is_docs_query(query):
        return [{
            "id": "auto-docs-user-guide",
            "name": "read_eda_docs",
            "arguments": {"topic": "user-guide"},
        }]

    return []
