"""Tests for generic CR detail routing and status cards."""
from eda_mcp_client.web.cr_detail import plan_cr_detail_from_context, plan_cr_detail_tool_call
from eda_mcp_client.web.fabric_detail import plan_fabric_followup_from_context
from eda_mcp_client.web.query_resolver import plan_detail_query, resolve_prefetch_calls
from eda_mcp_client.web.resource_detail import format_resource_detail_cards, should_use_resource_detail_cards
from eda_mcp_client.web.resource_status import oper_state, status_chips, status_sections


def _bgp_peer_cr():
    return {
        "metadata": {"name": "peer-1", "namespace": "eda"},
        "kind": "DefaultBGPPeer",
        "status": {"sessionState": "established", "operationalState": "up", "peerAddress": "10.0.0.1"},
        "spec": {"node": "leaf-1", "peerAddress": "10.0.0.1", "peerAS": 65001},
    }


def test_defaultbgppeer_detail_routing():
    call = plan_cr_detail_tool_call("show defaultbgppeer peer-1 detail")
    assert call is not None
    assert call["name"] == "get_eda_cr"
    assert call["arguments"]["resource_type"] == "defaultbgppeer"
    assert call["arguments"]["name"] == "peer-1"


def test_context_followup_after_bgp_list():
    prior = [
        {"role": "user", "content": "show defaultbgppeer"},
        {"role": "assistant", "content": "**DefaultBGPPeer(s)** — 5 row(s)\n\nNames: peer-1, peer-2, peer-3"},
    ]
    for q in ("show peer-1", "peer-1 detail", "show peer-1 detail"):
        plan = plan_cr_detail_from_context(q, prior)
        assert plan is not None, q
        tc = plan.tool_calls[0]
        assert tc["name"] == "get_eda_cr", q
        assert tc["arguments"]["name"] == "peer-1", q


def test_fabric_context_followup():
    prior = [
        {"role": "user", "content": "show fabrics"},
        {"role": "assistant", "content": "**Fabrics Overview** — 3 fabric(s)\n\n- **pod-1** (`Healthy`) · 14 parts"},
    ]
    plan = plan_fabric_followup_from_context("show pod-1", prior)
    assert plan is not None
    assert plan.tool_calls[0]["arguments"]["view"] == "fabrics_overview"
    assert plan.tool_calls[0]["arguments"]["filters"]["name"] == "pod-1"


def test_interface_detail_routing():
    call = plan_cr_detail_tool_call("show interface eth-1 detail")
    assert call is not None
    assert call["arguments"]["resource_type"] == "interface"
    assert call["arguments"]["name"] == "eth-1"


def test_isl_detail_routing():
    call = plan_cr_detail_tool_call("show isl isl-1 detail")
    assert call is not None
    assert call["arguments"]["resource_type"] == "isl"
    assert call["arguments"]["name"] == "isl-1"


def test_router_detail_routing():
    call = plan_cr_detail_tool_call("show router rtr-1 detail")
    assert call is not None
    assert call["arguments"]["resource_type"] == "router"


def test_topolink_context_followup():
    prior = [
        {"role": "user", "content": "show topolink"},
        {"role": "assistant", "content": "**TopoLink(s)** — 2 row(s)\n\nNames: link-a, link-b"},
    ]
    calls = resolve_prefetch_calls("show link-a", prior)
    assert calls
    assert calls[0]["name"] == "get_eda_cr"
    assert calls[0]["arguments"]["name"] == "link-a"


def test_status_sections_from_status_dict():
    cr = _bgp_peer_cr()
    sections = status_sections(cr)
    assert sections
    assert any(s["title"] == "Status" for s in sections)
    labels = {it["label"] for s in sections for it in s["items"]}
    assert any("session" in l.lower() for l in labels)


def test_resource_detail_cards_multiple_types():
    for kind in ("DefaultBGPPeer", "Interface", "ISL", "TopoLink", "Router"):
        cr = _bgp_peer_cr()
        cr["kind"] = kind
        assert should_use_resource_detail_cards(cr)
        disp = format_resource_detail_cards(cr, kind)
        assert disp["type"] == "resource_detail_cards"
        assert disp["sections"]


def test_oper_state_session():
    assert oper_state({"status": {"sessionState": "established"}}) == "established"


def test_plan_detail_query_still_works():
    plan = plan_detail_query("tell me more about vnet-1")
    assert plan and plan.tool_calls[0]["name"] == "get_eda_cr"
