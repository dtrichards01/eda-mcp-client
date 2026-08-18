"""Durable IP-prefix EQL catalog for chat (CRUD JSON store, like EQL aliases).

Chat shows the full enabled catalog; refine filters further on the EQL tab.
Platform tags: normal | srl | sros.
"""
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

PLATFORMS = ("normal", "srl", "sros")
_LOCK = threading.RLock()

_SRL_NI = ".namespace.node.srl.network-instance"
_SRL_EVPN = f"{_SRL_NI}.bgp-rib.afi-safi.evpn"
_SROS = ".namespace.node.sros.state"


def _evpn(rib: str, route: str) -> str:
    if rib == "local-rib":
        return f"{_SRL_EVPN}.local-rib.{route}"
    return f"{_SRL_EVPN}.rib-in-out.{rib}.{route}"


# Seed: short path-only base queries (filter further on EQL tab).
_SEED: list[dict[str, Any]] = [
    {
        "id": "srl-ipv4-rt",
        "title": "SRL · IPv4 route table",
        "description": (
            "Installed IPv4 routes (all NIs). Platform-specific — no normalized per-prefix route "
            "table exists; SROS equivalents are the base and VPRN route-tables. "
            "Filter further on the EQL tab."
        ),
        "platform": "srl",
        "group": "installed",
        "enabled": True,
        "eql": f"{_SRL_NI}.route-table.ipv4-unicast.route",
        "view_key": "srl_route_table_ipv4",
    },
    {
        "id": "srl-evpn-t1-local",
        "title": "SRL · EVPN T1 local-rib",
        "description": "NOTE: Ethernet AD (type 1) local-rib — often empty on single-homed EVPN labs. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("local-rib", "ethernet-ad-route"),
    },
    {
        "id": "srl-evpn-t1-in",
        "title": "SRL · EVPN T1 rib-in-post",
        "description": "NOTE: Ethernet AD (type 1) rib-in-post — often empty on single-homed EVPN labs.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("rib-in-post", "ethernet-ad-route"),
    },
    {
        "id": "srl-evpn-t1-out",
        "title": "SRL · EVPN T1 rib-out-post",
        "description": "NOTE: Ethernet AD (type 1) rib-out-post — often empty on single-homed EVPN labs.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("rib-out-post", "ethernet-ad-route"),
    },
    {
        "id": "srl-evpn-t2-local",
        "title": "SRL · EVPN T2 local-rib",
        "description": "MAC/IP (type 2) local-rib. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("local-rib", "mac-ip-route"),
        "view_key": "srl_evpn_rt2_mac_ip",
    },
    {
        "id": "srl-evpn-t2-in",
        "title": "SRL · EVPN T2 rib-in-post",
        "description": "MAC/IP (type 2) rib-in-post. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-in-post", "mac-ip-route"),
    },
    {
        "id": "srl-evpn-t2-out",
        "title": "SRL · EVPN T2 rib-out-post",
        "description": "MAC/IP (type 2) rib-out-post. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-out-post", "mac-ip-route"),
    },
    {
        "id": "srl-evpn-t3-local",
        "title": "SRL · EVPN T3 local-rib",
        "description": "IMET (type 3) local-rib. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("local-rib", "imet-route"),
    },
    {
        "id": "srl-evpn-t3-in",
        "title": "SRL · EVPN T3 rib-in-post",
        "description": "IMET (type 3) rib-in-post. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-in-post", "imet-route"),
        "view_key": "srl_evpn_rt3_imet",
    },
    {
        "id": "srl-evpn-t3-out",
        "title": "SRL · EVPN T3 rib-out-post",
        "description": "IMET (type 3) rib-out-post. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-out-post", "imet-route"),
    },
    {
        "id": "srl-evpn-t4-local",
        "title": "SRL · EVPN T4 local-rib",
        "description": "NOTE: Ethernet Segment (type 4) local-rib — often empty without multi-homing/ES.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("local-rib", "ethernet-segment-route"),
    },
    {
        "id": "srl-evpn-t4-in",
        "title": "SRL · EVPN T4 rib-in-post",
        "description": "NOTE: Ethernet Segment (type 4) rib-in-post — often empty without multi-homing/ES.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("rib-in-post", "ethernet-segment-route"),
        "view_key": "srl_evpn_rt4_es",
    },
    {
        "id": "srl-evpn-t4-out",
        "title": "SRL · EVPN T4 rib-out-post",
        "description": "NOTE: Ethernet Segment (type 4) rib-out-post — often empty without multi-homing/ES.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "note_only": True,
        "eql": _evpn("rib-out-post", "ethernet-segment-route"),
    },
    {
        "id": "srl-evpn-t5-local",
        "title": "SRL · EVPN T5 local-rib",
        "description": "IP-prefix (type 5) local-rib. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("local-rib", "ip-prefix-route"),
        "view_key": "srl_evpn_rt5_ip_prefix_local",
    },
    {
        "id": "srl-evpn-t5-in",
        "title": "SRL · EVPN T5 rib-in-post",
        "description": "IP-prefix (type 5) rib-in-post. Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-in-post", "ip-prefix-route"),
        "view_key": "srl_evpn_rt5_ip_prefix_rib_in",
    },
    {
        "id": "srl-evpn-t5-out",
        "title": "SRL · EVPN T5 rib-out-post",
        "description": "IP-prefix (type 5) rib-out-post (advertised). Filter on EQL tab.",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-out-post", "ip-prefix-route"),
        "view_key": "srl_evpn_rt5_ip_prefix",
    },
    {
        "id": "srl-l3vpn-ipv4-local",
        "title": "SRL · L3VPN-IPv4 local-rib",
        "description": "NOTE: VPN-IPv4 RIB — usually empty on EVPN DCGW lab; useful on SRL IPVPN labs.",
        "platform": "srl",
        "group": "note",
        "enabled": True,
        "note_only": True,
        "eql": f"{_SRL_NI}.bgp-rib.afi-safi.l3vpn-ipv4-unicast.l3vpn-ipv4-unicast.local-rib.route",
    },
    {
        "id": "sros-vprn-rt",
        "title": "SROS · VPRN route table",
        "description": "Installed VPRN IPv4 prefixes (evpn-ifl/bgp-vpn). Filter on EQL tab.",
        "platform": "sros",
        "group": "installed",
        "enabled": True,
        "eql": f"{_SROS}.service.vprn.route-table.unicast.ipv4.route",
        "view_key": "sros_evpn_ip_prefix_routes",
    },
    {
        "id": "sros-base-rt",
        "title": "SROS · Base router route table",
        "description": "Base router IPv4 routes. Filter on EQL tab.",
        "platform": "sros",
        "group": "installed",
        "enabled": True,
        "eql": f"{_SROS}.router.route-table.unicast.ipv4.route",
        "view_key": "sros_base_route_table_ipv4",
    },
    {
        "id": "sros-family-evpn",
        "title": "SROS · EVPN family-prefix",
        "description": "COUNTER-ONLY: per-neighbor EVPN received/active/sent (no per-route RIB in EQL).",
        "platform": "sros",
        "group": "wan-counters",
        "enabled": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.neighbor.statistics.family-prefix.evpn",
    },
    {
        "id": "sros-family-vpn-ipv4",
        "title": "SROS · VPN-IPv4 family-prefix",
        "description": "COUNTER-ONLY: per-neighbor VPN-IPv4 counts.",
        "platform": "sros",
        "group": "wan-counters",
        "enabled": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.neighbor.statistics.family-prefix.vpn-ipv4",
        "view_key": "sros_bgp_family_prefix_vpn_ipv4",
    },
    {
        "id": "sros-rpf-evpn",
        "title": "SROS · routes-per-family EVPN",
        "description": "COUNTER-ONLY: node-level EVPN route counts.",
        "platform": "sros",
        "group": "wan-counters",
        "enabled": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.statistics.routes-per-family.evpn",
        "view_key": "sros_bgp_routes_per_family_evpn",
    },
    {
        "id": "sros-rpf-vpn-ipv4",
        "title": "SROS · routes-per-family VPN-IPv4",
        "description": "COUNTER-ONLY: node-level VPN-IPv4 route counts.",
        "platform": "sros",
        "group": "wan-counters",
        "enabled": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.statistics.routes-per-family.vpn-ipv4",
    },
    {
        "id": "sros-vprn-nh",
        "title": "SROS · VPRN resolving nexthop",
        "description": "Nexthop + tunnel-type (VXLAN vs LDP). Filter on EQL tab.",
        "platform": "sros",
        "group": "mpls",
        "enabled": True,
        "eql": f"{_SROS}.service.vprn.route-table.unicast.ipv4.route.nexthop.resolving-nexthop",
    },
    {
        "id": "srl-ldp-bindings",
        "title": "SRL · LDP ipv4 bindings",
        "description": "Parent ipv4.bindings — all nested LDP binding metrics.",
        "platform": "srl",
        "group": "mpls",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings",
    },
    {
        "id": "srl-ldp-received-fec",
        "title": "SRL · LDP received-prefix-fec",
        "description": "Received FEC bindings (label, used-in-forwarding, ingress-lsr-fec).",
        "platform": "srl",
        "group": "mpls",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec",
        "view_key": "srl_ldp_received_prefix_fec",
    },
    {
        "id": "srl-ldp-advertised-fec",
        "title": "SRL · LDP advertised-prefix-fec",
        "description": "Advertised FEC bindings.",
        "platform": "srl",
        "group": "mpls",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.advertised-prefix-fec",
        "view_key": "srl_ldp_advertised_prefix_fec",
    },
    {
        "id": "srl-ldp-received-address",
        "title": "SRL · LDP received-address",
        "description": "Received address bindings.",
        "platform": "srl",
        "group": "mpls",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-address",
        "view_key": "srl_ldp_received_address",
    },
    {
        "id": "srl-ldp-next-hop",
        "title": "SRL · LDP FEC next-hop",
        "description": "Nested next-hop under received-prefix-fec.",
        "platform": "srl",
        "group": "mpls",
        "enabled": True,
        "eql": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec.next-hop",
        "view_key": "srl_ldp_next_hop",
    },
        {
        "id": "sros-ldp-prefixes",
        "title": "SROS · LDP active prefixes",
        "description": "LDP FEC table. Filter on EQL tab.",
        "platform": "sros",
        "group": "mpls",
        "enabled": True,
        "eql": f"{_SROS}.router.ldp.bindings.active.prefixes",
        "view_key": "sros_ldp_active_prefixes",
    },
    {
        "id": "sros-ldp-in-label",
        "title": "SROS · LDP in-label",
        "description": "Nested in-label list. Filter on EQL tab.",
        "platform": "sros",
        "group": "mpls",
        "enabled": True,
        "eql": f"{_SROS}.router.ldp.bindings.active.prefixes.in-label",
        "view_key": "sros_ldp_in_label",
    },
    {
        "id": "sros-ldp-out-label",
        "title": "SROS · LDP out-label",
        "description": "Nested out-label list. Filter on EQL tab.",
        "platform": "sros",
        "group": "mpls",
        "enabled": True,
        "eql": f"{_SROS}.router.ldp.bindings.active.prefixes.out-label",
        "view_key": "sros_ldp_out_label",
    },
    {
        "id": "sros-tunnel-table",
        "title": "SROS · IPv4 tunnel-table",
        "description": "Tunnel-table (LDP FECs etc.). Filter on EQL tab.",
        "platform": "sros",
        "group": "mpls",
        "enabled": True,
        "eql": f"{_SROS}.router.tunnel-table.ipv4.tunnel",
        "view_key": "sros_tunnel_table_ipv4",
    },

    # SROS CLI → EQL catalog (per-route EVPN/VPN RIB still missing — proxies marked cli_only)
    {
        "id": "sros-cli-evpn-ip-prefix",
        "title": "SROS · BGP EVPN ip-prefix",
        "description": "CLI-only: show router bgp routes evpn ip-prefix. Proxy: VPRN installed RT (no per-route EVPN RIB in EQL).",
        "platform": "sros",
        "group": "evpn",
        "enabled": True,
        "cli_only": True,
        "eql": f"{_SROS}.service.vprn.route-table.unicast.ipv4.route",
        "view_key": "sros_evpn_ip_prefix_routes",
    },
    {
        "id": "sros-cli-evpn-ip-prefix-hunt",
        "title": "SROS · BGP EVPN ip-prefix hunt",
        "description": "CLI-only: show router bgp routes evpn ip-prefix hunt. No EVPN rib-in/out — same VPRN proxy + family-prefix for peer counts.",
        "platform": "sros",
        "group": "evpn",
        "enabled": True,
        "cli_only": True,
        "eql": f"{_SROS}.service.vprn.route-table.unicast.ipv4.route",
    },
    {
        "id": "sros-cli-evpn-mac",
        "title": "SROS · BGP EVPN mac",
        "description": "CLI-only: show router bgp routes evpn mac. Proxy: VPLS FDB (may be empty while BGP MAC RIB has routes).",
        "platform": "sros",
        "group": "evpn",
        "enabled": True,
        "cli_only": True,
        "note_only": True,
        "eql": f"{_SROS}.service.vpls.fdb.mac",
    },
    {
        "id": "sros-cli-evpn-auto-disc",
        "title": "SROS · BGP EVPN auto-disc",
        "description": "CLI-only: show router bgp routes evpn auto-disc. Proxy: EVPN family-prefix counts.",
        "platform": "sros",
        "group": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.neighbor.statistics.family-prefix.evpn",
    },
    {
        "id": "sros-cli-evpn-all",
        "title": "SROS · BGP EVPN routes (all)",
        "description": "CLI-only: show router bgp routes evpn. Proxy: routes-per-family.evpn counts.",
        "platform": "sros",
        "group": "evpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.statistics.routes-per-family.evpn",
    },
    {
        "id": "sros-cli-vpn-ipv4",
        "title": "SROS · BGP vpn-ipv4",
        "description": "CLI-only: show router bgp routes vpn-ipv4. No vpn-ipv4 under bgp.rib — family-prefix counts.",
        "platform": "sros",
        "group": "vpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.neighbor.statistics.family-prefix.vpn-ipv4",
        "view_key": "sros_bgp_family_prefix_vpn_ipv4",
    },
    {
        "id": "sros-cli-vpn-ipv4-hunt",
        "title": "SROS · BGP vpn-ipv4 hunt",
        "description": "CLI-only: show router bgp routes vpn-ipv4 hunt. Proxy: routes-per-family.vpn-ipv4.",
        "platform": "sros",
        "group": "vpn",
        "enabled": True,
        "cli_only": True,
        "counter_only": True,
        "eql": f"{_SROS}.router.bgp.statistics.routes-per-family.vpn-ipv4",
    },
    {
        "id": "sros-bgp-rib-ipv4-local",
        "title": "SROS · BGP RIB IPv4 local-rib",
        "description": "Real path: bgp.rib.ipv4-unicast.local-rib (not EVPN/VPN).",
        "platform": "sros",
        "group": "bgp",
        "enabled": True,
        "eql": f"{_SROS}.router.bgp.rib.ipv4-unicast.local-rib.routes",
    },
    {
        "id": "sros-bgp-rib-ipv4-in",
        "title": "SROS · BGP RIB IPv4 rib-in-post",
        "description": "Real path: IPv4-unicast rib-in-post (hunt-like for unicast only).",
        "platform": "sros",
        "group": "bgp",
        "enabled": True,
        "eql": f"{_SROS}.router.bgp.rib.ipv4-unicast.rib-in-out.rib-in-post.routes",
    },
    {
        "id": "sros-bgp-rib-ipv4-out",
        "title": "SROS · BGP RIB IPv4 rib-out-post",
        "description": "Real path: IPv4-unicast rib-out-post.",
        "platform": "sros",
        "group": "bgp",
        "enabled": True,
        "eql": f"{_SROS}.router.bgp.rib.ipv4-unicast.rib-in-out.rib-out-post.routes",
    },
    {
        "id": "srl-cli-evpn-ip-prefix",
        "title": "SRL · BGP EVPN ip-prefix",
        "description": "SRL T5 local-rib (CLI parity with SROS show … evpn ip-prefix).",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("local-rib", "ip-prefix-route"),
        "view_key": "srl_evpn_rt5_ip_prefix_local",
    },
    {
        "id": "srl-cli-evpn-ip-prefix-hunt",
        "title": "SRL · BGP EVPN ip-prefix hunt",
        "description": "SRL T5 rib-in-post (hunt-like).",
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("rib-in-post", "ip-prefix-route"),
        "view_key": "srl_evpn_rt5_ip_prefix_rib_in",
    },
    {
        "id": "srl-cli-evpn-mac",
        "title": "SRL · BGP EVPN mac",
        "description": (
            "SRL T2 MAC/IP local-rib (CLI parity). SRL-only by necessity — no SROS per-route "
            "EVPN RIB and no normalized EVPN table."
        ),
        "platform": "srl",
        "group": "evpn-rib",
        "enabled": True,
        "eql": _evpn("local-rib", "mac-ip-route"),
        "view_key": "srl_evpn_rt2_mac_ip",
    },
    # --- normalized (.namespace.node.normal.*) route/prefix-adjacent entries ---
    # Audited live 2026-08-13 (clab-3-tier-leaf-spine-dcgw, 12 SRL + 6 SROS).
    # There is NO normalized per-prefix route table — only counts. Kept here so
    # the cross-platform option is visible next to the platform-specific ones.
    {
        "id": "normal-fabric-active-routes",
        "title": "Normalized · fabric active-route count (SRL + SROS)",
        "description": (
            "COUNTER-ONLY but covers both platforms: active-routes per node/fabric/router "
            "(18 rows across 12 SRL + 6 SROS). Use platform route tables for per-prefix rows."
        ),
        "platform": "normal",
        "group": "installed",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.fabrics_eda_nokia_com.v1.fabric.statistics",
    },
    {
        "id": "normal-router-route-count",
        "title": "Normalized · router active-route count (SRL rows only)",
        "description": (
            "COUNTER-ONLY and SRL-only in practice: ipv4/ipv6ActiveRoutes per vnet router. "
            "SROS VPRNs carry routes but return no rows — use the SROS VPRN route-table."
        ),
        "platform": "normal",
        "group": "installed",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.router.statistics",
    },
    {
        "id": "normal-interconnect-route-count",
        "title": "Normalized · DCI interconnect route count (SROS rows only)",
        "description": (
            "COUNTER-ONLY: routerinterconnect active-route counts. SROS-only here because DCI "
            "interconnects live on the dc-gw-* nodes; SRL coverage untested, not disproven."
        ),
        "platform": "normal",
        "group": "installed",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.routerinterconnect.statistics",
    },
    {
        "id": "normal-bd-mac-count",
        "title": "Normalized · bridge-domain MAC count (SRL rows only)",
        "description": (
            "COUNTER-ONLY and SRL-only in practice: activeEntries/totalEntries per bd + vnet. "
            "SROS VPLS services are up yet return no rows here."
        ),
        "platform": "normal",
        "group": "note",
        "enabled": True,
        "counter_only": True,
        "eql": ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomain.statistics",
    },

]


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def catalog_path() -> Path:
    return install_root() / "data" / "ip_prefix_catalog.json"


def package_seed_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "ip_prefix_catalog.json"


def _normalize(entry: dict[str, Any]) -> dict[str, Any]:
    e = deepcopy(entry)
    e["id"] = str(e.get("id") or "").strip() or uuid.uuid4().hex[:12]
    e["title"] = str(e.get("title") or e["id"]).strip()
    e["description"] = str(e.get("description") or "").strip()
    platform = str(e.get("platform") or "normal").strip().lower()
    if platform not in PLATFORMS:
        platform = "normal"
    e["platform"] = platform
    e["group"] = str(e.get("group") or "general").strip() or "general"
    e["enabled"] = bool(e.get("enabled", True))
    e["counter_only"] = bool(e.get("counter_only", False))
    e["cli_only"] = bool(e.get("cli_only", False))
    e["note_only"] = bool(e.get("note_only", False))
    e["eql"] = re.sub(r"\s+", " ", str(e.get("eql") or "").strip())
    vk = e.get("view_key")
    e["view_key"] = str(vk).strip() if vk else None
    e["updated_at"] = str(e.get("updated_at") or _utcnow())
    if not e["eql"]:
        raise ValueError("eql is required")
    if not e["title"]:
        raise ValueError("title is required")
    return e


def _seed_entries() -> list[dict[str, Any]]:
    now = _utcnow()
    return [_normalize({**raw, "updated_at": now}) for raw in _SEED]


def ensure_store() -> Path:
    path = catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        pkg = package_seed_path()
        if pkg.exists() and pkg.resolve() != path.resolve():
            path.write_text(pkg.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            payload = {"version": 1, "entries": _seed_entries()}
            path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        if not pkg.exists():
            pkg.parent.mkdir(parents=True, exist_ok=True)
            pkg.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _load_unlocked() -> dict[str, Any]:
    path = ensure_store()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        data = {"version": 1, "entries": []}
    entries = data.get("entries") or data.get("aliases") or []
    if not isinstance(entries, list):
        entries = []
    data["entries"] = [_normalize(a) for a in entries if isinstance(a, dict)]
    data["version"] = int(data.get("version") or 1)
    return data


def _save_unlocked(data: dict[str, Any]) -> None:
    path = ensure_store()
    payload = {"version": int(data.get("version") or 1), "entries": data.get("entries") or []}
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def list_entries(
    *,
    platform: str | None = None,
    enabled_only: bool = False,
    include_disabled: bool = True,
) -> list[dict[str, Any]]:
    with _LOCK:
        data = _load_unlocked()
        items = list(data["entries"])
    if platform and platform not in ("", "all"):
        plat = platform.lower()
        items = [a for a in items if a["platform"] == plat]
    if enabled_only or not include_disabled:
        items = [a for a in items if a.get("enabled", True)]
    items.sort(key=lambda a: (a.get("platform") or "", a.get("group") or "", a.get("title") or ""))
    return items


def get_entry(entry_id: str) -> dict[str, Any] | None:
    with _LOCK:
        data = _load_unlocked()
        for e in data["entries"]:
            if e["id"] == entry_id:
                return e
    return None


def create_entry(body: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        data = _load_unlocked()
        entry = _normalize({**body, "id": body.get("id") or uuid.uuid4().hex[:12], "updated_at": _utcnow()})
        if any(e["id"] == entry["id"] for e in data["entries"]):
            raise ValueError(f"id already exists: {entry['id']}")
        data["entries"].append(entry)
        _save_unlocked(data)
        return entry


def update_entry(entry_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        data = _load_unlocked()
        for i, e in enumerate(data["entries"]):
            if e["id"] != entry_id:
                continue
            merged = {**e, **{k: v for k, v in body.items() if v is not None}, "id": entry_id, "updated_at": _utcnow()}
            entry = _normalize(merged)
            data["entries"][i] = entry
            _save_unlocked(data)
            return entry
        raise KeyError(entry_id)


def delete_entry(entry_id: str) -> None:
    with _LOCK:
        data = _load_unlocked()
        before = len(data["entries"])
        data["entries"] = [e for e in data["entries"] if e["id"] != entry_id]
        if len(data["entries"]) == before:
            raise KeyError(entry_id)
        _save_unlocked(data)


def reset_to_seed() -> list[dict[str, Any]]:
    with _LOCK:
        data = {"version": 1, "entries": _seed_entries()}
        _save_unlocked(data)
        return list(data["entries"])


def store_info() -> dict[str, Any]:
    path = ensure_store()
    return {"path": str(path), "exists": path.exists(), "count": len(list_entries(include_disabled=True))}


def is_ip_prefix_catalog_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    if re.search(r"\bip[- ]?prefix(?:es)?\b", q, re.I):
        return True
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?prefixes?\b", q, re.I):
        return True
    if re.search(r"\b(?:show|list)\s+(?:all\s+)?(?:ip\s+)?(?:routes?|prefixes?)\b", q, re.I) and re.search(
        r"\b(?:evpn|overlay|vprn|vpn[- ]?ipv4|type\s*[1-5]|rt[1-5]|ldp|tunnel[- ]?table)\b", q, re.I
    ):
        return True
    if re.search(r"\b(?:ip[- ]?prefix|prefix)\s+catalog\b", q, re.I):
        return True
    return False


def ip_prefix_catalog_suggestions(
    query: str = "",
    *,
    platform: str | None = None,
    limit: int | None = None,
    enabled_only: bool = True,
) -> list[dict[str, Any]]:
    """Full curated catalog for chat chips — short path-only EQL."""
    q = (query or "").lower()
    plat = (platform or "").lower().strip() or None
    if not plat:
        if re.search(r"\b(?:srl|sr[\s-]?linux)\b", q):
            plat = "srl"
        elif re.search(r"\b(?:sros|sr[\s-]?os|timos|dc-gw|dcgw)\b", q):
            plat = "sros"

    from eda_mcp_client.web.eql_filters import build_view_eql, parse_query_filters, prepare_eql_for_execution
    from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

    filt = parse_query_filters(query).to_dict()
    out: list[dict[str, Any]] = []
    for opt in list_entries(platform=plat, enabled_only=enabled_only):
        view_key = opt.get("view_key")
        if view_key and view_key in VIEWS_BY_KEY:
            view = VIEWS_BY_KEY[view_key]
            eql = prepare_eql_for_execution(build_view_eql(view, filt))
            args: dict[str, Any] = {"view": view_key, "filters": filt}
        else:
            eql = prepare_eql_for_execution(opt["eql"])
            args = {"eql": eql}
        item: dict[str, Any] = {
            "key": view_key or opt["eql"],
            "label": opt["title"],
            "description": opt["description"],
            "reason": opt["description"],
            "surface": f"namespace_node_{opt['platform']}",
            "kind": opt.get("group") or "general",
            "platform": opt["platform"],
            "eql": eql,
            "id": opt["id"],
            "counter_only": bool(opt.get("counter_only")),
            "cli_only": bool(opt.get("cli_only")),
            "note_only": bool(opt.get("note_only")),
            "tool": "query_eda_view" if view_key else "run_eda_eql",
            "arguments": args,
        }
        out.append(item)
        if limit is not None and len(out) >= limit:
            break
    return out
