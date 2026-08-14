"""Tests for generic CR list display."""
from eda_mcp_client.web.resource_list import format_cr_list_display
from eda_mcp_client.web.resource_context import names_from_assistant_content


def _row(name: str) -> dict:
    return {
        "kind": "Interface",
        "name": name,
        "metadata": {"namespace": "eda", "name": name},
        "spec": {"node": "leaf-1"},
        "status": {"oper-state": "up"},
    }


def test_cr_list_truncates_and_show_all_metadata():
    rows = [_row(f"if-{i}") for i in range(60)]
    disp = format_cr_list_display(rows, kind="Interface", max_cards=50)
    assert disp["truncated"] is True
    assert disp["total_count"] == 60
    assert disp["shown_count"] == 50
    assert len(disp["all_cards"]) == 60
    assert "Names (all):" in disp["markdown"]


def test_names_from_all_line():
    content = "**Interface(s)** — 60 row(s)\n\nNames: a, b…\n\nNames (all): if-1, if-2, if-3"
    names = names_from_assistant_content(content)
    assert names == ["if-1", "if-2", "if-3"]

def test_filter_cr_rows_by_node():
    from eda_mcp_client.web.resource_list import filter_cr_rows

    rows = [
        {"name": "eth-1", "spec": {"node": "leaf-1"}},
        {"name": "eth-2", "spec": {"node": "leaf-2"}},
    ]
    out = filter_cr_rows(rows, {"node": "leaf-1"})
    assert len(out) == 1
    assert out[0]["name"] == "eth-1"


def test_parse_interfaces_for_node():
    from eda_mcp_client.web.eql_filters import parse_query_filters

    f = parse_query_filters("show me all interfaces for leaf-1")
    assert f.node == "leaf-1"
    assert f.name is None

def test_parse_node_for_defaultbgppeer():
    from eda_mcp_client.web.eql_filters import parse_query_filters

    f = parse_query_filters("show defaultbgppeer for leaf-1")
    assert f.node == "leaf-1"
    assert f.name is None


def test_parse_node_on_keyword():
    from eda_mcp_client.web.eql_filters import parse_query_filters

    f = parse_query_filters("show interfaces on spine-1")
    assert f.node == "spine-1"


def test_parse_for_bd_stays_name():
    from eda_mcp_client.web.eql_filters import parse_query_filters

    f = parse_query_filters("show allocations for bd-1")
    assert f.name == "bd-1"
    assert f.node is None


def test_filter_cr_rows_node_endpoint():
    from eda_mcp_client.web.resource_list import filter_cr_rows

    rows = [
        {"name": "peer-1", "spec": {"nodeEndpoint": "leaf-2"}},
        {"name": "peer-2", "spec": {"node": "leaf-1"}},
    ]
    out = filter_cr_rows(rows, {"node": "leaf-2"})
    assert len(out) == 1
    assert out[0]["name"] == "peer-1"

def test_registry_plan_interfaces_for_node():
    from eda_mcp_client.web.eql_path_registry import registry_tool_plan
    from eda_mcp_client.web.query_resolver import plan_list_query

    for q in (
        "show interfaces for leaf-1",
        "show me all interfaces for leaf-1",
        "show interfaces on leaf-1",
    ):
        reg = registry_tool_plan(q)
        assert reg and reg["name"] == "list_eda_resources"
        assert reg["arguments"]["resource_type"] == "interface"
        assert reg["arguments"]["node"] == "leaf-1"

    plan = plan_list_query("show interfaces for leaf-1")
    assert plan and plan.tool_calls[0]["arguments"]["node"] == "leaf-1"

    all_plan = plan_list_query("show me all interfaces for leaf-1")
    args = all_plan.tool_calls[0]["arguments"]
    assert args["node"] == "leaf-1"
    assert args.get("show_all") is True


def test_registry_plan_defaultbgppeer_for_node():
    from eda_mcp_client.web.eql_path_registry import registry_tool_plan

    call = registry_tool_plan("show defaultbgppeer for leaf-1")
    assert call and call["name"] == "list_eda_resources"
    assert call["arguments"]["resource_type"] == "defaultbgppeer"
    assert call["arguments"]["node"] == "leaf-1"

