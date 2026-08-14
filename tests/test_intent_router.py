"""Intent router tests."""
from eda_mcp_client.web.intent_router import route_query


def test_show_services_prefetch():
    r = route_query("show me all services", [])
    assert r.branch == "prefetch"
    assert r.tool_calls
    assert r.tool_calls[0]["arguments"]["view"] == "services_overview"
    assert r.reasoning


def test_sros_evpn_prefetch():
    r = route_query("show router bgp routes evpn ip-prefix", [])
    assert r.branch == "prefetch"
    # Literal CLI goes to the converter; EDA-domain phrasing keeps its card.
    assert r.tool_calls[0]["name"] == "_cli_to_eql"
    assert r.eql_suggestions


def test_router_interconnects_keeps_dci_card():
    r = route_query("show router interconnects", [])
    assert r.branch == "prefetch"
    assert r.tool_calls[0]["name"] == "query_eda_view"


def test_general_branch():
    r = route_query("tell me a short joke about penguins", [])
    assert r.branch == "general"


def test_eda_guidance_on_miss_has_reasoning():
    r = route_query("check something on the fabric maybe", [])
    assert r.branch in ("guidance", "agent", "prefetch")
    assert r.reasoning
