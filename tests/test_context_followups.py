"""Multi-turn context routing: allocations + EVI/VNI combine."""

from eda_mcp_client.web.cr_catalog import match_cr_from_query
from eda_mcp_client.web.eql_filters import is_allocations_query
from eda_mcp_client.web.query_resolver import (
    plan_allocation_followup_from_context,
    plan_combine_from_context,
    resolve_prefetch_calls,
)


def test_resources_consumed_is_allocations() -> None:
    assert is_allocations_query("show resources consumed so far")


def test_filter_to_asn_not_filter_cr() -> None:
    assert match_cr_from_query("filter to asn") is None


def test_allocation_asn_followup() -> None:
    prior = [
        {"role": "user", "content": "show resources consumed so far"},
        {"role": "assistant", "content": "**Resource Allocations** — 500 row(s)"},
    ]
    plan = plan_allocation_followup_from_context("filter to asn", prior)
    assert plan is not None
    call = plan.tool_calls[0]
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "allocations"
    assert call["arguments"]["filters"]["pool"] == "asn-pool"


def test_combine_table_esi_vni() -> None:
    prior = [
        {"role": "user", "content": "show me vnet"},
        {"role": "assistant", "content": "**VirtualNetworks**"},
        {"role": "user", "content": "show me esi and vni"},
        {"role": "assistant", "content": "Here are the results for ESI and VNI."},
    ]
    plan = plan_combine_from_context("show in one table", prior)
    assert plan is not None
    views = [c["arguments"]["view"] for c in plan.tool_calls]
    assert views == ["services_overview"]


def test_resolve_prefetch_allocation_asn() -> None:
    prior = [
        {"role": "user", "content": "show resources consumed so far"},
        {"role": "assistant", "content": "**Resource Allocations**"},
    ]
    calls = resolve_prefetch_calls("asn", prior)
    assert calls[0]["name"] == "query_eda_view"
    assert calls[0]["arguments"]["filters"]["pool"] == "asn-pool"
