"""EDA EQL path registry — map natural language to the right query surface.

Surfaces:
  .cluster                          — cluster/platform scope (.apps, .config-engine, .state-engine, .topologies)
  .namespace.resources.cr.*         — config CRs (intent)
  .namespace.node.srl.*             — SR Linux operational state (per node)
  .namespace.node.sros.state.*      — SR OS operational state (per node; always include .state.)
  .namespace.alarms.*               — operational alarms
  .namespace.allocations.*          — index/IP allocations
  .namespace.apps.*                 — namespace apps
  .namespace.topologies.*           — namespace topologies
  .namespace.workflow.*             — namespace workflow
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from eda_mcp_client.web.eql_filters import QueryFilters, parse_query_filters


@dataclass(frozen=True)
class EQLSurface:
    key: str
    root: str
    label: str
    description: str


EQL_SURFACES: tuple[EQLSurface, ...] = (
    EQLSurface("cluster", ".cluster", "Cluster", "Cluster-wide platform state"),
    EQLSurface(
        "namespace_cr",
        ".namespace.resources.cr",
        "Namespace CRs",
        "Kubernetes custom resources (config/intent)",
    ),
    EQLSurface(
        "namespace_node_srl",
        ".namespace.node.srl",
        "SR Linux node state",
        "Live operational state from SR Linux nodes",
    ),
    EQLSurface(
        "namespace_node_sros",
        ".namespace.node.sros",
        "SR OS node state",
        "Live operational state from SR OS nodes",
    ),
    EQLSurface(
        "namespace_alarms",
        ".namespace.alarms",
        "Alarms",
        "Operational alarm state",
    ),
    EQLSurface(
        "namespace_allocations",
        ".namespace.allocations",
        "Allocations",
        "EVI/VNI/ASN/IP pool allocations",
    ),
)

# Canonical intermediate EQL path prefixes for segment autocomplete.
# Derived from EDA EQL root schema (not only paths with curated entries/views).
EQL_ROOT_SEGMENTS: tuple[str, ...] = (
    ".namespace.alarms",
    ".namespace.allocations",
    ".namespace.apps",
    ".namespace.node",
    ".namespace.resources",
    ".namespace.topologies",
    ".namespace.workflow",
    ".cluster.apps",
    ".cluster.config-engine",
    ".cluster.state-engine",
    ".cluster.topologies",
)



@dataclass(frozen=True)
class EQLPathEntry:
    key: str
    label: str
    table: str
    surface: str
    kind: str  # config | state | operational
    aliases: tuple[str, ...] = ()
    tokens: tuple[str, ...] = ()
    default_fields: tuple[str, ...] | None = None
    view_key: str | None = None
    cr_key: str | None = None
    description: str = ""
    nos_prefix: str | None = None  # srl | sros hint for NL queries


# Curated operational + cluster paths (extend as needed).
CURATED_PATHS: tuple[EQLPathEntry, ...] = (
    EQLPathEntry(
        key="mac_table",
        label="MAC address table",
        table=".namespace.node.srl.network-instance.bridge-table.mac-table.mac",
        surface="namespace_node_srl",
        kind="operational",
        aliases=(
            "mac address table",
            "mac address-table",
            "mac table",
            "mac-table",
            "mactable",
            "fdb",
            "forwarding database",
        ),
        tokens=("mac", "fdb"),
        default_fields=("address", "destination", "type", "last-update", ".namespace.node.name", ".namespace.node.srl.network-instance.name"),
        view_key="mac_table",
        nos_prefix="srl",
        description="SR Linux bridge MAC entries (network-instance bridge-table mac-table mac).",
    ),
    EQLPathEntry(
        key="alarms_active",
        label="Active alarms",
        table='.namespace.alarms.v1.alarm',
        surface="namespace_alarms",
        kind="operational",
        aliases=("alarms", "alarm", "active alarms", "open alarms", "show alarms", "list alarms"),
        tokens=("alarm",),
        view_key="alarms_active",
        description="Uncleared operational alarms.",
    ),
    EQLPathEntry(
        key="alarms_all",
        label="All alarms",
        table=".namespace.alarms.v1.alarm",
        surface="namespace_alarms",
        kind="operational",
        aliases=("all alarms", "alarm history", "cleared alarms"),
        tokens=("alarm",),
        view_key="alarms_all",
        description="All alarms including cleared.",
    ),
    EQLPathEntry(
        key="allocations",
        label="Resource allocations",
        table=".namespace.allocations.v1.template.instance.allocation",
        surface="namespace_allocations",
        kind="operational",
        aliases=("allocations", "resource allocation", "resource allocations", "resources consumed", "evi-pool", "vni-pool", "asn-pool"),
        tokens=("allocation", "pool"),
        view_key="allocations",
        description="Index/IP allocations from pools.",
    ),
    EQLPathEntry(
        key="node_srl_interface",
        label="SR Linux interfaces (node state)",
        table=".namespace.node.srl.interface",
        surface="namespace_node_srl",
        kind="state",
        aliases=("srl interface state", "node interface state", "interface state on node"),
        tokens=("interface", "oper"),
        default_fields=("name", ".node.name", "admin-state", "oper-state", "description"),
        nos_prefix="srl",
        description="Per-node SR Linux interface operational state.",
    ),
    EQLPathEntry(
        key="node_srl_route",
        label="SR Linux route table",
        table=".namespace.node.srl.network-instance.route-table.ipv4-unicast.route",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("route table", "routing table", "routes on node", "ip routes"),
        tokens=("route", "routing"),
        default_fields=("ipv4-prefix", ".namespace.node.name", "route-type", "next-hop", ".namespace.node.srl.network-instance.name"),
        nos_prefix="srl",
        description="SR Linux route table entries.",
    ),
    EQLPathEntry(
        key="node_srl_arp",
        label="SR Linux ARP/ND",
        table=".namespace.node.srl.arp",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("arp table", "arp entries", "neighbor table"),
        tokens=("arp", "neighbor"),
        default_fields=("ipv4-address", "link-layer-address", ".node.name"),
        nos_prefix="srl",
        description="SR Linux ARP/neighbor cache.",
    ),
    EQLPathEntry(
        key="node_srl_bgp",
        label="SR Linux BGP (node state)",
        table=".namespace.node.srl.network-instance.protocols.bgp",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("bgp on node", "node bgp", "srl bgp peers"),
        tokens=("bgp",),
        default_fields=("peer-address", "session-state", ".node.name"),
        nos_prefix="srl",
        description="SR Linux BGP session state on nodes (prepend srl: in NL queries).",
    ),
    EQLPathEntry(
        key="node_srl_ldp",
        label="SR Linux LDP IPv4 bindings",
        table=".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("srl ldp", "ldp bindings", "ldp received-prefix-fec"),
        tokens=("ldp",),
        view_key="srl_ldp_received_prefix_fec",
        default_fields=("prefix-fec", "label", "used-in-forwarding", ".node.name"),
        nos_prefix="srl",
        description="SR Linux LDP ipv4.bindings.received-prefix-fec.",
    ),
        EQLPathEntry(
        key="srl_evpn_ip_prefix",
        label="SR Linux EVPN IP-prefix (type 5)",
        table=".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("srl evpn ip prefix", "srl ip prefix routes"),
        tokens=("evpn", "ip-prefix"),
        view_key="srl_evpn_rt5_ip_prefix",
        nos_prefix="srl",
        description="SR Linux EVPN type-5 IP-prefix routes.",
    ),
    EQLPathEntry(
        key="sros_evpn_ip_prefix_cli",
        label="SR OS VPRN IPv4 route-table / EVPN family-prefix",
        table=".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
        surface="namespace_node_sros",
        kind="operational",
        aliases=("show router bgp routes evpn ip-prefix", "sros evpn ip prefix", "sros vprn route table"),
        tokens=("evpn", "ip-prefix", "bgp", "vprn"),
        view_key="sros_evpn_ip_prefix_routes",
        nos_prefix="sros",
        description="SR OS VPRN IPv4 routes in EQL; per-route EVPN RIB is CLI-only (`show router bgp routes evpn`). Peer counts: family-prefix.evpn.",
    ),
    EQLPathEntry(
        key="sros_bgp_family_prefix_evpn",
        label="SR OS BGP EVPN family-prefix counts",
        table=".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn",
        surface="namespace_node_sros",
        kind="operational",
        aliases=("sros evpn family-prefix", "family-prefix evpn"),
        tokens=("evpn", "bgp", "family-prefix"),
        view_key="sros_router_evpn_ip_prefix_routes",
        nos_prefix="sros",
        description="SR OS per-neighbor EVPN family-prefix statistics.",
    ),
    EQLPathEntry(
        key="srl_vxlan_vtep",
        label="SR Linux VXLAN VTEP",
        table=".namespace.node.srl.tunnel.vxlan-tunnel.vtep",
        surface="namespace_node_srl",
        kind="operational",
        aliases=("vxlan vtep", "srl vtep"),
        tokens=("vxlan", "vtep"),
        view_key="srl_vxlan_vtep",
        nos_prefix="srl",
        description="SR Linux VXLAN tunnel VTEPs.",
    ),
    EQLPathEntry(
        key="cluster_root",
        label="Cluster",
        table=".cluster",
        surface="cluster",
        kind="operational",
        aliases=("cluster", "cluster status", "platform status", "cluster state"),
        tokens=("cluster", "platform"),
        description="Cluster-wide platform state.",
    ),
)


_STATE_HINTS = re.compile(
    r"\b(?:state|status|oper(?:ational)?|current|live|learned|established|active|table)\b",
    re.I,
)
_CONFIG_HINTS = re.compile(r"\b(?:config|configuration|cr|resource|template|spec)\b", re.I)
_SRL_HINTS = re.compile(r"\b(?:srl|sr[\s-]?linux)\b", re.I)
_SROS_HINTS = re.compile(r"\b(?:sros|sr[\s-]?os|timos)\b", re.I)


def _entries_from_cr_catalog() -> tuple[EQLPathEntry, ...]:
    from eda_mcp_client.web.cr_catalog import CR_CATALOG

    out: list[EQLPathEntry] = []
    for cr in CR_CATALOG:
        kind = "state" if cr.key.endswith("state") or "state" in cr.kind.lower() else "config"
        out.append(
            EQLPathEntry(
                key=f"cr_{cr.key}",
                label=cr.label,
                table=cr.eql_all(),
                surface="namespace_cr",
                kind=kind,
                aliases=cr.aliases,
                tokens=(cr.key.replace("_", " "), cr.kind),
                cr_key=cr.key,
                description=f"CR {cr.label} ({cr.group}/{cr.version}/{cr.kind}).",
            )
        )
    return tuple(out)


_ALL_ENTRIES: tuple[EQLPathEntry, ...] | None = None


def all_registry_entries() -> tuple[EQLPathEntry, ...]:
    global _ALL_ENTRIES
    if _ALL_ENTRIES is None:
        seen: set[str] = set()
        merged: list[EQLPathEntry] = []
        for entry in (*CURATED_PATHS, *_entries_from_cr_catalog()):
            if entry.key in seen:
                continue
            seen.add(entry.key)
            merged.append(entry)
        _ALL_ENTRIES = tuple(merged)
    return _ALL_ENTRIES


@dataclass
class RegistryMatch:
    entry: EQLPathEntry
    score: int
    reason: str


def _score_entry(query: str, entry: EQLPathEntry) -> RegistryMatch | None:
    q = (query or "").lower().strip()
    if not q:
        return None
    score = 0
    reasons: list[str] = []
    for alias in entry.aliases:
        a = alias.lower()
        if a in q:
            if a in ("service", "services") and re.search(r"\bservices?\s+details?\b", q):
                continue
            score += len(a) + 10
            reasons.append(f"alias:{alias}")
    for token in entry.tokens:
        if re.search(rf"\b{re.escape(token.lower())}\b", q):
            score += len(token) + 2
            reasons.append(f"token:{token}")
    if entry.nos_prefix == "srl" and _SRL_HINTS.search(q):
        score += 8
        reasons.append("nos:srl")
    if entry.nos_prefix == "sros" and _SROS_HINTS.search(q):
        score += 8
        reasons.append("nos:sros")
    if entry.kind in ("state", "operational") and _STATE_HINTS.search(q):
        score += 5
        reasons.append("state-hint")
    if entry.kind == "config" and _CONFIG_HINTS.search(q):
        score += 3
        reasons.append("config-hint")
    if entry.surface == "cluster" and re.search(r"\bcluster\b", q):
        score += 6
        reasons.append("cluster")
    if score < 4:
        return None
    return RegistryMatch(entry=entry, score=score, reason=", ".join(reasons))


def match_registry(query: str, min_score: int = 8) -> RegistryMatch | None:
    """Return best registry entry for a natural-language query."""
    best: RegistryMatch | None = None
    for entry in all_registry_entries():
        m = _score_entry(query, entry)
        if m is None:
            continue
        if best is None or m.score > best.score:
            best = m
    if best and best.score >= min_score:
        return best
    return None


def _fields_clause(fields: tuple[str, ...] | None) -> str:
    if not fields:
        return ""
    inner = ", ".join(fields)
    return f" fields [{inner}]"


def build_eql_from_entry(entry: EQLPathEntry, filters: QueryFilters | None = None) -> str:
    """Compose an EQL string for a registry entry."""
    from eda_mcp_client.web.eql_filters import build_view_eql
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

    if entry.view_key and entry.view_key in VIEWS_BY_KEY:
        return build_view_eql(VIEWS_BY_KEY[entry.view_key], filters)
    eql = entry.table.strip() + _fields_clause(entry.default_fields)
    if filters and filters.name and entry.kind != "config":
        safe = filters.name.replace('"', '\\"')
        if entry.surface.startswith("namespace_node"):
            eql += f' where (.node.name = "{safe}")'
        else:
            eql += f' where (name = "{safe}")'
    return eql


def registry_tool_plan(query: str) -> dict[str, Any] | None:
    """Map query to a prefetch tool call (view, eql, or list CR)."""
    from eda_mcp_client.web.service_detail import plan_service_detail_tool_call

    detail = plan_service_detail_tool_call(query)
    if detail:
        return detail
    from eda_mcp_client.web.eql_views import match_eql_plans_from_query
    from eda_mcp_client.web.services_overview import is_services_overview_query, SERVICES_OVERVIEW_VIEW

    if is_services_overview_query(query):
        return {
            "id": "auto-services-overview",
            "name": "query_eda_view",
            "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": {}},
            "_reason": "services_overview",
        }

    existing = match_eql_plans_from_query(query)
    if existing:
        p = existing[0]
        return {
            "id": f"auto-view-{p.view.key}",
            "name": "query_eda_view",
            "arguments": {"view": p.view.key, "filters": p.filters.to_dict()},
            "_reason": f"eql_view:{p.view.key}",
        }

    m = match_registry(query)
    if not m:
        return None

    entry = m.entry
    filters = parse_query_filters(query)

    if entry.view_key:
        return {
            "id": f"auto-view-{entry.view_key}",
            "name": "query_eda_view",
            "arguments": {"view": entry.view_key, "filters": filters.to_dict()},
            "_reason": f"registry:{entry.key} ({m.reason})",
        }

    if entry.cr_key and entry.kind == "config" and not _STATE_HINTS.search(query):
        from eda_mcp_client.web.query_resolver import _list_resource_args

        return {
            "id": f"auto-{entry.cr_key}",
            "name": "list_eda_resources",
            "arguments": _list_resource_args(query, entry.cr_key),
            "_reason": f"registry_cr:{entry.key} ({m.reason})",
        }

    eql = build_eql_from_entry(entry, filters)
    return {
        "id": f"auto-eql-{entry.key}",
        "name": "run_eda_eql",
        "arguments": {"eql": eql},
        "_reason": f"registry_eql:{entry.key} ({m.reason})",
    }



_EQL_GUIDANCE_RE = re.compile(
    r"(?:"
    r"\bhow\s+(?:would|do|can|should)\s+(?:i|we)\b"
    r"|\bhow\s+to\b"
    r"|\bwhat(?:\s+\w+){0,6}\s+(?:eql|query)\b"
    r"|\bwhich(?:\s+\w+){0,6}\s+(?:eql|query)\b"
    r"|\beql\s+(?:for|to)\b"
    r"|\bquery\s+(?:for|to)\b"
    r"|\bshow\s+me\s+(?:the\s+)?(?:eql|query)\b"
    r")",
    re.I,
)


def is_eql_guidance_query(query: str) -> bool:
    """True when the user wants EQL guidance, not immediate execution."""
    q = (query or "").strip()
    if not q:
        return False
    if _EQL_GUIDANCE_RE.search(q):
        return True
    if re.search(r"\b(?:guidance|suggest|recommend|options?)\b", q, re.I) and re.search(
        r"\b(?:eql|query|check|find|list|show)\b", q, re.I
    ):
        return True
    return False


def suggestion_from_entry(entry: EQLPathEntry, filters: QueryFilters | None = None) -> dict[str, Any]:
    """Structured suggestion payload for UI and chat."""
    eql = build_eql_from_entry(entry, filters)
    tool = "query_eda_view" if entry.view_key else "run_eda_eql"
    args: dict[str, Any] = (
        {"view": entry.view_key, "filters": (filters or QueryFilters()).to_dict()}
        if entry.view_key
        else {"eql": eql}
    )
    return {
        "key": entry.key,
        "label": entry.label,
        "description": entry.description,
        "surface": entry.surface,
        "kind": entry.kind,
        "eql": eql,
        "tool": tool,
        "arguments": args,
    }


def registry_suggestions(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Ranked EQL suggestions for a natural-language ask."""
    scored: list[RegistryMatch] = []
    for entry in all_registry_entries():
        m = _score_entry(query, entry)
        if m:
            scored.append(m)
    scored.sort(key=lambda x: x.score, reverse=True)
    filters = parse_query_filters(query)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in scored[: max(limit, 1)]:
        item = suggestion_from_entry(m.entry, filters)
        if item["eql"] in seen:
            continue
        seen.add(item["eql"])
        item["reason"] = m.reason
        item["score"] = m.score
        out.append(item)
    return out



_EQL_FILTER_SNIPPETS: tuple[tuple[str, str, str], ...] = (
    ("node", "Node name", '.namespace.node.name = "NODE"'),
    ("ni_srl", "SR Linux NI", '.namespace.node.srl.network-instance.name = "default"'),
    ("prefix", "IPv4 prefix", 'prefix = "10.0.0.0/24"'),
    ("name", "CR name", 'name = "vnet-1"'),
    ("cleared", "Uncleared alarms", 'cleared = "false"'),
)



def _active_path_context(query: str, cursor: int | None = None) -> dict[str, Any]:
    """Path token at cursor (or end): for segment autocomplete while editing."""
    q = query or ""
    pos = cursor if cursor is not None else len(q)
    pos = max(0, min(pos, len(q)))
    boundary = (" ", chr(10), chr(9), "(")
    start = pos
    while start > 0 and q[start - 1] not in boundary:
        start -= 1
    # Fragment ends at cursor — not after caret.
    end = pos
    fragment = q[start:end]
    active = fragment.startswith(".")
    return {
        "query": q,
        "path_start": start,
        "path_end": end,
        "path_fragment": fragment if active else "",
        "cursor": pos,
        "active": active,
    }


def _has_incomplete_path_token(fragment: str) -> bool:
    if not fragment:
        return False
    if fragment.endswith("."):
        return True
    _, partial = _parse_path_query(fragment)
    return bool(partial)


def _is_known_table_path(path: str) -> bool:
    """Runnable EQL table leaf — not intermediate roots like .cluster."""
    base = (path or "").rstrip(".")
    if not base.startswith("."):
        return False
    if _path_has_child_segments(base):
        return False
    for entry in all_registry_entries():
        if entry.table.strip() == base:
            return True
    from eda_mcp_client.web.eql_views import EQL_VIEWS

    for view in EQL_VIEWS:
        table = view.eql.split(" fields ")[0].strip()
        if table == base:
            return True
    return False


def _path_has_child_segments(path: str) -> bool:
    base = (path or "").rstrip(".")
    if not base.startswith("."):
        return False
    depth = len(_path_segments(base))
    prefix = base + "."
    for p in _path_catalog():
        segs = _path_segments(p)
        if len(segs) <= depth:
            continue
        if p.lower().startswith(prefix.lower()):
            return True
    return False


def _fragment_table_path(fragment: str) -> str | None:
    """Return canonical table path when fragment is a complete leaf (optional trailing dot)."""
    base = (fragment or "").rstrip(".")
    if not base.startswith("."):
        return None
    if _is_known_table_path(base):
        return base
    return None


def _wants_filter_suggestions(query: str, fragment: str) -> bool:
    ql = (query or "").lower()
    if "--path" in ql:
        return True
    if " where" in ql or ql.endswith(" where"):
        return True
    if not fragment or not fragment.startswith("."):
        return False
    if _fragment_table_path(fragment):
        return True
  # Still drilling into child segments
    if fragment.endswith(".") and not _fragment_table_path(fragment):
        return False
    _, partial = _parse_path_query(fragment.rstrip("."))
    if partial and not _fragment_table_path(fragment):
        return False
    base = fragment.rstrip(".")
    if _path_has_child_segments(base):
        return False
    return _is_known_table_path(base)


def _segment_completion_item(
    full_query: str,
    path_start: int,
    path_end: int,
    candidate_path: str,
    *,
    trailing_dot: bool = True,
) -> dict[str, Any]:
    new_path = candidate_path
    if trailing_dot and _path_has_child_segments(candidate_path) and not new_path.endswith("."):
        new_path = new_path + "."
    new_query = full_query[:path_start] + new_path + full_query[path_end:]
    cursor_after = path_start + len(new_path)
    next_token = candidate_path.split(".")[-1] if candidate_path else new_path
    return {
        "key": f"segment:{candidate_path}",
        "label": next_token,
        "description": candidate_path,
        "surface": "path",
        "kind": "path",
        "eql": new_query,
        "path": candidate_path,
        "tool": "run_eda_eql",
        "arguments": {"eql": new_query.rstrip(".")},
        "completion_type": "segment",
        "path_start": path_start,
        "path_end": path_end,
        "cursor_after": cursor_after,
    }


def _parse_path_query(query: str) -> tuple[list[str], str]:
    """Split a dotted EQL path into completed segments and a partial tail token."""
    q = (query or "").strip()
    if not q.startswith("."):
        return [], ""
    body = q[1:]
    if not body:
        return [], ""
    if body.endswith("."):
        parts = [p for p in body[:-1].split(".") if p]
        return parts, ""
    parts = [p for p in body.split(".") if p]
    if len(parts) == 1:
        return [], parts[0]
    return parts[:-1], parts[-1]


def _path_segments(path: str) -> list[str]:
    return [p for p in path.lstrip(".").split(".") if p]


def _extract_eql_table_path(query: str) -> str | None:
    """Leading EQL table path before fields/where/--path modifiers."""
    q = (query or "").strip()
    if not q.startswith("."):
        return None
    for sep in (" --path", " fields ", " where"):
        idx = q.lower().find(sep)
        if idx > 0:
            q = q[:idx].rstrip()
    return q or None


def _append_where_clause(base_eql: str, clause: str) -> str:
    """Append a filter clause without duplicating where."""
    b = (base_eql or "").rstrip()
    bl = b.lower()
    if bl.endswith(" where"):
        return f"{b} ({clause})"
    if " where (" in bl:
        if b.endswith(")"):
            return f"{b[:-1]} AND {clause})"
        return f"{b} ({clause})"
    return f"{b} where ({clause})"


def _field_example_clause(field_path: str) -> str:
    fp = field_path.strip()
    examples = {
        "name": "vnet-1",
        "cleared": "false",
        "severity": "critical",
        "prefix": "10.0.0.0/24",
        ".namespace.node.name": "NODE",
        ".namespace.node.srl.network-instance.name": "default",
        ".node.name": "NODE",
    }
    sample = examples.get(fp, "VALUE")
    if fp.startswith("."):
        return f'{fp} = "{sample}"'
    return f'{fp} = "{sample}"'


def _collect_path_filter_fields(base_path: str) -> list[tuple[str, str, str]]:
    """Return (key, label, clause) filter fields for a table path."""
    base = (base_path or "").rstrip(".")
    if not base.startswith("."):
        return []
    fields: dict[str, tuple[str, str]] = {}

    def add_field(field_path: str, label: str | None = None) -> None:
        fp = field_path.strip()
        if not fp:
            return
        key = fp.lstrip(".")
        if key in fields:
            return
        clause = _field_example_clause(fp)
        fields[key] = (label or fp, clause)

    for entry in all_registry_entries():
        table = entry.table.strip()
        if table != base and not table.startswith(base + "."):
            continue
        if entry.default_fields:
            for f in entry.default_fields:
                add_field(f)
        if entry.kind == "config":
            add_field("name", "Name")
        if entry.surface.startswith("namespace_node"):
            add_field(".namespace.node.name", "Node name")
        if ".alarms." in table:
            add_field("cleared", "Cleared")
            add_field("severity", "Severity")

    from eda_mcp_client.web.eql_views import EQL_VIEWS

    for view in EQL_VIEWS:
        table = view.eql.split(" fields ")[0].strip()
        if table != base and not (table.startswith(base + ".") or base.startswith(table + ".")):
            continue
        for col in view.columns:
            add_field(col.path, col.header)
        nf = getattr(view, "name_filter_field", None)
        if nf:
            add_field(nf, nf.replace(".", " ").replace("-", " ").title())

    if base.startswith(".namespace.node"):
        add_field(".namespace.node.name", "Node name")
    if ".srl.network-instance" in base:
        add_field(".namespace.node.srl.network-instance.name", "Network instance")

    for key, label, clause in _EQL_FILTER_SNIPPETS:
        if key not in fields:
            fp = clause.split("=")[0].strip()
            if base.startswith(".namespace.node") and "node" in key:
                fields[key] = (label, clause)
            elif "alarm" in base and key == "cleared":
                fields[key] = (label, clause)
            elif entry_kind := ("config" if ".resources.cr." in base else ""):
                if key == "name" and entry_kind:
                    fields[key] = (label, clause)

    return [(k, fields[k][0], fields[k][1]) for k in sorted(fields, key=lambda x: fields[x][0].lower())]



def _cursor_in_where_clause(query: str, cursor: int | None = None) -> bool:
    q = query or ""
    pos = cursor if cursor is not None else len(q)
    pos = max(0, min(pos, len(q)))
    before = q[:pos].lower().rstrip()
    if before.endswith(" where"):
        return True
    if " where (" in before or " where(" in before:
        return True
    return False


def _append_filter_clause(base_eql: str, clause: str) -> str:
    """Add a filter clause, using AND when a where block already exists."""
    b = (base_eql or "").rstrip()
    bl = b.lower()
    if bl.endswith(" where"):
        return f"{b} ({clause})"
    if " where (" in bl:
        if b.rstrip().endswith(")"):
            return f"{b[:-1]} AND {clause})"
        return f"{b} ({clause})"
    return _append_where_clause(b, clause)


def eql_filter_suggestions(query: str, limit: int = 12, *, base_path: str | None = None) -> list[dict[str, Any]]:
    q = (query or "").rstrip()
    ql = q.lower()
    base = base_path or _extract_eql_table_path(q)
    if not base:
        base = q if q.startswith(".") else ""

    field_rows = _collect_path_filter_fields(base) if base.startswith(".") else []
    if not field_rows:
        field_rows = list(_EQL_FILTER_SNIPPETS)

    prefix = q
    if "--path" in ql:
        prefix = q.split("--path", 1)[0].rstrip()
    elif " where" in ql:
        prefix = q.rsplit(" where", 1)[0].rstrip()

    out: list[dict[str, Any]] = []
    for key, label, clause in field_rows:
        if clause.lower() in ql:
            continue
        eql = _append_filter_clause(prefix, clause)
        out.append({
            "key": f"filter:{key}",
            "label": label,
            "description": clause,
            "surface": "filter",
            "kind": "filter",
            "eql": eql,
            "path": clause.split("=")[0].strip(),
            "tool": "run_eda_eql",
            "arguments": {"eql": eql},
            "completion_type": "filter",
        })
        if len(out) >= limit:
            break
    return out


def eql_catalog_suggestions(prefix: str = "", limit: int = 40) -> list[dict[str, Any]]:
    """Path catalog without NL filter pollution."""
    p = (prefix or "").strip().lower()
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in all_registry_entries():
        path_only = entry.table.strip()
        base_eql = build_eql_from_entry(entry, None)
        label = entry.label
        hay = f"{path_only} {label} {' '.join(entry.aliases)} {entry.key}".lower()
        if p and not path_only.lower().startswith(p) and p not in hay and not label.lower().startswith(p):
            continue
        score = 10 if not p else 0
        if path_only.lower().startswith(p):
            score += 120 + len(p)
        elif label.lower().startswith(p):
            score += 100
        elif p in hay:
            score += 50
        item = {
            "key": entry.key,
            "label": label,
            "description": entry.description or path_only,
            "surface": entry.surface,
            "kind": entry.kind,
            "eql": base_eql,
            "path": path_only,
            "tool": "query_eda_view" if entry.view_key else "run_eda_eql",
            "arguments": (
                {"view": entry.view_key, "filters": {}}
                if entry.view_key
                else {"eql": base_eql}
            ),
            "nos_prefix": entry.nos_prefix or "",
            "completion_type": "path",
        }
        scored.append((score, item))
    scored.sort(key=lambda x: (-x[0], x[1]["label"].lower()))
    out, seen = [], set()
    for _, item in scored:
        sk = item["path"]
        if sk in seen:
            continue
        seen.add(sk)
        out.append(item)
        if len(out) >= limit:
            break
    return out





def _normalize_eql_path(eql: str) -> str:
    """Strip trailing dots from table path (invalid in EDA EQL)."""
    q = (eql or "").strip()
    while q.endswith(".") and q.count(".") > 1:
        q = q[:-1]
    return q


def eql_leaf_followup_suggestions(
    fragment: str,
    raw: str,
    limit: int = 30,
    *,
    path_start: int = 0,
    path_end: int = 0,
) -> list[dict[str, Any]]:
    """After a complete table path: filters, fields, where — EDA-style next steps."""
    table = _fragment_table_path(fragment)
    if not table:
        return []
    out: list[dict[str, Any]] = []
    ql = raw.lower()

    if fragment.endswith(".") and table:
        stripped_q = raw[:path_start] + table + raw[path_end:]
        out.append({
            "key": f"fixdot:{table}",
            "label": table.split(".")[-1],
            "description": "Complete path (remove trailing dot)",
            "surface": "path",
            "kind": "path",
            "eql": stripped_q,
            "path": table,
            "tool": "run_eda_eql",
            "arguments": {"eql": table},
            "completion_type": "segment",
            "path_start": path_start,
            "path_end": path_end,
            "cursor_after": path_start + len(table),
        })

    if " fields " not in ql:
        for item in eql_fields_suggestions(table, limit=3):
            item["completion_type"] = "fields"
            out.append(item)

    if " where" not in ql:
        out.append({
            "key": f"action:where:{table}",
            "label": "where (",
            "description": "Add where clause — pick a filter field next",
            "surface": "filter",
            "kind": "filter",
            "eql": f"{table} where (",
            "path": "where",
            "tool": "run_eda_eql",
            "arguments": {"eql": f"{table} where ("},
            "completion_type": "action",
            "path_start": path_start,
            "path_end": path_end,
            "cursor_after": path_start + len(table) + len(" where ("),
        })

    for item in eql_filter_suggestions(raw, limit=limit, base_path=table):
        if item.get("eql") in {x.get("eql") for x in out}:
            continue
        out.append(item)
        if len(out) >= limit:
            break
    return out[:limit]


def eql_where_field_suggestions(query: str, cursor: int | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """Suggest filter fields while typing inside a where clause."""
    raw = query or ""
    pos = cursor if cursor is not None else len(raw)
    pos = max(0, min(pos, len(raw)))
    before = raw[:pos]
    bl = before.lower()
    widx = bl.rfind(" where")
    if widx < 0:
        return []
    path_part = before[:widx].strip()
    base = _extract_eql_table_path(path_part) or path_part
    if not base.startswith("."):
        return []
    tail = before[widx:]
    partial_field = ""
    if "(" in tail:
        inner = tail.split("(", 1)[1]
        partial_field = inner.strip().split(" AND ")[-1].strip()
    field_rows = _collect_path_filter_fields(base)
    if not field_rows:
        field_rows = list(_EQL_FILTER_SNIPPETS)
    prefix_path = path_part
    out: list[dict[str, Any]] = []
    for key, label, clause in field_rows:
        field_name = clause.split("=")[0].strip()
        if partial_field and not field_name.lower().startswith(partial_field.lower()):
            continue
        if clause.lower() in bl:
            continue
        eql = _append_filter_clause(prefix_path, clause)
        out.append({
            "key": f"filter:{key}",
            "label": label,
            "description": clause,
            "surface": "filter",
            "kind": "filter",
            "eql": eql,
            "path": field_name,
            "tool": "run_eda_eql",
            "arguments": {"eql": eql},
            "completion_type": "filter",
        })
        if len(out) >= limit:
            break
    return out

def eql_fields_suggestions(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Suggest fields [...] after a complete table path."""
    q = (query or "").strip()
    if " fields " in q.lower():
        return []
    base = _extract_eql_table_path(q)
    if not base or not base.startswith("."):
        return []
    if _path_has_child_segments(base):
        return []
    from eda_mcp_client.web.eql_views import EQL_VIEWS

    fields: list[str] = []
    for view in EQL_VIEWS:
        table = view.eql.split(" fields ")[0].strip()
        if table != base:
            continue
        part = view.eql.split(" fields ", 1)[1].strip()
        if part.startswith("["):
            inner = part[1 : part.find("]")]
            fields.extend(f.strip() for f in inner.split(",") if f.strip())
    if not fields and base.startswith(".namespace.node"):
        fields = [".namespace.node.name", ".namespace.node.srl.network-instance.name"]
    if not fields:
        return []
    field_str = "fields [" + ", ".join(fields[:12]) + "]"
    full = f"{base} {field_str}"
    return [{
        "key": f"fields:{base}",
        "label": "Add fields",
        "description": field_str,
        "eql": full,
        "tool": "run_eda_eql",
        "arguments": {"eql": full},
        "completion_type": "fields",
    }]

def eql_suggest(query: str, limit: int = 30, cursor: int | None = None) -> dict[str, Any]:
    raw = query or ""
    q = raw.strip()
    ql = q.lower()
    if not q:
        return {"mode": "catalog", "suggestions": eql_catalog_suggestions("", limit=limit)}
    if "--path" in ql:
        base = _extract_eql_table_path(q.split("--path", 1)[0]) or q.split("--path", 1)[0].strip()
        filters = eql_filter_suggestions(raw, limit=limit, base_path=base)
        if filters:
            return {"mode": "filter", "suggestions": filters}
    if (
        _cursor_in_where_clause(raw, cursor)
        or ql.endswith(" where")
        or ql.endswith(" where ")
        or (" where " in ql and not ql.rstrip().endswith(")"))
    ):
        base = _extract_eql_table_path(q.rsplit(" where", 1)[0] if " where" in ql else q)
        filters = eql_filter_suggestions(raw, limit=limit, base_path=base)
        if filters:
            return {"mode": "filter", "suggestions": filters}

    where_fields = eql_where_field_suggestions(raw, cursor, limit=limit)
    if where_fields:
        return {"mode": "filter", "suggestions": where_fields}

    ctx = _active_path_context(raw, cursor)
    if ctx["active"] and ctx["path_fragment"]:
        fragment = ctx["path_fragment"]
        table = _fragment_table_path(fragment)
        if table:
            followups = eql_leaf_followup_suggestions(
                fragment,
                raw,
                limit=limit,
                path_start=ctx["path_start"],
                path_end=ctx["path_end"],
            )
            if followups:
                return {"mode": "filter", "suggestions": followups}
        seg = eql_path_segment_suggestions(
            fragment,
            limit=limit,
            full_query=raw,
            path_start=ctx["path_start"],
            path_end=ctx["path_end"],
        )
        if seg:
            return {"mode": "path", "suggestions": seg}
        if _has_incomplete_path_token(fragment) and not table:
            return {"mode": "path", "suggestions": []}

    if q.startswith("."):
        seg = eql_path_segment_suggestions(q, limit=limit)
        if seg:
            return {"mode": "path", "suggestions": seg}
    if q.startswith(".") or " fields " in ql:
        return {"mode": "path", "suggestions": eql_autocomplete(q, limit=limit)}
    scored = []
    for entry in all_registry_entries():
        m = _score_entry(q, entry)
        if m:
            item = suggestion_from_entry(entry, None)
            item["completion_type"] = "natural"
            item["score"] = m.score
            scored.append((m.score, item))
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored:
        return {"mode": "natural", "suggestions": [it for _, it in scored[:limit]]}
    return {"mode": "catalog", "suggestions": eql_catalog_suggestions(q, limit=limit)}




def _path_catalog() -> set[str]:
    paths: set[str] = set(EQL_ROOT_SEGMENTS)
    for surf in EQL_SURFACES:
        paths.add(surf.root)
    for entry in all_registry_entries():
        paths.add(entry.table.strip())
    return paths


def eql_path_segment_suggestions(
    query: str,
    limit: int = 30,
    *,
    full_query: str | None = None,
    path_start: int = 0,
    path_end: int | None = None,
) -> list[dict[str, Any]]:
    """Dot-boundary next-segment completion (never splits mid-token)."""
    q = (query or "").strip()
    if not q.startswith("."):
        return []
    completed, partial = _parse_path_query(q)
    if partial:
        partial_complete = False
        for path in _path_catalog():
            segs = _path_segments(path)
            if len(segs) <= len(completed):
                continue
            if [s.lower() for s in segs[: len(completed)]] != [s.lower() for s in completed]:
                continue
            if segs[len(completed)].lower() == partial.lower():
                partial_complete = True
                break
        if partial_complete:
            completed = completed + [partial]
            partial = ""
    depth = len(completed)
    next_tokens: dict[str, str] = {}

    for path in sorted(_path_catalog()):
        segs = _path_segments(path)
        if len(segs) <= depth:
            continue
        if [s.lower() for s in segs[:depth]] != [s.lower() for s in completed]:
            continue
        token = segs[depth]
        if partial and not token.lower().startswith(partial.lower()):
            continue
        candidate = "." + ".".join(completed + [token])
        next_tokens[candidate.lower()] = candidate

    fq = full_query if full_query is not None else q
    pe = path_end if path_end is not None else path_start + len(q)
    out: list[dict[str, Any]] = []
    for _, cand in sorted(next_tokens.items(), key=lambda x: x[1].lower())[:limit]:
        out.append(
            _segment_completion_item(fq, path_start, pe, cand, trailing_dot=_path_has_child_segments(cand))
        )
    return out


def eql_autocomplete(prefix: str, limit: int = 20) -> list[dict[str, Any]]:
    """Prefix/path autocomplete for the EQL tab."""
    p = (prefix or "").strip().lower()
    if not p:
        return []
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in all_registry_entries():
        eql = build_eql_from_entry(entry, None)
        label = entry.label
        table = entry.table
        hay = f"{eql} {label} {table} {' '.join(entry.aliases)}".lower()
        if p not in hay and not eql.lower().startswith(p):
            continue
        score = 0
        if eql.lower().startswith(p):
            score += 100 + len(p)
        elif table.lower().startswith(p):
            score += 80
        elif p in eql.lower():
            score += 40
        else:
            score += 10
        scored.append((score, suggestion_from_entry(entry, None)))
    scored.sort(key=lambda x: x[0], reverse=True)
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for _, item in scored:
        if item["eql"] in seen:
            continue
        seen.add(item["eql"])
        out.append(item)
        if len(out) >= limit:
            break
    return out


def registry_hints(query: str, limit: int = 4) -> list[str]:
    """Hints for the LLM system prompt when prefetch did not match."""
    scored: list[RegistryMatch] = []
    for entry in all_registry_entries():
        m = _score_entry(query, entry)
        if m:
            scored.append(m)
    scored.sort(key=lambda x: x.score, reverse=True)
    hints: list[str] = []
    for m in scored[:limit]:
        e = m.entry
        if e.view_key:
            hints.append(f'→ query_eda_view(view="{e.view_key}") — {e.description} [{e.surface}]')
        elif e.default_fields:
            hints.append(f'→ run_eda_eql — {e.table}{_fields_clause(e.default_fields)} [{e.surface}]')
        elif e.cr_key:
            hints.append(f'→ list_eda_resources(resource_type="{e.cr_key}") or EQL {e.table}')
        else:
            hints.append(f"→ run_eda_eql — {e.table} [{e.surface}]")
    return hints


def registry_catalog() -> dict[str, Any]:
    """API payload: all surfaces and curated paths."""
    return {
        "surfaces": [
            {"key": s.key, "root": s.root, "label": s.label, "description": s.description}
            for s in EQL_SURFACES
        ],
        "curated": [
            {
                "key": e.key,
                "label": e.label,
                "table": e.table,
                "surface": e.surface,
                "kind": e.kind,
                "view_key": e.view_key,
                "cr_key": e.cr_key,
                "description": e.description,
            }
            for e in CURATED_PATHS
        ],
        "cr_count": sum(1 for e in all_registry_entries() if e.cr_key),
        "examples": [
            suggestion_from_entry(e)
            for e in CURATED_PATHS
        ],
    }
