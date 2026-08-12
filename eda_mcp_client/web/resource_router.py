"""Universal resource query routing: catalog CRs + EQL operational views."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eda_mcp_client.web.query_resolver import PrefetchPlan


def plan_resource_list(query: str) -> "PrefetchPlan | None":
    """Route show/list <catalog-type> to list_eda_resources or EQL overview."""
    from eda_mcp_client.web.query_resolver import plan_list_query

    return plan_list_query(query)


def plan_resource_detail(query: str, prior_messages: list[dict] | None = None) -> "PrefetchPlan | None":
    """Route show <type> <name> [detail] to get_eda_cr or specialized overview."""
    from eda_mcp_client.web.cr_detail import plan_cr_detail_from_context, plan_cr_detail_tool_call
    from eda_mcp_client.web.query_resolver import PrefetchPlan, plan_detail_query

    if prior_messages:
        ctx = plan_cr_detail_from_context(query, prior_messages)
        if ctx:
            return ctx
    detail = plan_detail_query(query)
    if detail:
        return detail
    call = plan_cr_detail_tool_call(query)
    if call:
        return PrefetchPlan(tool_calls=[call])
    return None


def resolve_resource_tool_calls(query: str, prior_messages: list[dict] | None = None) -> list[dict]:
    """Single entry for prefetch routing (delegates to query_resolver)."""
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    return resolve_prefetch_calls(query, prior_messages)


def catalog_resource_types() -> list[str]:
    from eda_mcp_client.web.cr_catalog import catalog_keys

    return catalog_keys()
