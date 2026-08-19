"""Durable EQL alias registry with CRUD (JSON file under eda_mcp_client/data)."""

from __future__ import annotations

import json
import re
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eda_mcp_client.paths import install_root

PLATFORMS = ("normal", "srl", "sros", "any")
_LOCK = threading.RLock()

_SEED: list[dict[str, Any]] = [
    {
        "id": "sros-vprn-rt",
        "alias": "sros vprn routes",
        "title": "SROS VPRN IPv4 route-table",
        "description": (
            "Service VRF routes (protocol often evpn-ifl / bgp-vpn). Platform-specific — no "
            "normalized per-prefix route table exists; SRL equivalent is "
            "network-instance.route-table.ipv4-unicast.route."
        ),
        "platform": "sros",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route"
        ),
    },
    {
        "id": "sros-vprn-nh-resolve",
        "alias": "sros vprn nexthop",
        "title": "SROS VPRN resolving nexthop (VXLAN vs LDP)",
        "description": "Shows nexthop-ip + nexthop-tunnel-type for remote vs local prefixes.",
        "platform": "sros",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route.nexthop.resolving-nexthop"
        ),
    },
    {
        "id": "sros-base-rt",
        "alias": "sros base routes",
        "title": "SROS Base IPv4 route-table",
        "description": (
            "Base router IPv4 unicast routes. Platform-specific — closest normalized surface is "
            "`fabric active routes` (a per-node count, not per-prefix)."
        ),
        "platform": "sros",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.route-table.unicast.ipv4.route"
        ),
    },
    {
        "id": "sros-evpn-family",
        "alias": "sros evpn family-prefix",
        "title": "SROS BGP EVPN family-prefix counts",
        "description": "COUNTER-ONLY: per-neighbor EVPN received/active/sent (no per-route EVPN RIB in EQL).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn"
        ),
    },
    {
        "id": "sros-evpn-rpf",
        "alias": "sros evpn routes-per-family",
        "title": "SROS BGP routes-per-family EVPN",
        "description": "COUNTER-ONLY: node-level EVPN route counts.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-vpls-fdb",
        "alias": "sros vpls fdb",
        "title": "SROS VPLS FDB MAC",
        "description": "NOTE: VPLS FDB MAC — may be empty when no MAC learning / EVPN MAC in lab.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": (
            ".namespace.node.sros.state.service.vpls.fdb.mac"
        ),
    },
    {
        "id": "sros-vpls-bgp-evpn",
        "alias": "sros vpls bgp-evpn",
        "title": "SROS VPLS bgp-evpn status",
        "description": "NOTE: bgp-evpn service status if present in schema; may be empty/disabled on some labs.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.sros.state.service.vpls.bgp-evpn",
    },
    {
        "id": "sros-vpn-family",
        "alias": "sros vpn-ipv4 family-prefix",
        "title": "SROS BGP VPN-IPv4 family-prefix",
        "description": "COUNTER-ONLY: per-neighbor VPN-IPv4 counts.",
        "platform": "sros",
        "category": "vpn",
        "enabled": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.vpn-ipv4"
        ),
    },
    {
        "id": "sros-vpn-rpf",
        "alias": "sros vpn-ipv4 routes-per-family",
        "title": "SROS BGP routes-per-family VPN-IPv4",
        "description": "COUNTER-ONLY: node-level VPN-IPv4 route counts.",
        "platform": "sros",
        "category": "vpn",
        "enabled": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.vpn-ipv4"
        ),
    },
    {
        "id": "sros-ldp-prefixes",
        "alias": "sros ldp prefixes",
        "title": "SROS LDP active prefix bindings",
        "description": "FEC table: ip-prefix, fec-type, operation-type, flags.",
        "platform": "sros",
        "category": "ldp",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes"
        ),
    },
    {
        "id": "sros-ldp-out-label",
        "alias": "sros ldp out-label",
        "title": "SROS LDP out-label (nested)",
        "description": "Nested out-label list; leaf is `label` (+ next-hop, interface-name, status).",
        "platform": "sros",
        "category": "ldp",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.out-label"
        ),
    },
    {
        "id": "sros-ldp-in-label",
        "alias": "sros ldp in-label",
        "title": "SROS LDP in-label (nested)",
        "description": "Nested in-label list; leaf is `label`.",
        "platform": "sros",
        "category": "ldp",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.in-label"
        ),
    },
    {
        "id": "sros-tunnel-table",
        "alias": "sros tunnel-table",
        "title": "SROS IPv4 tunnel-table",
        "description": "Base tunnel-table (protocol=ldp for WAN MPLS FECs).",
        "platform": "sros",
        "category": "mpls",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.tunnel-table.ipv4.tunnel"
        ),
    },
    {
        "id": "sros-mpls-router",
        "alias": "sros mpls",
        "title": "SROS router MPLS state",
        "description": "NOTE: router.mpls state — may be empty depending on lab MPLS config.",
        "platform": "sros",
        "category": "mpls",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.sros.state.router.mpls",
    },
    {
        "id": "srl-ipv4-rt",
        "alias": "srl ipv4 routes",
        "title": "SRL IPv4 unicast route-table",
        "description": (
            "Fabric / service NI IPv4 routes. Platform-specific — no normalized per-prefix route "
            "table; SROS equivalents are state.router.route-table (base) and "
            "state.service.vprn.route-table (VRF)."
        ),
        "platform": "srl",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route"
        ),
    },
    {
        "id": "srl-vxlan-vtep",
        "alias": "srl vxlan vtep",
        "title": "SRL VXLAN VTEP tunnels",
        "description": "Fabric VXLAN tunnel endpoints.",
        "platform": "srl",
        "category": "tunnels",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.tunnel.vxlan-tunnel.vtep"
        ),
    },
    {
        "id": "srl-ldp",
        "alias": "srl ldp",
        "title": "SRL LDP received prefix FEC bindings",
        "description": "IPv4 LDP bindings (received-prefix-fec): label, used-in-forwarding, ingress-lsr-fec, entropy-label-transmit, prefix-fec keys. On WAN/MPLS nodes; often empty on pure EVPN fabric leaves.",
        "platform": "srl",
        "category": "ldp",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec",
    },
    {
        "id": "srl-ldp-bindings",
        "alias": "srl ldp bindings",
        "title": "SRL LDP IPv4 bindings (all)",
        "description": "Parent bindings table — exposes all nested LDP binding metrics under ipv4.bindings.",
        "platform": "srl",
        "category": "ldp",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings",
    },
    {
        "id": "srl-ldp-advertised",
        "alias": "srl ldp advertised",
        "title": "SRL LDP advertised prefix FEC",
        "description": "Outbound LDP prefix FEC label bindings.",
        "platform": "srl",
        "category": "ldp",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.advertised-prefix-fec",
    },
    {
        "id": "srl-ldp-received-address",
        "alias": "srl ldp received-address",
        "title": "SRL LDP received address bindings",
        "description": "Received address bindings under ipv4.bindings.",
        "platform": "srl",
        "category": "ldp",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-address",
    },
    {
        "id": "srl-ldp-next-hop",
        "alias": "srl ldp next-hop",
        "title": "SRL LDP FEC next-hop",
        "description": "Nested next-hop rows for received prefix FEC (next-hop, next-hop-type, interface).",
        "platform": "srl",
        "category": "ldp",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec.next-hop",
    },

    {
        "id": "srl-l3vpn-ipv4",
        "alias": "srl l3vpn-ipv4",
        "title": "SRL L3VPN-IPv4 local-rib",
        "description": "NOTE: VPN-IPv4 RIB — usually empty on EVPN DCGW lab; useful on SRL IPVPN labs.",
        "platform": "srl",
        "category": "vpn",
        "enabled": True,
        "note_only": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.l3vpn-ipv4-unicast.l3vpn-ipv4-unicast.local-rib.route"
        ),
    },
    {
        "id": "srl-evpn-t1-local",
        "alias": "srl evpn t1 local",
        "title": "SRL EVPN T1 local-rib",
        "description": "NOTE: Ethernet AD (type 1) — often empty on single-homed EVPN labs.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ethernet-ad-route",
    },
    {
        "id": "srl-evpn-t2-local",
        "alias": "srl evpn t2 local",
        "title": "SRL EVPN T2 local-rib",
        "description": (
            "MAC/IP (type 2) local-rib. SRL-only by necessity: SROS has NO per-route EVPN RIB in "
            "EQL and there is no normalized EVPN table — closest SROS options are the EVPN "
            "counters or CLI `show router bgp routes evpn mac`."
        ),
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.mac-ip-route"
        ),
    },
    {
        "id": "srl-evpn-t2-in",
        "alias": "srl evpn t2 rib-in",
        "title": "SRL EVPN T2 rib-in-post",
        "description": "MAC/IP (type 2) rib-in-post.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.mac-ip-route"
        ),
    },
    {
        "id": "srl-evpn-t2-out",
        "alias": "srl evpn t2 rib-out",
        "title": "SRL EVPN T2 rib-out-post",
        "description": "MAC/IP (type 2) rib-out-post.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.mac-ip-route"
        ),
    },
    {
        "id": "srl-evpn-t3-local",
        "alias": "srl evpn t3 local",
        "title": "SRL EVPN T3 local-rib",
        "description": "IMET (type 3) local-rib.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.imet-route",
    },
    {
        "id": "srl-evpn-t3-in",
        "alias": "srl evpn t3 rib-in",
        "title": "SRL EVPN T3 rib-in-post",
        "description": "IMET (type 3) rib-in-post.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.imet-route"
        ),
    },
    {
        "id": "srl-evpn-t3-out",
        "alias": "srl evpn t3 rib-out",
        "title": "SRL EVPN T3 rib-out-post",
        "description": "IMET (type 3) rib-out-post.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.imet-route"
        ),
    },
    {
        "id": "srl-evpn-t4-local",
        "alias": "srl evpn t4 local",
        "title": "SRL EVPN T4 local-rib",
        "description": "NOTE: Ethernet Segment (type 4) — often empty without multi-homing/ES.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ethernet-segment-route"
        ),
    },
    {
        "id": "srl-evpn-t4-in",
        "alias": "srl evpn t4 rib-in",
        "title": "SRL EVPN T4 rib-in-post",
        "description": "NOTE: ES (type 4) rib-in-post — often empty without multi-homing.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ethernet-segment-route"
        ),
    },
    {
        "id": "srl-evpn-t5",
        "alias": "srl evpn type5",
        "title": "SRL EVPN type-5 IP-prefix local-rib",
        "description": (
            "EVPN IP-prefix (type-5) local-rib. SRL-only by necessity: no SROS per-route EVPN RIB "
            "and no normalized EVPN table — for SROS use the installed VPRN route-table "
            "(evpn-ifl/bgp-vpn) or CLI `show router bgp routes evpn ip-prefix`."
        ),
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route"
        ),
    },
    {
        "id": "srl-evpn-t5-in",
        "alias": "srl evpn t5 rib-in",
        "title": "SRL EVPN T5 rib-in-post",
        "description": "IP-prefix (type 5) rib-in-post.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ip-prefix-route"
        ),
    },
    {
        "id": "srl-evpn-t5-out",
        "alias": "srl evpn t5 rib-out",
        "title": "SRL EVPN T5 rib-out-post",
        "description": "IP-prefix (type 5) rib-out-post (advertised).",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route"
        ),
    },
    {
        "id": "normal-alarms",
        "alias": "active alarms",
        "title": "Active alarms",
        "description": "Uncleared namespace alarms.",
        "platform": "normal",
        "category": "alarms",
        "enabled": True,
        "eql": ".namespace.alarms.v1.alarm where (cleared = \"false\")",
    },
    {
        "id": "normal-toponodes",
        "alias": "toponodes",
        "title": "TopoNodes",
        "description": "Cluster TopoNode inventory. Covers SRL + SROS (source of spec.operatingSystem).",
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": (
            ".namespace.resources.cr.core_eda_nokia_com.v1.toponode"
        ),
    },

    # --- normalized (.namespace.node.normal.*) — verified cross-platform ---
    # Audited 2026-08-13 on clab-3-tier-leaf-spine-dcgw (12 SRL + 6 SROS). The
    # normalized root has only 12 leaf tables (components / fabrics / interfaces
    # / services) — no route, RIB, EVPN or MAC tables. Entries below are
    # path-only so the UI shows every returned field. See platform_matrix.py.
    {
        "id": "normal-lldp-neighbors",
        "alias": "lldp neighbors",
        "title": "LLDP neighbours (normalized)",
        "description": (
            "Covers SRL + SROS: 108 rows across all 12 SRL and 6 SROS nodes. Carries "
            "mem_node_os plus neighbors[].node/interface — prefer this over the "
            "platform-specific LLDP paths for cross-platform topology checks."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.lldp",
    },
    {
        "id": "normal-node-cpu",
        "alias": "node cpu",
        "title": "Control-module CPU (normalized)",
        "description": (
            "Covers SRL + SROS with identical fields (utilization.instant/oneMinute/"
            "fiveMinutes, role, architecture). Richer than SROS state.system.cpu (3 fields)."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.cpu",
    },
    {
        "id": "normal-node-memory",
        "alias": "node memory",
        "title": "Control-module memory (normalized)",
        "description": (
            "Covers SRL + SROS (free/total/used bytes + utilizationPercent). Clear win: SROS "
            "has no single system-memory table — state.system.memory-pools is per-protocol only."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.memory",
    },
    {
        "id": "normal-fan-speed",
        "alias": "fan speed",
        "title": "Fan tray speed (normalized)",
        "description": (
            "Covers SRL + SROS (96 rows). Use fantray.fan — the sibling fan.fan table "
            "returned SRL rows only."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.normal.components_eda_nokia_com.v2.fantray.fan",
    },
    {
        "id": "normal-fabric-active-routes",
        "alias": "fabric active routes",
        "title": "Fabric active-route count (normalized)",
        "description": (
            "COUNTER-ONLY but covers SRL + SROS: active-routes per node/fabric/router. For "
            "per-prefix rows drop to the platform route tables (no normalized route table exists)."
        ),
        "platform": "normal",
        "category": "routes",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.fabrics_eda_nokia_com.v1.fabric.statistics",
    },
    {
        "id": "normal-bgp-sessions",
        "alias": "bgp sessions",
        "title": "BGP session state (cross-platform, CR layer)",
        "description": (
            "Covers SRL + SROS: 236 DefaultBGPPeer CRs with status.sessionState / "
            "operationalState / health. Use this instead of node state for SROS — SROS "
            "state.router.bgp.neighbor exposes only ip-address + router-name (no session-state)."
        ),
        "platform": "normal",
        "category": "bgp",
        "enabled": True,
        "eql": (
            ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer"
        ),
    },
    {
        "id": "normal-interface-oper",
        "alias": "interface oper-state",
        "title": "Interface oper-state (cross-platform, CR layer)",
        "description": (
            "Covers SRL + SROS: Interface CR status.members[].operationalState / speed / "
            "neighbors. There is NO normalized node-state interface table. Node attribution is "
            "spec.members[].node, so this is not per-node diffable like node tables."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": (
            ".namespace.resources.cr.interfaces_eda_nokia_com.v1.interface"
        ),
    },
    # --- normalized root, but single-platform in practice (honest labels) ---
    {
        "id": "normal-node-storage",
        "alias": "node storage",
        "title": "Control-module storage (normalized · SROS rows only)",
        "description": (
            "NOTE: normalized path but SROS-only in practice — only SROS nodes report volumes "
            "(cf1:/ etc.); SRL returns no rows. Not a cross-platform substitute."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.volume",
    },
    {
        "id": "normal-interface-trafficrate",
        "alias": "interface traffic rate",
        "title": "Interface traffic rate (normalized · SRL rows only)",
        "description": (
            "NOTE: normalized path but SRL-only in practice (82 rows, all SRL) despite having a "
            "mem_node_os field. For SROS interface counters use .namespace.node.sros.state.port."
        ),
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.member.trafficrate",
    },
    {
        "id": "normal-bd-mac-count",
        "alias": "bridgedomain mac count",
        "title": "Bridge-domain MAC count (normalized · SRL rows only)",
        "description": (
            "COUNTER-ONLY and SRL-only in practice: activeEntries/totalEntries per bd + vnet. "
            "SROS VPLS services are up in this lab yet return no rows here. Per-MAC rows are "
            "platform-specific (SRL bridge-table.mac-table.mac)."
        ),
        "platform": "normal",
        "category": "evpn",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomain.statistics",
    },
    {
        "id": "normal-router-route-count",
        "alias": "router route count",
        "title": "Router active-route count (normalized · SRL rows only)",
        "description": (
            "COUNTER-ONLY and SRL-only in practice: ipv4/ipv6ActiveRoutes per vnet router. "
            "SROS VPRNs carry routes but return no rows here — use the SROS VPRN route-table."
        ),
        "platform": "normal",
        "category": "routes",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.router.statistics",
    },
    {
        "id": "normal-interconnect-route-count",
        "alias": "interconnect route count",
        "title": "DCI interconnect route count (normalized · SROS rows only)",
        "description": (
            "COUNTER-ONLY: routerinterconnect active-route counts. SROS-only here because DCI "
            "interconnects live on the dc-gw-* nodes — SRL coverage is untested, not disproven."
        ),
        "platform": "normal",
        "category": "routes",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.routerinterconnect.statistics",
    },
    {
        "id": "normal-bdinterconnect-mac-count",
        "alias": "bd interconnect mac count",
        "title": "DCI bridge-domain interconnect MAC count (normalized · SROS rows only)",
        "description": (
            "COUNTER-ONLY: bridgedomaininterconnect activeEntries/totalEntries. SROS-only here "
            "for the same topology reason as the router interconnect counters."
        ),
        "platform": "normal",
        "category": "evpn",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomaininterconnect.statistics",
    },
    # --- platform-specific LLDP (kept; normalized alias preferred) ---
    {
        "id": "srl-lldp-neighbors",
        "alias": "srl lldp neighbors",
        "title": "SRL LLDP neighbours",
        "description": (
            "Platform-specific; prefer `lldp neighbors` (normalized) for cross-platform. "
            "SRL-only: 204 rows over 12 SRL nodes."
        ),
        "platform": "srl",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.srl.system.lldp.interface.neighbor",
    },
    {
        "id": "sros-lldp-neighbors",
        "alias": "sros lldp neighbors",
        "title": "SROS LLDP remote-system",
        "description": (
            "Platform-specific; prefer `lldp neighbors` (normalized) for cross-platform. "
            "SROS-only but richer per-neighbour (chassis-id, system-description, age)."
        ),
        "platform": "sros",
        "category": "ops",
        "enabled": True,
        "eql": ".namespace.node.sros.state.port.ethernet.lldp.dest-mac.remote-system",
    },

    # --- SROS CLI → EQL: show router bgp routes evpn / vpn-ipv4 ---
    # Re-verified 2026-08-12 on kind-eda-demo-wsl2 / clab-3-tier-leaf-spine-dcgw:
    # autocomplete under .namespace.node.sros.state.router.bgp.rib exposes only
    # ipv4/ipv6-unicast + label-ipv4/6 — NO evpn / vpn-ipv4 per-route RIB.
    # .bgp.routes.* has no completions. Proxies: family-prefix / routes-per-family,
    # VPRN installed RT (T5-ish), VPLS FDB (MAC-ish), service.evpn.statistics.
    {
        "id": "sros-cli-bgp-evpn-all",
        "alias": "sros bgp routes evpn",
        "title": "SROS · BGP EVPN routes (all types)",
        "description": "CLI-only: show router bgp routes evpn (auto-disc/eth-seg/incl-mcast/ip-prefix/mac/…). EQL has no per-route EVPN RIB — closest: family-prefix + routes-per-family EVPN counts.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-ip-prefix",
        "alias": "sros bgp routes evpn ip-prefix",
        "title": "SROS · BGP EVPN ip-prefix",
        "description": "SROS CLI: show router bgp routes evpn ip-prefix. EQL proxy: installed VPRN IPv4 route-table (no per-route EVPN RIB). SRL equivalent: srl bgp routes evpn ip-prefix (local-rib ip-prefix-route).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "eql": (
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-ip-prefix-hunt",
        "alias": "sros bgp routes evpn ip-prefix hunt",
        "title": "SROS · BGP EVPN ip-prefix hunt",
        "description": "CLI-only: show router bgp routes evpn ip-prefix hunt (RIB-in/out detail). No EVPN rib-in/out in EQL — proxy: VPRN installed RT + use family-prefix.evpn for peer counts.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "eql": (
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-mac",
        "alias": "sros bgp routes evpn mac",
        "title": "SROS · BGP EVPN mac",
        "description": "CLI-only: show router bgp routes evpn mac (per-route T2 RIB missing in EQL). Closest proxy: VPLS FDB MAC (often empty even when BGP MAC routes exist).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "note_only": True,
        "eql": (
            ".namespace.node.sros.state.service.vpls.fdb.mac"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-auto-disc",
        "alias": "sros bgp routes evpn auto-disc",
        "title": "SROS · BGP EVPN auto-disc",
        "description": "CLI-only: show router bgp routes evpn auto-disc (T1). No EQL path — proxy: EVPN family-prefix counts (often 0 routes of this type on single-homed labs).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-eth-seg",
        "alias": "sros bgp routes evpn eth-seg",
        "title": "SROS · BGP EVPN eth-seg",
        "description": "CLI-only: show router bgp routes evpn eth-seg (T4). Closest EQL: service.system.bgp.evpn.ethernet-segment (ES state, not BGP RIB).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "note_only": True,
        "eql": ".namespace.node.sros.state.service.system.bgp.evpn.ethernet-segment",
    },
    {
        "id": "sros-cli-bgp-evpn-incl-mcast",
        "alias": "sros bgp routes evpn incl-mcast",
        "title": "SROS · BGP EVPN incl-mcast",
        "description": "CLI-only: show router bgp routes evpn incl-mcast (T3). No EQL per-route path — proxy: EVPN routes-per-family counts.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-ipv6-prefix",
        "alias": "sros bgp routes evpn ipv6-prefix",
        "title": "SROS · BGP EVPN ipv6-prefix",
        "description": "CLI-only: show router bgp routes evpn ipv6-prefix. No EQL path — proxy: EVPN family-prefix counts.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-smet",
        "alias": "sros bgp routes evpn smet",
        "title": "SROS · BGP EVPN smet",
        "description": "CLI-only: show router bgp routes evpn smet. No EQL path — proxy: EVPN routes-per-family.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-mcast-join",
        "alias": "sros bgp routes evpn mcast-join-synch",
        "title": "SROS · BGP EVPN mcast-join-synch",
        "description": "CLI-only: show router bgp routes evpn mcast-join-synch. No EQL path — proxy: EVPN routes-per-family.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-mcast-leave",
        "alias": "sros bgp routes evpn mcast-leave-synch",
        "title": "SROS · BGP EVPN mcast-leave-synch",
        "description": "CLI-only: show router bgp routes evpn mcast-leave-synch. No EQL path — proxy: EVPN routes-per-family.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-evpn-spmsi-ad",
        "alias": "sros bgp routes evpn spmsi-ad",
        "title": "SROS · BGP EVPN spmsi-ad",
        "description": "CLI-only: show router bgp routes evpn spmsi-ad. No EQL path — proxy: EVPN routes-per-family.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn"
        ),
    },
    {
        "id": "sros-cli-bgp-vpn-ipv4",
        "alias": "sros bgp routes vpn-ipv4",
        "title": "SROS · BGP vpn-ipv4",
        "description": "CLI-only: show router bgp routes vpn-ipv4 (per-route VPN RIB missing — bgp.rib has ipv4-unicast/label only). Closest: vpn-ipv4 family-prefix counts; installed: VPRN RT.",
        "platform": "sros",
        "category": "vpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.vpn-ipv4"
        ),
    },
    {
        "id": "sros-cli-bgp-vpn-ipv4-hunt",
        "alias": "sros bgp routes vpn-ipv4 hunt",
        "title": "SROS · BGP vpn-ipv4 hunt",
        "description": "CLI-only: show router bgp routes vpn-ipv4 hunt. No VPN-IPv4 rib-in/out in EQL — proxy: vpn-ipv4 routes-per-family + VPRN RT for installed.",
        "platform": "sros",
        "category": "vpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.vpn-ipv4"
        ),
    },
    {
        "id": "sros-bgp-rib-ipv4-local",
        "alias": "sros bgp rib ipv4 local",
        "title": "SROS · BGP RIB IPv4 local-rib",
        "description": "Real EQL path (not EVPN/VPN): base BGP IPv4-unicast local-rib routes.",
        "platform": "sros",
        "category": "bgp",
        "enabled": True,
        "eql": ".namespace.node.sros.state.router.bgp.rib.ipv4-unicast.local-rib.routes",
    },
    {
        "id": "sros-bgp-rib-ipv4-in",
        "alias": "sros bgp rib ipv4 rib-in",
        "title": "SROS · BGP RIB IPv4 rib-in-post",
        "description": "Real EQL path: BGP IPv4-unicast rib-in-post (hunt-like for IPv4 unicast only — not EVPN).",
        "platform": "sros",
        "category": "bgp",
        "enabled": True,
        "eql": ".namespace.node.sros.state.router.bgp.rib.ipv4-unicast.rib-in-out.rib-in-post.routes",
    },
    {
        "id": "sros-bgp-rib-ipv4-out",
        "alias": "sros bgp rib ipv4 rib-out",
        "title": "SROS · BGP RIB IPv4 rib-out-post",
        "description": "Real EQL path: BGP IPv4-unicast rib-out-post (hunt-like for IPv4 unicast only — not EVPN).",
        "platform": "sros",
        "category": "bgp",
        "enabled": True,
        "eql": ".namespace.node.sros.state.router.bgp.rib.ipv4-unicast.rib-in-out.rib-out-post.routes",
    },
    {
        "id": "sros-evpn-dest-stats",
        "alias": "sros evpn statistics",
        "title": "SROS · EVPN destination statistics",
        "description": "service.evpn.statistics (TEP/ES dest counts) — not a BGP RIB substitute.",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.sros.state.service.evpn.statistics",
    },
    # SRL CLI-parity titles (paths already validated; mirror SROS catalog naming)
    {
        "id": "srl-cli-bgp-evpn-ip-prefix",
        "alias": "srl bgp routes evpn ip-prefix",
        "title": "SRL · BGP EVPN ip-prefix",
        "description": "SRL EVPN type-5 IP-prefix local-rib (EQL parity with SROS CLI show router bgp routes evpn ip-prefix). SR OS has no per-route EVPN RIB ??? use the sros bgp routes evpn ip-prefix alias (VPRN route-table proxy) on SROS nodes.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route"
        ),
    },
    {
        "id": "srl-cli-bgp-evpn-ip-prefix-hunt",
        "alias": "srl bgp routes evpn ip-prefix hunt",
        "title": "SRL · BGP EVPN ip-prefix hunt",
        "description": "SRL EVPN T5 rib-in-post + use rib-out alias for full hunt; real per-route RIB.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ip-prefix-route"
        ),
    },
    {
        "id": "srl-cli-bgp-evpn-mac",
        "alias": "srl bgp routes evpn mac",
        "title": "SRL · BGP EVPN mac",
        "description": "SRL EVPN type-2 MAC/IP local-rib (parity with SROS CLI show router bgp routes evpn mac).",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.mac-ip-route"
        ),
    },
    {
        "id": "srl-cli-bgp-evpn-auto-disc",
        "alias": "srl bgp routes evpn auto-disc",
        "title": "SRL · BGP EVPN auto-disc",
        "description": "SRL EVPN T1 ethernet-ad local-rib (often empty on single-homed labs).",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "note_only": True,
        "eql": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ethernet-ad-route",
    },
    {
        "id": "srl-arp-evpn",
        "alias": "srl evpn arp bindings",
        "title": "SRL EVPN-learned ARP bindings (IRB)",
        "description": (
            "ARP entries with origin=evpn — the IP-to-MAC bindings a leaf learns from EVPN "
            "type-2 MAC-IP routes rather than by ARPing locally. Empty means the IRB is not "
            "advertising ARP (evpnRouteAdvertisementType.arpDynamic) and a leaf that hosts the "
            "source subnet via anycast IRB cannot resolve remote hosts. CLI: "
            "`show arpnd arp-entries interface irb0`."
        ),
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.interface.subinterface.ipv4.arp.neighbor "
            "fields [.namespace.node.name, .namespace.node.srl.interface.name, "
            ".namespace.node.srl.interface.subinterface.index, ipv4-address, "
            "link-layer-address, origin, expiration-time] "
            'where (origin = "evpn")'
        ),
    },
    {
        "id": "srl-nd-evpn",
        "alias": "srl evpn nd bindings",
        "title": "SRL EVPN-learned ND bindings (IRB)",
        "description": (
            "IPv6 neighbour entries with origin=evpn — the ND counterpart of `srl evpn arp "
            "bindings`, populated by evpnRouteAdvertisementType.ndDynamic."
        ),
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.interface.subinterface.ipv6.neighbor-discovery.neighbor "
            "fields [.namespace.node.name, .namespace.node.srl.interface.name, "
            ".namespace.node.srl.interface.subinterface.index, ipv6-address, "
            "link-layer-address, origin, current-state] "
            'where (origin = "evpn")'
        ),
    },
    {
        "id": "srl-vrf-evpn-routes",
        "alias": "srl evpn host routes",
        "title": "SRL IP-VRF routes learned from EVPN",
        "description": (
            "route-type=bgp-evpn entries in the IP-VRF route table, including /32 host routes "
            "for remote clients. Check `active` — a host route can be present but inactive when "
            "the same leaf owns the prefix locally. CLI: "
            "`show network-instance <vrf> ipv4 route` (note: `route-table` is a dead-end token)."
        ),
        "platform": "srl",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route "
            "fields [.namespace.node.name, .namespace.node.srl.network-instance.name, "
            "ipv4-prefix, route-type, route-owner, active, preference, metric] "
            'where (route-type = "bgp-evpn")'
        ),
    },
    {
        "id": "srl-irb-proxy-arp",
        "alias": "srl irb proxy-arp enabled",
        "title": "SRL IRB subinterfaces with proxy-ARP on",
        "description": (
            "Config state showing which IRB subinterfaces have l3ProxyARPND.proxyARP applied, "
            "plus the ARP timeout (14400s vs the 300s bridge-domain MAC age). Booleans must be "
            "quoted in EQL: `proxy-arp = \"true\"` returns rows, `= true` returns none."
        ),
        "platform": "srl",
        "category": "ops",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.interface.subinterface.ipv4.arp "
            "fields [.namespace.node.name, .namespace.node.srl.interface.name, "
            ".namespace.node.srl.interface.subinterface.index, proxy-arp, timeout, "
            "learn-unsolicited] "
            'where (proxy-arp = "true")'
        ),
    },
    {
        "id": "srl-irb-arp-advertise",
        "alias": "srl irb arp advertise",
        "title": "SRL IRB EVPN ARP advertisement config",
        "description": (
            "Which IRB subinterfaces advertise ARP into EVPN and for which route-type "
            "(dynamic/static). This is the setting that populates `srl evpn arp bindings` on "
            "remote leaves; no rows means every client is advertised MAC-only (ip=0.0.0.0)."
        ),
        "platform": "srl",
        "category": "ops",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.interface.subinterface.ipv4.arp.evpn.advertise "
            "fields [.namespace.node.name, .namespace.node.srl.interface.name, "
            ".namespace.node.srl.interface.subinterface.index, route-type]"
        ),
    },

]


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def aliases_path() -> Path:
    """Writable store: install_root/data (dev = repo root/data) with package data fallback seed."""
    primary = install_root() / "data" / "eql_aliases.json"
    return primary


def package_seed_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "eql_aliases.json"


def _normalize(entry: dict[str, Any]) -> dict[str, Any]:
    e = deepcopy(entry)
    e["id"] = str(e.get("id") or "").strip() or uuid.uuid4().hex[:12]
    e["alias"] = str(e.get("alias") or "").strip()
    e["title"] = str(e.get("title") or e["alias"] or e["id"]).strip()
    e["description"] = str(e.get("description") or "").strip()
    platform = str(e.get("platform") or "any").strip().lower()
    if platform not in PLATFORMS:
        platform = "any"
    e["platform"] = platform
    e["category"] = str(e.get("category") or "general").strip() or "general"
    e["enabled"] = bool(e.get("enabled", True))
    e["counter_only"] = bool(e.get("counter_only", False))
    e["note_only"] = bool(e.get("note_only", False))
    e["cli_only"] = bool(e.get("cli_only", False))
    e["eql"] = re.sub(r"\s+", " ", str(e.get("eql") or "").strip())
    e["updated_at"] = str(e.get("updated_at") or _utcnow())
    if not e["alias"]:
        raise ValueError("alias is required")
    if not e["eql"]:
        raise ValueError("eql is required")
    return e


def _seed_entries() -> list[dict[str, Any]]:
    now = _utcnow()
    out = []
    for raw in _SEED:
        item = _normalize({**raw, "updated_at": now})
        out.append(item)
    return out


def ensure_store() -> Path:
    path = aliases_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        pkg = package_seed_path()
        if pkg.exists() and pkg.resolve() != path.resolve():
            path.write_text(pkg.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            payload = {"version": 1, "aliases": _seed_entries()}
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        # also write package seed for shipping if missing
        if not pkg.exists():
            pkg.parent.mkdir(parents=True, exist_ok=True)
            pkg.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _load_unlocked() -> dict[str, Any]:
    path = ensure_store()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {"version": 1, "aliases": []}
    aliases = data.get("aliases") or []
    if not isinstance(aliases, list):
        aliases = []
    data["aliases"] = [_normalize(a) for a in aliases if isinstance(a, dict)]
    data["version"] = int(data.get("version") or 1)
    return data


def _save_unlocked(data: dict[str, Any]) -> None:
    path = ensure_store()
    payload = {"version": int(data.get("version") or 1), "aliases": data.get("aliases") or []}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def list_aliases(
    *,
    platform: str | None = None,
    enabled_only: bool = False,
    include_disabled: bool = True,
) -> list[dict[str, Any]]:
    with _LOCK:
        data = _load_unlocked()
        items = list(data["aliases"])
    if platform and platform != "all":
        plat = platform.lower()
        items = [a for a in items if a["platform"] in (plat, "any") or plat == "any"]
    if enabled_only or not include_disabled:
        items = [a for a in items if a.get("enabled", True)]
    items.sort(key=lambda a: (a.get("platform") or "", a.get("category") or "", a.get("alias") or ""))
    return items


def get_alias(alias_id: str) -> dict[str, Any] | None:
    with _LOCK:
        data = _load_unlocked()
        for a in data["aliases"]:
            if a["id"] == alias_id:
                return deepcopy(a)
    return None


def create_alias(body: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        data = _load_unlocked()
        entry = _normalize({**body, "updated_at": _utcnow()})
        if any(a["id"] == entry["id"] for a in data["aliases"]):
            raise ValueError(f"alias id already exists: {entry['id']}")
        if any(a["alias"].lower() == entry["alias"].lower() for a in data["aliases"]):
            raise ValueError(f"alias name already exists: {entry['alias']}")
        data["aliases"].append(entry)
        _save_unlocked(data)
        return deepcopy(entry)


def update_alias(alias_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        data = _load_unlocked()
        for i, existing in enumerate(data["aliases"]):
            if existing["id"] != alias_id:
                continue
            merged = {**existing, **{k: v for k, v in body.items() if v is not None}}
            merged["id"] = alias_id
            merged["updated_at"] = _utcnow()
            entry = _normalize(merged)
            if any(
                a["alias"].lower() == entry["alias"].lower() and a["id"] != alias_id
                for a in data["aliases"]
            ):
                raise ValueError(f"alias name already exists: {entry['alias']}")
            data["aliases"][i] = entry
            _save_unlocked(data)
            return deepcopy(entry)
    raise KeyError(alias_id)


def trash_path() -> Path:
    return install_root() / "data" / "eql_aliases_trash.json"


def _load_trash_unlocked() -> dict[str, Any]:
    path = trash_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        return {"version": 1, "aliases": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "aliases": []}
    if not isinstance(data, dict):
        return {"version": 1, "aliases": []}
    aliases = data.get("aliases") or []
    if not isinstance(aliases, list):
        aliases = []
    data["aliases"] = [a for a in aliases if isinstance(a, dict)]
    data["version"] = int(data.get("version") or 1)
    return data


def _save_trash_unlocked(data: dict[str, Any]) -> None:
    path = trash_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"version": int(data.get("version") or 1), "aliases": data.get("aliases") or []}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def list_trash() -> list[dict[str, Any]]:
    with _LOCK:
        data = _load_trash_unlocked()
        items = list(data.get("aliases") or [])
    items.sort(key=lambda a: (a.get("deleted_at") or "", a.get("alias") or ""), reverse=True)
    return items


def restore_from_trash(alias_id: str) -> dict[str, Any]:
    with _LOCK:
        trash = _load_trash_unlocked()
        found = None
        keep = []
        for a in trash.get("aliases") or []:
            if a.get("id") == alias_id and found is None:
                found = a
            else:
                keep.append(a)
        if found is None:
            raise KeyError(alias_id)
        trash["aliases"] = keep
        _save_trash_unlocked(trash)
        restored = deepcopy(found)
        restored.pop("deleted_at", None)
        restored.pop("deleted", None)
        data = _load_unlocked()
        if any(a["id"] == restored.get("id") for a in data["aliases"]):
            restored["id"] = uuid.uuid4().hex[:12]
        base_alias = restored.get("alias") or restored["id"]
        alias_name = base_alias
        n = 2
        while any(a["alias"].lower() == alias_name.lower() for a in data["aliases"]):
            alias_name = f"{base_alias} (restored {n})"
            n += 1
        restored["alias"] = alias_name
        restored["enabled"] = bool(restored.get("enabled", True))
        restored["updated_at"] = _utcnow()
        entry = _normalize(restored)
        data["aliases"].append(entry)
        _save_unlocked(data)
        return deepcopy(entry)


def purge_trash(alias_id: str | None = None) -> int:
    """Permanently remove one or all trash entries. Returns count removed."""
    with _LOCK:
        trash = _load_trash_unlocked()
        before = len(trash.get("aliases") or [])
        if alias_id is None:
            trash["aliases"] = []
        else:
            trash["aliases"] = [a for a in (trash.get("aliases") or []) if a.get("id") != alias_id]
        removed = before - len(trash.get("aliases") or [])
        _save_trash_unlocked(trash)
        return removed


def delete_alias(alias_id: str) -> dict[str, Any]:
    """Soft-delete: move alias into trash JSON for later restore."""
    with _LOCK:
        data = _load_unlocked()
        found = None
        keep = []
        for a in data["aliases"]:
            if a["id"] == alias_id and found is None:
                found = a
            else:
                keep.append(a)
        if found is None:
            raise KeyError(alias_id)
        data["aliases"] = keep
        _save_unlocked(data)
        trash = _load_trash_unlocked()
        archived = deepcopy(found)
        archived["deleted"] = True
        archived["deleted_at"] = _utcnow()
        trash["aliases"] = [a for a in (trash.get("aliases") or []) if a.get("id") != alias_id]
        trash["aliases"].append(archived)
        _save_trash_unlocked(trash)
        return deepcopy(archived)


def reset_to_seed() -> list[dict[str, Any]]:
    with _LOCK:
        data = {"version": 1, "aliases": _seed_entries()}
        _save_unlocked(data)
        return deepcopy(data["aliases"])


def store_info() -> dict[str, Any]:
    path = ensure_store()
    return {"path": str(path), "exists": path.exists(), "trash": str(trash_path())}
