"""Services overview routing and row building."""
import pytest

from eda_mcp_client.web.query_resolver import plan_list_query, plan_services_overview, resolve_prefetch_calls
from eda_mcp_client.web.services_overview import (
    ServicesOverviewFilters,
    apply_overview_filters,
    build_overview_rows,
    format_services_overview_display,
    group_overview_rows,
    is_services_overview_query,
    parse_services_overview_filters,
)


def test_show_services_routes_to_overview() -> None:
    assert is_services_overview_query("show services")
    plan = plan_list_query("show services")
    assert plan and plan.tool_calls
    call = plan.tool_calls[0]
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "services_overview"


def test_build_overview_rows_joins_state() -> None:
    vnets = [{
        "metadata": {"name": "vnet-1", "namespace": "eda"},
        "spec": {
            "bridgeDomains": [{"name": "bd-1"}],
            "routers": [{"name": "router-1"}],
            "vlans": [{"name": "vlan-100-vnet-1", "spec": {"bridgeDomain": "bd-1", "vlanID": "100"}}],
        },
    }]
    bd_states = {"bd-1": {"name": "bd-1", "spec": {"evi": 101, "vni": 200}}}
    rtr_states = {"router-1": {"name": "router-1", "spec": {"evi": 100, "vni": 201}}}
    rows = build_overview_rows(vnets, bd_states, rtr_states)
    assert len(rows) == 3
    bd_row = next(r for r in rows if r["kind"] == "BridgeDomain")
    assert bd_row["evi"] == "101"
    assert bd_row["vni"] == "200"
    vlan_row = next(r for r in rows if r["kind"] == "VLAN")
    assert vlan_row["vlan_id"] == "100"
    assert vlan_row["evi"] == "101"


def test_filter_kind_and_evi() -> None:
    rows = [
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-1", "detail": "—", "vlan_id": "—", "evi": "101", "vni": "200"},
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "Router", "component": "router-1", "detail": "—", "vlan_id": "—", "evi": "100", "vni": "201"},
    ]
    filt = parse_services_overview_filters("filter to bd")
    assert filt.kind == "bridgedomain"
    assert len(apply_overview_filters(rows, filt)) == 1
    evi_filt = ServicesOverviewFilters(evi="100")
    assert len(apply_overview_filters(rows, evi_filt)) == 1


def test_services_followup_from_context() -> None:
    prior = [
        {"role": "user", "content": "show services"},
        {"role": "assistant", "content": "**Services Overview** — 4 row(s)"},
    ]
    calls = resolve_prefetch_calls("filter to bd", prior)
    assert calls
    assert calls[0]["arguments"]["view"] == "services_overview"
    assert calls[0]["arguments"]["filters"]["kind"] == "bridgedomain"


@pytest.mark.asyncio
async def test_fetch_services_overview_mock() -> None:
    from eda_mcp_client.web.services_overview import fetch_services_overview

    async def mock_call(tool: str, args: dict):
        if tool == "list-eda-resources":
            return {"structuredContent": {"data": [{
                "metadata": {"name": "vnet-1", "namespace": "eda"},
                "spec": {"bridgeDomains": [{"name": "bd-1"}]},
            }]}}
        if tool == "eql" and "bridgedomainstate" in args.get("eql", ""):
            return {"structuredContent": {"data": [{"name": "bd-1", "spec": {"evi": 1, "vni": 2}}]}}
        if tool == "eql" and "routerstate" in args.get("eql", ""):
            return {"structuredContent": {"data": []}}
        return {"structuredContent": {"data": []}}

    payload = await fetch_services_overview(mock_call)
    assert payload["view"] == "services_overview"
    assert payload["structuredContent"]["data"][0]["evi"] == "1"

def test_service_details_routes_to_overview():
    from eda_mcp_client.web.services_overview import is_services_overview_query
    from eda_mcp_client.web.query_resolver import plan_list_query

    assert is_services_overview_query("show me service details")
    plan = plan_list_query("show me service details")
    assert plan and plan.tool_calls[0]["arguments"]["view"] == "services_overview"


def test_standalone_bd_in_overview():
    from eda_mcp_client.web.services_overview import build_overview_rows

    rows = build_overview_rows([], {"bd-orphan": {"name": "bd-orphan", "spec": {"evi": 9, "vni": 8}}}, {})
    assert len(rows) == 1
    assert rows[0]["component"] == "bd-orphan"
    assert rows[0]["service"] == "—"
    assert rows[0]["profile"] == "standalone"


def test_vni_not_get_cr_followup():
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls, plan_detail_query

    prior = [
        {"role": "user", "content": "show me service details"},
        {"role": "assistant", "content": "**Routers** — 5 row(s)"},
    ]
    assert plan_detail_query("vni") is None
    calls = resolve_prefetch_calls("vni", prior)
    assert calls and calls[0]["name"] == "query_eda_view"
    assert calls[0]["arguments"]["view"] == "services_overview"


def test_evi_vni_one_table_services_overview():
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    calls = resolve_prefetch_calls("show vni and evi in one table", [])
    assert calls
    assert calls[0]["arguments"]["view"] == "services_overview"

def test_show_me_services_not_router():
    from eda_mcp_client.web.cr_catalog import match_cr_from_query
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    assert match_cr_from_query("show me services") is None
    calls = resolve_prefetch_calls("show me services", [])
    assert calls[0]["arguments"]["view"] == "services_overview"


def test_vnet_details_routes_to_overview():
    from eda_mcp_client.web.services_overview import is_services_overview_query
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    assert is_services_overview_query("show me vnet details")
    calls = resolve_prefetch_calls("show me vnet details", [])
    assert calls[0]["arguments"]["view"] == "services_overview"


def test_vnet_details_named_filters_overview():
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    calls = resolve_prefetch_calls("show me vnet details vnet-1", [])
    assert calls[0]["arguments"]["view"] == "services_overview"
    assert calls[0]["arguments"]["filters"]["name"] == "vnet-1"


def test_show_vnet_details_vnet1_not_none():
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    calls = resolve_prefetch_calls("show vnet details vnet-1", [])
    assert calls
    assert calls[0]["arguments"]["view"] == "services_overview"
    assert calls[0]["arguments"]["filters"]["name"] == "vnet-1"


def test_build_overview_rows_includes_irb_and_routed():
    vnets = [{
        "metadata": {"name": "vnet-2", "namespace": "eda"},
        "spec": {
            "routers": [{"name": "router-2"}],
            "irbInterfaces": [{
                "name": "irb-1",
                "spec": {
                    "router": "router-2",
                    "bridgeDomain": "bd-2",
                    "ipAddresses": [{"ipv4Address": {"ipPrefix": "10.0.0.1/24"}}],
                },
            }],
            "routedInterfaces": [{
                "name": "lo-1",
                "spec": {
                    "router": "router-2",
                    "interface": "lo0",
                    "ipv4Addresses": [{"ipPrefix": "1.1.1.1/32"}],
                },
            }],
        },
    }]
    rows = build_overview_rows(vnets, {}, {"router-2": {"name": "router-2", "spec": {"evi": 1, "vni": 2}}})
    kinds = {r["kind"] for r in rows}
    assert "IRB" in kinds
    assert "RoutedInterface" in kinds
    irb = next(r for r in rows if r["kind"] == "IRB")
    assert "10.0.0.1/24" in irb["detail"]
    ri = next(r for r in rows if r["kind"] == "RoutedInterface")
    assert "1.1.1.1/32" in ri["detail"]


def test_group_overview_rows_by_vnet():
    rows = [
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-1", "detail": "—", "vlan_id": "—", "evi": "1", "vni": "2"},
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "Router", "component": "router-1", "detail": "—", "vlan_id": "—", "evi": "3", "vni": "4"},
        {"service": "—", "namespace": "eda", "profile": "standalone", "kind": "BridgeDomain", "component": "bd-x", "detail": "—", "vlan_id": "—", "evi": "9", "vni": "8"},
    ]
    vnets, standalone = group_overview_rows(rows)
    assert len(vnets) == 1
    assert vnets[0]["name"] == "vnet-1"
    assert len(vnets[0]["components"]) == 2
    assert len(standalone) == 1


def test_format_services_overview_cards_display():
    from eda_mcp_client.web.services_overview import format_services_overview_display

    payload = {
        "display_mode": "cards",
        "filters": {},
        "structuredContent": {"data": []},
        "groups": {
            "vnets": [{"name": "vnet-1", "namespace": "eda", "profile": "l2-irb", "components": [{"kind": "Router", "name": "r1", "detail": "—", "evi": "1", "vni": "2", "vlan_id": "—"}]}],
            "standalone": [],
        },
        "vnet_count": 1,
        "standalone_count": 0,
    }
    disp = format_services_overview_display(payload)
    assert disp["type"] == "service_cards"
    assert disp["vnets"][0]["name"] == "vnet-1"


def test_show_all_services_routes_to_overview():
    assert is_services_overview_query("show me all services")


def test_vlan_hidden_for_loopback():
    from eda_mcp_client.web.services_overview import _vlan_id_for_routed

    inner = {"type": "loopback", "vlanID": "pool", "router": "r1", "interface": "lo0"}
    assert _vlan_id_for_routed(inner, "lo-routed", "lo0") is None
    inner2 = {"type": "routed", "vlanID": "100", "router": "r1", "interface": "eth-1"}
    assert _vlan_id_for_routed(inner2, "ri-1", "eth-1") == "100"


def test_vnet_compare_summary():
    from eda_mcp_client.web.services_overview import finalize_vnet_groups

    vnets = [{
        "name": "vnet-1",
        "namespace": "eda",
        "profile": "l2-irb",
        "components": [
            {"kind": "BridgeDomain", "name": "bd-1", "status": "up"},
            {"kind": "Router", "name": "router-1", "status": "down", "evpn_ip_prefix_count": 3},
            {"kind": "VLAN", "name": "vlan-100"},
        ],
    }]
    finalize_vnet_groups(vnets)
    summary = vnets[0]["compare_summary"]
    assert summary["counts"]["BridgeDomain"] == 1
    assert summary["counts"]["Router"] == 1
    assert summary["oper"]["ok"] == 1
    assert summary["oper"]["bad"] == 1
    assert summary["evpn_prefix_routes"] == 3
    assert vnets[0]["health"]["level"] == "bad"
    assert any(c["label"] == "EVPN routes" for c in vnets[0]["chips"])


def test_group_overview_rows_includes_compare_summary():
    rows = [
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-1", "detail": "—", "vlan_id": "—", "evi": "1", "vni": "2"},
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "Router", "component": "router-1", "detail": "—", "vlan_id": "—", "evi": "3", "vni": "4"},
    ]
    vnets, _ = group_overview_rows(rows)
    assert "compare_summary" in vnets[0]
    assert vnets[0]["compare_summary"]["counts"]["BridgeDomain"] == 1
    assert vnets[0]["health"]["label"]


def test_format_services_cards_adds_compare_summary():
    rows = [
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-1", "detail": "—", "vlan_id": "—", "evi": "1", "vni": "2"},
    ]
    vnets, standalone = group_overview_rows(rows)
    for v in vnets:
        v.pop("compare_summary", None)
        v.pop("health", None)
        v.pop("chips", None)
    disp = format_services_overview_display({
        "structuredContent": {"data": rows},
        "groups": {"vnets": vnets, "standalone": standalone},
        "display_mode": "cards",
        "vnet_count": 1,
    })
    assert disp["type"] == "service_cards"
    assert disp["vnets"][0]["compare_summary"]["counts"]["BridgeDomain"] == 1
    assert disp["vnets"][0]["health"]["label"]

def test_vnet_compare_summary_scalar_fields_differ():
    from eda_mcp_client.web.services_overview import finalize_vnet_groups

    vnets = [
        {
            "name": "vnet-1",
            "namespace": "eda",
            "profile": "l2-irb",
            "components": [
                {"kind": "BridgeDomain", "name": "bd-1", "evi": "1", "vni": "100"},
                {"kind": "Router", "name": "router-1", "evi": "1", "vni": "100"},
                {"kind": "VLAN", "name": "vlan-100", "vlan_id": "100", "evi": "1", "vni": "100"},
            ],
        },
        {
            "name": "vnet-2",
            "namespace": "eda",
            "profile": "l2-irb",
            "components": [
                {"kind": "BridgeDomain", "name": "bd-2", "evi": "2", "vni": "200"},
                {"kind": "Router", "name": "router-2", "evi": "2", "vni": "200"},
                {"kind": "VLAN", "name": "vlan-200", "vlan_id": "200", "evi": "2", "vni": "200"},
            ],
        },
    ]
    finalize_vnet_groups(vnets)
    f1 = vnets[0]["compare_summary"]["fields"]
    f2 = vnets[1]["compare_summary"]["fields"]
    assert f1["bd_evi"] == "1"
    assert f2["bd_evi"] == "2"
    assert f1["bd_vni"] == "100"
    assert f2["bd_vni"] == "200"
    assert f1["router_evi"] == "1"
    assert f2["router_evi"] == "2"
    assert f1["vlan_ids"] == "100"
    assert f2["vlan_ids"] == "200"
    assert f1["bd_evi"] != f2["bd_evi"]
    assert f1["bd_vni"] != f2["bd_vni"]


def test_group_overview_rows_compare_fields_from_rows():
    rows = [
        {"service": "vnet-1", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-1", "detail": "—", "vlan_id": "—", "evi": "1", "vni": "100"},
        {"service": "vnet-2", "namespace": "eda", "profile": "l2-only", "kind": "BridgeDomain", "component": "bd-2", "detail": "—", "vlan_id": "—", "evi": "2", "vni": "200"},
    ]
    vnets, _ = group_overview_rows(rows)
    by_name = {v["name"]: v["compare_summary"]["fields"] for v in vnets}
    assert by_name["vnet-1"]["bd_evi"] == "1"
    assert by_name["vnet-2"]["bd_evi"] == "2"
    assert by_name["vnet-1"]["bd_vni"] != by_name["vnet-2"]["bd_vni"]

def test_enrich_service_cards_nodes_and_ips():
    from eda_mcp_client.web.services_overview import (
        _apply_active_nodes_to_vnets,
        _ip_by_name,
        _merge_ip_maps,
        _nodes_by_name,
        _set_component_ip,
        finalize_vnet_groups,
        group_overview_rows,
    )

    bd_rows = [
        {"name": "bd-1", ".namespace.node.name": "leaf-1"},
        {"name": "bd-1", ".namespace.node.name": "leaf-2"},
    ]
    ri_rows = [
        {"name": "ri-1", ".namespace.node.name": "leaf-1", "spec": {"ipv4Addresses": [{"ipPrefix": "10.1.1.1/24"}]}},
    ]
    bd_nodes = _nodes_by_name(bd_rows)
    ri_ips = _merge_ip_maps(_ip_by_name(ri_rows))
    assert sorted(bd_nodes["bd-1"]) == ["leaf-1", "leaf-2"]
    assert ri_ips["ri-1"] == ["10.1.1.1/24"]

    rows = [
        {
            "service": "vnet-1", "namespace": "eda", "profile": "l2-only",
            "kind": "BridgeDomain", "component": "bd-1", "detail": "—",
            "vlan_id": "—", "evi": "1", "vni": "2",
        },
        {
            "service": "vnet-1", "namespace": "eda", "profile": "l2-only",
            "kind": "RoutedInterface", "component": "ri-1", "detail": "router=r1, if=eth-1, ip=—",
            "vlan_id": "100", "evi": "—", "vni": "—", "iface_type": "routed",
        },
    ]
    vnets, _ = group_overview_rows(rows)
    comp_bd = next(c for c in vnets[0]["components"] if c["kind"] == "BridgeDomain")
    comp_bd["active_nodes"] = sorted(bd_nodes["bd-1"])
    comp_bd["nodes"] = ", ".join(comp_bd["active_nodes"])
    comp_ri = next(c for c in vnets[0]["components"] if c["kind"] == "RoutedInterface")
    _set_component_ip(comp_ri, ri_ips["ri-1"])
    _apply_active_nodes_to_vnets(vnets)
    finalize_vnet_groups(vnets)

    assert vnets[0]["active_nodes"] == ["leaf-1", "leaf-2"]
    assert comp_ri["ip_prefix"] == "10.1.1.1/24"
    assert "leaf-1" in vnets[0]["compare_summary"]["fields"]["active_nodes"]
    assert any(c.get("label") == "Nodes" for c in vnets[0]["chips"])


def test_build_overview_rows_sets_ip_prefix():
    vnets = [{
        "metadata": {"name": "vnet-3", "namespace": "eda"},
        "spec": {
            "routedInterfaces": [{
                "name": "lo-1",
                "spec": {
                    "router": "router-1",
                    "interface": "lo0",
                    "ipv6Addresses": [{"ipPrefix": "fd00::1/128"}],
                },
            }],
        },
    }]
    rows = build_overview_rows(vnets, {}, {})
    ri = next(r for r in rows if r["kind"] == "RoutedInterface")
    assert ri["ip_prefix"] == "fd00::1/128"
