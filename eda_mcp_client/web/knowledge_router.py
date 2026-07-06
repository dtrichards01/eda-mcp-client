"""Knowledge query routing: EDA docs + CRD lookups."""
from __future__ import annotations

import re
from typing import Any

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.eda_crd import extract_resource_type_from_query, is_crd_query
from eda_mcp_client.web.eda_docs import is_docs_query, match_docs_topic


def is_knowledge_query(query: str) -> bool:
    return is_crd_query(query) or is_docs_query(query)


def auto_knowledge_tool_calls(query: str) -> list[dict[str, Any]]:
    """Deterministic prefetch for docs/CRD schema questions."""
    if not query or not is_knowledge_query(query):
        return []

    topic = match_docs_topic(query)
    docs_first = topic and is_docs_query(query) and not re.search(
        r"\b(crd|schema|spec\s+fields?|status\s+fields?|what\s+fields?)\b",
        query,
        re.I,
    )
    if docs_first:
        return [{
            "id": f"auto-docs-{topic.replace('/', '-')}",
            "name": "read_eda_docs",
            "arguments": {"topic": topic},
        }]

    # CRD/schema questions when a resource type is identifiable
    if is_crd_query(query):
        rtype = extract_resource_type_from_query(query)
        if rtype:
            return [{
                "id": f"auto-crd-{rtype}",
                "name": "lookup_eda_crd",
                "arguments": {"resource_type": rtype},
            }]

    # generic docs ask with no topic — user guide
    if is_docs_query(query):
        return [{
            "id": "auto-docs-user-guide",
            "name": "read_eda_docs",
            "arguments": {"topic": "user-guide"},
        }]

    return []
