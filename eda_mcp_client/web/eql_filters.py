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
    "eda-isl-ipv6",
    "group-tag-pool-local",
)

_NAME_PATTERNS = (
    re.compile(r'["\']([a-zA-Z][a-zA-Z0-9_-]+)["\']'),
    re.compile(r"\bfor\s+([a-zA-Z][a-zA-Z0-9_-]+)\b", re.I),
    re.compile(r"\b(router-[a-zA-Z0-9_-]+|bd-[a-zA-Z0-9_-]+)\b", re.I),
)


@dataclass
class QueryFilters:
    name: str | None = None
    pool: str | None = None

    def to_dict(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.name:
            out["name"] = self.name
        if self.pool:
            out["pool"] = self.pool
        return out

    @classmethod
    def from_dict(cls, data: dict[str, str] | None) -> "QueryFilters":
        if not data:
            return cls()
        return cls(name=data.get("name") or None, pool=data.get("pool") or None)


def parse_query_filters(query: str) -> QueryFilters:
    q = (query or "").strip()
    ql = q.lower()
    name: str | None = None
    pool: str | None = None

    for p in _KNOWN_POOLS:
        if p in ql:
            pool = p
            break

    for pat in _NAME_PATTERNS:
        m = pat.search(q)
        if m:
            name = m.group(1)
            break

    return QueryFilters(name=name, pool=pool)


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
    if any(t in q for t in ("allocated resource", "allocated resources", "resource allocation", "resource allocations")):
        return True
    if "allocation" in q or "allocations" in q:
        # avoid matching unrelated "allocation pool" CR list when asking for evi/vni only
        if re.search(r"\b(evi|vni)\b", q) and "allocat" not in q.replace("allocation", ""):
            pass
        if re.search(r"\b(evi|vni)\b", q) and not re.search(r"\ballocat", q):
            return False
        return True
    return False
