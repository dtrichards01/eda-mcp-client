"""SRL vs SROS EVPN IP-prefix routing."""
from eda_mcp_client.web.service_detail import plan_evpn_ip_prefix_query


def test_sros_cli_routes_sros():
    call = plan_evpn_ip_prefix_query("show router bgp routes evpn ip-prefix")
    assert call["name"] == "query_eda_view"
    assert call["arguments"]["view"] == "sros_evpn_ip_prefix_routes"
    assert "sros_router_evpn_ip_prefix_routes" in call["arguments"]["_fallback_views"]


def test_srl_hint_routes_srl():
    call = plan_evpn_ip_prefix_query("srl evpn ip prefix routes")
    assert call["arguments"]["view"] == "srl_evpn_rt5_ip_prefix"


def test_ambiguous_disambiguates():
    call = plan_evpn_ip_prefix_query("evpn ip prefix routes")
    assert call["name"] == "_disambiguate_platform"
    assert len(call["arguments"]["options"]) == 2
