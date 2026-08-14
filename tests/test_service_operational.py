"""Service context operational follow-ups."""
from eda_mcp_client.web.query_resolver import resolve_prefetch_calls
from eda_mcp_client.web.service_operational import parse_route_afi, plan_service_operational_followup
from eda_mcp_client.web.services_overview import parse_service_context_from_conversation


def _vnet_thread():
    return [
        {"role": "user", "content": "show services"},
        {"role": "assistant", "content": "**Services Overview (name=vnet-1)** — 2 row(s)\n| Service | ... | Kind | Name |\n| vnet-1 | eda | l2-only | BridgeDomain | bd-1 |"},
    ]


def test_parse_context_vnet():
    ctx = parse_service_context_from_conversation(_vnet_thread())
    assert ctx.vnet == "vnet-1"
    assert "bd-1" in ctx.bridge_domains


def test_mac_table_followup():
    plan = plan_service_operational_followup("active mac table for this service", _vnet_thread())
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["arguments"]["view"] == "mac_table"
    assert plan.tool_calls[0]["arguments"]["filters"].get("network_instance") == "bd-1"


def test_route_table_disambiguation():
    plan = plan_service_operational_followup("show ip route table", _vnet_thread())
    assert plan and plan.ambiguous
    assert plan.suggestions


def test_route_table_ipv4():
    plan = plan_service_operational_followup("show ipv4 route table", _vnet_thread())
    assert plan and plan.tool_calls[0]["arguments"]["view"] == "srl_route_table_ipv4"


def test_route_table_both():
    assert parse_route_afi("show ipv4 and ipv6 route table") == "both"
    plan = plan_service_operational_followup("show ipv4 and ipv6 route table", _vnet_thread())
    views = [c["arguments"]["view"] for c in plan.tool_calls]
    assert "srl_route_table_ipv4" in views and "srl_route_table_ipv6" in views


def test_prefetch_mac_from_context():
    calls = resolve_prefetch_calls("mac table for this service", _vnet_thread())
    assert calls and calls[0]["arguments"]["view"] == "mac_table"


def test_resolve_route_disambiguation():
    # Unqualified "ip route table" resolves to IPv4; ipv6 needs to be asked for.
    calls = resolve_prefetch_calls("show ip route table", _vnet_thread())
    assert calls and calls[0]["name"] == "query_eda_view"
    assert calls[0]["arguments"]["view"] == "srl_route_table_ipv4"

    v6 = resolve_prefetch_calls("show ipv6 route table", _vnet_thread())
    assert v6 and v6[0]["arguments"]["view"] == "srl_route_table_ipv6"


def test_route_table_uses_router_not_bd():
    thread = [
        {"role": "user", "content": "show services"},
        {"role": "assistant", "content": "**Services Overview (name=vnet-1)**\n| vnet-1 | eda | BridgeDomain | bd-1 |\n| vnet-1 | eda | Router | router-1 |"},
    ]
    plan = plan_service_operational_followup("show ipv4 route table", thread)
    assert plan and plan.tool_calls
    ni = plan.tool_calls[0]["arguments"]["filters"].get("network_instance")
    assert ni == "router-1"


def test_extract_field_node_alias():
    from eda_mcp_client.web.eql_views import extract_field

    row = {".namespace.node.name": "leaf-1", "network-instance.name": "bd-1", "address": "aa:bb"}
    assert extract_field(row, ".namespace.node.name") == "leaf-1"
    assert extract_field(row, ".node.name") == "leaf-1"
    assert extract_field(row, ".namespace.node.srl.network-instance.name") == "bd-1"


def test_where_is_mac_learnt_direct():
    plan = plan_service_operational_followup("where is 00:11:22:33:44:55 learnt", [])
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["arguments"]["view"] == "mac_table"
    assert plan.tool_calls[0]["arguments"]["filters"]["mac_address"] == "00:11:22:33:44:55"


def test_where_is_prefix_learnt_direct():
    plan = plan_service_operational_followup("where is 10.0.0.0/24 learnt", [])
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["arguments"]["view"] == "srl_route_table_ipv4"
    assert plan.tool_calls[0]["arguments"]["filters"]["prefix"] == "10.0.0.0/24"


def test_prefix_lookup_from_context():
    thread = _vnet_thread() + [
        {"role": "assistant", "content": "Route table\n| Prefix |\n| 192.168.1.0/24 |"},
        {"role": "user", "content": "where is this prefix learnt"},
    ]
    plan = plan_service_operational_followup("where is this prefix learnt", thread)
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["arguments"]["filters"].get("prefix") == "192.168.1.0/24"


def test_mac_lookup_with_vnet_context():
    plan = plan_service_operational_followup(
        "where is aa:bb:cc:dd:ee:ff learnt for this service", _vnet_thread()
    )
    assert plan and plan.tool_calls
    f = plan.tool_calls[0]["arguments"]["filters"]
    assert f.get("mac_address") == "aa:bb:cc:dd:ee:ff"
    assert f.get("network_instance") == "bd-1"


def test_build_view_eql_mac_and_prefix_filters():
    from eda_mcp_client.web.eql_filters import QueryFilters, build_view_eql
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

    mac_eql = build_view_eql(
        VIEWS_BY_KEY["mac_table"],
        QueryFilters(mac_address="00:11:22:33:44:55", network_instance="bd-1"),
    )
    assert 'address = "00:11:22:33:44:55"' in mac_eql
    assert '.namespace.node.srl.network-instance.name = "bd-1"' in mac_eql

    route_eql = build_view_eql(
        VIEWS_BY_KEY["srl_route_table_ipv4"],
        QueryFilters(prefix="10.0.0.0/24"),
    )
    assert 'prefix = "10.0.0.0/24"' in route_eql


def test_default_ni_route_eql():
    from eda_mcp_client.web.eql_filters import QueryFilters, build_view_eql
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

    eql = build_view_eql(
        VIEWS_BY_KEY["srl_route_table_ipv4"],
        QueryFilters(network_instance="default"),
    )
    assert ".namespace.node.srl.network-instance.name" in eql
    assert 'name = "default"' in eql
    assert "ipv4-unicast.route" in eql


def test_mac_ni_field_in_eql():
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY
    assert ".namespace.node.srl.network-instance.name" in VIEWS_BY_KEY["mac_table"].eql
