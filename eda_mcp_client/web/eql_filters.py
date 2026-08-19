"""Parse natural-language filters and build EQL with where clauses."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eda_mcp_client.web.eql_views import EQLView

_KNOWN_POOLS = (
    "evi-pool",
    "vni-pool",
    "asn-pool",
    "eda-isl-ipv6",
    "group-tag-pool-local",
)

# Short names users say in follow-ups ("filter to asn" -> asn-pool)
ALLOCATION_POOL_SHORTCUTS: dict[str, str] = {
    "asn": "asn-pool",
    "evi": "evi-pool",
    "vni": "vni-pool",
    "ip": "ip-pool",
}

_FOR_STOPWORDS = frozenset({"this", "it", "that", "service", "services", "them", "one"})

_RESOURCE_NAME_PREFIXES = ("bd-", "router-", "vnet-", "fabric-", "pod-", "rtr-")

_EQL_FULL_OUTPUT_RE = re.compile(
    r"(?:ip-prefix-route|mac-ip-route|ethernet-ad-route|imet-route|ethernet-segment-route"
    r"|bgp-rib\.afi-safi\.evpn|route-table\.(?:unicast\.)?ipv4(?:-unicast)?\.route"
    r"|service\.vprn\.route-table)",
    re.I,
)
_EQL_FIELDS_RE = re.compile(r"\s+fields\s*\[[^\]]*\]", re.I)

SRL_NETWORK_INSTANCE_NAME = ".namespace.node.srl.network-instance.name"
SRL_NODE_NAME = ".namespace.node.name"

_NAME_PATTERNS = (
    re.compile(r'["\']([a-zA-Z][a-zA-Z0-9_-]+)["\']'),
    re.compile(r"\bfor\s+([a-zA-Z][a-zA-Z0-9_-]+)\b", re.I),
    re.compile(r"\b(router-[a-zA-Z0-9_-]+|bd-[a-zA-Z0-9_-]+|vnet-[a-zA-Z0-9_-]+)\b", re.I),
)


@dataclass
class QueryFilters:
    name: str | None = None
    pool: str | None = None
    node: str | None = None
    network_instance: str | None = None
    mac_address: str | None = None
    prefix: str | None = None
    cleared: str | None = None
    fabric: str | None = None
    namespace: str | None = None
    oper_state: str | None = None

    def to_dict(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.name:
            out["name"] = self.name
        if self.pool:
            out["pool"] = self.pool
        if self.node:
            out["node"] = self.node
        if self.network_instance:
            out["network_instance"] = self.network_instance
        if self.mac_address:
            out["mac_address"] = self.mac_address
        if self.prefix:
            out["prefix"] = self.prefix
        if self.cleared:
            out["cleared"] = self.cleared
        if self.fabric:
            out["fabric"] = self.fabric
        if self.namespace:
            out["namespace"] = self.namespace
        if self.oper_state:
            out["oper_state"] = self.oper_state
        return out

    @classmethod
    def from_dict(cls, data: dict[str, str] | None) -> "QueryFilters":
        if not data:
            return cls()
        return cls(
            name=data.get("name") or None,
            pool=data.get("pool") or None,
            node=data.get("node") or None,
            network_instance=data.get("network_instance") or None,
            mac_address=data.get("mac_address") or None,
            prefix=data.get("prefix") or None,
            cleared=data.get("cleared") or None,
            fabric=data.get("fabric") or None,
            namespace=data.get("namespace") or None,
            oper_state=data.get("oper_state") or None,
        )


_ALLOCATION_POOL_RE = re.compile(
    r"\b([a-zA-Z0-9][\w-]*-pool|nb-[\w-]+(?:ipv4|ipv6))\b",
    re.I,
)


def allocation_pool_in_query(query: str) -> bool:
    '''True when the query names an allocation pool (evi-pool, asn-pool, nb-eda-isl-ipv4, etc.).'''
    q = (query or "").strip()
    if not q:
        return False
    ql = q.lower()
    for p in _KNOWN_POOLS:
        if p in ql:
            return True
    return bool(_ALLOCATION_POOL_RE.search(q))



_MAC_COLON_RE = re.compile(r"\b([0-9a-f]{2}(?::[0-9a-f]{2}){5})\b", re.I)
_MAC_DASH_RE = re.compile(r"\b([0-9a-f]{2}(?:-[0-9a-f]{2}){5})\b", re.I)
_MAC_DOT_RE = re.compile(r"\b([0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4})\b", re.I)
_IPV4_PREFIX_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})\b")
_IPV4_HOST_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_IPV6_PREFIX_RE = re.compile(
    r"\b((?:[0-9a-f]{0,4}:){2,}[0-9a-f:.]+/\d{1,3})\b",
    re.I,
)
_LOOKUP_INTENT_RE = re.compile(
    r"\b(?:where is|where's|wheres|find|lookup|locate|search for|which node|on which)\b",
    re.I,
)


def normalize_mac_address(value: str) -> str:
    raw = (value or "").strip().lower()
    raw = raw.replace("-", ":").replace(".", "")
    if len(raw) == 12 and ":" not in raw:
        return ":".join(raw[i : i + 2] for i in range(0, 12, 2))
    if "." in value and _MAC_DOT_RE.search(value):
        m = _MAC_DOT_RE.search(value)
        if m:
            parts = m.group(1).lower().split(".")
            return ":".join(f"{int(p, 16):04x}"[2:] for p in parts)
    return raw


def parse_mac_address(query: str) -> str | None:
    q = query or ""
    for pat in (_MAC_COLON_RE, _MAC_DASH_RE, _MAC_DOT_RE):
        m = pat.search(q)
        if m:
            return normalize_mac_address(m.group(1))
    return None


def parse_ip_prefix(query: str) -> tuple[str, str] | None:
    """Return (prefix, afi) where afi is ipv4 or ipv6."""
    q = query or ""
    m6 = _IPV6_PREFIX_RE.search(q)
    if m6:
        return m6.group(1), "ipv6"
    m4 = _IPV4_PREFIX_RE.search(q)
    if m4:
        return m4.group(1), "ipv4"
    if _LOOKUP_INTENT_RE.search(q) or re.search(r"\bprefix\b", q, re.I):
        mhost = _IPV4_HOST_RE.search(q)
        if mhost:
            host = mhost.group(1)
            if host.count(".") == 3:
                return f"{host}/32", "ipv4"
    return None


def is_mac_lookup_intent(query: str) -> bool:
    q = query or ""
    if parse_mac_address(q):
        return True
    if not _LOOKUP_INTENT_RE.search(q):
        return False
    return bool(re.search(r"\b(?:mac|mac address|mac-address|fdb)\b", q, re.I))


def is_prefix_lookup_intent(query: str) -> bool:
    q = query or ""
    if parse_ip_prefix(q):
        return True
    if not _LOOKUP_INTENT_RE.search(q):
        return False
    return bool(re.search(r"\b(?:prefix|route|subnet|network)\b", q, re.I))


def parse_mac_from_messages(messages: list[dict] | None) -> str | None:
    if not messages:
        return None
    for m in reversed(messages):
        mac = parse_mac_address(m.get("content") or "")
        if mac:
            return mac
    return None


def parse_prefix_from_messages(messages: list[dict] | None) -> tuple[str, str] | None:
    if not messages:
        return None
    for m in reversed(messages):
        pref = parse_ip_prefix(m.get("content") or "")
        if pref:
            return pref
    return None




def _is_resource_name_token(candidate: str) -> bool:
    """True when for/on token names a CR/allocation, not a TopoNode."""
    lower = (candidate or "").strip().lower()
    if not lower or lower in _FOR_STOPWORDS:
        return True
    if lower.endswith("-pool"):
        return True
    return lower.startswith(_RESOURCE_NAME_PREFIXES)



_INTERFACE_INSTANCE_PREFIX_RE = re.compile(
    r"^(?:eth|ethernet|irb|lag|lo|system|mgmt|port|loopback|netw)",
    re.I,
)


def _looks_like_interface_instance_name(token: str) -> bool:
    t = (token or "").strip()
    if not t:
        return False
    if "/" in t or "." in t:
        return True
    return bool(_INTERFACE_INSTANCE_PREFIX_RE.match(t.lower()))


def _parse_node_suffix_for_interface_list(query: str) -> str | None:
    """show interfaces leaf-1 without for/on prefix."""
    q = (query or "").strip()
    m = re.search(
        r"\b(?:show|list|display|get|fetch)(?:\s+me)?\s+(?:all\s+)?interfaces?\s+([a-zA-Z][a-zA-Z0-9_.-]+)\s*\.?\s*$",
        q,
        re.I,
    )
    if not m:
        return None
    cand = m.group(1)
    if cand.lower() in _FOR_STOPWORDS:
        return None
    if _looks_like_interface_instance_name(cand):
        return None
    if _is_resource_name_token(cand):
        return None
    return cand

def _parse_for_on_node(query: str, current_name: str | None) -> tuple[str | None, str | None]:
    """Extract node from show/list for|on <node> when token is not a resource name."""
    q = query or ""
    name = current_name
    node: str | None = None
    for prep in ("for", "on"):
        m = re.search(rf"\b{prep}\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
        if not m:
            continue
        cand = m.group(1)
        if _is_resource_name_token(cand):
            continue
        node = cand
        if name and name.lower() == cand.lower():
            name = None
        break
    return node, name


def strip_eql_fields(eql: str) -> str:
    """Remove fields [...] projection from an EQL string."""
    return _EQL_FIELDS_RE.sub("", (eql or "").strip()).strip()


def eql_prefers_full_output(eql: str) -> bool:
    """Paths where EDA UI shows all columns ??? run path-only, not fields [...]."""
    q = (eql or "").strip()
    if not q:
        return False
    return bool(_EQL_FULL_OUTPUT_RE.search(q))


def prepare_eql_for_execution(eql: str, *, preserve_fields: bool = False) -> str:
    """Strip fields projection so results match native EDA viewer width.

    Automated paths (views, aliases, chat shortcuts) omit fields so EDA returns all
    columns. Set preserve_fields=True when the user explicitly typed fields [...]
    in the EQL tab or Tools eql form.
    """
    q = (eql or "").strip()
    if not q or preserve_fields:
        return q
    if "fields [" not in q.lower():
        return q
    return strip_eql_fields(q)



_TOPOLINK_QUERY_RE = re.compile(r"\b(?:topo[- ]?)?links?\b", re.I)


def _is_topolink_query(query: str) -> bool:
    return bool(_TOPOLINK_QUERY_RE.search(query or ""))


def _parse_fabric_scope(query: str) -> str | None:
    """Extract fabric name from for|in <fabric> on topolink-style queries."""
    q = query or ""
    for prep in ("for", "in"):
        m = re.search(rf"\b{prep}\s+(?:fabric\s+)?([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
        if not m:
            continue
        cand = m.group(1)
        if cand.lower() in _FOR_STOPWORDS:
            continue
        return cand
    return None


def parse_query_filters(query: str) -> QueryFilters:
    q = (query or "").strip()
    ql = q.lower()
    name: str | None = None
    pool: str | None = None

    m = _ALLOCATION_POOL_RE.search(q)
    if m:
        pool = m.group(1)

    if not pool:
        for p in _KNOWN_POOLS:
            if p in ql:
                pool = p
                break

    for pat in _NAME_PATTERNS:
        m = pat.search(q)
        if m:
            candidate = m.group(1)
            if candidate.lower() in _FOR_STOPWORDS:
                continue
            name = candidate
            break

    node: str | None = None
    m_node = re.search(r"\bnode\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
    if m_node:
        node = m_node.group(1)

    network_instance: str | None = None
    m_ni = re.search(
        r"\b(?:network[- ]instance|networinstance|ni)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b",
        q,
        re.I,
    )
    if not m_ni:
        m_ni = re.search(r"\bnetwork-instance\s+([a-zA-Z][a-zA-Z0-9_-]+)\s+ipv[46]\b", q, re.I)
    if m_ni:
        network_instance = m_ni.group(1)
    elif name and (name.lower().startswith("bd-") or name.lower().startswith("bd-bd-")):
        network_instance = name

    cleared: str | None = None
    fabric: str | None = None
    if re.search(r"\b(?:active|uncleared|open)\s+alarms?\b", ql):
        cleared = "false"
    elif re.search(r"\b(?:cleared|all)\s+alarms?\b", ql):
        cleared = None
    elif "alarm" in ql and "cleared" in ql:
        cleared = "true" if "not cleared" not in ql and "uncleared" not in ql else "false"

    mac_address = parse_mac_address(q)
    prefix_info = parse_ip_prefix(q)
    prefix = prefix_info[0] if prefix_info else None


    ns_filter: str | None = None
    m_ns = re.search(r"\b(?:in|namespace)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
    if m_ns and m_ns.group(1).lower() not in _FOR_STOPWORDS:
        ns_filter = m_ns.group(1)

    oper_filter: str | None = None
    m_oper = re.search(
        r"\b(?:oper(?:ational)?[- ]?state|state)\s+(up|down|degraded|failed|unknown|ready|active)\b",
        ql,
    )
    if m_oper:
        oper_filter = m_oper.group(1)
    else:
        m_oper2 = re.search(r"\boper\s+(up|down)\b", ql)
        if m_oper2:
            oper_filter = m_oper2.group(1)

    if not node:
        scoped = _parse_node_suffix_for_interface_list(q)
        if scoped:
            node = scoped
    if not node:
        parsed_node, name = _parse_for_on_node(q, name)
        if parsed_node:
            node = parsed_node

    if node:
        from eda_mcp_client.web.query_resolver import _is_cr_type_name

        if _is_cr_type_name(node):
            node = None

    fabric: str | None = None
    if _is_topolink_query(q):
        fabric = _parse_fabric_scope(q)
        if fabric:
            if name and name.lower() == fabric.lower():
                name = None
            if node and node.lower() == fabric.lower():
                node = None

    return QueryFilters(
        name=name,
        pool=pool,
        node=node,
        network_instance=network_instance,
        mac_address=mac_address,
        prefix=prefix,
        cleared=cleared,
        fabric=fabric,
        namespace=ns_filter,
        oper_state=oper_filter,
    )


def allocation_key_for_name(name: str) -> str:
    """Map service name (bd-1, router-1) to allocation table key (bd-bd-1, rtr-router-1)."""
    n = name.strip()
    lower = n.lower()
    if lower.startswith("bd-bd-") or lower.startswith("rtr-"):
        return n
    if lower.startswith("bd-"):
        return f"bd-{n}"
    if lower.startswith("router-"):
        return f"rtr-{n}"
    return n


def is_bridge_name(name: str) -> bool:
    lower = name.lower()
    return lower.startswith("bd-") or lower.startswith("bd-bd-")


def is_router_name(name: str) -> bool:
    lower = name.lower()
    return lower.startswith("router-") or lower.startswith("rtr-")


def build_view_eql(view: "EQLView", filters: QueryFilters | dict[str, str] | None = None) -> str:
    """Append EQL where clause for name/pool filters. Requires parentheses around conditions."""
    if isinstance(filters, dict):
        filters = QueryFilters.from_dict(filters)
    elif filters is None:
        filters = QueryFilters()

    eql = view.eql.strip()
    clauses: list[str] = []

    if view.key == "allocations":
        if filters.name:
            clauses.append(f'key = "{allocation_key_for_name(filters.name)}"')
        if filters.pool:
            clauses.append(f'.namespace.allocations.v1.template.name = "{filters.pool}"')
    elif view.key.startswith("srl_evpn_"):
        if filters.node:
            clauses.append(f'.namespace.node.name = "{filters.node}"')
        if filters.network_instance:
            clauses.append(f'.namespace.node.srl.network-instance.name = "{filters.network_instance}"')
        if filters.prefix and "ip_prefix" in view.key:
            clauses.append(f'ipv4-prefix = "{filters.prefix}"')
    elif view.key in ("srl_route_table_ipv4", "srl_route_table_ipv6", "srl_route_table"):
        if filters.node:
            clauses.append(f'.namespace.node.name = "{filters.node}"')
        if filters.network_instance:
            clauses.append(f'.namespace.node.srl.network-instance.name = "{filters.network_instance}"')
        elif filters.name and is_router_name(filters.name):
            clauses.append(f'.namespace.node.srl.network-instance.name = "{filters.name}"')
        if filters.prefix:
            if view.key == "srl_route_table_ipv6":
                clauses.append(f'prefix = "{filters.prefix}"')
            else:
                clauses.append(f'ipv4-prefix = "{filters.prefix}"')
    elif view.key in ("sros_router_evpn_ip_prefix_routes", "sros_evpn_ip_prefix_routes", "sros_evpn_mac_routes"):
        if filters.node:
            clauses.append(f'.namespace.node.name = "{filters.node}"')
        if filters.network_instance:
            clauses.append(f'service-name = "{filters.network_instance}"')
        if filters.prefix:
            clauses.append(f'ipv4-prefix = "{filters.prefix}"')
        if filters.mac_address:
            clauses.append(f'address = "{filters.mac_address}"')
    elif view.key in ("sros_base_route_table_ipv4",):
        if filters.node:
            clauses.append(f'.namespace.node.name = "{filters.node}"')
        if filters.prefix:
            clauses.append(f'ipv4-prefix = "{filters.prefix}"')
    elif view.key == "mac_table":
        if filters.node:
            clauses.append(f'.namespace.node.name = "{filters.node}"')
        if filters.network_instance:
            clauses.append(f'.namespace.node.srl.network-instance.name = "{filters.network_instance}"')
        elif filters.name and is_bridge_name(filters.name):
            clauses.append(f'.namespace.node.srl.network-instance.name = "{filters.name}"')
        if filters.mac_address:
            clauses.append(f'address = "{filters.mac_address}"')
    elif view.key in ("alarms_active", "alarms_all"):
        if filters.name:
            clauses.append(f'name = "{filters.name}"')
        if filters.cleared in ("true", "false"):
            clauses.append(f'cleared = "{filters.cleared}"')
    else:
        if filters.name:
            field = getattr(view, "name_filter_field", "name") or "name"
            clauses.append(f'{field} = "{filters.name}"')
        if filters.pool and getattr(view, "supports_pool_filter", False):
            clauses.append(f'.namespace.allocations.v1.template.name = "{filters.pool}"')

    if not clauses:
        return eql
    return f"{eql} where ({' AND '.join(clauses)})"


def is_allocations_query(query: str) -> bool:
    q = (query or "").lower()
    if ".namespace.allocations" in q:
        return True
    if allocation_pool_in_query(query):
        return True
    if any(t in q for t in (
        "allocated resource",
        "allocated resources",
        "resource allocation",
        "resource allocations",
        "resources consumed",
        "resource consumed",
        "consumed so far",
        "consumed resources",
    )):
        return True
    if "allocation" in q or "allocations" in q:
        return True
    if "consumed" in q and "resource" in q:
        return True
    return False


def allocation_pool_from_query(query: str) -> str | None:
    """Map follow-up text (asn, filter to evi, evi-pool) to a pool template name."""
    q = (query or "").strip()
    if not q:
        return None
    ql = q.lower()
    filters = parse_query_filters(q)
    if filters.pool:
        return filters.pool
    m = re.search(
        r"\b(?:filter(?:\s+(?:to|by|for))?|just|only|show)?\s*"
        r"(asn|evi|vni|ip)(?:\s+pool)?\b",
        ql,
    )
    if m:
        return ALLOCATION_POOL_SHORTCUTS.get(m.group(1))
    if ql in ALLOCATION_POOL_SHORTCUTS:
        return ALLOCATION_POOL_SHORTCUTS[ql]
    if ql.endswith("-pool") and ql in _KNOWN_POOLS:
        return ql
    m2 = _ALLOCATION_POOL_RE.search(q)
    return m2.group(1) if m2 else None


def allocation_context_in_text(text: str) -> bool:
    blob = (text or "").lower()
    return any(
        token in blob
        for token in (
            "resource allocations",
            "resource allocation",
            "allocated resource",
            "resources consumed",
            "consumed so far",
            "query_eda_view",
            'view": "allocations"',
            "asn-pool",
            "evi-pool",
            "vni-pool",
            ".namespace.allocations",
        )
    )
