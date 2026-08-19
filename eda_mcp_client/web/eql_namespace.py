"""Namespace scoping helpers for EQL queries."""
from __future__ import annotations

import re

NAMESPACES_EQL = ".namespace.resources.cr.core_eda_nokia_com.v1.namespace fields [name]"


def scope_eql_to_namespace(eql: str, namespace: str | None) -> str:
    """Append or extend a where clause to filter by EDA namespace."""
    query = (eql or "").strip()
    ns = (namespace or "").strip()
    if not query or not ns:
        return query
    safe_ns = ns.replace('"', '\\"')
    clause = f'(.namespace.name = "{safe_ns}")'
    if not re.search(r"\bwhere\b", query, re.I):
        return f"{query} where {clause}"
    open_paren = re.search(r"\bwhere\b\s*\(", query, re.I)
    if open_paren:
        insert_at = open_paren.end()
        return f"{query[:insert_at]}{clause} AND {query[insert_at:]}"
    return f"{query} AND {clause}"