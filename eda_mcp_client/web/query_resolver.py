"""Smart list-query resolution: protocol keywords, disambiguation, suggestions."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from eda_mcp_client.web.cr_catalog import CR_BY_KEY, CR_CATALOG, _is_list_query, match_cr_from_query, resolve_cr
from eda_mcp_client.web.eql_filters import parse_query_filters
from eda_mcp_client.web.eql_compose import compose_service_field_plans, parse_requested_fields
from eda_mcp_client.web.eql_views import match_eql_plans_from_query


@dataclass
class Suggestion:
    resource_type: str
    label: str
    hint: str
    command: str = ""


@dataclass
class PrefetchPlan:
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    ambiguous: bool = False
    reason: str = ""


def _has_token(q: str, token: str) -> bool:
    return bool(re.search(rf"\b{re.escape(token)}\b", q))


def _has_interface(q: str) -> bool:
    return _has_token(q, "interface") or _has_token(q, "interfaces")


def _has_ldp(q: str) -> bool:
    """LDP token but not LLDP (which contains the substring ldp)."""
    if _has_token(q, "lldp"):
        return False
    return _has_token(q, "ldp")


def _match_qualified_interface(q: str) -> str | None:
    """Map protocol/domain + interface queries to the right CR key."""
    if not _has_interface(q):
        return None
    if _has_ldp(q) or _has_token(q, "mpls"):
        if any(w in q for w in ("state", "status", "oper")):
            return "ldpinterfacestate"
        return "defaultldpinterface"
    if _has_token(q, "ospf"):
        if any(w in q for w in ("state", "status")):
            return "ospfinterfacestate"
        return "defaultospfinterface"
    if _has_token(q, "default") and not _has_ldp(q):
        if any(w in q for w in ("state", "status")):
            return "defaultinterfacestate"
        return "defaultinterface"
    if _has_token(q, "system"):
        if any(w in q for w in ("state", "status")):
            return "systeminterfacestate"
        return "systeminterface"
    if _has_token(q, "breakout"):
        return "breakout"
    if _has_token(q, "irb"):
        if any(w in q for w in ("state", "status")):
            return "irbinterfacestate"
        return "irbinterface"
    if _has_token(q, "edge"):
        return "edgeinterface"
    if _has_token(q, "routed"):
        if any(w in q for w in ("state", "status")):
            return "routedinterfacestate"
        return "routedinterface"
    if _has_token(q, "bridge") and _has_token(q, "interface"):
        if any(w in q for w in ("state", "status")):
            return "bridgeinterfacestate"
        return "bridgeinterface"
    return None




def _has_bridge_domain_token(q: str) -> bool:
    if any(t in q for t in ("bridge domain", "bridgedomain", "bridge-domain", "bridgedomainstate")):
        return True
    if "bridge" in q and "domain" in q:
        return True
    return bool(re.search(r"\bbd\b", q))


def _has_router_token(q: str) -> bool:
    return bool(re.search(r"\brouter\b", q))

def _mpls_suggestions() -> list[Suggestion]:
    return [
        Suggestion("defaultldpinterface", "Default LDP Interfaces", "MPLS/LDP interface config"),
        Suggestion("defaultldprouter", "Default LDP Routers", "LDP router config"),
        Suggestion("ldpinterfacestate", "LDP Interface State", "operational LDP interface state"),
        Suggestion("labelblock", "Label Blocks", "MPLS label blocks"),
    ]


def _interface_suggestions(q: str) -> list[Suggestion]:
    opts = [
        Suggestion("interface", "Interfaces", "standard interface CRs"),
        Suggestion("defaultinterface", "Default Interfaces", "routing default interfaces"),
        Suggestion("defaultldpinterface", "Default LDP Interfaces", "MPLS/LDP interfaces"),
        Suggestion("defaultospfinterface", "Default OSPF Interfaces", "OSPF interfaces"),
        Suggestion("systeminterface", "System Interfaces", "system interfaces"),
        Suggestion("breakout", "Breakouts", "breakout interfaces"),
    ]
    if _has_token(q, "mpls") or _has_ldp(q):
        return [o for o in opts if "ldp" in o.resource_type or o.resource_type == "labelblock"] + [
            Suggestion("defaultldprouter", "Default LDP Routers", "LDP routers under MPLS"),
        ]
    return opts


def format_suggestions_markdown(suggestions: list[Suggestion], preamble: str = "") -> str:
    lines = [preamble] if preamble else []
    if not preamble:
        lines.append("I couldn't run that query directly. Try one of these:")
    for s in suggestions:
        cmd = s.command or f"show {s.hint}"
        lines.append(f"- **{s.label}** ? `{cmd}`")
    return "\n".join(lines)


def allocation_pool_suggestions_from_display(display: dict) -> list[Suggestion]:
    """Build per-pool chips after a full Resource Allocations table."""
    if not display or display.get("type") != "table":
        return []
    headers = display.get("headers") or []
    try:
        pool_idx = headers.index("Pool")
    except ValueError:
        return []
    seen: list[str] = []
    for row in display.get("rows") or []:
        if pool_idx < len(row):
            val = str(row[pool_idx] or "").strip()
            if val and val not in seen:
                seen.append(val)
    return [
        Suggestion("allocations", pool, pool, command=f"show {pool} allocations")
        for pool in seen[:12]
    ]


def _match_cr_token(query: str) -> "CRDefinition | None":
    """Find CR type in query without requiring list verbs."""
    if not query:
        return None
    q = query.lower()
    if "workflow" in q and "definition" not in q and not any(x in q for x in ("instance", "instances")):
        return None
    best: tuple[int, CRDefinition] | None = None
    for cr in CR_CATALOG:
        for alias in cr.aliases:
            a = alias.lower()
            if a not in q:
                continue
            if a in ("node", "nodes") and any(
                x in q for x in ("default", "interface", "topolink", "topo link")
            ):
                continue
            if a == "service" and "router" not in q:
                continue
            if a in ("filter", "filters") and _FILTER_VERB_RE.search(q):
                continue
            if a in ("interface", "interfaces") and any(
                x in q for x in ("breakout", "default", "ospf", "bgp", "system", "irb", "edge", "mpls", "ldp", "routed", "bridge")
            ):
                continue
            if a in ("router", "routers") and any(x in q for x in ("default", "bgp", "ospf")):
                continue
            if a.endswith(" state") and not any(x in q for x in ("state", "status")):
                continue
            score = len(a)
            if best is None or score > best[0]:
                best = (score, cr)
    return best[1] if best else None


_DETAIL_HINTS = re.compile(
    r"\b(detail|details|info|information|describe|tell me about|look up|lookup)\b",
    re.I,
)
_DETAIL_NAME_PATTERNS = (
    re.compile(r"\bdetail(?:s)?\s+for\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\bdetail(?:s)?\s+of\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\bshow\s+detail(?:s)?\s+(?:for\s+)?([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\b(?:info|information)\s+(?:about|on|for)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\b(?:describe|show)\s+(?!all\b|every\b)([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\btell\s+me\s+more\s+about\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\b(?:what\s+about|more\s+on|more\s+about|drill\s+(?:into|down\s+on))\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    re.compile(r"\bget\s+(?!all\b|every\b)([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
)




_POSSESSIVE_SUFFIX_RE = re.compile(r"['\u2019]s$", re.I)



_LIST_ALL_PREFIX_RE = re.compile(r"^(?:all|every)\s+", re.I)
_LIST_ALL_QUANTIFIER = frozenset({"all", "every"})


def _strip_list_all_prefix(remainder: str) -> str:
    """Drop leading all/every from list remainder: all vnets -> vnets."""
    return _LIST_ALL_PREFIX_RE.sub("", (remainder or "").strip())






def _is_resource_list_for_node(query: str) -> bool:
    """True when query lists a CR type scoped to a topo node (interfaces for leaf-1)."""
    if not query:
        return False
    filters = parse_query_filters(query)
    if not filters.node:
        return False
    if _match_cr_token(query):
        return True
    return match_cr_from_query(query) is not None

def _list_resource_args(query: str, cr_key: str) -> dict[str, Any]:
    """Build list_eda_resources arguments including optional filters."""
    filters = parse_query_filters(query)
    args: dict[str, Any] = {"resource_type": cr_key}
    if filters.node:
        args["node"] = filters.node
    if filters.name:
        args["name"] = filters.name
    if filters.fabric:
        args["fabric"] = filters.fabric
    if filters.namespace:
        args["namespace"] = filters.namespace
    if filters.oper_state:
        args["oper_state"] = filters.oper_state
    if _is_list_all_query(query):
        args["show_all"] = True
    else:
        args["max_display"] = 50
    return args

def _is_list_all_query(query: str) -> bool:
    """True for show/list/get all <resource> style queries."""
    return bool(re.search(
        r"\b(?:list|show|display|get|fetch|how)(?:\s+me)?\s+(?:all|every)\s+\S",
        (query or "").strip(),
        re.I,
    ))

def _normalize_list_remainder(remainder: str) -> str:
    """Normalize trailing possessives/punctuation: vnet's -> vnets."""
    r = (remainder or "").strip().lower().rstrip("?.!")
    if _POSSESSIVE_SUFFIX_RE.search(r):
        return _POSSESSIVE_SUFFIX_RE.sub("s", r)
    return r


def _list_remainder(query: str) -> str | None:
    """Text after list/show verb, e.g. 'vnets' from 'show vnets'."""
    m = re.search(r"\b(?:list|show|display|get|fetch|all|every|how)\s+(.+)$", (query or "").strip(), re.I)
    if not m:
        return None
    return _normalize_list_remainder(m.group(1))


def _is_cr_type_token(name: str, cr: "CRDefinition") -> bool:
    """True when name is a resource-type alias/plural, not an instance name."""
    if not name or not cr:
        return False
    n = name.strip().lower()
    tokens: set[str] = {cr.key.lower(), cr.kind.lower(), cr.label.lower()}
    tokens.update(a.lower() for a in cr.aliases)
    tokens.update(f"{a}s" for a in cr.aliases)
    tokens.update(f"{a}es" for a in cr.aliases if a.endswith("y"))
    tokens.update({cr.key.lower() + "s", cr.kind.lower() + "s"})
    if n in tokens:
        return True
    if n.endswith("s") and n[:-1] in tokens:
        return True
    remainder = _list_remainder(name)  # unused guard
    _ = remainder
    return False


def _list_query_targets_type(query: str, cr: "CRDefinition") -> bool:
    """True when a list/show query names the CR type itself (show vnets, show virtual networks)."""
    remainder = _strip_list_all_prefix(_list_remainder(query) or "")
    if not remainder:
        return False
    if _is_cr_type_name(remainder):
        return True
    alias_set = {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
    if remainder in alias_set:
        return True
    if remainder.endswith("s") and remainder[:-1] in alias_set:
        return True
    for alias in sorted(cr.aliases, key=len, reverse=True):
        if remainder == alias.lower() or remainder.startswith(alias.lower() + " "):
            return True
    return False



def _cr_type_aliases() -> set[str]:
    """All catalog alias tokens (incl. simple plurals) for type-vs-instance checks."""
    out: set[str] = set()
    for cr in CR_CATALOG:
        for a in cr.aliases + (cr.key, cr.kind, cr.label.lower()):
            tok = a.lower().strip()
            if not tok:
                continue
            out.add(tok)
            if not tok.endswith("s"):
                out.add(tok + "s")
            if tok.endswith("y") and len(tok) > 2:
                out.add(tok[:-1] + "ies")
    return out


_CR_TYPE_ALIASES: set[str] | None = None


def _cr_type_alias_set() -> set[str]:
    global _CR_TYPE_ALIASES
    if _CR_TYPE_ALIASES is None:
        _CR_TYPE_ALIASES = _cr_type_aliases()
    return _CR_TYPE_ALIASES

def _is_cr_type_name(name: str) -> bool:
    """True when token is a resource-type alias, not an instance name."""
    n = (name or "").strip().lower()
    if not n:
        return False
    if n in _cr_type_alias_set():
        return True
    if n.endswith("s") and n[:-1] in _cr_type_alias_set():
        return True
    if n.endswith("ies") and (n[:-3] + "y") in _cr_type_alias_set():
        return True
    return False


def _extract_detail_name(query: str) -> str | None:
    """Pull instance name from detail-style phrasing."""
    if _is_resource_list_for_node(query):
        return None
    skip = {"detail", "details", "for", "show", "the", "a", "an", "me", "all", "every"}
    for pat in _DETAIL_NAME_PATTERNS:
        m = pat.search(query or "")
        if m:
            name = m.group(1)
            if name.lower() not in skip and not _is_cr_type_name(name):
                return name
    filters = parse_query_filters(query)
    if filters.name and not _is_cr_type_name(filters.name):
        return filters.name
    from eda_mcp_client.web.services_overview import parse_services_overview_filters
    svc_name = parse_services_overview_filters(query).name
    if svc_name:
        return svc_name
    return filters.name if filters.name else None




def _looks_like_detail_followup(query: str) -> bool:
    """True when the user is following up on a named resource, not a general question."""
    q = (query or "").strip()
    if not q:
        return False
    if _DETAIL_HINTS.search(q):
        return True
    return bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{1,62}", q))


def _cr_from_assistant_context(prior_messages: list[dict] | None) -> "CRDefinition | None":
    from eda_mcp_client.web.workflow_executor import assistant_has_pending_dry_run

    for msg in reversed(prior_messages or []):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content") or ""
        if assistant_has_pending_dry_run(content):
            return None
        m = re.search(r"\*\*([^*]+)\*\*", content)
        if not m:
            continue
        title = m.group(1).strip().lower()
        cr = resolve_cr(title.rstrip("s")) or resolve_cr(title)
        if cr:
            return cr
    return None


def _names_from_assistant(content: str) -> list[str]:
    m = re.search(r"Names:\s*(.+)", content)
    if not m:
        return []
    return [n.strip() for n in m.group(1).replace("…", "").split(",") if n.strip()]


def _canonical_name_from_prior(name: str, prior_messages: list[dict] | None) -> str:
    """Return prior-list spelling for a name (case-insensitive match)."""
    target = (name or "").strip().lower()
    if not target:
        return name
    for msg in reversed(prior_messages or []):
        if msg.get("role") != "assistant":
            continue
        for n in _names_from_assistant(msg.get("content") or ""):
            if n.lower() == target:
                return n
    return name


def _name_in_prior_names(name: str, prior_messages: list[dict] | None) -> bool:
    target = (name or "").strip().lower()
    if not target:
        return False
    for msg in reversed(prior_messages or []):
        if msg.get("role") != "assistant":
            continue
        for n in _names_from_assistant(msg.get("content") or ""):
            if n.lower() == target:
                return True
    return False


def _extract_resource_name(query: str, cr: "CRDefinition") -> str | None:
    alias_set = {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
    name = _extract_detail_name(query)
    if name and name.lower() not in alias_set:
        return name
    for token in (cr.key, cr.kind) + cr.aliases:
        m = re.search(rf"\b{re.escape(token)}\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", query, re.I)
        if m:
            cand = m.group(1)
            if cand.lower() not in alias_set and cand.lower() not in _POST_CR_STOPWORDS:
                if _looks_like_instance_name(cand):
                    return cand
    filters = parse_query_filters(query)
    if filters.name and filters.name.lower() not in alias_set:
        return filters.name
    m = re.search(r"\b(?:named|called)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", query, re.I)
    if m:
        return m.group(1)
    # Bare k8s-style name when query is short (follow-up: "leaf-fabric-1")
    stripped = query.strip()
    if re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{1,62}", stripped):
        if _is_field_token(stripped):
            return None
        return stripped
    return None


_FIELD_TOKEN_NAMES = frozenset({
    "vni", "evi", "esi", "asn", "vlan", "bd", "vnet", "vn", "mac", "fdb",
})


def _is_field_token(name: str | None) -> bool:
    return bool(name) and name.strip().lower() in _FIELD_TOKEN_NAMES


def _is_field_query(query: str) -> bool:
    """True when the query is about EVI/VNI/field values, not a named resource."""
    from eda_mcp_client.web.eql_compose import parse_requested_fields

    q = (query or "").strip().lower()
    if parse_requested_fields(query):
        return True
    if re.fullmatch(r"(?:evi|vni|esi|asn)\b", q):
        return True
    if re.search(r"\b(?:evi|vni|esi)\b", q) and re.search(r"\b(?:one|single|same)\s+table\b", q):
        return True
    return False


_POST_CR_STOPWORDS = frozenset({
    "in", "on", "at", "to", "for", "with", "from", "by", "of", "the", "a", "an",
    "looks", "look", "work", "works", "build", "create", "deploy", "is", "are",
    "eda", "nokia", "you", "how", "what", "when", "where", "why", "explain",
    "describe", "about", "like", "named", "called", "details", "detail",
})

_WORKFLOW_CONFIRM_WORDS = frozenset({"confirm", "yes", "apply", "commit", "ok", "proceed"})


def _is_workflow_confirm(query: str) -> bool:
    return (query or "").strip().lower() in _WORKFLOW_CONFIRM_WORDS


def plan_detail_query(query: str) -> PrefetchPlan | None:
    """Prefetch get_eda_cr when query names a specific resource instance."""
    if not query:
        return None
    from eda_mcp_client.web.eda_docs import is_docs_query
    if is_docs_query(query):
        return None
    if _is_workflow_confirm(query):
        return None
    from eda_mcp_client.web.fabric_detail import plan_fabric_detail_tool_call
    from eda_mcp_client.web.cr_detail import plan_cr_detail_tool_call

    fabric_detail = plan_fabric_detail_tool_call(query)
    if fabric_detail:
        reason = fabric_detail.pop("_reason", "")
        plan = PrefetchPlan(tool_calls=[fabric_detail])
        if reason:
            plan.suggestions = []
        return plan

    cr_detail = plan_cr_detail_tool_call(query)
    if cr_detail:
        return PrefetchPlan(tool_calls=[cr_detail])

    if _is_field_query(query):
        return None
    # EQL field views take precedence
    if match_eql_plans_from_query(query):
        return None
    if _is_resource_list_for_node(query):
        return None
    cr = _match_cr_token(query)
    if not cr:
        return None
    name = _extract_resource_name(query, cr)
    if not name:
        return None
    if _is_field_token(name):
        return None
    if name.lower() in _LIST_ALL_QUANTIFIER:
        return None
    # List-all queries: "show vnets", "show virtual networks", "show fabrics"
    if _is_list_query(query):
        if _list_query_targets_type(query, cr):
            return None
        if _is_cr_type_token(name, cr):
            return None
        if name.lower() in {a.lower() for a in cr.aliases + (cr.key, cr.kind)}:
            return None
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-get-{cr.key}-{name}",
        "name": "get_eda_cr",
        "arguments": {"resource_type": cr.key, "name": name},
    }])





_COMBINE_HINTS = re.compile(
    r"\b(?:combine|merge|join|together|both|single table|one table|same table|"
    r"in one table|in a single table|one combined table|put together)\b",
    re.I,
)

_FILTER_VERB_RE = re.compile(r"\bfilter\s+(?:to|by|for)\b", re.I)


def _fields_from_conversation(messages: list[dict] | None) -> list[str]:
    """Collect composable field keys mentioned in recent chat."""
    from eda_mcp_client.web.eql_compose import fields_from_conversation

    return fields_from_conversation(messages)


_STATE_FOLLOWUP_RE = re.compile(
    r"\b(?:current\s+state|oper(?:ational)?\s+state|session\s+state|their\s+state|"
    r"peer\s+state|connection\s+state|up\s+or\s+down|established|idle|active)\b",
    re.I,
)

_BGP_CONTEXT_RE = re.compile(
    r"\b(?:bgp\s*(?:peer|peers|session|sessions)|bgppeer|defaultbgppeer)\b",
    re.I,
)


def _assistant_text_blob(prior_messages: list[dict] | None) -> str:
    parts: list[str] = []
    for msg in prior_messages or []:
        if (msg.get("role") or "").lower() == "assistant":
            parts.append(str(msg.get("content") or ""))
    return "\n".join(parts)


def _user_text_blob(prior_messages: list[dict] | None) -> str:
    parts: list[str] = []
    for msg in prior_messages or []:
        if (msg.get("role") or "").lower() == "user":
            parts.append(str(msg.get("content") or ""))
    return " ".join(parts)


def _bgp_context_in_conversation(prior_messages: list[dict] | None) -> bool:
    blob = f"{_assistant_text_blob(prior_messages)} {_user_text_blob(prior_messages)}".lower()
    if _BGP_CONTEXT_RE.search(blob):
        return True
    return any(
        token in blob
        for token in (
            "bgppeers",
            "defaultbgppeers",
            "bgp peer as",
            "bgp sessions",
            "list_eda_resources",
            "resource_type=\"bgppeer\"",
            "resource_type=\"defaultbgppeer\"",
        )
    )


def _bgp_session_state_views() -> list[str]:
    return ["bgp_peer_session_state", "default_bgp_peer_session_state"]


def plan_oper_state_followup_from_context(
    query: str,
    prior_messages: list[dict] | None,
) -> PrefetchPlan | None:
    """Follow-up: after BGP peer/session list, fetch operational session state via EQL."""
    from eda_mcp_client.web.eql_views import resolve_view

    q = (query or "").strip()
    if not q or not prior_messages:
        return None
    if not _STATE_FOLLOWUP_RE.search(q):
        return None
    if not _bgp_context_in_conversation(prior_messages):
        cr = _cr_from_assistant_context(prior_messages)
        if cr and cr.key == "interface":
            view = resolve_view("interface_oper_state")
            if view:
                return PrefetchPlan(tool_calls=[{
                    "id": "auto-view-interface_oper_state",
                    "name": "query_eda_view",
                    "arguments": {"view": view.key, "filters": parse_query_filters(q).to_dict()},
                }])
        return None
    filters = parse_query_filters(q).to_dict()
    return PrefetchPlan(tool_calls=[
        {
            "id": f"auto-view-{view_key}",
            "name": "query_eda_view",
            "arguments": {"view": view_key, "filters": filters},
        }
        for view_key in _bgp_session_state_views()
    ])


def _conversation_blob(prior_messages: list[dict] | None) -> str:
    return " ".join((m.get("content") or "") for m in (prior_messages or []))


def _allocation_context_in_conversation(prior_messages: list[dict] | None) -> bool:
    from eda_mcp_client.web.eql_filters import allocation_context_in_text

    return allocation_context_in_text(_conversation_blob(prior_messages))


def plan_allocation_followup_from_context(
    query: str,
    prior_messages: list[dict] | None,
) -> PrefetchPlan | None:
    """Follow-up: narrow a prior allocations table to a pool (asn, evi, vni, ...)."""
    from eda_mcp_client.web.eql_filters import allocation_pool_from_query

    q = (query or "").strip()
    if not q or not prior_messages:
        return None
    if not _allocation_context_in_conversation(prior_messages):
        return None
    pool = allocation_pool_from_query(q)
    if not pool:
        return None
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-alloc-{pool}",
        "name": "query_eda_view",
        "arguments": {"view": "allocations", "filters": {"pool": pool}},
    }])


def plan_combine_from_context(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    """Follow-up: combine prior EVI + VNI results into composed EQL views."""
    q = query or ""
    if not _COMBINE_HINTS.search(q):
        return None
    fields = parse_requested_fields(q)
    if len(fields) < 2:
        fields = _fields_from_conversation(prior_messages)
    if len(fields) < 2:
        return None
    svc = plan_services_combine_from_context(query, prior_messages)
    if svc:
        return svc
    from eda_mcp_client.web.services_overview import SERVICES_OVERVIEW_VIEW

    if len(fields) >= 2:
        return PrefetchPlan(tool_calls=[{
            "id": "auto-services-overview-combine",
            "name": "query_eda_view",
            "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": {}},
        }])
    svc = plan_services_combine_from_context(query, prior_messages)
    if svc:
        return svc
    plans = compose_service_field_plans(q, fields, parse_query_filters(q))
    if not plans:
        return None
    return PrefetchPlan(tool_calls=[
        {
            "id": f"auto-view-{p.view.key}",
            "name": "query_eda_view",
            "arguments": {"view": p.view.key, "filters": p.filters.to_dict()},
        }
        for p in plans
    ])



def plan_service_detail(query: str, prior_messages: list[dict] | None = None) -> PrefetchPlan | None:
    """EVPN route types, overlay/underlay, advertised prefixes for services."""
    from eda_mcp_client.web.service_detail import plan_service_detail_tool_call

    call = plan_service_detail_tool_call(query)
    if not call:
        return None
    reason = call.pop("_reason", "")
    plan = PrefetchPlan(tool_calls=[call])
    if reason:
        plan.suggestions = []
    return plan


def plan_eql_registry_query(query: str) -> PrefetchPlan | None:
    """Resolve via EQL path registry when no dedicated view planner matched."""
    from eda_mcp_client.web.eql_path_registry import registry_tool_plan

    call = registry_tool_plan(query)
    if not call:
        return None
    reason = call.pop("_reason", "")
    plan = PrefetchPlan(tool_calls=[call])
    if reason:
        plan.suggestions = []  # noqa: reserved for future disambiguation
    return plan




def plan_interconnects_overview(query: str, prior_messages: list[dict] | None = None) -> PrefetchPlan | None:
    from eda_mcp_client.web.interconnects_overview import (
        INTERCONNECTS_OVERVIEW_VIEW,
        is_interconnects_overview_query,
        parse_interconnects_overview_filters,
    )

    q = query or ""
    if not is_interconnects_overview_query(q):
        return None
    filters = parse_interconnects_overview_filters(q)
    return PrefetchPlan(tool_calls=[{
        "id": "auto-interconnects-overview",
        "name": "query_eda_view",
        "arguments": {"view": INTERCONNECTS_OVERVIEW_VIEW, "filters": filters.to_dict()},
        "_reason": "Interconnects overview (RouterInterconnect / BridgeDomainInterconnect)",
    }])


def plan_fabrics_overview(query: str, prior_messages: list[dict] | None = None) -> PrefetchPlan | None:
    from eda_mcp_client.web.fabric_detail import (
        is_fabrics_overview_query,
        parse_fabrics_overview_filters,
        plan_fabric_followup_from_context,
    )
    from eda_mcp_client.web.fabrics_overview import FABRICS_OVERVIEW_VIEW

    q = query or ""
    if is_fabrics_overview_query(q):
        filters = parse_fabrics_overview_filters(q)
        return PrefetchPlan(tool_calls=[{
            "id": "auto-fabrics-overview",
            "name": "query_eda_view",
            "arguments": {"view": FABRICS_OVERVIEW_VIEW, "filters": filters.to_dict()},
        }])
    ctx = plan_fabric_followup_from_context(q, prior_messages)
    if ctx:
        return ctx
    return None


def plan_services_overview(query: str, prior_messages: list[dict] | None = None) -> PrefetchPlan | None:
    """Route show services / filtered follow-ups to the unified overview table."""
    from eda_mcp_client.web.services_overview import (
        SERVICES_OVERVIEW_VIEW,
        is_services_overview_query,
        parse_services_overview_filters,
        services_context_in_conversation,
    )

    q = query or ""
    if _is_resource_list_for_node(q):
        return None
    if is_services_overview_query(q):
        filters = parse_services_overview_filters(q)
        return PrefetchPlan(tool_calls=[{
            "id": "auto-services-overview",
            "name": "query_eda_view",
            "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": filters.to_dict()},
        }])

    if not prior_messages or not services_context_in_conversation(prior_messages):
        return None

    filters = parse_services_overview_filters(q)
    if not filters.to_dict():
        return None
    return PrefetchPlan(tool_calls=[{
        "id": "auto-services-overview-filter",
        "name": "query_eda_view",
        "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": filters.to_dict()},
    }])


def plan_services_combine_from_context(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    """After EVI/VNI split tables, offer one consolidated services overview instead."""
    from eda_mcp_client.web.services_overview import SERVICES_OVERVIEW_VIEW, services_context_in_conversation
    from eda_mcp_client.web.eql_compose import fields_from_conversation

    q = query or ""
    if not _COMBINE_HINTS.search(q):
        return None
    if services_context_in_conversation(prior_messages):
        return None
    fields = fields_from_conversation(prior_messages)
    if len(fields) < 2:
        return None
    blob = _conversation_blob(prior_messages).lower()
    if not any(t in blob for t in ("vnet", "virtual network", "virtualnetwork", "service")):
        return None
    return PrefetchPlan(tool_calls=[{
        "id": "auto-services-overview-combine",
        "name": "query_eda_view",
        "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": {}},
    }])




def plan_service_operational_followup(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    from eda_mcp_client.web.service_operational import plan_service_operational_followup as _plan
    return _plan(query, prior_messages)


def plan_service_field_followup(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    """Follow-up: evi/vni/one-table after services or router/vnet context."""
    from eda_mcp_client.web.services_overview import (
        SERVICES_OVERVIEW_VIEW,
        is_services_overview_query,
        parse_services_overview_filters,
        services_context_in_conversation,
    )
    from eda_mcp_client.web.eql_compose import parse_requested_fields

    q = (query or "").strip()
    if not q:
        return None
    if is_services_overview_query(q):
        return None
    fields = parse_requested_fields(q)
    has_fields = bool(fields) or _is_field_query(q)
    if not has_fields:
        return None
    if not services_context_in_conversation(prior_messages):
        blob = _conversation_blob(prior_messages).lower()
        if not any(t in blob for t in ("router", "vnet", "virtual network", "service", "bridge domain")):
            return None
    filters = parse_services_overview_filters(q)
    if len(fields) >= 2 or _COMBINE_HINTS.search(q):
        return PrefetchPlan(tool_calls=[{
            "id": "auto-services-overview-fields",
            "name": "query_eda_view",
            "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": filters.to_dict()},
        }])
    if fields == ["evi"] or fields == ["vni"]:
        return PrefetchPlan(tool_calls=[{
            "id": "auto-services-overview-fields",
            "name": "query_eda_view",
            "arguments": {"view": SERVICES_OVERVIEW_VIEW, "filters": filters.to_dict()},
        }])
    return None




def plan_list_with_context(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    """Follow-up: show interfaces ? for leaf-1 (reuse prior CR list type)."""
    from eda_mcp_client.web.resource_context import (
        is_node_only_followup,
        is_show_instance_followup,
        list_cr_from_conversation,
        node_from_followup,
        show_instance_from_followup,
    )

    from eda_mcp_client.web.workflow_executor import is_workflow_undo_query

    q = (query or "").strip()
    if is_workflow_undo_query(q):
        return None
    cr = list_cr_from_conversation(prior_messages)
    if not cr:
        return None

    if cr.key == "toponode":
        if not is_node_only_followup(q):
            return None
        name = node_from_followup(q)
        if not name:
            return None
        return PrefetchPlan(tool_calls=[{
            "id": f"auto-{cr.key}-name",
            "name": "list_eda_resources",
            "arguments": {"resource_type": cr.key, "name": name},
        }])

    if is_show_instance_followup(q):
        instance = show_instance_from_followup(q)
        if instance:
            from eda_mcp_client.web.resource_context import name_in_prior_context

            alias_set = {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
            if instance.lower() in alias_set or name_in_prior_context(instance, prior_messages):
                return None
            if cr.key == "toponode":
                return None
            return PrefetchPlan(tool_calls=[{
                "id": f"auto-{cr.key}-node",
                "name": "list_eda_resources",
                "arguments": {"resource_type": cr.key, "node": instance},
            }])

    if not is_node_only_followup(q):
        return None
    node = node_from_followup(q)
    if not node:
        return None
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-{cr.key}-node",
        "name": "list_eda_resources",
        "arguments": {"resource_type": cr.key, "node": node},
    }])


def plan_cr_detail_from_context(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    from eda_mcp_client.web.cr_detail import plan_cr_detail_from_context as _plan
    return _plan(query, prior_messages)


def plan_detail_with_context(query: str, prior_messages: list[dict] | None) -> PrefetchPlan | None:
    """Resolve detail follow-ups using prior list context (fabrics -> pod-1)."""
    from eda_mcp_client.web.workflow_executor import (
        find_applied_workflow_from_messages,
        find_pending_workflow_from_messages,
        is_workflow_confirm_query,
        is_workflow_undo_query,
    )

    qstrip = (query or "").strip()
    if is_workflow_confirm_query(qstrip) and find_pending_workflow_from_messages(prior_messages or []):
        return None
    from eda_mcp_client.web.workflow_executor import parse_transaction_undo_command

    if parse_transaction_undo_command(qstrip):
        return None
    if is_workflow_undo_query(qstrip) and find_applied_workflow_from_messages(prior_messages or []):
        return None
    if _is_field_query(query):
        return None
    plan = plan_detail_query(query)
    if plan:
        for tc in plan.tool_calls:
            if tc.get("name") == "get_eda_cr":
                args = tc.get("arguments") or {}
                if args.get("name"):
                    args["name"] = _canonical_name_from_prior(str(args["name"]), prior_messages)
        return plan
    q = query or ""
    if not _looks_like_detail_followup(q):
        return None
    name = _extract_detail_name(q)
    stripped = q.strip()
    if not name and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{1,62}", stripped):
        name = stripped
    if not name:
        return None
    in_prior = _name_in_prior_names(name, prior_messages)
    cr = _cr_from_assistant_context(prior_messages)
    if not cr and not in_prior:
        cr = _match_cr_token(q)
    if not cr:
        return None
    alias_set = {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
    if name.lower() in alias_set:
        return None
    name = _canonical_name_from_prior(name, prior_messages)
    return PrefetchPlan(tool_calls=[{
        "id": f"auto-get-{cr.key}-{name}",
        "name": "get_eda_cr",
        "arguments": {"resource_type": cr.key, "name": name},
    }])





WORKFLOW_WRITE_TOOLS = frozenset({
    "trans-post-transaction",
    "start_workflow",
    "run_eda_workflow_definition",
    "run_eda_prompt",
    "create_vnet_template",
    "rotate-node-certificate",
    "get-custom-resource-schema",
})

_TRANSACTION_VALIDATION_MARKERS = (
    "trans-post-transaction requires",
    "crs must be a non-empty array",
    "missing:",
)


def is_transaction_validation_error(error: str | BaseException) -> bool:
    """True when trans-post-transaction failed argument validation (not MCP/cluster errors)."""
    text = error if isinstance(error, str) else str(error)
    low = text.lower()
    return any(m in low for m in _TRANSACTION_VALIDATION_MARKERS) or (
        "trans-post-transaction" in low and "requires" in low and "crs" in low
    )


def is_intentional_workflow_query(query: str, prior_messages: list[dict] | None = None) -> bool:
    """True when the user explicitly asked for a workflow write/dry-run/confirm path."""
    from eda_mcp_client.web.prompt_tools import (
        normalize_run_query,
        plan_prompt_prefetch,
        plan_vnet_template_prefetch,
    )
    from eda_mcp_client.web.workflow_executor import (
        find_pending_workflow_from_messages,
        is_workflow_confirm_query,
        is_workflow_undo_query,
        parse_transaction_undo_command,
    )

    qn = normalize_run_query((query or "").strip())
    if not qn:
        return False
    if (
        is_workflow_undo_query(qn)
        or parse_transaction_undo_command(qn)
        or plan_prompt_prefetch(qn)
        or plan_vnet_template_prefetch(qn)
    ):
        return True
    prior = prior_messages or []
    pending = find_pending_workflow_from_messages(prior) if prior else None
    if pending and is_workflow_confirm_query(qn):
        return True
    return False


def is_non_eda_query(query: str) -> bool:
    """True when the query has no EDA operation signals (no regex whack-a-mole)."""
    return not is_eda_query(query)


def should_route_general_chat(
    query: str,
    prior_messages: list[dict] | None,
    prefetch_calls: list[dict],
    *,
    workflow_agent: bool = False,
) -> bool:
    """Default to general LLM chat when nothing deterministic matched."""
    if workflow_agent:
        return False
    if is_intentional_workflow_query(query, prior_messages):
        return False
    if prefetch_calls:
        return False
    # Contextual EDA follow-ups (show interfaces → for leaf-1) need prior messages.
    if is_eda_query(query, prior_messages):
        return False
    if not is_eda_query(query, None):
        return True
    return False


_EDA_KEYWORD_RE = re.compile(
    r"\b(?:eda|fabric|fabrics|vnet|vnets|virtualnetwork|virtual\s+network|toponode|topolink|"
    r"workflow|namespace|eql|bridgedomain|router|interface|interfaces|isl|alarm|deviation|"
    r"mac|mactable|fdb|address-table|routing|routes?|bridge-table|network-instance|"
    r"deploy-fabric|create-fabric|mcp\s+prompt|workflowdefinition|transaction|txn|bgp|evpn|sros|timos|dc-gw|ip-prefix|ip\\s+prefix)\\b",
    re.I,
)



_AFFIRMATIVE_REPLY_RE = re.compile(
    r"^(yes|yeah|yep|sure|ok|okay|please|please do|go ahead|do it|search)$",
    re.I,
)

_WEB_SEARCH_OFFER_RE = re.compile(
    r"(web\s*search|search the web|look\s+it\s+up|search for|latest updates|sports news)",
    re.I,
)


_IMMEDIATE_WEB_SEARCH_RE = re.compile(
    r"\b(?:today|tonight|yesterday|this week|this month|right now|latest|current|recent|"
    r"news|headlines|breaking|score|scores|weather|forecast|temperature|"
    r"who won|who is winning|who's winning|live score|results|standings|"
    r"quarter.?finals?|semi.?finals?|world.?cup|election|stock price|share price|"
    r"release date|what happened)\b",
    re.I,
)


def plan_immediate_web_search(query: str) -> str | None:
    """Heuristic: queries that almost always need live web data (skip an LLM planning round)."""
    q = (query or "").strip()
    if len(q) < 6:
        return None
    if _IMMEDIATE_WEB_SEARCH_RE.search(q):
        return q
    return None


def _last_assistant_message(prior_messages: list[dict] | None) -> str:
    if not prior_messages:
        return ""
    for msg in reversed(prior_messages):
        if (msg.get("role") or "").lower() == "assistant":
            return str(msg.get("content") or "")
    return ""


def _prior_user_question(prior_messages: list[dict] | None) -> str:
    """Most recent user message before the latest reply (skip short affirmatives)."""
    if not prior_messages:
        return ""
    users = [
        str(m.get("content") or "").strip()
        for m in prior_messages
        if (m.get("role") or "").lower() == "user"
    ]
    if len(users) >= 2:
        return users[-2]
    return users[-1] if users else ""


def is_affirmative_web_search_followup(
    query: str,
    prior_messages: list[dict] | None = None,
) -> bool:
    qn = (query or "").strip()
    if not _AFFIRMATIVE_REPLY_RE.match(qn):
        return False
    assistant = _last_assistant_message(prior_messages)
    if not assistant:
        return False
    return bool(_WEB_SEARCH_OFFER_RE.search(assistant))


def plan_web_search_followup(
    query: str,
    prior_messages: list[dict] | None = None,
) -> dict[str, str] | None:
    if not is_affirmative_web_search_followup(query, prior_messages):
        return None
    topic = _prior_user_question(prior_messages) or query
    return {"query": topic}


def is_eda_query(query: str, prior_messages: list[dict] | None = None) -> bool:
    """True when the query should use EDA tools, prefetch, or workflow paths."""
    q = (query or "").strip()
    if not q:
        return False
    from eda_mcp_client.web.prompt_tools import (
        normalize_run_query,
        plan_prompt_prefetch,
        plan_vnet_template_prefetch,
        plan_workflow_catalog_prefetch,
    )
    from eda_mcp_client.web.knowledge_router import is_knowledge_query
    from eda_mcp_client.web.tool_router import is_workflow_runs_query
    from eda_mcp_client.web.workflow_executor import (
        is_workflow_confirm_query,
        is_workflow_undo_query,
        parse_transaction_undo_command,
    )

    qn = normalize_run_query(q)
    if is_affirmative_web_search_followup(qn, prior_messages):
        return False
    from eda_mcp_client.web.workflow_executor import find_pending_workflow_from_messages as _fpw
    pending = _fpw(prior_messages) if prior_messages else None
    if (
        (pending and is_workflow_confirm_query(qn))
        or is_workflow_undo_query(qn)
        or parse_transaction_undo_command(qn)
        or plan_prompt_prefetch(qn)
        or plan_vnet_template_prefetch(qn)
        or plan_workflow_catalog_prefetch(qn)
        or is_knowledge_query(qn)
        or is_workflow_runs_query(qn)
    ):
        return True

    from eda_mcp_client.web.service_detail import (
        is_service_routes_query,
        plan_service_detail_tool_call,
    )

    if plan_list_query(qn) or plan_detail_query(qn):
        return True
    if is_service_routes_query(qn) or plan_service_detail_tool_call(qn):
        return True
    if (
        plan_services_overview(qn, prior_messages)
        or plan_fabrics_overview(qn, prior_messages)
        or plan_interconnects_overview(qn, prior_messages)
        or plan_allocation_followup_from_context(qn, prior_messages)
        or plan_oper_state_followup_from_context(qn, prior_messages)
        or plan_detail_with_context(qn, prior_messages)
        or plan_combine_from_context(qn, prior_messages)
        or plan_list_with_context(qn, prior_messages)
        or plan_cr_detail_from_context(qn, prior_messages)
    ):
        return True

    ql = qn.lower()
    if ql.startswith(".namespace"):
        return True
    from eda_mcp_client.web.cli_eql_mapper import is_cli_to_eql_query

    if is_cli_to_eql_query(qn):
        return True
    if "transaction" in ql and any(w in ql for w in ("list", "show", "recent", "failed", "all")):
        return True
    if _EDA_KEYWORD_RE.search(ql):
        return True
    if re.search(r"\b(?:list|show|get|run|create|deploy|start)\s+\w", ql):
        if match_cr_from_query(qn) or _match_cr_token(qn):
            return True
    return False


def needs_workflow_write_tools(query: str, prior_messages: list[dict] | None = None) -> bool:
    """True when workflow write tools (trans-post-transaction, etc.) may be invoked."""
    return is_intentional_workflow_query(query, prior_messages)




def _prefetch_plan_to_calls(plan: PrefetchPlan, query: str) -> list[dict[str, Any]]:
    """Convert a planner result to chat prefetch tool calls (including suggestion chips)."""
    if plan.tool_calls:
        calls = [dict(c) for c in plan.tool_calls]
        for tc in calls:
            if plan.reason and not tc.get("_reason"):
                tc["_reason"] = plan.reason
        return calls
    if plan.suggestions:
        return [{
            "id": "suggestions",
            "name": "_suggestions",
            "arguments": {
                "suggestions": [
                    {
                        "resource_type": s.resource_type,
                        "label": s.label,
                        "hint": s.hint,
                        "command": s.command,
                    }
                    for s in plan.suggestions
                ],
                "query": query,
                "preamble": plan.reason or "Your query needs a more specific choice:",
            },
        }]
    return []


def resolve_prefetch_calls(query: str, prior_messages: list[dict] | None) -> list[dict]:
    """Run context-aware planners; always return a list of tool call dicts."""
    from eda_mcp_client.web.cli_eql_mapper import plan_cli_to_eql
    from eda_mcp_client.web.prompt_tools import normalize_run_query, plan_prompt_prefetch
    from eda_mcp_client.web.workflow_executor import (
        find_pending_workflow_from_messages,
        is_workflow_confirm_query,
        is_workflow_undo_query,
        parse_transaction_undo_command,
    )

    query = normalize_run_query(query)
    q_stripped = (query or "").strip()
    if parse_transaction_undo_command(q_stripped):
        return []
    if is_workflow_undo_query(q_stripped):
        return []
    # A bare "confirm" answering a pending workflow is an answer, not a lookup.
    if is_workflow_confirm_query(query) and find_pending_workflow_from_messages(
        prior_messages or []
    ):
        return []
    # CLI → EQL conversion is deterministic and must win over generic "show …" planners.
    cli_calls = plan_cli_to_eql(query)
    if cli_calls:
        return cli_calls
    prompt_calls = plan_prompt_prefetch(query)
    if prompt_calls:
        return prompt_calls
    # Core show/list (interfaces, nodes, links) must win over contextual node scoping
    # from a prior list (e.g. show interfaces after show defaultbgppeer).
    list_plan = plan_list_query(query)
    if list_plan and list_plan.tool_calls:
        calls = _prefetch_plan_to_calls(list_plan, query)
        if calls:
            return calls
    for planner in (
        lambda: plan_service_detail(query, prior_messages),
        lambda: plan_service_operational_followup(query, prior_messages),
        lambda: plan_interconnects_overview(query, prior_messages),
        lambda: plan_services_overview(query, prior_messages),
        lambda: plan_service_field_followup(query, prior_messages),
        lambda: plan_allocation_followup_from_context(query, prior_messages),
        lambda: plan_oper_state_followup_from_context(query, prior_messages),
        lambda: plan_combine_from_context(query, prior_messages),
        lambda: plan_cr_detail_from_context(query, prior_messages),
        lambda: plan_list_with_context(query, prior_messages),
        lambda: plan_detail_with_context(query, prior_messages),
    ):
        plan = planner()
        if plan:
            calls = _prefetch_plan_to_calls(plan, query)
            if calls:
                return calls
    from eda_mcp_client.web.tool_router import auto_tool_calls_for_query
    tool_calls = auto_tool_calls_for_query(query)
    if tool_calls:
        return tool_calls
    from eda_mcp_client.web.knowledge_router import auto_knowledge_tool_calls
    return auto_knowledge_tool_calls(query)





_GET_VERB_RE = re.compile(r"^\s*get\s+(.+)$", re.I)


def _looks_like_instance_name(token: str) -> bool:
    t = (token or "").strip()
    if not t or " " in t:
        return False
    if _is_cr_type_name(t):
        return False
    if re.search(r"[-_.]\d", t):
        return True
    if re.search(r"\d", t) and re.search(r"[-_]", t):
        return True
    if re.match(r"^[a-z][a-z0-9]*-[a-z0-9][a-z0-9_-]*$", t, re.I):
        return True
    return False


def _list_command_suggestions(cr: "CRDefinition") -> list[Suggestion]:
    """User-facing command alternatives for a matched CR type."""
    plural = cr.aliases[0] if cr.aliases else cr.key
    if not plural.endswith("s"):
        plural = f"{plural}s"
    short_candidates = [a for a in cr.aliases if " " not in a]
    short = next((a for a in short_candidates if a.endswith("s")), None)
    if not short:
        short = next((a for a in short_candidates if len(a) <= 8), None)
    if not short:
        short = short_candidates[0] if short_candidates else plural
    if not short.endswith("s"):
        short_plural = f"{short}s"
    else:
        short_plural = short
    cmds = [
        Suggestion(cr.key, cr.label, short_plural, command=f"show {short_plural}"),
        Suggestion(cr.key, cr.label, short_plural, command=f"list {short_plural}"),
    ]
    if any(" " in a for a in cr.aliases):
        long_alias = next((a for a in cr.aliases if " " in a), None)
        if long_alias:
            cmds.append(Suggestion(cr.key, cr.label, long_alias, command=f"show {long_alias}"))
    return cmds


def _match_cr_from_remainder(remainder: str) -> "CRDefinition | None":
    norm = _strip_list_all_prefix(_normalize_list_remainder(remainder))
    if not norm:
        return None
    cr = resolve_cr(norm)
    if cr:
        return cr
    return match_cr_from_query(f"show {norm}")


def _plan_get_query(query: str) -> PrefetchPlan | None:
    """Handle 'get <resource>' patterns: auto-route list or suggest alternatives."""
    m = _GET_VERB_RE.match((query or "").strip())
    if not m:
        return None
    remainder = _strip_list_all_prefix(_normalize_list_remainder(m.group(1)))
    if not remainder or _looks_like_instance_name(remainder):
        return None
    cr = _match_cr_from_remainder(remainder)
    if not cr:
        return None
    suggestions = _list_command_suggestions(cr)
    raw = (query or "").strip().lower()
    ambiguous_get = bool(_POSSESSIVE_SUFFIX_RE.search(m.group(1).strip().lower())) or raw.startswith("get ")
    return PrefetchPlan(
        tool_calls=[{
            "id": f"auto-{cr.key}",
            "name": "list_eda_resources",
            "arguments": {"resource_type": cr.key},
        }],
        suggestions=suggestions if ambiguous_get else [],
        ambiguous=bool(suggestions),
    )


def _with_get_suggestions(query: str, plan: "PrefetchPlan") -> "PrefetchPlan":
    """A "get <resource>" query still offers show/list alternatives.

    The registry planner can answer these before the CR branch runs, so the
    suggestions are attached here rather than at a single planner.
    """
    if plan.suggestions or not re.match(r"^\s*get\b", query, re.I):
        return plan
    calls = plan.tool_calls or []
    if len(calls) != 1 or calls[0].get("name") != "list_eda_resources":
        return plan
    key = (calls[0].get("arguments") or {}).get("resource_type")
    cr = CR_BY_KEY.get(key) if key else None
    if cr:
        plan.suggestions = _list_command_suggestions(cr)
    return plan


def plan_list_query(query: str) -> PrefetchPlan | None:
    """
    Resolve a list/show query to tool call(s) or suggestions.
    Returns None if this is not a list-style query.
    """
    if not query or not _is_list_query(query):
        return None
    q = query.lower()

    svc_plan = plan_services_overview(query)
    if svc_plan:
        return svc_plan

    fab_plan = plan_fabrics_overview(query)
    if fab_plan:
        return fab_plan

    # "details of vnet-1" is a detail query, not a list-all
    if _DETAIL_HINTS.search(query) and _extract_detail_name(query):
        from eda_mcp_client.web.services_overview import is_services_overview_query
        if not is_services_overview_query(query):
            return None

    qualified_early = _match_qualified_interface(q)
    if qualified_early and qualified_early in CR_BY_KEY:
        return PrefetchPlan(tool_calls=[{
            "id": f"auto-{qualified_early}",
            "name": "list_eda_resources",
            "arguments": _list_resource_args(query, qualified_early),
        }])

    cr_early = match_cr_from_query(query)
    if cr_early:
        plan = PrefetchPlan(tool_calls=[{
            "id": f"auto-{cr_early.key}",
            "name": "list_eda_resources",
            "arguments": _list_resource_args(query, cr_early.key),
        }])
        if re.match(r"^\s*get\b", query, re.I):
            plan.suggestions = _list_command_suggestions(cr_early)
        return plan

    reg_plan = plan_eql_registry_query(query)
    if reg_plan:
        return _with_get_suggestions(query, reg_plan)

    eql_plans = match_eql_plans_from_query(query)
    if eql_plans:
        return PrefetchPlan(tool_calls=[
            {
                "id": f"auto-view-{p.view.key}",
                "name": "query_eda_view",
                "arguments": {"view": p.view.key, "filters": p.filters.to_dict()},
            }
            for p in eql_plans
        ])

    if "bgp" in q and re.search(r"\b(?:session|sessions)\b", q) and not re.search(
        r"\b(?:config|configuration|cr|resource)\b", q
    ):
        return PrefetchPlan(tool_calls=[
            {
                "id": f"auto-view-{view_key}",
                "name": "query_eda_view",
                "arguments": {"view": view_key, "filters": parse_query_filters(query).to_dict()},
            }
            for view_key in _bgp_session_state_views()
        ])

    qualified = _match_qualified_interface(q)
    if qualified and qualified in CR_BY_KEY:
        return PrefetchPlan(tool_calls=[{
            "id": f"auto-{qualified}",
            "name": "list_eda_resources",
            "arguments": _list_resource_args(query, qualified),
        }])

    # MPLS/LDP mentioned without "interface" — suggest rather than generic list
    if (_has_token(q, "mpls") or _has_ldp(q)) and not _has_interface(q):
        return PrefetchPlan(suggestions=_mpls_suggestions(), ambiguous=True)

    # Generic "interfaces" with no qualifier already handled by catalog; if interface token but ambiguous qualifiers
    if _has_interface(q) and any(w in q for w in ("mpls", "ldp", "ospf", "routing")):
        return PrefetchPlan(suggestions=_interface_suggestions(q), ambiguous=True)

    get_plan = _plan_get_query(query)
    if get_plan:
        return get_plan

    return None


def apply_qualified_interface_to_catalog_match(query: str, cr_key: str | None) -> str | None:
    """Override catalog match when protocol keywords imply a specific interface CR."""
    qualified = _match_qualified_interface(query.lower())
    if qualified:
        return qualified
    return cr_key
