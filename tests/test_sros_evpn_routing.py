"""SROS EVPN ip-prefix CLI routing."""
from eda_mcp_client.web.query_resolver import resolve_prefetch_calls
from eda_mcp_client.web.service_detail import plan_service_detail_tool_call


def test_sros_cli_evpn_ip_prefix_prefetch():
    q = "show router bgp routes evpn ip-prefix"
    call = plan_service_detail_tool_call(q)
    assert call
    assert call["arguments"]["view"] == "sros_router_evpn_ip_prefix_routes"
    assert call["arguments"].get("_fallback_views")


def test_sros_cli_resolve_prefetch():
    calls = resolve_prefetch_calls("show router bgp routes evpn ip-prefix", [])
    assert calls
    assert calls[0]["arguments"]["view"] == "sros_router_evpn_ip_prefix_routes"
