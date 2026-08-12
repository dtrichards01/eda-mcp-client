"""Resource detail card formatting."""
from eda_mcp_client.web.resource_detail import format_resource_detail_cards, should_use_resource_detail_cards
from eda_mcp_client.web.resource_status import oper_state, status_chips, status_sections


def test_status_chips_from_cr():
    cr = {"status": {"oper-state": "up", "phase": "Ready"}}
    chips = status_chips(cr)
    assert any(c["value"] == "up" for c in chips)


def test_resource_detail_cards_shape():
    cr = {
        "metadata": {"name": "peer-1", "namespace": "eda"},
        "kind": "DefaultBGPPeer",
        "status": {"sessionState": "established", "operationalState": "up"},
        "spec": {"node": "leaf-1", "peerAddress": "10.0.0.1"},
    }
    assert should_use_resource_detail_cards(cr)
    disp = format_resource_detail_cards(cr, "DefaultBGPPeer")
    assert disp["type"] == "resource_detail_cards"
    assert disp["name"] == "peer-1"
    assert disp["health"]["level"] in ("healthy", "unknown", "degraded", "unhealthy")
    assert disp["sections"]


def test_oper_state():
    assert oper_state({"status": {"oper-state": "up"}}) == "up"


def test_interface_status_sections():
    cr = {
        "metadata": {"name": "eth-1", "namespace": "eda"},
        "kind": "Interface",
        "status": {"oper-state": "up", "admin-state": "enable"},
        "spec": {"node": "leaf-1"},
    }
    sections = status_sections(cr)
    assert sections
    disp = format_resource_detail_cards(cr, "Interface")
    assert disp["sections"][0]["title"] in ("Status", "Configuration")


def test_spec_only_cr_gets_cards():
    cr = {"metadata": {"name": "x-1"}, "spec": {"node": "n1"}, "status": {}}
    assert should_use_resource_detail_cards(cr)
