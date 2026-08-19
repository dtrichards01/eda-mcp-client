"""SRL LDP alias paths use ipv4.bindings metrics."""
from eda_mcp_client.web.eql_aliases import get_alias
from eda_mcp_client.web.eql_views import VIEWS_BY_KEY


def test_srl_ldp_alias_ipv4_bindings():
    a = get_alias("srl-ldp")
    assert a is not None
    assert "ipv4.bindings.received-prefix-fec" in a["eql"]
    assert not a.get("note_only")


def test_srl_ldp_bindings_parent_alias():
    a = get_alias("srl-ldp-bindings")
    assert a is not None
    assert a["eql"].endswith("ipv4.bindings")


def test_srl_ldp_view_keys():
    assert "srl_ldp_received_prefix_fec" in VIEWS_BY_KEY
    assert "ipv4.bindings" in VIEWS_BY_KEY["srl_ldp_received_prefix_fec"].eql
