"""Generic CR detail prefetch routing for all listable resource types."""
from __future__ import annotations

import re


_DETAIL = re.compile(r"\b(?:detail|details|info|describe)\b", re.I)


def plan_cr_detail_tool_call(query: str) -> dict[str, object] | None:
    """Route show <cr-type> <name> detail to get_eda_cr."""
    from eda_mcp_client.web.fabric_detail import plan_fabric_detail_tool_call
    from eda_mcp_client.web.query_resolver import _match_cr_token
    from eda_mcp_client.web.resource_context import extract_instance_name
    from eda_mcp_client.web.services_overview import is_services_overview_query

    if not query or not _DETAIL.search(query):
        return None
    if plan_fabric_detail_tool_call(query):
        return None
    if is_services_overview_query(query):
        return None
    cr = _match_cr_token(query)
    if not cr:
        return None
    name = extract_instance_name(query, cr)
    if not name:
        return None
    return {
        "id": f"auto-cr-detail-{cr.key}-{name}",
        "name": "get_eda_cr",
        "arguments": {"resource_type": cr.key, "name": name},
        "_reason": "cr_detail",
    }


def plan_cr_detail_from_context(query: str, prior_messages: list[dict] | None):
    """Follow-up detail after listing any CR type: show peer-1, peer-1 detail, etc."""
    from eda_mcp_client.web.fabric_detail import plan_fabric_followup_from_context
    from eda_mcp_client.web.query_resolver import PrefetchPlan, _match_cr_token, plan_detail_query
    from eda_mcp_client.web.resource_context import (
        active_cr_from_conversation,
        canonical_name_from_prior,
        cr_context_in_conversation,
        extract_instance_name,
        is_cr_detail_query,
        is_show_instance_followup,
        name_in_prior_context,
    )
    from eda_mcp_client.web.services_overview import is_services_overview_query

    q = (query or "").strip()
    if not q or not prior_messages:
        return None
    if is_services_overview_query(q):
        return None

    fab = plan_fabric_followup_from_context(q, prior_messages)
    if fab:
        return fab

    existing = plan_detail_query(q)
    if existing:
        for tc in existing.tool_calls:
            if tc.get("name") == "get_eda_cr":
                args = tc.get("arguments") or {}
                if args.get("name"):
                    args["name"] = canonical_name_from_prior(str(args["name"]), prior_messages)
        return existing

    cr = active_cr_from_conversation(prior_messages)
    if not cr:
        if not cr_context_in_conversation(prior_messages):
            return None
        cr = _match_cr_token(q)
    if not cr:
        return None

    name = extract_instance_name(q, cr)
    if not name:
        return None
    if name.lower() in {a.lower() for a in cr.aliases + (cr.key, cr.kind)}:
        return None
    skip_prior = cr.key == "toponode" and (
        is_show_instance_followup(q) or is_cr_detail_query(q)
    )
    if (
        not name_in_prior_context(name, prior_messages)
        and not is_cr_detail_query(q)
        and not skip_prior
    ):
        return None

    name = canonical_name_from_prior(name, prior_messages)
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-get-{cr.key}-{name}",
        "name": "get_eda_cr",
        "arguments": {"resource_type": cr.key, "name": name},
    }])
