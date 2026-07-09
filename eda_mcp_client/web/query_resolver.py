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


def _is_list_all_query(query: str) -> bool:
    """True for show/list/get all <resource> style queries."""
    return bool(re.search(
        r"\b(?:list|show|display|get|fetch)\s+(?:all|every)\s+\S",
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
    m = re.search(r"\b(?:list|show|display|get|fetch|all|every)\s+(.+)$", (query or "").strip(), re.I)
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
    alias_set = {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
    if remainder in alias_set:
        return True
    if remainder.endswith("s") and remainder[:-1] in alias_set:
        return True
    for alias in sorted(cr.aliases, key=len, reverse=True):
        if remainder == alias.lower() or remainder.startswith(alias.lower() + " "):
            return True
    return False

def _extract_detail_name(query: str) -> str | None:
    """Pull instance name from detail-style phrasing."""
    skip = {"detail", "details", "for", "show", "the", "a", "an", "me", "all", "every"}
    for pat in _DETAIL_NAME_PATTERNS:
        m = pat.search(query or "")
        if m:
            name = m.group(1)
            if name.lower() not in skip:
                return name
    filters = parse_query_filters(query)
    return filters.name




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
        return stripped
    return None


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
    # EQL field views take precedence
    if match_eql_plans_from_query(query):
        return None
    cr = _match_cr_token(query)
    if not cr:
        return None
    name = _extract_resource_name(query, cr)
    if not name:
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
    r"\b(combine|merge|join|together|both|single table|one table|put together)\b",
    re.I,
)


def _fields_from_conversation(messages: list[dict] | None) -> list[str]:
    """Collect composable field keys mentioned in recent chat."""
    text = " ".join((m.get("content") or "") for m in (messages or []))
    order = ("evi", "vni")
    found: list[str] = []
    for f in order:
        if re.search(rf"\b{re.escape(f)}\b", text, re.I):
            found.append(f)
    return found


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
    # No direct EDA intent in the query itself — general chat even if prior context misfired
    if not is_eda_query(query, None):
        return True
    if prefetch_calls:
        return False
    return not is_eda_query(query, prior_messages)


_EDA_KEYWORD_RE = re.compile(
    r"\b(?:eda|fabric|fabrics|vnet|vnets|virtualnetwork|virtual\s+network|toponode|topolink|"
    r"workflow|namespace|eql|bridgedomain|router|interface|interfaces|isl|alarm|deviation|"
    r"deploy-fabric|create-fabric|mcp\s+prompt|workflowdefinition|transaction|txn)\b",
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

    if plan_list_query(qn) or plan_detail_query(qn):
        return True
    if plan_detail_with_context(qn, prior_messages) or plan_combine_from_context(qn, prior_messages):
        return True

    ql = qn.lower()
    if ql.startswith(".namespace"):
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


def resolve_prefetch_calls(query: str, prior_messages: list[dict] | None) -> list[dict]:
    """Run context-aware planners; always return a list of tool call dicts."""
    from eda_mcp_client.web.prompt_tools import normalize_run_query, plan_prompt_prefetch
    from eda_mcp_client.web.workflow_executor import parse_transaction_undo_command

    query = normalize_run_query(query)
    if parse_transaction_undo_command((query or "").strip()):
        return []
    prompt_calls = plan_prompt_prefetch(query)
    if prompt_calls:
        return prompt_calls
    from eda_mcp_client.web.knowledge_router import auto_knowledge_tool_calls
    knowledge_calls = auto_knowledge_tool_calls(query)
    if knowledge_calls:
        return knowledge_calls
    for planner in (
        lambda: plan_combine_from_context(query, prior_messages),
        lambda: plan_detail_with_context(query, prior_messages),
    ):
        plan = planner()
        if plan and plan.tool_calls:
            return plan.tool_calls
    from eda_mcp_client.web.tool_router import auto_tool_calls_for_query
    return auto_tool_calls_for_query(query)





_GET_VERB_RE = re.compile(r"^\s*get\s+(.+)$", re.I)


def _looks_like_instance_name(token: str) -> bool:
    t = (token or "").strip()
    if not t or " " in t:
        return False
    if re.search(r"[-_.]\d", t):
        return True
    if re.search(r"\d", t) and re.search(r"[-_]", t):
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


def plan_list_query(query: str) -> PrefetchPlan | None:
    """
    Resolve a list/show query to tool call(s) or suggestions.
    Returns None if this is not a list-style query.
    """
    if not query or not _is_list_query(query):
        return None
    # "details of vnet-1" is a detail query, not a list-all
    if _DETAIL_HINTS.search(query) and _extract_detail_name(query):
        return None
    q = query.lower()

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

    qualified = _match_qualified_interface(q)
    if qualified and qualified in CR_BY_KEY:
        return PrefetchPlan(tool_calls=[{
            "id": f"auto-{qualified}",
            "name": "list_eda_resources",
            "arguments": {"resource_type": qualified},
        }])

    # MPLS/LDP mentioned without "interface" — suggest rather than generic list
    if (_has_token(q, "mpls") or _has_ldp(q)) and not _has_interface(q):
        return PrefetchPlan(suggestions=_mpls_suggestions(), ambiguous=True)

    cr = match_cr_from_query(query)
    if cr:
        plan = PrefetchPlan(tool_calls=[{
            "id": f"auto-{cr.key}",
            "name": "list_eda_resources",
            "arguments": {"resource_type": cr.key},
        }])
        if re.match(r"^\s*get\b", query, re.I):
            plan.suggestions = _list_command_suggestions(cr)
        return plan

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
