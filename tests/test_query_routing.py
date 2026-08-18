import pytest

"""Routing tests for show/list vnets and detail disambiguation."""
from eda_mcp_client.web.query_resolver import plan_detail_query, plan_list_query
from eda_mcp_client.web.tool_router import auto_tool_calls_for_query


def _list_call(query: str):
    plan = plan_list_query(query)
    assert plan and plan.tool_calls
    return plan.tool_calls[0]


def _assert_list_vnets(query: str):
    call = _list_call(query)
    assert call["name"] == "list_eda_resources"
    assert call["arguments"]["resource_type"] == "virtualnetwork"


def test_show_all_vnets_routes_to_list():
    assert plan_detail_query("show all vnets") is None
    _assert_list_vnets("show all vnets")
    auto = auto_tool_calls_for_query("show all vnets")
    assert auto[0]["name"] == "list_eda_resources"
    assert auto[0]["arguments"]["resource_type"] == "virtualnetwork"


def test_list_all_fabrics_routes_to_overview():
    assert plan_detail_query("list all fabrics") is None
    call = _list_call("list all fabrics")
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "fabrics_overview"


def test_get_all_topnodes_routes_to_list():
    assert plan_detail_query("get all topnodes") is None
    call = _list_call("get all topnodes")
    assert call["name"] == "list_eda_resources"
    assert call["arguments"]["resource_type"] == "toponode"


def test_show_vnets_routes_to_list():
    assert plan_detail_query("show vnets") is None
    _assert_list_vnets("show vnets")
    auto = auto_tool_calls_for_query("show vnets")
    assert auto[0]["name"] == "list_eda_resources"


def test_show_virtual_networks_routes_to_list():
    assert plan_detail_query("show virtual networks") is None
    _assert_list_vnets("show virtual networks")


def test_list_vnets_still_works():
    _assert_list_vnets("list vnets")


def test_vnet_detail_still_works():
    plan = plan_detail_query("tell me more about vnet-1")
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["name"] == "get_eda_cr"
    assert plan.tool_calls[0]["arguments"]["name"] == "vnet-1"


def test_details_of_vnet_routes_to_get_cr():
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    prior = [
        {"role": "user", "content": "show vnets"},
        {"role": "assistant", "content": "**Virtual Networks** — 2\n\nNames: vnet-1, vnet-2"},
    ]
    calls = resolve_prefetch_calls("details of vnet-1", prior + [{"role": "user", "content": "details of vnet-1"}])
    assert calls and calls[0]["name"] == "query_eda_view"
    assert calls[0]["arguments"]["view"] == "services_overview"
    assert calls[0]["arguments"]["filters"]["name"] == "vnet-1"

    for phrasing in ("get vnet-1", "describe vnet-1"):
        cr_calls = resolve_prefetch_calls(phrasing, prior)
        assert cr_calls and cr_calls[0]["name"] == "get_eda_cr", phrasing
        assert cr_calls[0]["arguments"]["name"] == "vnet-1", phrasing


def test_trans_post_success_uses_eda_status():
    from eda_mcp_client.web.workflow_executor import trans_post_transaction_succeeded

    ok = {"structuredContent": {"success": True, "dryRun": True, "transactionId": 1, "state": "complete"}}
    bad = {"structuredContent": {"success": False, "dryRun": True, "state": "failed"}}
    assert trans_post_transaction_succeeded(ok, dry_run=True)
    assert not trans_post_transaction_succeeded(bad, dry_run=True)



def test_get_vnets_possessive_routes_to_list():
    assert plan_detail_query("get vnet's") is None
    _assert_list_vnets("get vnet's")


def test_get_vnets_routes_to_list():
    _assert_list_vnets("get vnets")


def test_get_fabric_routes_to_overview():
    call = _list_call("get fabric")
    assert call["arguments"]["view"] == "fabrics_overview"


def test_get_vnet_instance_routes_to_detail():
    auto = auto_tool_calls_for_query("get vnet-1")
    assert auto[0]["name"] == "get_eda_cr"
    assert auto[0]["arguments"]["name"] == "vnet-1"


def test_get_query_includes_command_suggestions():
    plan = plan_list_query("get vnet's")
    assert plan and plan.tool_calls
    assert plan.suggestions
    cmds = {s.command for s in plan.suggestions}
    assert "show vnets" in cmds
    assert "list vnets" in cmds



@pytest.mark.parametrize(
    "query",
    [
        "what is the time",
        "hello",
        "what is python",
        "how are you",
        "what is the weather in London",
        "weather conditions",
        "weather report for London",
        "give me a report for Paris",
    ],
)
def test_non_eda_queries_skip_transaction_prefetch(query):
    from eda_mcp_client.web.query_resolver import is_eda_query, is_non_eda_query, resolve_prefetch_calls

    assert is_non_eda_query(query), query
    assert not is_eda_query(query), query
    calls = resolve_prefetch_calls(query, [])
    assert not any(c.get("name") == "trans-post-transaction" for c in calls), calls


PENDING_WORKFLOW = [
    {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
    {
        "role": "assistant",
        "content": "Dry-run submitted for fabric **test**. Reply **confirm** to apply (dryRun=false).",
    },
]


def test_eda_queries_still_detected():
    from eda_mcp_client.web.query_resolver import is_eda_query

    assert is_eda_query("run create-fabric fabric_name=test fabric_namespace=eda")
    assert is_eda_query("show vnets")
    assert is_eda_query("get vnet's")
    # "confirm" is only an EDA query when it answers a pending workflow.
    assert is_eda_query("confirm", PENDING_WORKFLOW)
    assert not is_eda_query("confirm", [])


if __name__ == "__main__":
    test_details_of_vnet_routes_to_get_cr()
    test_trans_post_success_uses_eda_status()
    print("query routing tests OK")

def test_weather_and_place_reports_non_eda_with_prior_eda_context():
    from eda_mcp_client.web.query_resolver import is_eda_query, is_non_eda_query, plan_detail_with_context

    prior = [
        {"role": "user", "content": "show vnets"},
        {"role": "assistant", "content": "**Virtual Networks** — 2"},
    ]
    for query in (
        "weather conditions",
        "weather report for London",
        "give me a report for Paris",
        "what is the weather in London",
    ):
        assert is_non_eda_query(query), query
        assert not is_eda_query(query, prior + [{"role": "user", "content": query}]), query
        assert plan_detail_with_context(query, prior) is None, query


def test_workflow_write_tools_only_for_workflow_queries():
    from eda_mcp_client.web.query_resolver import needs_workflow_write_tools

    assert needs_workflow_write_tools("run create-fabric fabric_name=test fabric_namespace=eda")
    assert needs_workflow_write_tools("confirm", PENDING_WORKFLOW)
    assert not needs_workflow_write_tools("confirm", [])
    assert not needs_workflow_write_tools("show vnets")
    assert not needs_workflow_write_tools("weather conditions")
    assert not needs_workflow_write_tools("give me a report for Paris")


def test_vni_pool_routes_to_allocations_view():
    from eda_mcp_client.web.eql_filters import allocation_pool_in_query, is_allocations_query, parse_query_filters
    from eda_mcp_client.web.eql_views import match_eql_plans_from_query

    assert allocation_pool_in_query("show vni-pool allocations")
    assert allocation_pool_in_query("nb-clab3tier-asn-pool")
    assert is_allocations_query("vni-pool")
    filters = parse_query_filters("show nb-clab3tier-asn-pool allocations")
    assert filters.pool == "nb-clab3tier-asn-pool"
    plans = match_eql_plans_from_query("show vni-pool allocations")
    assert plans and plans[0].view.key == "allocations"
    assert plans[0].filters.pool == "vni-pool"


def test_allocation_pool_suggestions_from_display():
    from eda_mcp_client.web.query_resolver import allocation_pool_suggestions_from_display

    display = {
        "type": "table",
        "headers": ["Key", "Value", "Pool", "Type", "Namespace"],
        "rows": [
            ["bd-bd-1", "101", "evi-pool", "Index", "ns"],
            ["bd-bd-1", "200", "vni-pool", "Index", "ns"],
        ],
    }
    sugs = allocation_pool_suggestions_from_display(display)
    assert len(sugs) == 2
    assert sugs[0].command == "show evi-pool allocations"


def test_bgp_state_followup_from_context() -> None:
    from eda_mcp_client.web.query_resolver import plan_oper_state_followup_from_context

    prior = [
        {"role": "user", "content": "show all bgp sessions"},
        {"role": "assistant", "content": "**BGPPeers(s)** — 236 DefaultBGPPeers(s)\n| Namespace | Name | ..."},
    ]
    plan = plan_oper_state_followup_from_context("current state", prior)
    assert plan is not None
    names = [c["name"] for c in plan.tool_calls]
    assert names == ["query_eda_view", "query_eda_view"]
    views = [c["arguments"]["view"] for c in plan.tool_calls]
    assert "bgp_peer_session_state" in views

def test_show_interfaces_routes_to_list_without_show_all_flag():
    from eda_mcp_client.web.query_resolver import _list_resource_args

    plain = plan_list_query("show interfaces")
    assert plain and plain.tool_calls
    assert plain.tool_calls[0]["name"] == "list_eda_resources"
    assert plain.tool_calls[0]["arguments"]["resource_type"] == "interface"
    assert not plain.tool_calls[0]["arguments"].get("show_all")
    assert plain.tool_calls[0]["arguments"].get("max_display") == 50
    args = _list_resource_args("show interfaces", "interface")
    assert not args.get("show_all")
    assert args.get("max_display") == 50


def test_show_all_interfaces_sets_show_all():
    all_q = plan_list_query("show all interfaces")
    assert all_q and all_q.tool_calls
    assert all_q.tool_calls[0]["arguments"].get("show_all") is True


def test_show_link_instance_routes_to_detail_not_list():
    from eda_mcp_client.web.tool_router import auto_tool_calls_for_query

    auto = auto_tool_calls_for_query("show link-a")
    assert auto and auto[0]["name"] == "get_eda_cr"
    assert auto[0]["arguments"]["name"] == "link-a"


def test_show_topnodes_routes_to_list_not_detail():
    from eda_mcp_client.web.tool_router import auto_tool_calls_for_query

    assert plan_detail_query("show topnodes") is None
    call = _list_call("show topnodes")
    assert call["arguments"]["resource_type"] == "toponode"
    auto = auto_tool_calls_for_query("show topnodes")
    assert auto[0]["name"] == "list_eda_resources"


def test_show_qos_routes_to_ingress_policy():
    call = _list_call("show qos")
    assert call["arguments"]["resource_type"] == "ingresspolicy"


def test_show_dhcp_routes_to_dhcprelay():
    call = _list_call("show dhcp")
    assert call["arguments"]["resource_type"] == "dhcprelay"



def test_show_nodes_and_links_use_list_eda_resources_cards_path():
    from eda_mcp_client.web.formatters import format_tool_display

    node_rows = [{
        "kind": "TopoNode",
        "name": "leaf-1",
        "metadata": {"namespace": "eda", "name": "leaf-1"},
        "status": {"sync-state": "Synced", "oper-state": "up"},
    }]
    link_rows = [{
        "kind": "TopoLink",
        "name": "link-a",
        "metadata": {"namespace": "eda", "name": "link-a"},
        "spec": {"localNode": "leaf-1", "remoteNode": "leaf-2"},
        "status": {"link-state": "up"},
    }]
    for resource_type, rows in (("toponode", node_rows), ("topolink", link_rows)):
        plan = plan_list_query(f"show {resource_type}s")
        assert plan.tool_calls[0]["arguments"]["resource_type"] == resource_type
        result = {
            "structuredContent": {"data": rows},
            "kind": rows[0]["kind"],
            "resource_type": resource_type,
            "max_display": 50,
        }
        disp = format_tool_display("list_eda_resources", result)
        assert disp["type"] == "cr_list_cards", resource_type
        assert disp["cards"][0]["name"] == rows[0]["name"]
