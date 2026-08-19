"""Operational state follow-ups after services / vnet context (MAC, routes)."""
from __future__ import annotations

import re
from typing import Any

from eda_mcp_client.web.eql_filters import (
    QueryFilters,
    is_bridge_name,
    is_mac_lookup_intent,
    is_prefix_lookup_intent,
    is_router_name,
    parse_ip_prefix,
    parse_mac_address,
    parse_mac_from_messages,
    parse_prefix_from_messages,
    parse_query_filters,
)
from eda_mcp_client.web.query_resolver import PrefetchPlan, Suggestion
from eda_mcp_client.web.services_overview import (
    parse_service_context_from_conversation,
    services_context_in_conversation,
)


_MAC_QUERY = re.compile(
    r"\b(?:mac(?:\s+|-)?(?:address\s+)?table|mac\s+table|fdb|forwarding\s+database)\b",
    re.I,
)
_ROUTE_QUERY = re.compile(
    r"\b(?:route\s+table|routing\s+table|ip\s+routes?|routes?\s+table|show\s+routes?|"
    r"ipv[46]\s+route|network-instance\s+\S+\s+ipv[46]\s+route)\b",
    re.I,
)
_THIS_SERVICE = re.compile(r"\b(?:this\s+service|for\s+this|for\s+it|this\s+vnet|this\s+one)\b", re.I)
_THIS_REF = re.compile(r"\b(?:this|that)\s+(?:mac|prefix|route|address)\b", re.I)
_IPV4 = re.compile(r"\b(?:ipv4|ip\s*v4|v4\s+unicast)\b", re.I)
_IPV6 = re.compile(r"\b(?:ipv6|ip\s*v6|v6\s+unicast)\b", re.I)
_BOTH_AFI = re.compile(r"\b(?:both|ipv4\s+and\s+ipv6|ip\s*v4\s+and\s+ip\s*v6)\b", re.I)


def is_mac_table_followup(query: str) -> bool:
    q = query or ""
    if is_mac_lookup_intent(q):
        return True
    if _MAC_QUERY.search(q):
        return True
    if re.search(r"\bactive\s+mac\b", q, re.I):
        return True
    return bool(re.search(r"\bmac\b", q, re.I) and re.search(r"\b(?:table|address|fdb)\b", q, re.I))


def is_route_table_followup(query: str) -> bool:
    q = query or ""
    if is_prefix_lookup_intent(q):
        return True
    return bool(_ROUTE_QUERY.search(q))


def parse_route_afi(query: str, prefix: str | None = None) -> str | None:
    """Return ipv4, ipv6, both, or None when ambiguous."""
    q = query or ""
    if prefix:
        info = parse_ip_prefix(prefix) or parse_ip_prefix(f"x {prefix}")
        if info:
            return info[1]
    if _BOTH_AFI.search(q):
        return "both"
    has4 = bool(_IPV4.search(q))
    has6 = bool(_IPV6.search(q))
    if has4 and has6:
        return "both"
    if has4:
        return "ipv4"
    if has6:
        return "ipv6"
    info = parse_ip_prefix(q)
    if info:
        return info[1]
    return None


def _resolve_mac_target(query: str, prior_messages: list[dict] | None) -> str | None:
    mac = parse_mac_address(query)
    if mac:
        return mac
    if _THIS_REF.search(query or "") or (
        is_mac_lookup_intent(query) and re.search(r"\b(?:it|this|that)\b", query or "", re.I)
    ):
        return parse_mac_from_messages(prior_messages)
    return None


def _resolve_prefix_target(query: str, prior_messages: list[dict] | None) -> tuple[str, str] | None:
    pref = parse_ip_prefix(query)
    if pref:
        return pref
    if _THIS_REF.search(query or "") or (
        is_prefix_lookup_intent(query) and re.search(r"\b(?:it|this|that)\b", query or "", re.I)
    ):
        return parse_prefix_from_messages(prior_messages)
    return None


def _filters_for_context(
    query: str, prior_messages: list[dict] | None, *, for_route: bool = False
) -> tuple[QueryFilters, str]:
    """Merge explicit query filters with service/vnet context from the thread."""
    filters = parse_query_filters(query)
    ctx = parse_service_context_from_conversation(prior_messages)
    reason_parts: list[str] = []
    this_service = bool(_THIS_SERVICE.search(query or ""))

    mac_target = _resolve_mac_target(query, prior_messages) if not for_route else None
    if mac_target:
        filters.mac_address = mac_target
        reason_parts.append(f"MAC **{mac_target}**")

    prefix_target = _resolve_prefix_target(query, prior_messages) if for_route else None
    if prefix_target:
        filters.prefix = prefix_target[0]
        reason_parts.append(f"prefix **{prefix_target[0]}**")

    if ctx.vnet:
        reason_parts.append(f"service **{ctx.vnet}**")
    if ctx.namespace:
        reason_parts.append(f"namespace {ctx.namespace}")

    if this_service and not filters.name:
        if ctx.vnet:
            filters.name = ctx.vnet

    if for_route:
        if filters.network_instance and is_bridge_name(filters.network_instance):
            filters.network_instance = None
        if not filters.network_instance and not filters.prefix:
            if filters.name and is_router_name(filters.name):
                filters.network_instance = filters.name
            elif ctx.routers:
                filters.network_instance = ctx.routers[0]
                reason_parts.append(f"router **{ctx.routers[0]}**")
            elif this_service or ctx.vnet:
                reason_parts.append(
                    "no router in service context — searching all network-instances"
                )
        elif filters.prefix and not filters.network_instance:
            reason_parts.append("cluster-wide prefix lookup")
    else:
        if this_service and not filters.network_instance:
            if ctx.bridge_domains:
                filters.network_instance = ctx.bridge_domains[0]
                reason_parts.append(f"bridge domain **{ctx.bridge_domains[0]}**")
            elif ctx.routers:
                filters.network_instance = ctx.routers[0]
        if not filters.network_instance and not filters.mac_address:
            if filters.name and is_bridge_name(filters.name):
                filters.network_instance = filters.name
            elif ctx.bridge_domains and (ctx.vnet or this_service):
                filters.network_instance = ctx.bridge_domains[0]
                reason_parts.append(f"bridge domain **{ctx.bridge_domains[0]}**")
            elif ctx.routers and not ctx.bridge_domains:
                filters.network_instance = ctx.routers[0]
                reason_parts.append(f"router **{ctx.routers[0]}**")
        elif filters.mac_address and not filters.network_instance:
            reason_parts.append("cluster-wide MAC lookup")

    if filters.node:
        reason_parts.append(f"node **{filters.node}**")
    if filters.network_instance:
        reason_parts.append(f"network-instance **{filters.network_instance}**")

    return filters, "; ".join(reason_parts) if reason_parts else "operational state query"


def _tool_call(view: str, filters: QueryFilters, reason: str) -> dict[str, Any]:
    return {
        "id": f"auto-{view}",
        "name": "query_eda_view",
        "arguments": {"view": view, "filters": filters.to_dict()},
        "_reason": reason,
    }


def plan_service_operational_followup(
    query: str, prior_messages: list[dict] | None
) -> PrefetchPlan | None:
    """MAC table / route table / where-is-it-learnt after services or vnet context."""
    q = (query or "").strip()
    if not q:
        return None

    has_ctx = services_context_in_conversation(prior_messages)
    mac_lookup = is_mac_lookup_intent(q) or bool(_resolve_mac_target(q, prior_messages))
    prefix_lookup = is_prefix_lookup_intent(q) or bool(_resolve_prefix_target(q, prior_messages))
    mac = is_mac_table_followup(q) or mac_lookup
    route = is_route_table_followup(q) or prefix_lookup

    has_direct = bool(parse_mac_address(q) or parse_ip_prefix(q))
    if not mac and not route:
        return None
    if (
        not has_ctx
        and not parse_query_filters(q).name
        and not _THIS_SERVICE.search(q)
        and not has_direct
        and not (_THIS_REF.search(q) and prior_messages)
    ):
        if mac and not mac_lookup:
            return None
        if route and parse_route_afi(q) is None and not prefix_lookup:
            pass
        elif not has_ctx and not mac_lookup and not prefix_lookup and not (
            route and (parse_route_afi(q) or parse_query_filters(q).network_instance)
        ):
            return None

    filters, ctx_reason = _filters_for_context(q, prior_messages, for_route=route)

    if mac:
        if is_mac_lookup_intent(q) and not filters.mac_address:
            return PrefetchPlan(
                ambiguous=True,
                reason="Need a MAC address to search — e.g. `where is 00:11:22:33:44:55 learnt`",
                suggestions=[
                    Suggestion(
                        "mac-lookup",
                        "Find MAC address",
                        "Search bridge tables cluster-wide",
                        "where is 00:11:22:33:44:55 learnt",
                    ),
                ],
            )
        verb = "Looking up where MAC is learnt" if filters.mac_address else "MAC table"
        reason = f"{verb} for {ctx_reason}."
        if not filters.network_instance and not filters.node and not filters.mac_address:
            reason += " Tip: specify bridge domain, node, or MAC address."
        return PrefetchPlan(
            tool_calls=[_tool_call("mac_table", filters, reason)],
            reason=reason,
        )

    if prefix_lookup and not filters.prefix:
        return PrefetchPlan(
            ambiguous=True,
            reason="Need a prefix to search — e.g. `where is 10.0.0.0/24 learnt`",
            suggestions=[
                Suggestion(
                    "prefix-ipv4",
                    "Find IPv4 prefix",
                    "Search route tables cluster-wide",
                    "where is 10.0.0.0/24 learnt",
                ),
                Suggestion(
                    "prefix-ipv6",
                    "Find IPv6 prefix",
                    "Search route tables cluster-wide",
                    "where is 2001:db8::/32 learnt",
                ),
            ],
        )

    afi = parse_route_afi(q, filters.prefix)
    if afi is None:
        return PrefetchPlan(
            ambiguous=True,
            reason="IP route table needs address family — choose IPv4, IPv6, or both.",
            suggestions=[
                Suggestion("route-ipv4", "IPv4 route table", "SRL network-instance ipv4-unicast", "show ipv4 route table"),
                Suggestion("route-ipv6", "IPv6 route table", "SRL network-instance ipv6-unicast", "show ipv6 route table"),
                Suggestion("route-both", "IPv4 + IPv6", "Both AFI route tables", "show ipv4 and ipv6 route table"),
            ],
        )

    views = []
    if afi in ("ipv4", "both"):
        views.append("srl_route_table_ipv4")
    if afi in ("ipv6", "both"):
        views.append("srl_route_table_ipv6")

    afi_label = {"ipv4": "IPv4", "ipv6": "IPv6", "both": "IPv4 and IPv6"}[afi]
    verb = "Looking up where prefix is installed" if filters.prefix else f"{afi_label} route table"
    reason = f"{verb} for {ctx_reason}."
    return PrefetchPlan(
        tool_calls=[_tool_call(v, filters, reason) for v in views],
        reason=reason,
    )
