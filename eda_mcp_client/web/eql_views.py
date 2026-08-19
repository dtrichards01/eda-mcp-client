"""Field-specific EQL views: natural-language aliases → EQL + table columns."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from eda_mcp_client.web.eql_compose import (
    compose_service_field_plans,
    parse_requested_fields,
    resolve_composed_view,
)
from eda_mcp_client.web.eql_filters import (
    QueryFilters,
    allocation_key_for_name,
    build_view_eql,
    is_allocations_query,
    is_bridge_name,
    is_router_name,
    parse_query_filters,
)


@dataclass
class EQLPlan:
    view: "EQLView"
    filters: QueryFilters

    @property
    def eql(self) -> str:
        return build_view_eql(self.view, self.filters)


@dataclass(frozen=True)
class EQLColumn:
    path: str
    header: str


@dataclass(frozen=True)
class EQLView:
    key: str
    label: str
    eql: str
    columns: tuple[EQLColumn, ...]
    aliases: tuple[str, ...]
    description: str = ""
    name_filter_field: str = "name"
    supports_pool_filter: bool = False

    def column_spec(self) -> list[dict[str, str]]:
        return [{"path": c.path, "header": c.header} for c in self.columns]


_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    ".node.name": (".namespace.node.name", "node.name", ".node.name"),
    "prefix": ("prefix", "ipv4-prefix", "ipv6-prefix"),
    "ipv4-prefix": ("prefix", "ipv4-prefix"),
    "ipv6-prefix": ("prefix", "ipv6-prefix"),
    "network-instance.name": (".namespace.node.srl.network-instance.name", "network-instance.name", "name"),
    ".namespace.node.srl.network-instance.name": (".namespace.node.srl.network-instance.name", "network-instance.name", "name"),
}


def _walk_dotted(row: dict[str, Any], path: str) -> Any:
    val_any: Any = row
    for part in path.lstrip(".").split("."):
        if not isinstance(val_any, dict):
            return None
        val_any = val_any.get(part)
    return val_any


def extract_field(row: dict[str, Any], path: str) -> Any:
    """Read a dotted field from an EQL row; unwraps {autonomousSystem: N} AS objects."""
    candidates = _FIELD_ALIASES.get(path, (path,))
    val = None
    for candidate in candidates:
        if candidate.startswith("."):
            val = row.get(candidate)
        else:
            val = row.get(candidate)
            if val is None:
                val = _walk_dotted(row, candidate)
        if val is not None:
            break
    if val is None and path in ("network-instance.name", ".namespace.node.srl.network-instance.name"):
        for key in (".namespace.node.srl.network-instance.name", "network-instance.name", "name"):
            val = row.get(key)
            if val is not None:
                break
        if val is None:
            ni = row.get("network-instance")
            if isinstance(ni, dict):
                val = ni.get("name")
    if isinstance(val, dict) and "autonomousSystem" in val:
        return val.get("autonomousSystem")
    return val


# Add views here: key, EQL with fields [...], short column headers, natural-language aliases.
EQL_VIEWS: tuple[EQLView, ...] = (
    EQLView(
        key="bridgedomain_vni",
        label="BridgeDomain VNIs",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomain "
            "fields [name, .namespace.name, status.vni]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Name"),
            EQLColumn("status.vni", "VNI"),
        ),
        aliases=(
            "bridge domain vni",
            "bridgedomain vni",
            "bd vni",
            "l2 vni",
            "vnet vni",
            "vn vni",
            "status.vni",
            "vni for bridge",
            "vni for bridgedomain",
        ),
        description="VNI values assigned to bridge domains (L2/VNet segments).",
    ),
    EQLView(
        key="router_vni",
        label="Router VNIs",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.router "
            "fields [name, .namespace.name, status.vni]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Router"),
            EQLColumn("status.vni", "VNI"),
        ),
        aliases=(
            "router vni",
            "router vnis",
            "l3 vni",
            "layer 3 vni",
            "l3 service vni",
            "service router vni",
            "vni for router",
            "vni for routers",
        ),
        description="VNI values on L3 service routers.",
    ),
    EQLView(
        key="bridgedomainstate_evi",
        label="BridgeDomain State EVI",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomainstate "
            "fields [name, .namespace.name, spec.evi]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Bridge Domain"),
            EQLColumn("spec.evi", "EVI"),
        ),
        aliases=(
            "bridge domain evi",
            "bridgedomain evi",
            "bridgedomainstate evi",
            "bd evi",
            "l2 evi",
            "evi for bridge",
            "evi for bridgedomain",
            "bridge evi",
            "evi bridge domain",
            "status.evi bridge",
            "evi values",
            "evi value",
        ),
        description="EVI values from BridgeDomainState (spec.evi).",
    ),
    EQLView(
        key="routerstate_evi",
        label="Router State EVI",
        eql=(
            ".namespace.resources.cr.services_eda_nokia_com.v2.routerstate "
            "fields [name, .namespace.name, spec.evi]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Router"),
            EQLColumn("spec.evi", "EVI"),
        ),
        aliases=(
            "router evi",
            "router evis",
            "routerstate evi",
            "evi for router",
            "evi for routers",
            "l3 evi",
            "service router evi",
            "status.evi router",
            "evi values",
            "evi value",
        ),
        description="EVI values from RouterState (spec.evi).",
    ),

    EQLView(
        key="allocations",
        label="Resource Allocations",
        eql=(
            ".namespace.allocations.v1.template.instance.allocation "
            "fields [key, allocation, .namespace.allocations.v1.template.name, "
            ".namespace.allocations.type, .namespace.name]"
        ),
        columns=(
            EQLColumn("key", "Key"),
            EQLColumn("allocation", "Value"),
            EQLColumn(".namespace.allocations.v1.template.name", "Pool"),
            EQLColumn(".namespace.allocations.type", "Type"),
            EQLColumn(".namespace.name", "Namespace"),
        ),
        aliases=(
            "allocations",
            "allocated resources",
            "resource allocations",
            "show allocations",
            "list allocations",
            "allocation table",
            "pool allocations",
            "allocated resource",
        ),
        description="Index/IP allocations from .namespace.allocations (filter by name or pool).",
        name_filter_field="key",
    ),

    EQLView(
        key="bgp_peer_as",
        label="BGP Peer AS Numbers",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer "
            "fields [name, .namespace.name, spec.peerAS, spec.localAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.peerAS", "Peer AS"),
            EQLColumn("spec.localAS", "Local AS"),
        ),
        aliases=(
            "bgp peer as",
            "bgp peer asn",
            "bgp as numbers",
            "bgp as number",
            "peer as",
            "peer asn",
            "as numbers for bgp",
            "autonomous system",
            "autonomous systems",
            "list as numbers",
            "show as numbers",
            "bgp peers as",
        ),
        description="BGP peer local and peer autonomous system numbers (short AS columns).",
    ),
    EQLView(
        key="bgp_peer_peer_as_only",
        label="BGP Peer AS (peer only)",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer "
            "fields [name, .namespace.name, spec.peerAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.peerAS", "Peer AS"),
        ),
        aliases=(
            "peer as only",
            "just peer as",
            "only peer as",
            "list peer as",
        ),
        description="Peer AS numbers only (no local AS).",
    ),
    EQLView(
        key="interface_oper_state",
        label="Interface Oper State",
        eql=(
            ".namespace.resources.cr.interfaces_eda_nokia_com.v1.interface "
            "fields [name, .namespace.name, spec.node, status.oper-state]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Interface"),
            EQLColumn("spec.node", "Node"),
            EQLColumn("status.oper-state", "Oper State"),
        ),
        aliases=(
            "interface oper state",
            "interface operational state",
            "oper state",
        ),
        description="Interface operational state per node.",
    ),
    EQLView(
        key="bgp_peer_session_state",
        label="BGP Peer Session State",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.bgppeer "
            "fields [name, .namespace.name, spec.node, spec.peerAddress, "
            "status.sessionState, status.operationalState, status.peerAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.node", "Node"),
            EQLColumn("spec.peerAddress", "Peer Address"),
            EQLColumn("status.sessionState", "Session State"),
            EQLColumn("status.operationalState", "Oper State"),
            EQLColumn("status.peerAS", "Peer AS"),
        ),
        aliases=(
            "bgp session state",
            "bgp sessions state",
            "bgp peer session state",
            "bgp peer session",
            "bgp session status",
            "bgp peer status",
            "bgp established",
            "bgp peers established",
            "show bgp peers",
            "show bgp sessions",
        ),
        description="Operational BGP peer session state (Established, Idle, etc.).",
        name_filter_field="name",
    ),
    EQLView(
        key="default_bgp_peer_session_state",
        label="Default BGP Peer Session State",
        eql=(
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer "
            "fields [name, .namespace.name, spec.node, spec.peerAddress, "
            "status.sessionState, status.operationalState, status.peerAS]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Peer"),
            EQLColumn("spec.node", "Node"),
            EQLColumn("spec.peerAddress", "Peer Address"),
            EQLColumn("status.sessionState", "Session State"),
            EQLColumn("status.operationalState", "Oper State"),
            EQLColumn("status.peerAS", "Peer AS"),
        ),
        aliases=(
            "default bgp peer session state",
            "default bgp session state",
            "default bgp peer status",
        ),
        description="Operational DefaultBGP peer session state.",
        name_filter_field="name",
    ),
    EQLView(
        key="mac_table",
        label="MAC Address Table",
        eql=(
            ".namespace.node.srl.network-instance.bridge-table.mac-table.mac "
            "fields [address, destination, type, last-update, .namespace.node.name, .namespace.node.srl.network-instance.name]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("address", "MAC Address"),
            EQLColumn("destination", "Destination"),
            EQLColumn("type", "Type"),
            EQLColumn("last-update", "Last Update"),
        ),
        aliases=(
            "mac address table",
            "mac address-table",
            "mac table",
            "mac-table",
            "mactable",
            "bridge table mac",
            "show mac",
            "active mac table",
            "active mac",
            "fdb",
            "forwarding database",
        ),
        description=(
            "SR Linux MAC entries from node state "
            "(network-instance bridge-table mac-table mac). Filter: node leaf-1, for bd-1."
        ),
    ),
    EQLView(
        key="alarms_active",
        label="Active Alarms",
        eql=(
            '.namespace.alarms.v1.alarm fields [name, severity, description, cleared, resource, '
            '.namespace.name] where (cleared = "false")'
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Alarm"),
            EQLColumn("severity", "Severity"),
            EQLColumn("description", "Description"),
            EQLColumn("resource", "Resource"),
            EQLColumn("cleared", "Cleared"),
        ),
        aliases=(
            "alarms",
            "alarm",
            "active alarms",
            "open alarms",
            "uncleared alarms",
            "show alarms",
            "list alarms",
        ),
        description="Operational alarms (uncleared) from .namespace.alarms.v1.alarm.",
        name_filter_field="name",
    ),
    EQLView(
        key="alarms_all",
        label="All Alarms",
        eql=(
            ".namespace.alarms.v1.alarm fields [name, severity, description, cleared, resource, "
            ".namespace.name]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Alarm"),
            EQLColumn("severity", "Severity"),
            EQLColumn("description", "Description"),
            EQLColumn("resource", "Resource"),
            EQLColumn("cleared", "Cleared"),
        ),
        aliases=(
            "all alarms",
            "cleared alarms",
            "alarm history",
        ),
        description="All operational alarms including cleared.",
        name_filter_field="name",
    ),
    EQLView(
        key="srl_route_table_ipv4",
        label="SR Linux IPv4 Route Table",
        eql=(
            ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ipv4-prefix", "Prefix"),
            EQLColumn("route-type", "Route Type"),
            EQLColumn("next-hop", "Next Hop"),
        ),
        aliases=(
            "ipv4 route table",
            "ipv4 routes",
            "ip v4 route table",
            "ipv4 unicast routes",
        ),
        description="SR Linux IPv4 unicast routes (network-instance route-table ipv4-unicast).",
    ),
    EQLView(
        key="srl_route_table_ipv6",
        label="SR Linux IPv6 Route Table",
        eql=(
            ".namespace.node.srl.network-instance.route-table.ipv6-unicast.route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("prefix", "Prefix"),
            EQLColumn("route-type", "Route Type"),
            EQLColumn("next-hop", "Next Hop"),
        ),
        aliases=(
            "ipv6 route table",
            "ipv6 routes",
            "ip v6 route table",
            "ipv6 unicast routes",
        ),
        description="SR Linux IPv6 unicast routes (network-instance route-table ipv6-unicast).",
    ),
    EQLView(
        key="srl_route_table",
        label="SR Linux Route Table",
        eql=(
            ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ipv4-prefix", "Prefix"),
            EQLColumn("route-type", "Route Type"),
            EQLColumn("next-hop", "Next Hop"),
        ),
        aliases=(
            "route table",
            "routing table",
            "ip route table",
            "ip routes",
            "underlay routes",
            "underlay route table",
            "show routes",
        ),
        description="SR Linux route table — prefer srl_route_table_ipv4 or ipv6 when AFI is known.",
    ),
    EQLView(
        key="srl_evpn_rt1_ead",
        label="EVPN Type 1 (Ethernet AD)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ethernet-ad-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 1", "ethernet ad routes", "ead routes"),
        description="SR Linux EVPN type 1 Ethernet Auto-Discovery routes.",
    ),
    EQLView(
        key="srl_evpn_rt2_mac_ip",
        label="EVPN Type 2 (MAC/IP)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.mac-ip-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("mac-address", "MAC"),
            EQLColumn("ip-address", "IP"),
            EQLColumn("route-distinguisher", "RD"),
            EQLColumn("esi", "ESI"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 2", "mac ip routes", "mac-ip routes"),
        description="SR Linux EVPN type 2 MAC/IP routes (path-only; UI shows all returned fields).",
    ),
    EQLView(
        key="srl_evpn_rt3_imet",
        label="EVPN Type 3 (IMET)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.imet-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 3", "imet routes"),
        description="SR Linux EVPN type 3 IMET routes.",
    ),
    EQLView(
        key="srl_evpn_rt4_es",
        label="EVPN Type 4 (Ethernet Segment)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ethernet-segment-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 4", "ethernet segment routes", "esi routes"),
        description="SR Linux EVPN type 4 Ethernet Segment routes.",
    ),
    EQLView(
        key="srl_evpn_rt5_ip_prefix",
        label="EVPN Type 5 (IP Prefix)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ip-prefix", "Prefix"),
            EQLColumn("ip-prefix-length", "Len"),
            EQLColumn("route-distinguisher", "RD"),
            EQLColumn("gateway-ip", "GW"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=(
            "evpn type 5",
            "ip prefix routes",
            "ip-prefix routes",
            "advertised ip prefixes",
            "ip prefixes advertised",
        ),
        description="SR Linux EVPN type-5 IP-prefix routes (local-rib default). Path-only; UI shows all returned fields.",
    ),
    EQLView(
        key="srl_evpn_rt5_ip_prefix_local",
        label="EVPN Type 5 (IP Prefix local-rib)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ip-prefix", "Prefix"),
            EQLColumn("ip-prefix-length", "Len"),
            EQLColumn("route-distinguisher", "RD"),
            EQLColumn("gateway-ip", "GW"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 5 local", "local-rib ip-prefix", "srl evpn local-rib type 5"),
        description="SR Linux EVPN type-5 IP prefix routes (local-rib). Path-only; UI shows all returned fields.",
    ),
    EQLView(
        key="srl_evpn_rt5_ip_prefix_rib_in",
        label="EVPN Type 5 (IP Prefix rib-in-post)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ip-prefix-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ip-prefix", "Prefix"),
            EQLColumn("ip-prefix-length", "Len"),
            EQLColumn("route-distinguisher", "RD"),
            EQLColumn("gateway-ip", "GW"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 5 rib-in", "rib-in-post ip-prefix"),
        description="SR Linux EVPN type-5 IP prefix routes (rib-in-post). Path-only; UI shows all returned fields.",
    ),
    EQLView(
        key="srl_evpn_rt5_ip_prefix_rib_out",
        label="EVPN Type 5 (IP Prefix rib-out-post)",
        eql=(
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(".namespace.node.srl.network-instance.name", "Network Instance"),
            EQLColumn("ip-prefix", "Prefix"),
            EQLColumn("ip-prefix-length", "Len"),
            EQLColumn("route-distinguisher", "RD"),
            EQLColumn("gateway-ip", "GW"),
            EQLColumn("neighbor", "Neighbor"),
            EQLColumn("valid-route", "Valid"),
            EQLColumn("best-route", "Best"),
        ),
        aliases=("evpn type 5 rib-out", "rib-out-post ip-prefix", "advertised type 5"),
        description="SR Linux EVPN type-5 IP-prefix routes (rib-out-post / advertised). Path-only; UI shows all returned fields.",
    ),
    EQLView(
        key="srl_vxlan_vtep",
        label="SR Linux VXLAN VTEPs",
        eql=(
            ".namespace.node.srl.tunnel.vxlan-tunnel.vtep "
            "fields [address, .namespace.node.name]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("address", "VTEP"),
        ),
        aliases=("vxlan vtep", "srl vtep", "vxlan tunnel vtep"),
        description="SR Linux VXLAN tunnel VTEP entries.",
    ),
    EQLView(
        key="sros_evpn_mac_routes",
        label="SROS VPLS FDB MAC",
        eql=(
            ".namespace.node.sros.state.service.vpls.fdb.mac "
            "fields [.namespace.node.name, service-name, mac-address]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("service-name", "Service"),
            EQLColumn("mac-address", "MAC"),
        ),
        aliases=("sros evpn mac", "sros mac routes", "timos evpn mac", "sros vpls fdb"),
        description="SR OS VPLS FDB MAC entries (EQL has no per-route EVPN MAC RIB; use VPLS FDB).",
    ),
    EQLView(
        key="sros_router_evpn_ip_prefix_routes",
        label="SROS BGP EVPN family-prefix counts",
        eql=(
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("ip-address", "Neighbor"),
            EQLColumn("received", "Received"),
            EQLColumn("active", "Active"),
            EQLColumn("sent", "Sent"),
        ),
        aliases=(
            "show router bgp routes evpn ip-prefix",
            "router bgp routes evpn ip-prefix",
            "bgp evpn ip-prefix routes",
            "sros router evpn ip prefix",
            "sros evpn family-prefix",
        ),
        description=(
            "SR OS per-neighbor EVPN family-prefix stats (EQL has no per-route EVPN RIB). "
            "For prefixes: use sros_evpn_ip_prefix_routes (VPRN RT) or CLI `show router bgp routes evpn`."
        ),
    ),
    EQLView(
        key="sros_evpn_ip_prefix_routes",
        label="SROS VPRN IPv4 Route Table",
        eql=(
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("service-name", "Service"),
            EQLColumn("ipv4-prefix", "Prefix"),
            EQLColumn("protocol", "Protocol"),
            EQLColumn("next-hop", "Next Hop"),
        ),
        aliases=(
            "sros evpn ip prefix",
            "sros ip prefix routes",
            "timos evpn ip-prefix",
            "vprn evpn ip-prefix",
            "sros vprn route table",
            "vprn route-table",
        ),
        description=(
            "SR OS VPRN IPv4 route-table (protocol often evpn-ifl / bgp-vpn). "
            "Per-prefix EVPN BGP RIB is CLI-only: `show router bgp routes evpn`."
        ),
    ),
    EQLView(
        key="sros_base_route_table_ipv4",
        label="SROS Base IPv4 Route Table",
        eql=(
            ".namespace.node.sros.state.router.route-table.unicast.ipv4.route"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("ipv4-prefix", "Prefix"),
            EQLColumn("protocol", "Protocol"),
            EQLColumn("next-hop", "Next Hop"),
        ),
        aliases=("sros base route table", "sros router route-table", "base ipv4 routes"),
        description="SR OS Base router IPv4 unicast route-table.",
    ),
    EQLView(
        key="sros_bgp_family_prefix_vpn_ipv4",
        label="SROS BGP VPN-IPv4 family-prefix counts",
        eql=(
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.vpn-ipv4"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("ip-address", "Neighbor"),
            EQLColumn("received", "Received"),
            EQLColumn("active", "Active"),
            EQLColumn("sent", "Sent"),
        ),
        aliases=("sros vpn-ipv4 counts", "family-prefix vpn-ipv4", "vpn-ipv4 family-prefix"),
        description="SR OS per-neighbor VPN-IPv4 family-prefix stats. Per-prefix VPNv4 RIB: CLI `show router bgp routes vpn-ipv4`.",
    ),
    EQLView(
        key="sros_bgp_routes_per_family_evpn",
        label="SROS BGP routes-per-family EVPN",
        eql=(
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn "
            "fields [.namespace.node.name, received, active, sent]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("received", "Received"),
            EQLColumn("active", "Active"),
            EQLColumn("sent", "Sent"),
        ),
        aliases=("sros routes-per-family evpn", "bgp routes-per-family evpn"),
        description="SR OS global BGP EVPN routes-per-family counters.",
    ),
    EQLView(
        key="srl_ldp_received_prefix_fec",
        label="SRL LDP Received Prefix FEC",
        eql=".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec",
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("network-instance.name", "NI"),
            EQLColumn("prefix-fec", "Prefix FEC"),
            EQLColumn("lsr-id", "LSR ID"),
            EQLColumn("label-space-id", "Label space"),
            EQLColumn("label", "Label"),
            EQLColumn("used-in-forwarding", "Used"),
            EQLColumn("ingress-lsr-fec", "Ingress FEC"),
            EQLColumn("entropy-label-transmit", "Entropy TX"),
        ),
        aliases=("srl ldp", "srl ldp bindings", "ldp received-prefix-fec", "srl ldp prefixes"),
        description="SR Linux LDP ipv4.bindings.received-prefix-fec (label + forwarding flags).",
    ),
    EQLView(
        key="srl_ldp_advertised_prefix_fec",
        label="SRL LDP Advertised Prefix FEC",
        eql=".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.advertised-prefix-fec",
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("network-instance.name", "NI"),
            EQLColumn("prefix-fec", "Prefix FEC"),
            EQLColumn("lsr-id", "LSR ID"),
            EQLColumn("label", "Label"),
        ),
        aliases=("srl ldp advertised", "ldp advertised-prefix-fec"),
        description="SR Linux advertised prefix FEC bindings.",
    ),
    EQLView(
        key="srl_ldp_received_address",
        label="SRL LDP Received Address",
        eql=".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-address",
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("network-instance.name", "NI"),
        ),
        aliases=("srl ldp received-address", "ldp received-address"),
        description="SR Linux received address bindings under ipv4.bindings.",
    ),
    EQLView(
        key="srl_ldp_next_hop",
        label="SRL LDP FEC Next-hop",
        eql=".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec.next-hop",
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("next-hop", "Next hop"),
            EQLColumn("next-hop-type", "Type"),
            EQLColumn("interface", "Interface"),
        ),
        aliases=("srl ldp next-hop", "ldp next-hop"),
        description="SR Linux nested next-hop under received-prefix-fec.",
    ),
        EQLView(
        key="sros_ldp_active_prefixes",
        label="SROS LDP Active Prefix Bindings",
        eql=(
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("ip-prefix", "Prefix"),
            EQLColumn("fec-type", "FEC"),
            EQLColumn("operation-type", "Op"),
            EQLColumn("flags", "Flags"),
        ),
        aliases=("sros ldp", "ldp bindings", "ldp active prefixes"),
        description="SR OS LDP active prefix bindings (labels are nested in-label/out-label tables).",
    ),
    EQLView(
        key="sros_ldp_out_label",
        label="SROS LDP Out Labels",
        eql=(
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.out-label "
            "fields [.namespace.node.name, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.operation-type, "
            "label, next-hop, interface-name, status]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(
                ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix",
                "Prefix",
            ),
            EQLColumn("label", "Out Label"),
            EQLColumn("next-hop", "Next Hop"),
            EQLColumn("interface-name", "Interface"),
            EQLColumn("status", "Status"),
        ),
        aliases=("sros ldp out-label", "ldp out-label", "ldp egress label"),
        description="SR OS LDP nested out-label rows (leaf field `label`).",
    ),
    EQLView(
        key="sros_ldp_in_label",
        label="SROS LDP In Labels",
        eql=(
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.in-label "
            "fields [.namespace.node.name, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.operation-type, "
            "label, id]"
        ),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn(
                ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix",
                "Prefix",
            ),
            EQLColumn("label", "In Label"),
            EQLColumn("id", "ID"),
        ),
        aliases=("sros ldp in-label", "ldp in-label", "ldp ingress label"),
        description="SR OS LDP nested in-label rows (leaf field `label`).",
    ),
    EQLView(
        key="sros_tunnel_table_ipv4",
        label="SROS IPv4 Tunnel Table",
        eql=(
            ".namespace.node.sros.state.router.tunnel-table.ipv4.tunnel"),
        columns=(
            EQLColumn(".namespace.node.name", "Node"),
            EQLColumn("ipv4-prefix", "Prefix"),
            EQLColumn("protocol", "Protocol"),
            EQLColumn("next-hop", "Next Hop"),
            EQLColumn("metric", "Metric"),
        ),
        aliases=("sros tunnel table", "tunnel-table ipv4", "mpls tunnel table"),
        description="SR OS Base IPv4 tunnel-table.",
    ),
    EQLView(
        key="topolink_state",
        label="TopoLink State",
        eql=(
            ".namespace.resources.cr.core_eda_nokia_com.v1.topolink "
            "fields [name, .namespace.name, spec.localNode, spec.remoteNode, status.link-state]"
        ),
        columns=(
            EQLColumn(".namespace.name", "Namespace"),
            EQLColumn("name", "Link"),
            EQLColumn("spec.localNode", "Local"),
            EQLColumn("spec.remoteNode", "Remote"),
            EQLColumn("status.link-state", "State"),
        ),
        aliases=("topolink state", "link state", "topo link state"),
        description="TopoLink connectivity state.",
    ),
)

VIEWS_BY_KEY: dict[str, EQLView] = {v.key: v for v in EQL_VIEWS}


def view_keys() -> list[str]:
    return [v.key for v in EQL_VIEWS]


def resolve_view(key: str | None) -> EQLView | None:
    if not key:
        return None
    q = key.strip().lower().replace("-", "_").replace(" ", "_")
    if q in VIEWS_BY_KEY:
        return VIEWS_BY_KEY[q]
    for view in EQL_VIEWS:
        if q == view.label.lower().replace(" ", "_"):
            return view
    composed = resolve_composed_view(q)
    if composed:
        return composed
    return None


_FIELD_HINTS = re.compile(
    r"\b(vni|evi|asn|as number|as numbers|autonomous system|oper state|session state|bgp session|"
    r"bgp peer state|link state|allocation|allocations|allocated|mac address|mac table|mac-table|"
    r"address-table|alarms?|evpn|ip[- ]?prefix|overlay|underlay|route type|fields? \[)\b",
    re.I,
)


def _is_detail_query(query: str) -> bool:
    q = (query or "").lower().strip()
    if q.startswith(".namespace"):
        return True
    if is_allocations_query(query):
        return True
    if _FIELD_HINTS.search(q):
        return True
    if "fields [" in q:
        return True
    return any(
        any(alias in q for alias in view.aliases)
        for view in EQL_VIEWS
    )




def _has_bridge_domain(q: str) -> bool:
    if any(t in q for t in ("bridge domain", "bridgedomain", "bridge-domain", "bridgedomainstate")):
        return True
    if "bridge" in q and "domain" in q:
        return True
    return bool(re.search(r"\bbd\b", q))


def _has_router(q: str) -> bool:
    return bool(re.search(r"\brouter\b", q))



def _wants_both_bridge_and_router(q: str) -> bool:
    if "both" in q:
        return True
    if "bridge and router" in q or "router and bridge" in q:
        return True
    if re.search(r"\ball\s+(evi|vnis?|vni)\b", q):
        return True
    return False


def _service_field_views(q: str, field: str, filters: QueryFilters | None = None) -> list[EQLView]:
    """Return one or both service field views (bridge/router) for evi or vni."""
    keys_by_field = {
        "evi": ("bridgedomainstate_evi", "routerstate_evi"),
        "vni": ("bridgedomain_vni", "router_vni"),
    }
    pair = keys_by_field.get(field)
    if not pair:
        return []
    filters = filters or parse_query_filters(q)
    if filters.name:
        if is_bridge_name(filters.name):
            v = VIEWS_BY_KEY.get(pair[0])
            return [v] if v else []
        if is_router_name(filters.name):
            v = VIEWS_BY_KEY.get(pair[1])
            return [v] if v else []
    bridge = _has_bridge_domain(q)
    router = _has_router(q)
    both = _wants_both_bridge_and_router(q) or (bridge and router)
    if both or (not bridge and not router):
        return [v for k in pair if (v := VIEWS_BY_KEY.get(k))]
    if bridge:
        v = VIEWS_BY_KEY.get(pair[0])
        return [v] if v else []
    if router:
        v = VIEWS_BY_KEY.get(pair[1])
        return [v] if v else []
    return []


def _token_field_views_match(q: str) -> list[EQLView]:
    """Route field keywords + domain tokens to one or more EQL views."""
    if re.search(r"\bevi\b", q):
        return _service_field_views(q, "evi")
    if re.search(r"\bvni\b", q):
        return _service_field_views(q, "vni")
    return []


def _token_field_view_match(q: str) -> EQLView | None:
    """Route field keywords + domain tokens to the right EQL view."""
    has_evi = bool(re.search(r"\bevi\b", q))
    has_vni = bool(re.search(r"\bvni\b", q))
    bridge = _has_bridge_domain(q)
    router = _has_router(q)

    if has_evi:
        if bridge and not router:
            return VIEWS_BY_KEY.get("bridgedomainstate_evi")
        if router and not bridge:
            return VIEWS_BY_KEY.get("routerstate_evi")
    if has_vni:
        if bridge and not router:
            return VIEWS_BY_KEY.get("bridgedomain_vni")
        if router and not bridge:
            return VIEWS_BY_KEY.get("router_vni")
    return None


def evi_view_suggestions() -> list[tuple[str, str, str]]:
    """label, hint phrase, view key — for ambiguous EVI queries."""
    return [
        ("Bridge Domain EVI", "bridge domain evi", "bridgedomainstate_evi"),
        ("Router EVI", "router evi", "routerstate_evi"),
    ]




def match_eql_plans_from_query(query: str) -> list[EQLPlan]:
    """Match natural-language or pasted EQL to view plan(s) with optional filters."""
    if not query or not _is_detail_query(query):
        return []
    q = query.lower().strip()
    filters = parse_query_filters(query)

    if q.startswith(".namespace"):
        if ".namespace.allocations" in q and "allocations" in VIEWS_BY_KEY:
            view = VIEWS_BY_KEY["allocations"]
            return [EQLPlan(view=view, filters=filters)]
        best_len = 0
        best_view: EQLView | None = None
        for view in EQL_VIEWS:
            base = view.eql.split(" fields")[0].strip().lower()
            if base in q and len(base) > best_len:
                best_len = len(base)
                best_view = view
        if best_view:
            return [EQLPlan(view=best_view, filters=filters)]
        return []

    if is_allocations_query(query):
        view = VIEWS_BY_KEY.get("allocations")
        if view:
            return [EQLPlan(view=view, filters=filters)]

    from eda_mcp_client.web.eql_filters import allocation_pool_in_query

    if allocation_pool_in_query(query):
        view = VIEWS_BY_KEY.get("allocations")
        if view:
            return [EQLPlan(view=view, filters=filters)]

    requested_fields = parse_requested_fields(query)
    if len(requested_fields) >= 2:
        composed = compose_service_field_plans(query, requested_fields, filters)
        if composed:
            return composed

    if requested_fields == ["evi"]:
        views = _service_field_views(q, "evi", filters)
        if views:
            return [EQLPlan(view=v, filters=filters) for v in views]
    if requested_fields == ["vni"]:
        views = _service_field_views(q, "vni", filters)
        if views:
            return [EQLPlan(view=v, filters=filters) for v in views]

    if "alarm" in q:
        if filters.cleared == "true" or "all alarms" in q or "cleared alarm" in q:
            view = VIEWS_BY_KEY.get("alarms_all")
        else:
            view = VIEWS_BY_KEY.get("alarms_active")
        if view:
            return [EQLPlan(view=view, filters=filters)]

    if re.search(r"\bmac\b", q) and re.search(r"\b(?:table|address|fdb)\b", q):
        view = VIEWS_BY_KEY.get("mac_table")
        if view:
            return [EQLPlan(view=view, filters=filters)]

    best: tuple[int, EQLView] | None = None
    for view in EQL_VIEWS:
        for alias in view.aliases:
            a = alias.lower()
            if a not in q:
                continue
            score = len(a)
            if best is None or score > best[0]:
                best = (score, view)
    if best:
        return [EQLPlan(view=best[1], filters=filters)]
    return []


def match_eql_views_from_query(query: str) -> list[EQLView]:
    """Match natural-language or pasted EQL to one or more field views."""
    return [p.view for p in match_eql_plans_from_query(query)]


def match_eql_view_from_query(query: str) -> EQLView | None:
    """Match natural-language or pasted EQL to a predefined field view."""
    views = match_eql_views_from_query(query)
    return views[0] if views else None
