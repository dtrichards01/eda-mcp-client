"""EQL guidance and autocomplete."""
from eda_mcp_client.web.eql_path_registry import (
    eql_autocomplete,
    is_eql_guidance_query,
    registry_suggestions,
)


def test_guidance_query_detection():
    assert is_eql_guidance_query("how would I check mac addresses")
    assert is_eql_guidance_query("how do I list alarms")
    assert not is_eql_guidance_query("show mac address-table")


def test_mac_address_suggestions():
    suggestions = registry_suggestions("how would I check mac addresses", limit=4)
    assert suggestions
    joined = " ".join(s["eql"].lower() for s in suggestions)
    assert "mac" in joined


def test_autocomplete_prefix():
    items = eql_autocomplete(".namespace.node.srl.network-instance.bridge-table", limit=5)
    assert items
    assert any("mac" in i["eql"].lower() for i in items)


def test_try_eql_guidance_reply():
    from eda_mcp_client.web.chat import try_eql_guidance_reply

    resp = try_eql_guidance_reply("how would I check mac addresses")
    assert resp is not None
    assert resp.get("eql_suggestions")
    assert "mac" in resp["reply"].lower()


def test_allocations_question_prefers_view_not_docs():
    from eda_mcp_client.web.knowledge_router import auto_knowledge_tool_calls
    from eda_mcp_client.web.query_resolver import resolve_prefetch_calls

    q = "what is eql for resource allocation"
    calls = resolve_prefetch_calls(q, [])
    assert calls
    assert calls[0]["name"] == "query_eda_view"
    assert calls[0]["arguments"]["view"] == "allocations"
    assert auto_knowledge_tool_calls(q)[0]["name"] != "read_eda_docs"


def test_format_eql_mac_table_columns():
    from eda_mcp_client.web.formatters import format_eql_result_display

    eql = ".namespace.node.srl.network-instance.bridge-table.mac-table.mac"
    rows = [{
        ".namespace.name": "clab-3-tier",
        ".namespace.node.name": "leaf-1",
        ".namespace.node.srl.network-instance.name": "bd-1",
        "address": "00:00:5E:00:01:01",
        "destination": "irb-interface",
        "destination-type": "irb-interface",
        "is-protected": False,
        "last-update": "Tue Aug 04 2026",
    }]
    display = format_eql_result_display({"structuredContent": {"data": rows}, "eql": eql}, eql)
    assert display["type"] == "table"
    assert "address" in " ".join(display["headers"]).lower() or "MAC" in " ".join(display["headers"])
    assert display["rows"][0]
