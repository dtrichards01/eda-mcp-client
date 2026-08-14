"""Service route suggestions and prefetch."""
import re
from eda_mcp_client.web.service_detail import (
    is_service_detail_guidance_query,
    plan_service_detail_tool_call,
    service_detail_suggestions,
)


def test_show_ip_routes_prefetch_not_guidance():
    assert not is_service_detail_guidance_query("show ip routes")
    call = plan_service_detail_tool_call("show ip routes")
    assert call and call["arguments"]["view"] == "srl_route_table_ipv4"


def test_ip_prefix_suggestions_are_complete_eql():
    items = service_detail_suggestions("show ip prefixes", limit=4)
    assert items
    assert len(items) <= 4
    for item in items:
        assert item["eql"].startswith(".namespace.")
        # Curated views run through query_eda_view; normalized paths run as raw EQL.
        if item["tool"] == "query_eda_view":
            assert item["arguments"]["view"]
        else:
            assert item["tool"] == "run_eda_eql"
            assert item["arguments"]["eql"] == item["eql"]


def test_underlay_suggestions_not_all_evpn_types():
    items = service_detail_suggestions("show ip routes", limit=6)
    labels = {i["label"] for i in items}
    assert not any("Type 4" in lb for lb in labels)
    assert any("IPv4" in lb for lb in labels)
