"""Lookup EDA CRD field definitions from crd.eda.dev."""
from __future__ import annotations

import re
from typing import Any

import httpx

from eda_mcp_client.web.cr_catalog import CRDefinition, match_cr_from_query, resolve_cr

CRD_BASE_URL = "https://crd.eda.dev"

# State-only kinds without a CRD page → config CRD to show
_STATE_TO_CONFIG_KIND: dict[str, str] = {
    "bridgedomainstate": "bridgedomain",
    "routerstate": "router",
    "defaultrouterstate": "defaultrouter",
    "ldprouterstate": "defaultldprouter",
}

_CRD_QUERY_HINTS = re.compile(
    r"\b(crd|crd\.eda\.dev|schema|spec\s+fields?|status\s+fields?|"
    r"custom\s+resource\s+definition|field\s+definition|what\s+fields?)\b",
    re.I,
)
_WHAT_IS = re.compile(r"\bwhat\s+is\b", re.I)


def _group_to_domain(group: str) -> str:
    return group.replace("_", ".")


def _plural_kind(kind: str) -> str:
    k = kind.lower()
    if k.endswith("state"):
        base = k[: -len("state")]
        if base.endswith("y"):
            return base[:-1] + "ies"
        return base + "s"
    if k.endswith("s"):
        return k
    if k.endswith("y"):
        return k[:-1] + "ies"
    return k + "s"


def crd_url_for_cr(cr: CRDefinition) -> str:
    lookup_kind = _STATE_TO_CONFIG_KIND.get(cr.kind.lower(), cr.kind)
    plural = _plural_kind(lookup_kind)
    domain = _group_to_domain(cr.group)
    return f"{CRD_BASE_URL}/{plural}.{domain}/{cr.version}"


async def fetch_crd_html(url: str, *, verify_ssl: bool = True) -> str:
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, verify=verify_ssl) as client:
        r = await client.get(url, headers={"User-Agent": "eda-mcp-client/0.1"})
        r.raise_for_status()
        return r.text


def parse_crd_fields(text: str) -> list[dict[str, str]]:
    """Parse SPEC/STATUS field lists from crd.eda.dev HTML."""
    fields: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for m in re.finditer(r'id="(spec|status)\.([a-zA-Z][\w.-]*)"\s', text, re.I):
        section = m.group(1).upper()
        name = m.group(2)
        key = (section, name)
        if key in seen:
            continue
        chunk = text[m.end() : m.end() + 1500]
        tm = re.search(
            r">\s*(string|integer|object|array|boolean)\s*</span>",
            chunk,
            re.I,
        )
        typ = tm.group(1).lower() if tm else "unknown"
        fields.append({"section": section, "name": name, "type": typ})
        seen.add(key)

    if fields:
        return fields

    # Plain-text fallback (markdown mirrors)
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.upper() in ("SPEC", "STATUS"):
            section = line.upper()
            continue
        m = re.match(r"^([a-zA-Z][\w.-]*)\s+(string|integer|object|array|boolean)\s*#?\s*$", line, re.I)
        if m and section:
            fields.append({"section": section, "name": m.group(1), "type": m.group(2).lower()})
    return fields


def extract_resource_type_from_query(query: str) -> str | None:
    cr = match_cr_from_query(query)
    if cr:
        return cr.key
    cr = resolve_cr((query or "").strip())
    return cr.key if cr else None


def is_crd_query(query: str) -> bool:
    if not query:
        return False
    q = query.lower()
    if "crd.eda.dev" in q:
        return True
    if _CRD_QUERY_HINTS.search(q):
        return bool(extract_resource_type_from_query(query))
    if _WHAT_IS.search(q) and extract_resource_type_from_query(query):
        return True
    return False


def format_crd_result(
    cr: CRDefinition,
    url: str,
    fields: list[dict[str, str]],
    *,
    note: str = "",
) -> dict[str, Any]:
    spec = [f for f in fields if f["section"] == "SPEC"]
    status = [f for f in fields if f["section"] == "STATUS"]
    lines = [f"**{cr.label}** (`{cr.kind}`) — [crd.eda.dev]({url})"]
    if note:
        lines.append(note)
    if spec:
        lines.append("\n**SPEC fields:**")
        for f in spec:
            lines.append(f"- `{f['name']}` ({f['type']})")
    if status:
        lines.append("\n**STATUS fields:**")
        for f in status:
            lines.append(f"- `{f['name']}` ({f['type']})")
    if not fields:
        lines.append("\n(No fields parsed from CRD page.)")
    table_rows = [[f["section"], f["name"], f["type"]] for f in fields]
    return {
        "type": "table" if table_rows else "text",
        "title": f"CRD — {cr.label}",
        "headers": ["Section", "Field", "Type"],
        "rows": table_rows,
        "markdown": "\n".join(lines),
        "summary": f"{len(spec)} spec, {len(status)} status fields",
        "url": url,
        "resource_type": cr.key,
        "kind": cr.kind,
        "fields": fields,
    }
