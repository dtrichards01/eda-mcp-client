"""Field-specific EQL views: natural-language aliases → EQL + table columns."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from eda_mcp_client.web.eql_compose import (
    compose_service_field_plans,
    parse_requested_fields,
    resolve_composed_view,
)
from eda_mcp_client.web.eql_filters import (
    QueryFilters,
    allocation_key_for_name,
    build_view_eql,
    is_allocations_query,
    is_bridge_name,
    is_router_name,
    parse_query_filters,
)


@dataclass
class EQLPlan:
    view: "EQLView"
    filters: QueryFilters

    @property
    def eql(self) -> str:
        return build_view_eql(self.view, self.filters)


@dataclass(frozen=True)
class EQLColumn:
    path: str
    header: str


@dataclass(frozen=True)
class EQLView:
    key: str
    label: str
    eql: str
    columns: tuple[EQLColumn, ...]
    aliases: tuple[str, ...]
    description: str = ""
    name_filter_field: str = "name"
    supports_pool_filter: bool = False

    def column_spec(self) -> list[dict[str, str]]:
        return [{"path": c.path, "header": c.header} for c in self.columns]


def extract_field(row: dict[str, Any], path: str) -> Any:
    """Read a dotted field from an EQL row; unwraps {autonomousSystem: N} AS objects."""
    if path.startswith("."):
        val = row.get(path)
    else:
        val = row.get(path)
        if val is None:
            val_any: Any = row
            for part in path.split("."):
                if not isinstance(val_any, dict):
                    val_any = None
                    break
                val_any = val_any.get(part)
            val = val_any
    if isinstance(val, dict) and "autonomousSystem" in val:
        return val.get("autonomousSystem")
    return val


# Add views here: key, EQL with fields [...], short column headers, natural-language aliases.
EQL_VIEWS: tuple[EQLView, ...] = (
    EQLView(
        key="bridgedomain_vni",
        label="BridgeDomain VNIs",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomain "
            "fields [name, .namespace.name, status.vni]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Name"),
            EQLColumn("status.vni", "VNI"),
        ),
        aliases=(
            "bridge domain vni",
            "bridgedomain vni",
            "bd vni",
            "l2 vni",
            "vnet vni",
            "vn vni",
            "status.vni",
            "vni for bridge",
            "vni for bridgedomain",
        ),
        description="VNI values assigned to bridge domains (L2/VNet segments).",
    ),
    EQLView(
        key="router_vni",
        label="Router VNIs",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.router "
            "fields [name, .namespace.name, status.vni]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Router"),
            EQLColumn("status.vni", "VNI"),
        ),
        aliases=(
            "router vni",
            "router vnis",
            "l3 vni",
            "layer 3 vni",
            "l3 service vni",
            "service router vni",
            "vni for router",
            "vni for routers",
        ),
        description="VNI values on L3 service routers.",
    ),
    EQLView(
        key="bridgedomainstate_evi",
        label="BridgeDomain State EVI",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomainstate "
            "fields [name, .namespace.name, spec.evi]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Bridge Domain"),
            EQLColumn("spec.evi", "EVI"),
        ),
        aliases=(
            "bridge domain evi",
            "bridgedomain evi",
            "bridgedomainstate evi",
            "bd evi",
            "l2 evi",
            "evi for bridge",
            "evi for bridgedomain",
            "bridge evi",
            "evi bridge domain",
            "status.evi bridge",
            "evi values",
            "evi value",
        ),
        description="EVI values from BridgeDomainState (spec.evi).",
    ),
    EQLView(
        key="routerstate_evi",
        label="Router State EVI",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.routerstate "
            "fields [name, .namespace.name, spec.evi]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Router"),
            EQLColumn("spec.evi", "EVI"),
        ),
        aliases=(
            "router evi",
            "router evis",
            "routerstate evi",
            "evi for router",
            "evi for routers",
            "l3 evi",
            "service router evi",
            "status.evi router",
            "evi values",
            "evi value",
        ),
        description="EVI values from RouterState (spec.evi).",
    ),

    EQLView(
        key="allocations",
        label="Resource Allocations",
        eql=(
            ".namespace.allocations.v1.template.instance.allocation "
            "fields [key, allocation, .namespace.allocations.v1.template.name, "
            ".namespace.allocations.type, .namespace.name]"
        ),
        columns=(
            EQLColumn("key", "Key"),
            EQLColumn("allocation", "Value"),
            EQLColumn(".namespace.allocations.v1.template.name", "Pool"),
            EQLColumn(".namespace.allocations.type", "Type"),
            EQLColumn(".namespace.name", "Namespace"),
        ),
        aliases=(
            "allocations",
            "allocated resources",
            "resource allocations",
            "show allocations",
            "list allocations",
            "allocation table",
            "pool allocations",
            "allocated resource",
        ),
        description="Index/IP allocations from .namespace.allocations (filter by name or pool).",
        name_filter_field="key",
    ),

    EQLView(
        key="bgp_peer_as",
        label="BGP Peer AS Numbers",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer "
            "fields [name, .namespace.name, spec.peerAS, spec.localAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.peerAS", "Peer AS"),
            EQLColumn("spec.localAS", "Local AS"),
        ),
        aliases=(
            "bgp peer as",
            "bgp peer asn",
            "bgp as numbers",
            "bgp as number",
            "peer as",
            "peer asn",
            "as numbers for bgp",
            "autonomous system",
            "autonomous systems",
            "list as numbers",
            "show as numbers",
            "bgp peers as",
        ),
        description="BGP peer local and peer autonomous system numbers (short AS columns).",
    ),
    EQLView(
        key="bgp_peer_peer_as_only",
        label="BGP Peer AS (peer only)",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer "
            "fields [name, .namespace.name, spec.peerAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.peerAS", "Peer AS"),
        ),
        aliases=(
            "peer as only",
            "just peer as",
            "only peer as",
            "list peer as",
        ),
        description="Peer AS numbers only (no local AS).",
    ),
    EQLView(
        key="interface_oper_state",
        label="Interface Oper State",
        eql=(
            ".namespace.resources.cr.interfaces_eda_nokia_com.v1.interface "
            "fields [name, .namespace.name, spec.node, status.oper-state]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Interface"),
            EQLColumn("spec.node", "Node"),
            EQLColumn("status.oper-state", "Oper State"),
        ),
        aliases=(
            "interface oper state",
            "interface operational state",
            "oper state",
        ),
        description="Interface operational state per node.",
    ),
    EQLView(
        key="topolink_state",
        label="TopoLink State",
        eql=(
            ".namespace.resources.cr.core_eda_nokia_com.v1.topolink "
            "fields [name, .namespace.name, spec.localNode, spec.remoteNode, status.link-state]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Link"),
            EQLColumn("spec.localNode", "Local"),
            EQLColumn("spec.remoteNode", "Remote"),
            EQLColumn("status.link-state", "State"),
        ),
        aliases=("topolink state", "link state", "topo link state"),
        description="TopoLink connectivity state.",
    ),
)

VIEWS_BY_KEY: dict[str, EQLView] = {v.key: v for v in EQL_VIEWS}


def view_keys() -> list[str]:
    return [v.key for v in EQL_VIEWS]


def resolve_view(key: str | None) -> EQLView | None:
    if not key:
        return None
    q = key.strip().lower().replace("-", "_").replace(" ", "_")
    if q in VIEWS_BY_KEY:
        return VIEWS_BY_KEY[q]
    for view in EQL_VIEWS:
        if q == view.label.lower().replace(" ", "_"):
            return view
    composed = resolve_composed_view(q)
    if composed:
        return composed
    return None


_FIELD_HINTS = re.compile(
    r"\b(vni|evi|asn|as number|as numbers|autonomous system|oper state|link state|allocation|allocations|allocated|fields? \[)\b",
    re.I,
)


def _is_detail_query(query: str) -> bool:
    q = (query or "").lower().strip()
    if q.startswith(".namespace"):
        return True
    if is_allocations_query(query):
        return True
    if _FIELD_HINTS.search(q):
        return True
    if "fields [" in q:
        return True
    return any(
        any(alias in q for alias in view.aliases)
        for view in EQL_VIEWS
    )




def _has_bridge_domain(q: str) -> bool:
    if any(t in q for t in ("bridge domain", "bridgedomain", "bridge-domain", "bridgedomainstate")):
        return True
    if "bridge" in q and "domain" in q:
        return True
    return bool(re.search(r"\bbd\b", q))


def _has_router(q: str) -> bool:
    return bool(re.search(r"\brouter\b", q))



def _wants_both_bridge_and_router(q: str) -> bool:
    if "both" in q:
        return True
    if "bridge and router" in q or "router and bridge" in q:
        return True
    if re.search(r"\ball\s+(evi|vnis?|vni)\b", q):
        return True
    return False


def _service_field_views(q: str, field: str, filters: QueryFilters | None = None) -> list[EQLView]:
    """Return one or both service field views (bridge/router) for evi or vni."""
    keys_by_field = {
        "evi": ("bridgedomainstate_evi", "routerstate_evi"),
        "vni": ("bridgedomain_vni", "router_vni"),
    }
    pair = keys_by_field.get(field)
    if not pair:
        return []
    filters = filters or parse_query_filters(q)
    if filters.name:
        if is_bridge_name(filters.name):
            v = VIEWS_BY_KEY.get(pair[0])
            return [v] if v else []
        if is_router_name(filters.name):
            v = VIEWS_BY_KEY.get(pair[1])
            return [v] if v else []
    bridge = _has_bridge_domain(q)
    router = _has_router(q)
    both = _wants_both_bridge_and_router(q) or (bridge and router)
    if both or (not bridge and not router):
        return [v for k in pair if (v := VIEWS_BY_KEY.get(k))]
    if bridge:
        v = VIEWS_BY_KEY.get(pair[0])
        return [v] if v else []
    if router:
        v = VIEWS_BY_KEY.get(pair[1])
        return [v] if v else []
    return []


def _token_field_views_match(q: str) -> list[EQLView]:
    """Route field keywords + domain tokens to one or more EQL views."""
    if re.search(r"\bevi\b", q):
        return _service_field_views(q, "evi")
    if re.search(r"\bvni\b", q):
        return _service_field_views(q, "vni")
    return []


def _token_field_view_match(q: str) -> EQLView | None:
    """Route field keywords + domain tokens to the right EQL view."""
    has_evi = bool(re.search(r"\bevi\b", q))
    has_vni = bool(re.search(r"\bvni\b", q))
    bridge = _has_bridge_domain(q)
    router = _has_router(q)

    if has_evi:
        if bridge and not router:
            return VIEWS_BY_KEY.get("bridgedomainstate_evi")
        if router and not bridge:
            return VIEWS_BY_KEY.get("routerstate_evi")
    if has_vni:
        if bridge and not router:
            return VIEWS_BY_KEY.get("bridgedomain_vni")
        if router and not bridge:
            return VIEWS_BY_KEY.get("router_vni")
    return None


def evi_view_suggestions() -> list[tuple[str, str, str]]:
    """label, hint phrase, view key — for ambiguous EVI queries."""
    return [
        ("Bridge Domain EVI", "bridge domain evi", "bridgedomainstate_evi"),
        ("Router EVI", "router evi", "routerstate_evi"),
    ]




def match_eql_plans_from_query(query: str) -> list[EQLPlan]:
    """Match natural-language or pasted EQL to view plan(s) with optional filters."""
    if not query or not _is_detail_query(query):
        return []
    q = query.lower().strip()
    filters = parse_query_filters(query)

    if q.startswith(".namespace"):
        if ".namespace.allocations" in q and "allocations" in VIEWS_BY_KEY:
            view = VIEWS_BY_KEY["allocations"]
            return [EQLPlan(view=view, filters=filters)]
        best_len = 0
        best_view: EQLView | None = None
        for view in EQL_VIEWS:
            base = view.eql.split(" fields")[0].strip().lower()
            if base in q and len(base) > best_len:
                best_len = len(base)
                best_view = view
        if best_view:
            return [EQLPlan(view=best_view, filters=filters)]
        return []

    if is_allocations_query(query):
        view = VIEWS_BY_KEY.get("allocations")
        if view:
            return [EQLPlan(view=view, filters=filters)]

    requested_fields = parse_requested_fields(query)
    if len(requested_fields) >= 2:
        composed = compose_service_field_plans(query, requested_fields, filters)
        if composed:
            return composed

    if requested_fields == ["evi"]:
        views = _service_field_views(q, "evi", filters)
        if views:
            return [EQLPlan(view=v, filters=filters) for v in views]
    if requested_fields == ["vni"]:
        views = _service_field_views(q, "vni", filters)
        if views:
            return [EQLPlan(view=v, filters=filters) for v in views]

    best: tuple[int, EQLView] | None = None
    for view in EQL_VIEWS:
        for alias in view.aliases:
            a = alias.lower()
            if a not in q:
                continue
            score = len(a)
            if best is None or score > best[0]:
                best = (score, view)
    if best:
        return [EQLPlan(view=best[1], filters=filters)]
    return []


def match_eql_views_from_query(query: str) -> list[EQLView]:
    """Match natural-language or pasted EQL to one or more field views."""
    return [p.view for p in match_eql_plans_from_query(query)]


def match_eql_view_from_query(query: str) -> EQLView | None:
    """Match natural-language or pasted EQL to a predefined field view."""
    views = match_eql_views_from_query(query)
    return views[0] if views else None
