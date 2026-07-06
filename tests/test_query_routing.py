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

if __name__ == "__main__":
    test_details_of_vnet_routes_to_get_cr()
    test_trans_post_success_uses_eda_status()
    print("query routing tests OK")
