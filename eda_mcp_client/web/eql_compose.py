"""Compose EQL views dynamically from requested fields (evi, vni, ...)."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from eda_mcp_client.web.eql_filters import QueryFilters, is_bridge_name, is_router_name, parse_query_filters

if TYPE_CHECKING:
    from eda_mcp_client.web.eql_views import EQLColumn, EQLPlan, EQLView

# Extensible registry: field key -> (EQL path, column header) per service kind
SERVICE_SPECS: dict[str, dict] = {
    "bridge": {
        "table": ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomainstate",
        "name_label": "Bridge Domain",
        "key_prefix": "bridgedomainstate",
        "label_prefix": "BridgeDomain State",
        "fields": {
            "evi": ("spec.evi", "EVI"),
            "vni": ("spec.vni", "VNI"),
        },
    },
    "router": {
        "table": ".namespace.resources.cr.services_eda_nokia_com.v2.routerstate",
        "name_label": "Router",
        "key_prefix": "routerstate",
        "label_prefix": "Router State",
        "fields": {
            "evi": ("spec.evi", "EVI"),
            "vni": ("spec.vni", "VNI"),
        },
    },
}

# Natural-language tokens that map to composable fields
FIELD_PATTERNS: dict[str, re.Pattern[str]] = {
    "evi": re.compile(r"\b(?:evi|esi)\b", re.I),
    "vni": re.compile(r"\bvni\b", re.I),
}

_FIELD_TITLE_RE = re.compile(
    r"\b(?:bridge\s+domain\s+state\s+)?evi\b|\brouter\s+state\s+vni\b|\bevi\b.*\bvni\b|\bvni\b.*\bevi\b",
    re.I,
)

COMPOSED_VIEWS: dict[str, "EQLView"] = {}


def parse_requested_fields(query: str) -> list[str]:
    """Extract composable field keys mentioned in the query, in canonical order."""
    return fields_from_text(query or "")


def fields_from_text(text: str) -> list[str]:
    """Extract composable field keys (evi, vni) from arbitrary chat text."""
    q = text or ""
    order = ("evi", "vni")
    found = [f for f in order if f in FIELD_PATTERNS and FIELD_PATTERNS[f].search(q)]
    if len(found) >= 2:
        return found
    # Titles like **Bridge Domain State EVI** or table headers | EVI |
    if re.search(r"\bevi\b", q, re.I):
        if "evi" not in found:
            found.append("evi")
    if re.search(r"\bvni\b", q, re.I):
        if "vni" not in found:
            found.append("vni")
    # "esi and vni" in one user turn
    if re.search(r"\besi\b", q, re.I) and re.search(r"\bvni\b", q, re.I) and "evi" not in found:
        found.insert(0, "evi")
    return [f for f in order if f in found]


def fields_from_conversation(messages: list[dict] | None) -> list[str]:
    """Collect composable fields mentioned across the whole chat thread."""
    text = " ".join((m.get("content") or "") for m in (messages or []))
    return fields_from_text(text)


def _has_bridge_domain(q: str) -> bool:
    if any(t in q for t in ("bridge domain", "bridgedomain", "bridge-domain", "bridgedomainstate")):
        return True
    if "bridge" in q and "domain" in q:
        return True
    return bool(re.search(r"\bbd\b", q))


def _has_router(q: str) -> bool:
    return bool(re.search(r"\brouter\b", q))


def _wants_both_services(q: str) -> bool:
    if "both" in q:
        return True
    if "bridge and router" in q or "router and bridge" in q:
        return True
    if re.search(r"\ball\s+(evi|vnis?|vni)\b", q):
        return True
    return False


def resolve_service_keys(query: str, filters: QueryFilters | None = None) -> list[str]:
    """Which service tables to query: bridge, router, or both."""
    q = (query or "").lower()
    filters = filters or parse_query_filters(query)
    if filters.name:
        if is_bridge_name(filters.name):
            return ["bridge"]
        if is_router_name(filters.name):
            return ["router"]
    bridge = _has_bridge_domain(q)
    router = _has_router(q)
    if _wants_both_services(q) or (bridge and router):
        return ["bridge", "router"]
    if bridge:
        return ["bridge"]
    if router:
        return ["router"]
    return ["bridge", "router"]


def get_or_create_composed_view(service: str, fields: list[str]) -> "EQLView":
    from eda_mcp_client.web.eql_views import EQLColumn, EQLView

    spec = SERVICE_SPECS[service]
    key = f"{spec['key_prefix']}_{'_'.join(fields)}"
    if key in COMPOSED_VIEWS:
        return COMPOSED_VIEWS[key]

    columns: list[EQLColumn] = [
        EQLColumn(".namespace.name", "Namespace"),
        EQLColumn("name", spec["name_label"]),
    ]
    field_paths: list[str] = []
    for f in fields:
        path, header = spec["fields"][f]
        field_paths.append(path)
        columns.append(EQLColumn(path, header))

    field_str = ", ".join(field_paths)
    eql = f'{spec["table"]} fields [name, .namespace.name, {field_str}]'
    labels = " & ".join(spec["fields"][f][1] for f in fields)
    view = EQLView(
        key=key,
        label=f"{spec['label_prefix']} {labels}",
        eql=eql,
        columns=tuple(columns),
        aliases=tuple(),
        description=f"Composed view: {', '.join(fields)} on {service}.",
    )
    COMPOSED_VIEWS[key] = view
    return view


def compose_service_field_plans(query: str, fields: list[str], filters: QueryFilters | None = None) -> list["EQLPlan"]:
    """Build one plan per service table with all requested fields in a single EQL query."""
    from eda_mcp_client.web.eql_views import EQLPlan

    filters = filters or parse_query_filters(query)
    plans: list[EQLPlan] = []
    for service in resolve_service_keys(query, filters):
        view = get_or_create_composed_view(service, fields)
        plans.append(EQLPlan(view=view, filters=filters))
    return plans


def resolve_composed_view(key: str) -> "EQLView | None":
    return COMPOSED_VIEWS.get(key)
