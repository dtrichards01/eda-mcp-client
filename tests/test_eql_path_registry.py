"""EQL path registry routing."""
from eda_mcp_client.web.eql_path_registry import (
    match_registry,
    registry_tool_plan,
    registry_catalog,
)
from eda_mcp_client.web.query_resolver import is_eda_query, plan_list_query


def test_mac_table_registry_match():
    m = match_registry("show mac address-table")
    assert m and m.entry.key == "mac_table"


def test_alarms_registry_match():
    m = match_registry("show alarms")
    assert m and m.entry.view_key == "alarms_active"


def test_registry_plan_mac():
    call = registry_tool_plan("show mac address-table")
    assert call and call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "mac_table"


def test_registry_plan_route_eql():
    call = registry_tool_plan("show route table on node leaf-1")
    assert call and call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "srl_route_table_ipv4"
    assert call["arguments"]["filters"]["node"] == "leaf-1"


def test_cluster_registry():
    m = match_registry("cluster status")
    assert m and m.entry.surface == "cluster"


def test_catalog_api_shape():
    cat = registry_catalog()
    assert "surfaces" in cat and "curated" in cat
    assert any(s["key"] == "namespace_node_srl" for s in cat["surfaces"])


def test_prefetch_mac_via_list_query():
    assert is_eda_query("show mac address-table")
    plan = plan_list_query("show mac address-table")
    assert plan and plan.tool_calls[0]["arguments"].get("view") == "mac_table"


def test_path_segment_suggestions():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(".namespace")
    assert items
    paths = [i["eql"] for i in items]
    assert any(p.startswith(".namespace.") for p in paths)


def test_path_segment_filters_as_typed():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(".namespace.node")
    assert items
    assert all(i["eql"].lower().startswith(".namespace.node") for i in items)

def test_namespace_segment_suggestions_complete():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(".namespace.")
    segments = {i["eql"].removeprefix(".namespace.").rstrip(".") for i in items}
    expected = {
        "alarms",
        "allocations",
        "apps",
        "node",
        "resources",
        "topologies",
        "workflow",
    }
    assert expected.issubset(segments), f"missing {expected - segments}, got {segments}"


def test_cluster_segment_suggestions():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(".cluster.")
    segments = {i["eql"].removeprefix(".cluster.").rstrip(".") for i in items}
    expected = {"apps", "config-engine", "state-engine", "topologies"}
    assert expected.issubset(segments), f"missing {expected - segments}, got {segments}"

def test_root_segment_only_namespace_and_cluster():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    for q in [".", ".n", ".na", ".clu", ".name"]:
        items = eql_path_segment_suggestions(q)
        labels = {i["eql"] for i in items}
        norm = {lb.rstrip(".") for lb in labels}
        assert norm.issubset({".namespace", ".cluster"}), f"{q} -> {labels}"
        assert not any(".clu.ster" in i["eql"] or ".name.space" in i["eql"] for i in items)


def test_path_filter_suggestions_for_network_instance():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    path = ".namespace.node.srl.network-instance"
    r = eql_suggest(f"{path} --path")
    assert r["mode"] == "filter"
    assert r["suggestions"], "expected filter field suggestions"
    labels = {s.get("label", "") for s in r["suggestions"]}
    assert any("node" in lb.lower() or "network" in lb.lower() for lb in labels)
    first = r["suggestions"][0]["eql"]
    assert " where (" in first
    assert " where where" not in first

def test_cluster_segment_at_cursor_not_filter_noise():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    q = ".namespace.node.name"
    r = eql_suggest(q, cursor=len(".namespace.node."))
    assert r["mode"] == "path"
    labels = {s.get("label", "") for s in r["suggestions"]}
    assert "srl" in labels or "sros" in labels
    assert r["mode"] != "filter"


def test_partial_name_token_no_filter_fallback():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    r = eql_suggest(".namespace.node.name", cursor=len(".namespace.node.name"))
    assert r["mode"] == "path"
    assert not r["suggestions"] or all(
        s.get("completion_type") != "filter" for s in r["suggestions"]
    )


def test_cluster_dot_only_segments():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    r = eql_suggest(".cluster.", cursor=8)
    assert r["mode"] == "path"
    labels = {s.get("label", "") for s in r["suggestions"]}
    assert "config-engine" in labels
    assert not any(s.get("completion_type") == "filter" for s in r["suggestions"])


def test_segment_completion_carries_cursor():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(
        ".cluster.",
        full_query=".cluster.",
        path_start=0,
        path_end=8,
    )
    assert items
    first = items[0]
    assert first["eql"].startswith(".cluster.")
    assert first.get("cursor_after") > 0
    assert first.get("path_start") == 0

def test_alarm_leaf_path_filter_suggestions():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    path = ".namespace.alarms.v1.alarm"
    r = eql_suggest(path, cursor=len(path))
    assert r["suggestions"], "expected follow-up suggestions at leaf path"
    assert r["mode"] == "filter"
    labels = {s.get("label", "") for s in r["suggestions"]}
    assert any("Cleared" in lb or "where" in lb.lower() for lb in labels)


def test_alarm_trailing_dot_followup():
    from eda_mcp_client.web.eql_path_registry import eql_suggest

    q = ".namespace.alarms.v1.alarm."
    r = eql_suggest(q, cursor=len(q))
    assert r["suggestions"]
    assert any(
        s.get("eql") == ".namespace.alarms.v1.alarm" or "where" in s.get("label", "").lower()
        for s in r["suggestions"]
    )


def test_leaf_segment_no_trailing_dot():
    from eda_mcp_client.web.eql_path_registry import eql_path_segment_suggestions

    items = eql_path_segment_suggestions(
        ".namespace.alarms.v1.",
        full_query=".namespace.alarms.v1.",
        path_start=0,
        path_end=22,
    )
    alarm = [i for i in items if i.get("eql", "").endswith("alarm") or ".alarm" in i.get("eql", "")]
    assert alarm
    assert not alarm[0]["eql"].endswith("alarm.")
