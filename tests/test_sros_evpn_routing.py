"""SROS EVPN ip-prefix CLI routing."""
from eda_mcp_client.web.query_resolver import resolve_prefetch_calls
from eda_mcp_client.web.service_detail import plan_service_detail_tool_call


def test_sros_cli_evpn_ip_prefix_prefetch():
    q = "show router bgp routes evpn ip-prefix"
    call = plan_service_detail_tool_call(q)
    assert call
    assert call["arguments"]["view"] == "sros_evpn_ip_prefix_routes"
    assert "sros_router_evpn_ip_prefix_routes" in call["arguments"]["_fallback_views"]


def test_sros_cli_resolve_prefetch():
    # A literal CLI command is answered by the CLI to EQL converter, which
    # maps it to the same VPRN route table the curated view queries.
    calls = resolve_prefetch_calls("show router bgp routes evpn ip-prefix", [])
    assert calls and calls[0]["name"] == "_cli_to_eql"
    suggestions = calls[0]["arguments"]["suggestions"]
    assert suggestions
    assert suggestions[0]["eql"].endswith("vprn.route-table.unicast.ipv4.route")
