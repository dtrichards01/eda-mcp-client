"""Tests for chat list UX fixes: link alias, node sync, topolink fabric filter."""
from eda_mcp_client.web.cr_catalog import match_cr_from_query, match_topolink_list_query
from eda_mcp_client.web.eql_filters import parse_query_filters
from eda_mcp_client.web.query_resolver import plan_list_query
from eda_mcp_client.web.resource_list import filter_cr_rows, format_cr_list_display


def test_show_link_routes_to_topolink():
    for q in ("show link", "show links", "list link", "show me links"):
        cr = match_topolink_list_query(q)
        assert cr and cr.key == "topolink", q
        plan = plan_list_query(q)
        assert plan and plan.tool_calls[0]["name"] == "list_eda_resources", q
        assert plan.tool_calls[0]["arguments"]["resource_type"] == "topolink", q


def test_show_topolink_still_works():
    cr = match_cr_from_query("show topolink")
    assert cr and cr.key == "topolink"


def test_topolink_fabric_filter_parsing():
    f = parse_query_filters("show topolink for pod-1")
    assert f.fabric == "pod-1"
    assert f.name is None
    assert f.node is None

    f2 = parse_query_filters("show links in fabric pod-2")
    assert f2.fabric == "pod-2"


def test_topolink_fabric_filter_rows():
    rows = [
        {
            "name": "link-a",
            "metadata": {"labels": {"eda.nokia.com/fabric": "pod-1"}},
            "spec": {"localNode": "leaf-1", "remoteNode": "leaf-2"},
        },
        {
            "name": "link-b",
            "spec": {"fabric": "pod-2", "localNode": "leaf-3", "remoteNode": "leaf-4"},
        },
    ]
    out = filter_cr_rows(rows, {"fabric": "pod-1"})
    assert len(out) == 1
    assert out[0]["name"] == "link-a"


def test_toponode_sync_state_card():
    row = {
        "kind": "TopoNode",
        "name": "leaf-1",
        "metadata": {"namespace": "eda", "name": "leaf-1"},
        "status": {"sync-state": "Synced", "oper-state": "up"},
    }
    disp = format_cr_list_display([row], kind="TopoNode")
    card = disp["cards"][0]
    assert card["health"]["label"] == "Synced"
    assert card["health"]["level"] == "healthy"
    sync_chips = [c for c in card["chips"] if c["label"] == "Sync"]
    assert sync_chips and sync_chips[0]["value"] == "Synced"
    assert sync_chips[0]["tone"] == "ok"


def test_plan_list_topolink_for_fabric():
    plan = plan_list_query("show topolink for pod-1")
    assert plan
    args = plan.tool_calls[0]["arguments"]
    assert args["resource_type"] == "topolink"
    assert args["fabric"] == "pod-1"
