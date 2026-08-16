
def test_interfaces_for_node_routing():
    """interfaces for leaf-1 must list CRs on node, not services overview or get_eda_cr."""
    from eda_mcp_client.web.intent_router import route_query
    from eda_mcp_client.web.query_resolver import (
        plan_detail_query,
        plan_list_query,
        plan_services_overview,
        resolve_prefetch_calls,
    )
    from eda_mcp_client.web.services_overview import parse_services_overview_filters
    from eda_mcp_client.web.tool_router import auto_tool_calls_for_query

    prior = [
        {"role": "assistant", "content": "Services Overview - 5 virtual network(s)"},
    ]

    for q in (
        "interfaces for leaf-1",
        "how interfaces for leaf-1",
        "show interfaces for leaf-1",
        "show interfaces on leaf-1",
        "show interfaces leaf-1",
        "show interface leaf-1",
        "show defaultbgppeer for leaf-1",
    ):
        assert parse_services_overview_filters(q).to_dict() == {}, q
        assert plan_services_overview(q, prior) is None, q
        assert plan_detail_query(q) is None, q

        plan = plan_list_query(q)
        assert plan and plan.tool_calls, q
        call = plan.tool_calls[0]
        assert call["name"] == "list_eda_resources", q
        assert call["arguments"]["node"] == "leaf-1", q

        for resolver in (resolve_prefetch_calls, auto_tool_calls_for_query):
            calls = resolver(q, prior) if resolver is resolve_prefetch_calls else resolver(q)
            assert calls and calls[0]["name"] == "list_eda_resources", q
            assert calls[0]["arguments"]["node"] == "leaf-1", q

        routed = route_query(q)
        assert routed.branch == "prefetch", q
        assert routed.tool_calls[0]["name"] == "list_eda_resources", q

def test_normalize_tool_call_preserves_node_filter():
    from eda_mcp_client.web.tool_router import normalize_tool_call

    _, args = normalize_tool_call(
        "list_eda_resources",
        {"resource_type": "interface", "node": "leaf-1", "show_all": True},
    )
    assert args["resource_type"] == "interface"
    assert args["node"] == "leaf-1"
    assert args.get("show_all") is True


def test_interfaces_member_node_filter():
    from eda_mcp_client.web.resource_list import filter_cr_rows

    rows = [
        {"name": "eth-1", "spec": {"members": [{"node": "leaf-1"}]}},
        {"name": "eth-2", "spec": {"members": [{"node": "leaf-2"}]}},
    ]
    out = filter_cr_rows(rows, {"node": "leaf-1"})
    assert len(out) == 1
    assert out[0]["name"] == "eth-1"

