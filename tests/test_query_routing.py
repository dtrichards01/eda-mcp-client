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


def test_list_all_fabrics_routes_to_list():
    assert plan_detail_query("list all fabrics") is None
    call = _list_call("list all fabrics")
    assert call["name"] == "list_eda_resources"
    assert call["arguments"]["resource_type"] == "fabric"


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
    assert calls and calls[0]["name"] == "get_eda_cr"
    assert calls[0]["arguments"]["name"] == "vnet-1"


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


def test_get_fabric_routes_to_list():
    call = _list_call("get fabric")
    assert call["arguments"]["resource_type"] == "fabric"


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


def test_eda_queries_still_detected():
    from eda_mcp_client.web.query_resolver import is_eda_query

    assert is_eda_query("run create-fabric fabric_name=test fabric_namespace=eda")
    assert is_eda_query("show vnets")
    assert is_eda_query("confirm")
    assert is_eda_query("get vnet's")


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
    assert needs_workflow_write_tools("confirm")
    assert not needs_workflow_write_tools("show vnets")
    assert not needs_workflow_write_tools("weather conditions")
    assert not needs_workflow_write_tools("give me a report for Paris")
