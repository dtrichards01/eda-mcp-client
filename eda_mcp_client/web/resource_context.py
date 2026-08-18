"""Generic CR list context for multi-turn detail follow-ups."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eda_mcp_client.web.cr_catalog import CRDefinition

_NAMES_LINE = re.compile(r"Names:\s*(.+)", re.I)
_NAMES_ALL_LINE = re.compile(r"Names \(all\):\s*(.+)", re.I)
_BOLD_TITLE = re.compile(r"\*\*([^*]+)\*\*")
_LIST_ROW = re.compile(r"^\s*[-|]\s*\*?\*?([a-zA-Z][a-zA-Z0-9_.-]+)", re.M)
_INSTANCE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.-]{1,62}$")
_SKIP = frozenset({"detail", "details", "for", "show", "the", "a", "an", "me", "all", "every", "of", "get", "revert", "undo", "restore", "rollback", "confirm"})


def names_from_assistant_content(content: str) -> list[str]:
    names: list[str] = []
    m_all = _NAMES_ALL_LINE.search(content or "")
    if m_all:
        for part in m_all.group(1).replace("…", "").split(","):
            n = part.strip().strip("`")
            if n and _INSTANCE.match(n):
                names.append(n)
    if names:
        return names
    m = _NAMES_LINE.search(content or "")
    if m:
        for part in m.group(1).replace("…", "").split(","):
            n = part.strip().strip("`")
            if n and _INSTANCE.match(n):
                names.append(n)
    if names:
        return names
    for m in _LIST_ROW.finditer(content or ""):
        n = m.group(1)
        if n.lower() not in {"namespace", "name", "health", "fabric", "components"}:
            names.append(n)
    return names


_SKIP_TITLE_PREFIXES = frozenset({"why", "query failed", "prefetch"})


def _normalize_title_for_cr(title: str) -> str:
    title = title.strip()
    title = re.sub(r"\(s\)$", "", title, flags=re.I).strip()
    if title.endswith("s") and not title.endswith("ss"):
        title = title[:-1]
    return title


def cr_from_assistant_title(content: str):
    from eda_mcp_client.web.cr_catalog import resolve_cr

    for m in _BOLD_TITLE.finditer(content or ""):
        raw = m.group(1).strip().rstrip(":")
        low = raw.lower()
        if low in _SKIP_TITLE_PREFIXES or low.startswith("why"):
            continue
        title = _normalize_title_for_cr(raw)
        cr = resolve_cr(title) or resolve_cr(title.lower())
        if cr:
            return cr
    return None



_NODE_ONLY_FOLLOWUP_RE = re.compile(
    r"^\s*(?:show(?:\s+me)?\s+)?(?:for|on)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\s*\.?\s*$",
    re.I,
)


def is_node_only_followup(query: str) -> bool:
    """Bare node scoping after a list: for leaf-1 / show me for leaf-1 / on leaf-1."""
    q = (query or "").strip()
    if not q:
        return False
    m = _NODE_ONLY_FOLLOWUP_RE.match(q)
    if not m:
        return False
    cand = m.group(1)
    from eda_mcp_client.web.eql_filters import _is_resource_name_token

    return not _is_resource_name_token(cand)


def node_from_followup(query: str) -> str | None:
    q = (query or "").strip()
    m = _NODE_ONLY_FOLLOWUP_RE.match(q)
    if not m:
        return None
    return m.group(1)



_SHOW_INSTANCE_FOLLOWUP_RE = re.compile(
    r"^\s*(?:show(?:\s+me)?\s+)?([a-zA-Z][a-zA-Z0-9_.-]+)\s*\.?\s*$",
    re.I,
)


def is_show_instance_followup(query: str) -> bool:
    """Bare instance scoping after a list: show leaf-1 (not for/on node syntax)."""
    q = (query or "").strip()
    if not q or is_node_only_followup(q):
        return False
    m = _SHOW_INSTANCE_FOLLOWUP_RE.match(q)
    if not m:
        return False
    cand = m.group(1)
    if cand.lower() in _SKIP:
        return False
    from eda_mcp_client.web.query_resolver import _is_cr_type_name

    if _is_cr_type_name(cand):
        return False
    return bool(_INSTANCE.match(cand))


def show_instance_from_followup(query: str) -> str | None:
    q = (query or "").strip()
    m = _SHOW_INSTANCE_FOLLOWUP_RE.match(q)
    if not m:
        return None
    return m.group(1)



def list_cr_from_conversation(messages: list[dict] | None):
    """Most recent CR list type from assistant markdown title (**Interface(s)** …)."""
    for msg in reversed(messages or []):
        if msg.get("role") != "assistant":
            continue
        cr = cr_from_assistant_title(msg.get("content") or "")
        if cr:
            return cr
    return None

def cr_context_in_conversation(messages: list[dict] | None, cr_key: str | None = None) -> bool:
    for msg in reversed(messages or []):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content") or ""
        cr = cr_from_assistant_title(content)
        if cr and (cr_key is None or cr.key == cr_key):
            return True
        low = content.lower()
        if cr_key is None and ("fabrics overview" in low or "services overview" in low):
            return True
    return False


def active_cr_from_conversation(messages: list[dict] | None):
    for msg in reversed(messages or []):
        if msg.get("role") != "assistant":
            continue
        cr = cr_from_assistant_title(msg.get("content") or "")
        if cr:
            return cr
    return None


def name_in_prior_context(name: str, messages: list[dict] | None) -> bool:
    target = (name or "").strip().lower()
    if not target:
        return False
    for msg in reversed(messages or []):
        if msg.get("role") != "assistant":
            continue
        for n in names_from_assistant_content(msg.get("content") or ""):
            if n.lower() == target:
                return True
    return False


def canonical_name_from_prior(name: str, messages: list[dict] | None) -> str:
    target = (name or "").strip().lower()
    if not target:
        return name
    for msg in reversed(messages or []):
        if msg.get("role") != "assistant":
            continue
        for n in names_from_assistant_content(msg.get("content") or ""):
            if n.lower() == target:
                return n
    return name


def _alias_set(cr: "CRDefinition | None") -> set[str]:
    from eda_mcp_client.web.cr_catalog import CR_CATALOG

    if cr:
        return {a.lower() for a in cr.aliases + (cr.key, cr.kind, cr.label.lower())}
    out: set[str] = set()
    for c in CR_CATALOG:
        out.update(a.lower() for a in c.aliases)
        out.update({c.key.lower(), c.kind.lower(), c.label.lower()})
    return out


def extract_instance_name(query: str, cr: "CRDefinition | None" = None) -> str | None:
    q = (query or "").strip()
    if not q:
        return None
    aliases = _alias_set(cr)
    patterns = (
        re.compile(r"\bdetail(?:s)?\s+(?:for|of)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
        re.compile(r"\b([a-zA-Z][a-zA-Z0-9_.-]+)\s+detail(?:s)?\b", re.I),
        re.compile(r"\bshow\s+detail(?:s)?\s+(?:for\s+)?([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
        re.compile(r"\b(?:show|get)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\s+detail\b", re.I),
        re.compile(r"\b(?:show|get)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I),
    )
    for pat in patterns:
        m = pat.search(q)
        if not m:
            continue
        cand = m.group(1)
        if cand.lower() in _SKIP or cand.lower() in aliases:
            continue
        if _INSTANCE.match(cand):
            return cand
    if cr:
        for token in (cr.key, cr.kind) + cr.aliases:
            m = re.search(rf"\b{re.escape(token)}\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", q, re.I)
            if m:
                cand = m.group(1)
                if cand.lower() not in aliases and _INSTANCE.match(cand):
                    return cand
    if _INSTANCE.fullmatch(q):
        return q
    return None


def is_cr_detail_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if re.search(r"\b(?:detail|details|info|describe)\b", q, re.I):
        return True
    return bool(_INSTANCE.fullmatch(q))
