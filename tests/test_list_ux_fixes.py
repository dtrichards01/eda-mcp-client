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
    box = card.get("node_state_box") or {}
    assert box.get("label") == "Node state"
    assert box.get("value") == "Synced"
    assert box.get("tone") == "ok"
    assert not any(c.get("label") == "Sync" for c in card["chips"])
    assert not any("node state" in str(c.get("label", "")).lower() for c in card["chips"])


def test_plan_list_topolink_for_fabric():
    plan = plan_list_query("show topolink for pod-1")
    assert plan
    args = plan.tool_calls[0]["arguments"]
    assert args["resource_type"] == "topolink"
    assert args["fabric"] == "pod-1"


def test_toponode_compare_summary():
    row = {
        "kind": "TopoNode",
        "name": "leaf-1",
        "metadata": {
            "namespace": "eda",
            "name": "leaf-1",
            "labels": {"eda.nokia.com/role": "leaf"},
        },
        "spec": {
            "operatingSystem": "srl",
            "productionAddress": {"ipv4": "192.168.1.1"},
        },
        "status": {"sync-state": "Synced", "oper-state": "up", "node-state": "ready"},
    }
    disp = format_cr_list_display([row], kind="TopoNode")
    assert disp.get("compare_mode") == "toponode"
    card = disp["cards"][0]
    assert card.get("compare_key") == "TopoNode:eda/leaf-1"
    summary = card.get("compare_summary") or {}
    fields = summary.get("fields") or {}
    assert fields["platform"] == "srl"
    assert fields["role"] == "leaf"
    assert fields["sync_state"] == "Synced"
    assert fields["oper_state"] == "up"
    assert fields["address"] == "192.168.1.1"
    assert summary.get("oper", {}).get("ok") == 1

def test_toponode_sync_flat_key_and_not_synced():
    row = {
        "kind": "TopoNode",
        "name": "leaf-2",
        "metadata": {"namespace": "eda", "name": "leaf-2"},
        "status.sync-state": "NotSynced",
        "status.oper-state": "up",
    }
    disp = format_cr_list_display([row], kind="toponode")
    card = disp["cards"][0]
    assert card["sync_accent"] == "bad"
    assert card["health"]["level"] == "unhealthy"
    box = card.get("node_state_box") or {}
    assert box.get("value") == "NotSynced"
    assert box.get("tone") == "bad"
    oper_chips = [c for c in card["chips"] if str(c.get("label", "")).lower().startswith("oper")]
    assert oper_chips and oper_chips[0]["value"] == "up"


def test_oper_state_not_sync_state():
    from eda_mcp_client.web.resource_status import oper_state, sync_state

    row = {"status": {"sync-state": "Synced", "oper-state": "up"}}
    assert sync_state(row) == "Synced"
    assert oper_state(row) == "up"


def test_sync_tone_mapping():
    from eda_mcp_client.web.resource_status import sync_tone

    assert sync_tone("Synced") == "ok"
    assert sync_tone("NotSynced") == "bad"
    assert sync_tone("OutOfSync") == "bad"
    assert sync_tone("Syncing") == "warn"
    assert sync_tone("unknown") == "warn"


def test_toponode_node_state_fallback_when_sync_missing():
    row = {
        "kind": "TopoNode",
        "name": "leaf-3",
        "metadata": {"namespace": "eda", "name": "leaf-3"},
        "status": {"node-state": "Synced", "oper-state": "up"},
    }
    disp = format_cr_list_display([row], kind="TopoNode")
    card = disp["cards"][0]
    box = card.get("node_state_box") or {}
    assert box.get("value") == "Synced"
    assert box.get("tone") == "ok"
    assert not any("node state" in str(c.get("label", "")).lower() for c in card["chips"])

def test_interface_member_oper_state_card():
    row = {
        "kind": "Interface",
        "name": "eth-1",
        "metadata": {"namespace": "eda", "name": "eth-1"},
        "status": {
            "members": [
                {"node": "leaf-1", "operationalState": "up"},
                {"node": "leaf-2", "operationalState": "down"},
            ]
        },
    }
    disp = format_cr_list_display([row], kind="Interface")
    card = disp["cards"][0]
    assert card["health"]["label"].lower() == "down"
    assert card["health"]["level"] == "unhealthy"
    oper_chips = [c for c in card["chips"] if str(c.get("label", "")).lower().startswith("oper")]
    assert oper_chips and oper_chips[0]["value"].lower() == "down"
    assert oper_chips[0]["tone"] == "bad"

