"""Platform matrix: EVPN IP-prefix and normalization must not cross-map to fabric counts."""
from eda_mcp_client.web.platform_matrix import equivalents_for, matrix_entry_for


SRL_RT = ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route"
SRL_EVPN_T5 = (
    ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route"
)
SROS_VPRN = ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route"
SROS_EVPN_COUNTER = (
    ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
)
FABRIC_STATS = ".namespace.node.normal.fabrics_eda_nokia_com.v1.fabric.statistics"


def test_srl_route_table_maps_route_table_not_fabric_count():
    entry = matrix_entry_for(SRL_RT)
    assert entry is not None
    assert entry["id"] == "route-table-ipv4"
    kinds = {e["kind"] for e in equivalents_for(SRL_RT, "srl")}
    assert "normalized" not in kinds


def test_srl_evpn_ip_prefix_maps_dedicated_entry():
    entry = matrix_entry_for(SRL_EVPN_T5)
    assert entry is not None
    assert entry["id"] == "evpn-ip-prefix"
    eq = equivalents_for(SRL_EVPN_T5, "srl")
    plat = [e for e in eq if e.get("kind") == "platform"]
    assert len(plat) == 1
    assert "vprn.route-table" in plat[0]["eql"]
    proxy = [e for e in eq if e.get("kind") == "proxy"]
    assert proxy


def test_sros_vprn_maps_evpn_ip_prefix_and_offers_srl_t5():
    entry = matrix_entry_for(SROS_VPRN)
    assert entry is not None
    assert entry["id"] == "evpn-ip-prefix"
    eq = equivalents_for(SROS_VPRN, "sros")
    plat = [e for e in eq if e.get("kind") == "platform"]
    assert len(plat) == 1
    assert "ip-prefix-route" in plat[0]["eql"]


def test_sros_evpn_counter_does_not_match_per_route_evpn():
    entry = matrix_entry_for(SROS_EVPN_COUNTER)
    assert entry is None or entry.get("id") != "evpn-routes"


def test_fabric_stats_is_counter_only_entry():
    entry = matrix_entry_for(FABRIC_STATS)
    assert entry is not None
    assert entry["id"] == "fabric-active-routes"
    assert entry.get("counter_only")
