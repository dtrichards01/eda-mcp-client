"""Fetch Nokia EDA public documentation from docs.eda.dev."""
from __future__ import annotations

import re
from typing import Any

from eda_mcp_client.web.cr_catalog import CRDefinition, match_cr_from_query, resolve_cr

DOCS_BASE_URL = "https://docs.eda.dev/26.4"

# State kinds → config CR docs page (same idea as crd.eda.dev)
_STATE_TO_CONFIG_KIND: dict[str, str] = {
    "bridgedomainstate": "bridgedomain",
    "routerstate": "router",
    "defaultrouterstate": "defaultrouter",
    "ldprouterstate": "defaultldprouter",
    "fabricstate": "fabric",
}


def _group_to_domain(group: str) -> str:
    return group.replace("_", ".")


def docs_url_for_cr(cr: CRDefinition) -> str:
    """Derive docs.eda.dev path from catalog GVK (apps/<domain>/docs/resources/<kind>/)."""
    kind = _STATE_TO_CONFIG_KIND.get(cr.kind.lower(), cr.kind.lower())
    domain = _group_to_domain(cr.group)
    return f"{DOCS_BASE_URL.rstrip('/')}/apps/{domain}/docs/resources/{kind}/"


# topic key -> path under DOCS_BASE_URL (no leading slash)
DOC_TOPICS: dict[str, str] = {
    "user-guide": "user-guide/",
    "administration": "user-guide/administration/platform-operations/",
    "admin-guide": "user-guide/administration/platform-operations/",
    "admin": "user-guide/administration/platform-operations/",
    "platform-operations": "user-guide/administration/platform-operations/",
    "backup-and-restore": "user-guide/administration/backup-and-restore/",
    "certificate-management": "user-guide/administration/certificate-management/",
    "overview": "user-guide/",
    "resources": "user-guide/resources/",
    "eql": "user-guide/eda-query-language/",
    "eda-query-language": "user-guide/eda-query-language/",
    "query-language": "user-guide/eda-query-language/",
    "namespaces": "user-guide/namespaces/",
    "alarms": "user-guide/alarms/",
    "workflows": "user-guide/workflows/",
    "transactions": "user-guide/transactions/",
    "transaction": "user-guide/transactions/",
    "merge-requests": "user-guide/merge-requests/",
    "merge-request": "user-guide/merge-requests/",
    "branches": "user-guide/branches/",
    "branch": "user-guide/branches/",
    "allocation-pools": "user-guide/allocation-pools/",
    "allocation-pool": "user-guide/allocation-pools/",
    "network-topology": "user-guide/network-topology/",
    "topologies": "user-guide/topologies/",
    "topology": "user-guide/topologies/",
    "dashboards": "user-guide/dashboards/",
    "dashboard": "user-guide/dashboards/",
    "data-grids": "user-guide/data-grids/",
    "data-grid": "user-guide/data-grids/",
    "schema-forms": "user-guide/schema-forms/",
    "schema-form": "user-guide/schema-forms/",
    "signing-in": "user-guide/signing-in/",
    "navigation-panel": "user-guide/navigation-panel/",
    "hotkeys": "user-guide/hotkeys/",
    "ask-eda-mcp-server": "user-guide/ask-eda-mcp-server/",
    "api": "development/api/",
    "fabric": "apps/fabrics.eda.nokia.com/docs/resources/fabric/",
    "services": "apps/services.eda.nokia.com/docs/",
    "virtualnetwork": "apps/services.eda.nokia.com/docs/resources/virtualnetwork/",
    "bridgedomain": "apps/services.eda.nokia.com/docs/resources/bridgedomain/",
    "router": "apps/services.eda.nokia.com/docs/resources/router/",
}

# Phrases in user queries -> topic key (longest match wins)
DOC_TOPIC_ALIASES: tuple[tuple[str, str], ...] = (
    ("eda query language", "eql"),
    ("query language", "eql"),
    ("natural language query", "eql"),
    ("natural-language query", "eql"),
    ("eql syntax", "eql"),
    ("how does eql", "eql"),
    ("how eql", "eql"),
    ("eql", "eql"),
    ("custom resource", "resources"),
    ("kubernetes resource", "resources"),
    ("eda resources", "resources"),
    ("resources", "resources"),
    ("resource model", "resources"),
    ("krm", "resources"),
    ("user guide", "user-guide"),
    ("documentation", "user-guide"),
    ("docs", "user-guide"),
    ("openapi", "api"),
    ("rest api", "api"),
    ("api", "api"),
    ("namespace", "namespaces"),
    ("alarm", "alarms"),
    ("workflow", "workflows"),
    ("merge request", "merge-requests"),
    ("merge requests", "merge-requests"),
    ("transaction pipeline", "transactionpipeline"),
    ("transactions", "transactions"),
    ("transaction", "transactions"),
    ("allocation pool", "allocation-pools"),
    ("allocation pools", "allocation-pools"),
    ("network topology", "network-topology"),
    ("data grid", "data-grids"),
    ("data grids", "data-grids"),
    ("schema form", "schema-forms"),
    ("schema forms", "schema-forms"),
    ("signing in", "signing-in"),
    ("navigation panel", "navigation-panel"),
    ("ask eda mcp", "ask-eda-mcp-server"),
    ("eda mcp server", "ask-eda-mcp-server"),
    ("topology", "topologies"),
    ("topologies", "topologies"),
    ("dashboard", "dashboards"),
    ("dashboards", "dashboards"),
    ("branch", "branches"),
    ("branches", "branches"),
    ("virtual network", "virtualnetwork"),
    ("bridge domain", "bridgedomain"),
    ("bridgedomain", "bridgedomain"),
    ("build a fabric", "fabric"),
    ("create a fabric", "fabric"),
    ("deploy a fabric", "fabric"),
    ("fabric architecture", "fabric"),
    ("fabric structure", "fabric"),
    ("fabric looks", "fabric"),
    ("fabric look", "fabric"),
    ("how fabric", "fabric"),
    ("fabric", "fabric"),
)

USER_GUIDE_SECTIONS: frozenset[str] = frozenset({
    "transactions", "transaction", "merge-requests", "merge-request", "branches", "branch",
    "allocation-pools", "allocation-pool", "network-topology", "topologies", "topology",
    "dashboards", "dashboard", "data-grids", "data-grid", "schema-forms", "schema-form",
    "signing-in", "navigation-panel", "hotkeys", "ask-eda-mcp-server", "namespaces",
    "namespace", "alarms", "alarm", "workflows", "workflow", "resources", "eql",
})

_TOPIC_STOPWORDS = re.compile(
    r"\b(a|an|the|what|is|are|how|does|do|to|explain|tell|me|about|describe|works?|work)\b",
    re.I,
)


def _topic_tokens(query: str) -> list[str]:
    q = _TOPIC_STOPWORDS.sub(" ", (query or "").lower())
    q = re.sub(r"[^\w\s-]", " ", q)
    return [t for t in re.split(r"\s+", q.strip()) if t]


def _singularize(token: str) -> str:
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("s") and not token.endswith("ss") and len(token) > 3:
        return token[:-1]
    return token


def _match_user_guide_section(query: str) -> str | None:
    """Match user-guide slugs from question tokens (e.g. 'what is a transaction')."""
    for token in _topic_tokens(query):
        for candidate in (token, _singularize(token), token + "s"):
            key = candidate.replace("_", "-")
            if key in DOC_TOPICS and key in USER_GUIDE_SECTIONS:
                return key
            # plural slug e.g. transaction -> transactions
            plural = key + "s" if not key.endswith("s") else key
            if plural in DOC_TOPICS and plural in USER_GUIDE_SECTIONS:
                return plural
    return None


_DOCS_QUERY_HINTS = re.compile(
    r"\b(how\s+(?:does|do|to|you|can|would)|what\s+is|what\s+are|what\s+does|explain|"
    r"documentation|user\s+guide|docs\.eda\.dev|tell\s+me\s+about|describe|"
    r"how\s+(?:a|an|the)\s+\w+\s+(?:look|work|function))\b",
    re.I,
)

# Common verbs in docs-style questions — not CR instance names
_DOCS_VERB_HINTS = re.compile(
    r"\b(build|create|deploy|provision|look|looks|structure|architecture|overview|work|works|setup|set\s+up)\b",
    re.I,
)


def docs_url_for_topic(topic: str) -> str:
    raw = (topic or "").strip()
    key = raw.lower().replace(" ", "-").replace("_", "-")
    if key in DOC_TOPICS:
        path = DOC_TOPICS[key]
        if path.startswith("http"):
            return path
        return f"{DOCS_BASE_URL.rstrip('/')}/{path.lstrip('/')}"
    cr = resolve_cr(key) or resolve_cr(raw)
    if cr:
        return docs_url_for_cr(cr)
    # Allow full docs paths, e.g. apps/foo.eda.nokia.com/docs/resources/bar/
    path = raw.lstrip("/")
    if path.startswith("http"):
        return path
    return f"{DOCS_BASE_URL.rstrip('/')}/{path}"


def match_docs_topic(query: str) -> str | None:
    """Map natural-language query to a docs topic key, or None."""
    if not query:
        return None
    q = query.lower()
    if "fabric" in q:
        if any(w in q for w in ("look", "looks", "appearance", "structure", "architecture", "overview", "model")):
            return "fabric"
        if any(w in q for w in ("build", "create", "deploy", "provision", "set up", "setup")):
            return "fabric"
    if "docs.eda.dev" in q:
        m = re.search(r"docs\.eda\.dev/(?:\d+\.\d+/)?([a-z0-9./-]+)", q)
        if m:
            return m.group(1).rstrip("/")
    best: tuple[int, str] | None = None
    for phrase, topic in DOC_TOPIC_ALIASES:
        if phrase in q:
            score = len(phrase)
            if best is None or score > best[0]:
                best = (score, topic)
    if best:
        return best[1]
    section = _match_user_guide_section(query)
    if section:
        return section
    cr = match_cr_from_query(query)
    return cr.key if cr else None


def is_docs_query(query: str) -> bool:
    if not query:
        return False
    q = query.lower()
    if "docs.eda.dev" in q:
        return True
    topic = match_docs_topic(query) or _match_user_guide_section(query)
    if _DOCS_QUERY_HINTS.search(q) and topic:
        return True
    if _DOCS_VERB_HINTS.search(q) and topic and re.search(
        r"\b(?:how|what|explain|describe|tell|show)\b", q, re.I
    ):
        return True
    if any(p in q for p in ("how does eql", "how eql", "what is eql", "explain eql")):
        return True
    if "eda docs" in q or "eda documentation" in q:
        return True
    if re.search(r"\bin\s+eda\b", q) and topic and re.search(
        r"\b(?:how|what|explain|describe|tell)\b", q, re.I
    ):
        return True
    return False




def extract_article_html(html: str) -> str:
    """Isolate main doc content (strip site nav/sidebar)."""
    m = re.search(r"<article[^>]*>(.*?)</article>", html, re.S | re.I)
    if m:
        return m.group(1)
    m = re.search(r'<div[^>]*class="[^"]*md-content[^"]*"[^>]*>(.*?)</div>', html, re.S | re.I)
    if m:
        return m.group(1)
    return html


def html_to_markdown(html: str) -> str:
    """Convert docs HTML to readable Markdown."""
    from markdownify import markdownify

    article = extract_article_html(html)
    article = re.sub(r"<nav[^>]*>.*?</nav>", " ", article, flags=re.S | re.I)
    article = re.sub(r"<script[^>]*>.*?</script>", " ", article, flags=re.S | re.I)
    article = re.sub(r"<style[^>]*>.*?</style>", " ", article, flags=re.S | re.I)
    md = markdownify(
        article,
        heading_style="ATX",
        bullets="-",
        strip=["img"],
    )
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def docs_summary_excerpt(markdown: str, max_len: int = 320) -> str:
    """Short summary for chat reply — first substantive paragraph."""
    for line in markdown.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("!["):
            continue
        if line.startswith("-") and len(line) < 30:
            continue
        plain = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        plain = re.sub(r"`([^`]+)`", r"\1", plain)
        if len(plain) >= 40:
            return plain[:max_len] + ("…" if len(plain) > max_len else "")
    return "Documentation page fetched."


async def fetch_eda_docs_markdown(url: str, *, verify_ssl: bool = True) -> str:
    """Fetch a docs.eda.dev page and return main content as Markdown."""
    import httpx

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, verify=verify_ssl) as client:
        r = await client.get(url, headers={"User-Agent": "eda-mcp-client/0.1"})
        r.raise_for_status()
        return html_to_markdown(r.text)


def format_docs_result(topic: str, url: str, text: str) -> dict[str, Any]:
    excerpt = (text or "").strip()
    if len(excerpt) > 12000:
        excerpt = excerpt[:12000] + "\n\n…(truncated)"
    return {
        "type": "text",
        "title": f"EDA Docs — {topic}",
        "summary": docs_summary_excerpt(excerpt),
        "markdown": excerpt,
        "url": url,
        "topic": topic,
    }
