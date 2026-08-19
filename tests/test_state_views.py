"""EQL routing for MAC table, alarms, and other operational state."""
from eda_mcp_client.web.eql_filters import build_view_eql, parse_query_filters
from eda_mcp_client.web.eql_views import VIEWS_BY_KEY, match_eql_plans_from_query
from eda_mcp_client.web.query_resolver import is_eda_query, plan_list_query, resolve_prefetch_calls


def test_mac_table_routes_to_eql():
    assert is_eda_query("show mac address-table")
    plan = plan_list_query("show mac address-table")
    assert plan and plan.tool_calls
    call = plan.tool_calls[0]
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "mac_table"


def test_mac_table_eql_path():
    view = VIEWS_BY_KEY["mac_table"]
    assert "network-instance.bridge-table.mac-table.mac" in view.eql


def test_mac_table_node_filter():
    view = VIEWS_BY_KEY["mac_table"]
    filters = parse_query_filters("show mac table for node leaf-1")
    eql = build_view_eql(view, filters)
    assert '.namespace.node.name = "leaf-1"' in eql


def test_alarms_routes_to_eql_not_cr_list():
    plan = plan_list_query("show alarms")
    assert plan and plan.tool_calls
    call = plan.tool_calls[0]
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "alarms_active"


def test_alarms_eql_has_cleared_filter():
    view = VIEWS_BY_KEY["alarms_active"]
    assert "cleared" in view.eql


def test_all_alarms_view():
    plans = match_eql_plans_from_query("show all alarms")
    assert plans and plans[0].view.key == "alarms_all"


def test_prefetch_mac_table():
    calls = resolve_prefetch_calls("show mac address-table", [])
    assert calls and calls[0]["arguments"]["view"] == "mac_table"


def test_mac_table_ni_path_in_view():
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY
    assert ".namespace.node.srl.network-instance.name" in VIEWS_BY_KEY["mac_table"].eql
