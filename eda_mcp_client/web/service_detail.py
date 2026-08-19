"""Service detail routing — EVPN routes, overlay/underlay, advertised prefixes."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from eda_mcp_client.web.eql_filters import QueryFilters, parse_query_filters


@dataclass(frozen=True)
class EvpnRouteSpec:
    route_type: int
    view_key: str
    srl_table: str
    label: str
    aliases: tuple[str, ...]
    description: str
    sros_table: str | None = None


_RIB_BASE = ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post"
_RIB_OUT = ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post"
_RIB_LOCAL = ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib"

EVPN_ROUTE_SPECS: tuple[EvpnRouteSpec, ...] = (
    EvpnRouteSpec(
        1,
        "srl_evpn_rt1_ead",
        f"{_RIB_BASE}.ethernet-ad-route",
        "EVPN type 1 (Ethernet AD)",
        (
            "evpn type 1",
            "evpn route type 1",
            "route type 1",
            "rt1",
            "ethernet ad",
            "ethernet-ad",
            "ead routes",
            "ethernet auto-discovery",
        ),
        "SR Linux EVPN Ethernet Auto-Discovery routes (type 1).",
    ),
    EvpnRouteSpec(
        2,
        "srl_evpn_rt2_mac_ip",
        f"{_RIB_LOCAL}.mac-ip-route",
        "EVPN type 2 (MAC/IP)",
        (
            "evpn type 2",
            "evpn route type 2",
            "route type 2",
            "rt2",
            "mac ip routes",
            "mac-ip routes",
            "mac/ip routes",
            "type 2 routes",
        ),
        "SR Linux EVPN MAC/IP advertisement routes (type 2).",
        sros_table=".namespace.node.sros.state.service.vpls.fdb.mac",
    ),
    EvpnRouteSpec(
        3,
        "srl_evpn_rt3_imet",
        f"{_RIB_BASE}.imet-route",
        "EVPN type 3 (IMET)",
        (
            "evpn type 3",
            "evpn route type 3",
            "route type 3",
            "rt3",
            "imet routes",
            "inclusive multicast",
            "multicast ethernet tag",
        ),
        "SR Linux EVPN inclusive multicast Ethernet tag routes (type 3).",
    ),
    EvpnRouteSpec(
        4,
        "srl_evpn_rt4_es",
        f"{_RIB_BASE}.ethernet-segment-route",
        "EVPN type 4 (Ethernet Segment)",
        (
            "evpn type 4",
            "evpn route type 4",
            "route type 4",
            "rt4",
            "ethernet segment routes",
            "esi routes",
            "es routes",
        ),
        "SR Linux EVPN Ethernet Segment routes (type 4).",
    ),
    EvpnRouteSpec(
        5,
        "srl_evpn_rt5_ip_prefix",
        f"{_RIB_OUT}.ip-prefix-route",
        "EVPN type 5 (IP prefix)",
        (
            "evpn type 5",
            "evpn route type 5",
            "route type 5",
            "rt5",
            "ip prefix routes",
            "ip-prefix routes",
            "ip prefixes advertised",
            "advertised ip prefixes",
            "advertised prefixes",
            "host routes evpn",
            "show router bgp routes evpn ip-prefix",
            "router bgp routes evpn ip-prefix",
            "bgp routes evpn ip-prefix",
            "evpn ip-prefix",
        ),
        "SR Linux EVPN IP prefix routes (type 5) — advertised/received in bgp-rib evpn.",
        sros_table=".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
    ),
)

SPECS_BY_VIEW: dict[str, EvpnRouteSpec] = {s.view_key: s for s in EVPN_ROUTE_SPECS}

_SERVICE_CTX = re.compile(
    r"\b(?:service|services|vnet|vnets|virtual\s*network|router|routers|bridgedomain|bridge\s*domain|bd|mac-vrf|ip-vrf)\b",
    re.I,
)
_ROUTE_DETAIL = re.compile(
    r"\b(?:evpn|route[s]?|routing|ip[- ]?prefix(?:es)?|overlay|underlay|advertis(?:ed|ing)|mac[- ]?ip|imet|ethernet[- ]?segment|esi)\b",
    re.I,
)
_EVPN_TYPE_RE = re.compile(
    r"\b(?:evpn\s+)?(?:route[- ]?)?type\s*([1-5])\b|\brt([1-5])\b|\btype\s*([1-5])\s+(?:evpn\s+)?routes?\b",
    re.I,
)
_UNDERLAY_RE = re.compile(r"\bunderlay\b", re.I)
_OVERLAY_RE = re.compile(r"\boverlay\b", re.I)
_SROS_HINT = re.compile(r"\b(?:sros|sr[\s-]?os|timos|dc-gw|dcgw)\b", re.I)
_SROS_CLI_EVPN = re.compile(
    r"\b(?:show\s+)?router\s+bgp\s+routes\s+evpn\b|\bbgp\s+routes\s+evpn\s+ip[- ]?prefix\b",
    re.I,
)


def runnable_view_suggestion(
    view_key: str,
    reason: str,
    query: str,
    *,
    fallback_views: list[str] | None = None,
) -> dict[str, Any]:
    """Build a chat/EQL chip with complete runnable EQL (fields + optional where)."""
    from eda_mcp_client.web.eql_filters import build_view_eql, parse_query_filters, prepare_eql_for_execution
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

    view = VIEWS_BY_KEY.get(view_key)
    if not view:
        return {}
    filt = parse_query_filters(query)
    eql = prepare_eql_for_execution(build_view_eql(view, filt))
    args: dict[str, Any] = {"view": view_key, "filters": filt.to_dict()}
    if fallback_views:
        args["_fallback_views"] = fallback_views
    return {
        "key": view_key,
        "label": view.label,
        "description": view.description,
        "surface": "namespace_node_srl" if view_key.startswith("srl_") else "namespace_node_sros",
        "kind": "operational",
        "eql": eql,
        "tool": "query_eda_view",
        "arguments": args,
        "reason": reason,
    }


_UNDERLAY_ROUTES_RE = re.compile(
    r"\b(?:show\s+)?(?:ip\s+)?routes?\b(?!\s+(?:evpn|bgp))|\bunderlay\b|\broute[\s-]?table\b",
    re.I,
)
_IP_PREFIX_ONLY_RE = re.compile(r"\bip[- ]?prefix(?:es)?\b|advertised\s+prefix", re.I)

_SRL_HINT = re.compile(r"\b(?:srl|sr[\s-]?linux)\b", re.I)


def parse_evpn_route_type(query: str) -> int | None:
    q = query or ""
    m = _EVPN_TYPE_RE.search(q)
    if not m:
        return None
    for g in m.groups():
        if g:
            return int(g)
    return None


def match_evpn_route_spec(query: str) -> EvpnRouteSpec | None:
    q = (query or "").lower()
    rt = parse_evpn_route_type(query)
    if rt is not None:
        for spec in EVPN_ROUTE_SPECS:
            if spec.route_type == rt:
                return spec
    best: EvpnRouteSpec | None = None
    best_score = 0
    for spec in EVPN_ROUTE_SPECS:
        score = 0
        for alias in spec.aliases:
            if alias in q:
                score += len(alias) + 5
        if score > best_score:
            best_score = score
            best = spec
    if best and best_score >= 12:
        return best
    return None


def is_service_routes_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if not _ROUTE_DETAIL.search(q):
        return False
    if _SERVICE_CTX.search(q):
        return True
    if parse_evpn_route_type(q) is not None:
        return True
    if _UNDERLAY_RE.search(q) or _OVERLAY_RE.search(q):
        return True
    if _SROS_CLI_EVPN.search(q):
        return True
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?(?:evpn|ip[- ]?prefix)", q, re.I):
        return True
    return False


def is_service_detail_guidance_query(query: str) -> bool:
    """Generic service route ask — return runnable options instead of one wrong query."""
    if not is_service_routes_query(query):
        return False
    if match_evpn_route_spec(query):
        return False
    if plan_service_detail_tool_call(query):
        return False
    if _UNDERLAY_ROUTES_RE.search(query) and not _IP_PREFIX_ONLY_RE.search(query):
        return False
    if _IP_PREFIX_ONLY_RE.search(query) and not _OVERLAY_RE.search(query):
        return False
    if _UNDERLAY_RE.search(query) and not _OVERLAY_RE.search(query):
        return False
    if _OVERLAY_RE.search(query) and not _UNDERLAY_RE.search(query):
        return True
    return True


def service_detail_suggestions(query: str, limit: int = 8) -> list[dict[str, Any]]:
    q = query or ""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_view(key: str, reason: str, *, fallbacks: list[str] | None = None) -> None:
        item = runnable_view_suggestion(key, reason, q, fallback_views=fallbacks)
        if not item or item.get("eql") in seen:
            return
        seen.add(item["eql"])
        out.append(item)

    underlay = bool(_UNDERLAY_ROUTES_RE.search(q) and not re.search(r"\bevpn\b", q, re.I))
    ip_prefix = bool(_IP_PREFIX_ONLY_RE.search(q))
    overlay = bool(_OVERLAY_RE.search(q) or parse_evpn_route_type(q))

    if underlay and not ip_prefix:
        add_view("srl_route_table_ipv4", "underlay: SR Linux IPv4 routes (add node/router in query, e.g. leaf-1)")
        add_view("srl_route_table_ipv6", "underlay: SR Linux IPv6 routes")
        return out[:limit]

    if ip_prefix and not overlay:
        from eda_mcp_client.web.ip_prefix_catalog import ip_prefix_catalog_suggestions

        return ip_prefix_catalog_suggestions(q, limit=limit)

    add_view("srl_route_table_ipv4", "underlay: SR Linux IPv4 route table")
    if overlay or not underlay:
        for spec in EVPN_ROUTE_SPECS:
            add_view(spec.view_key, f"overlay: EVPN type {spec.route_type}")
    if _SROS_HINT.search(q):
        add_view("sros_evpn_mac_routes", "SROS VPLS FDB MAC")
        add_view("sros_evpn_ip_prefix_routes", "SROS VPRN IPv4 route-table")
        add_view("sros_router_evpn_ip_prefix_routes", "SROS EVPN family-prefix peer counts")

    return out[:limit]



def plan_evpn_ip_prefix_query(query: str) -> dict[str, Any] | None:
    """SRL vs SROS EVPN IP-prefix routing."""
    q = query or ""
    if not (_SROS_CLI_EVPN.search(q) or re.search(r"\bevpn\s+ip[- ]?prefix\b", q, re.I)):
        return None
    if re.search(r"\bmac\b", q, re.I):
        return None
    srl = bool(_SRL_HINT.search(q))
    sros = bool(_SROS_HINT.search(q) or _SROS_CLI_EVPN.search(q))
    filters = parse_query_filters(q).to_dict()
    if srl and not sros:
        return {
            "id": "auto-srl-evpn-ip-prefix",
            "name": "query_eda_view",
            "arguments": {"view": "srl_evpn_rt5_ip_prefix", "filters": filters},
            "_reason": "SR Linux EVPN type-5 IP-prefix routes",
        }
    if sros and not srl:
        return {
            "id": "auto-sros-evpn-ip-prefix",
            "name": "query_eda_view",
            "arguments": {
                "view": "sros_evpn_ip_prefix_routes",
                "filters": filters,
                "_fallback_views": ["sros_router_evpn_ip_prefix_routes"],
            },
            "_reason": "SR OS VPRN route-table + EVPN family-prefix stats (no per-route EVPN EQL; CLI for RIB)",
        }
    return {
        "id": "auto-evpn-ip-prefix-disambig",
        "name": "_disambiguate_platform",
        "arguments": {
            "query": q,
            "options": [
                {"label": "SR Linux", "view": "srl_evpn_rt5_ip_prefix", "cli": "bgp-rib afi-safi evpn rib-out-post ip-prefix-route"},
                {"label": "SR OS (TiMOS)", "view": "sros_evpn_ip_prefix_routes", "cli": "show router bgp routes evpn (EQL: VPRN RT + family-prefix.evpn)"},
            ],
        },
        "_reason": "EVPN IP-prefix — SRL and SR OS use different CLIs/EQL paths; pick a platform",
    }


def plan_service_detail_tool_call(query: str) -> dict[str, Any] | None:
    """Single deterministic prefetch when the ask is specific enough."""
    q = query or ""
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?(?:ip\s+)?routes?\b", q, re.I) and not re.search(
        r"\bevpn\b", q, re.I
    ):
        view = "srl_route_table_ipv6" if re.search(r"\bipv6\b", q, re.I) else "srl_route_table_ipv4"
        if re.search(r"\bipv4\b", q, re.I):
            view = "srl_route_table_ipv4"
        return {
            "id": "auto-srl-route-table",
            "name": "query_eda_view",
            "arguments": {"view": view, "filters": parse_query_filters(q).to_dict()},
            "_reason": "service_detail:underlay_ip_routes",
        }
    ip_prefix = plan_evpn_ip_prefix_query(q)
    if ip_prefix:
        return ip_prefix
    if _UNDERLAY_RE.search(q) and not _OVERLAY_RE.search(q) and not parse_evpn_route_type(q):
        return {
            "id": "auto-srl-route-table",
            "name": "query_eda_view",
            "arguments": {"view": "srl_route_table_ipv4", "filters": parse_query_filters(q).to_dict()},
            "_reason": "service_detail:underlay",
        }

    if _SROS_CLI_EVPN.search(q) and not _SRL_HINT.search(q):
        view = "sros_evpn_ip_prefix_routes"
        if re.search(r"\bmac\b", q, re.I):
            view = "sros_evpn_mac_routes"
        return {
            "id": "auto-sros-evpn-cli",
            "name": "query_eda_view",
            "arguments": {"view": view, "filters": parse_query_filters(q).to_dict()},
            "_reason": "SROS CLI: show router bgp routes evpn",
        }

    spec = match_evpn_route_spec(q)
    if not spec:
        return None

    if (_SROS_CLI_EVPN.search(q) or _SROS_HINT.search(q)) and not _SRL_HINT.search(q):
        if spec.route_type == 2 or (_SROS_CLI_EVPN.search(q) and "mac" in q.lower()):
            return {
                "id": "auto-sros-evpn-mac",
                "name": "query_eda_view",
                "arguments": {"view": "sros_evpn_mac_routes", "filters": parse_query_filters(q).to_dict()},
                "_reason": "service_detail:sros_mac",
            }
        if spec.route_type == 5 or _SROS_CLI_EVPN.search(q):
            view = "sros_evpn_ip_prefix_routes"
            return {
                "id": "auto-sros-evpn-ip-prefix",
                "name": "query_eda_view",
                "arguments": {"view": view, "filters": parse_query_filters(q).to_dict()},
                "_reason": "SROS VPRN route-table / EVPN family-prefix (CLI for per-route EVPN RIB)",
            }

    return {
        "id": f"auto-{spec.view_key}",
        "name": "query_eda_view",
        "arguments": {"view": spec.view_key, "filters": parse_query_filters(q).to_dict()},
        "_reason": f"service_detail:evpn_rt{spec.route_type}",
    }
