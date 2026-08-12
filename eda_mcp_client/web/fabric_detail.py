"""Fabric overview routing — show fabrics / fabric detail cards."""
from __future__ import annotations

import re

from eda_mcp_client.web.fabrics_overview import FabricsOverviewFilters, FABRICS_OVERVIEW_VIEW
from eda_mcp_client.web.resource_context import (
    canonical_name_from_prior,
    extract_instance_name,
    name_in_prior_context,
)

_FABRIC_TOKEN = re.compile(r"\bfabrics?\b", re.I)
_DETAIL = re.compile(r"\b(detail|details)\b", re.I)
_FABRIC_NAME = re.compile(r"\b(?:pod|fabric)-[a-zA-Z0-9_-]+\b", re.I)


def is_fabrics_overview_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if not _FABRIC_TOKEN.search(q):
        return False
    if _DETAIL.search(q) and _extract_fabric_name(q):
        return False
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?fabrics?\b", q, re.I):
        return True
    if re.search(r"\bfabrics?\s+overview\b", q, re.I):
        return True
    if re.fullmatch(r"(?:show|list|get)?\s*(?:me\s+)?(?:all\s+)?fabrics?", q, re.I):
        return True
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?fabrics?\s+overview\b", q, re.I):
        return True
    return False


def is_fabric_detail_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if re.search(r"\bdetails?\s+of\s+fabric\b", q, re.I):
        return False
    if re.search(r"\bshow\s+fabric\s+[a-zA-Z][a-zA-Z0-9_.-]+\s+detail", q, re.I):
        return True
    if re.search(r"\bfabric\s+detail(?:s)?\s+(?:for|of)\s+[a-zA-Z]", q, re.I):
        return True
    if _DETAIL.search(q) and _extract_fabric_name(q):
        if re.search(r"\b(?:show|list)\s+(?:me\s+)?fabric\b", q, re.I):
            return True
        if _FABRIC_NAME.search(q):
            return True
    return False


def fabrics_context_in_text(text: str) -> bool:
    t = (text or "").lower()
    return "fabrics overview" in t or "**fabrics overview**" in t


def fabrics_context_in_conversation(messages: list[dict] | None) -> bool:
    return fabrics_context_in_text(" ".join((m.get("content") or "") for m in (messages or [])))


def fabric_names_from_assistant(content: str) -> list[str]:
    names: list[str] = []
    for m in re.finditer(r"\*\*([a-zA-Z][a-zA-Z0-9_.-]+)\*\*", content or ""):
        n = m.group(1)
        if n.lower() not in {"fabrics overview", "healthy", "degraded"}:
            names.append(n)
    return names


def _extract_fabric_name(query: str) -> str | None:
    q = query or ""
    m = re.search(r"\bfabric\s+([a-zA-Z][a-zA-Z0-9_.-]+)\s+detail", q, re.I)
    if m:
        return m.group(1)
    m = re.search(r"\bdetail(?:s)?\s+(?:for|of)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
    if m and (_FABRIC_TOKEN.search(q) or _FABRIC_NAME.search(q)):
        return m.group(1)
    m = _FABRIC_NAME.search(q)
    if m:
        return m.group(0)
    filt = parse_fabrics_overview_filters(q)
    return filt.name


def parse_fabrics_overview_filters(query: str, data: dict[str, str] | None = None) -> FabricsOverviewFilters:
    base = FabricsOverviewFilters.from_dict(data)
    if base.name:
        return base
    q = query or ""
    for pat in (
        re.compile(r'["\']([a-zA-Z][a-zA-Z0-9_-]+)["\']'),
        re.compile(r"\bfor\s+([a-zA-Z][a-zA-Z0-9_-]+)\b", re.I),
        _FABRIC_NAME,
        re.compile(r"\bfabric\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    ):
        m = pat.search(q)
        if m:
            base.name = m.group(1) if m.lastindex else m.group(0)
            break
    return base


def plan_fabric_detail_tool_call(query: str) -> dict[str, object] | None:
    if not is_fabric_detail_query(query):
        return None
    filters = parse_fabrics_overview_filters(query)
    return {
        "id": f"auto-fabric-detail-{filters.name or 'unknown'}",
        "name": "query_eda_view",
        "arguments": {"view": FABRICS_OVERVIEW_VIEW, "filters": filters.to_dict()},
        "_reason": "fabric_detail",
    }


def plan_fabric_followup_from_context(query: str, prior_messages: list[dict] | None):
    from eda_mcp_client.web.query_resolver import PrefetchPlan

    if not prior_messages or not fabrics_context_in_conversation(prior_messages):
        return None
    if is_fabrics_overview_query(query):
        return None
    name = _extract_fabric_name(query) or extract_instance_name(query)
    if not name:
        return None
    if not _FABRIC_NAME.search(name) and not name_in_prior_context(name, prior_messages):
        for msg in reversed(prior_messages):
            if msg.get("role") != "assistant":
                continue
            if name not in fabric_names_from_assistant(msg.get("content") or ""):
                continue
            break
        else:
            if not _DETAIL.search(query or ""):
                return None
    name = canonical_name_from_prior(name, prior_messages)
    filters = FabricsOverviewFilters(name=name)
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-fabric-detail-{name}",
        "name": "query_eda_view",
        "arguments": {"view": FABRICS_OVERVIEW_VIEW, "filters": filters.to_dict()},
    }])
