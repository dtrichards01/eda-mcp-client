"""Platform applicability + normalized/SRL/SROS equivalence matrix for EQL queries.

Single maintained source of truth for:

* which node platforms an EQL query can possibly return rows for
  (``platform_applicability``) — used to disable impossible node selections in
  the EQL-tab Diff picker;
* the cross-platform equivalent of a platform-specific query
  (``equivalents_for``) — used to offer "use the SROS equivalent" /
  "use the normalized query" actions;
* the audit matrix itself (``MATRIX``) — normalized vs SRL vs SROS coverage per
  functional area, with the live evidence each verdict is based on.

Evidence was collected on kind context ``kind-eda-demo-wsl2``, namespace
``clab-3-tier-leaf-spine-dcgw`` (12 SRL: leaf-1..8 + spine-1..4; 6 SROS:
dc-gw-1..4 + pe-1..2) on 2026-08-13 via MCP ``eql``. ``rows`` / ``srl`` /
``sros`` in each entry are observed counts, not guesses. Re-verify with
``scripts/validate_eql_seeds.py`` and ``scripts/audit_platform_matrix.py``.

Coverage verdicts
-----------------
``both``      normalized path returned rows for SRL **and** SROS nodes.
``srl_only``  normalized path exists but only SRL nodes produced rows here.
``sros_only`` normalized path exists but only SROS nodes produced rows here.
``none``      no normalized path for this function — platform-specific only.
``cr_layer``  cross-platform coverage comes from the CR/status layer
              (``.namespace.resources.cr.*``), not ``.namespace.node.normal.*``.
"""

from __future__ import annotations

import re
from typing import Any

# Platform tokens shared with eql_aliases.PLATFORMS / ip_prefix_catalog.
PLATFORM_SRL = "srl"
PLATFORM_SROS = "sros"
PLATFORM_NORMAL = "normal"
PLATFORM_ANY = "any"

NODE_SRL_ROOT = ".namespace.node.srl."
NODE_SROS_ROOT = ".namespace.node.sros."
NODE_NORMAL_ROOT = ".namespace.node.normal."

# --- normalized root ------------------------------------------------------
# `.namespace.node.normal.<app>_eda_nokia_com.<ver>.<kind>.<table>` is EDA's
# vendor-neutral *app* state, NOT a full normalized device model. Only 12 leaf
# tables exist (components / fabrics / interfaces / services); container paths
# (e.g. `...v1.interface`) are not queryable and return 0 rows. There is no
# normalized route table, BGP RIB, EVPN RIB or MAC/FDB table.
NORMALIZED_LEAF_TABLES: tuple[str, ...] = (
    ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.cpu",
    ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.memory",
    ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.volume",
    ".namespace.node.normal.components_eda_nokia_com.v2.fan.fan",
    ".namespace.node.normal.components_eda_nokia_com.v2.fantray.fan",
    ".namespace.node.normal.fabrics_eda_nokia_com.v1.fabric.statistics",
    ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.lldp",
    ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.member.trafficrate",
    ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomain.statistics",
    ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomaininterconnect.statistics",
    ".namespace.node.normal.services_eda_nokia_com.v2.router.statistics",
    ".namespace.node.normal.services_eda_nokia_com.v2.routerinterconnect.statistics",
)

# Normalized tables that only produced rows for one platform in this lab. Used
# for a *non-blocking* advisory (normalized root still allows every node).
NORMALIZED_SINGLE_PLATFORM: dict[str, str] = {
    ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.volume": PLATFORM_SROS,
    ".namespace.node.normal.components_eda_nokia_com.v2.fan.fan": PLATFORM_SRL,
    ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.member.trafficrate": PLATFORM_SRL,
    ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomain.statistics": PLATFORM_SRL,
    ".namespace.node.normal.services_eda_nokia_com.v2.router.statistics": PLATFORM_SRL,
    ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomaininterconnect.statistics": PLATFORM_SROS,
    ".namespace.node.normal.services_eda_nokia_com.v2.routerinterconnect.statistics": PLATFORM_SROS,
}

# --- the audit matrix ----------------------------------------------------
# Each entry: one functional area. `normal` / `srl` / `sros` hold the best EQL
# path for that platform (empty string = none exists). `evidence` records the
# live row/node counts behind the verdict.
MATRIX: list[dict[str, Any]] = [
    {
        "id": "lldp-neighbors",
        "function": "LLDP neighbours",
        "normal": ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.lldp",
        "srl": ".namespace.node.srl.system.lldp.interface.neighbor",
        "sros": ".namespace.node.sros.state.port.ethernet.lldp.dest-mac.remote-system",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "Normalized LLDP is the best cross-platform surface: 108 rows over all "
            "12 SRL + 6 SROS nodes, and it carries mem_node_os (srl/sros) plus "
            "neighbors[].node/interface. Platform paths are richer per-neighbour "
            "(SROS remote-system has chassis-id/system-description) but single-platform."
        ),
        "evidence": {"normal": "108 rows / 12 SRL + 6 SROS / 13 fields",
                     "srl": "204 rows / 12 SRL / 13 fields",
                     "sros": "28 rows / 6 SROS / 16 fields"},
    },
    {
        "id": "node-cpu",
        "function": "Control-module CPU utilisation",
        "normal": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.cpu",
        "srl": ".namespace.node.srl.platform.control",
        "sros": ".namespace.node.sros.state.system.cpu",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "Normalized CPU covers both platforms with identical fields "
            "(utilization.instant/oneMinute/fiveMinutes, role, architecture). "
            "Prefer it over the platform paths — SROS system.cpu exposes only 3 fields."
        ),
        "evidence": {"normal": "18 rows / 12 SRL + 6 SROS / 10 fields",
                     "srl": "12 rows / 12 SRL / 14 fields",
                     "sros": "18 rows / 6 SROS / 3 fields"},
    },
    {
        "id": "node-memory",
        "function": "Control-module memory",
        "normal": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.memory",
        "srl": ".namespace.node.srl.platform.control",
        "sros": "",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "Normalized memory covers both platforms (free/total/used bytes + "
            "utilizationPercent). Clear win for normalized: SROS has no single system-memory "
            "table — state.system.memory-pools is a container of ~40 per-protocol pools "
            "(oam, ospf, pki, …) and returns no rows itself."
        ),
        "evidence": {"normal": "18 rows / 12 SRL + 6 SROS / 9 fields",
                     "sros": "state.system.memory-pools: 0 rows (container only)"},
    },
    {
        "id": "fan-speed",
        "function": "Fan / environmental",
        "normal": ".namespace.node.normal.components_eda_nokia_com.v2.fantray.fan",
        "srl": ".namespace.node.normal.components_eda_nokia_com.v2.fan.fan",
        "sros": "",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "Use fantray.fan for cross-platform (96 rows, 12 SRL + 6 SROS). "
            "The sibling fan.fan table returned SRL rows only."
        ),
        "evidence": {"normal": "96 rows / 12 SRL + 6 SROS / 5 fields",
                     "srl": "fan.fan: 72 rows / 12 SRL only"},
    },
    {
        "id": "fabric-active-routes",
        "function": "Per-node fabric route count",
        "normal": ".namespace.node.normal.fabrics_eda_nokia_com.v1.fabric.statistics",
        "srl": "",
        "sros": "",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "counter_only": True,
        "note": (
            "Normalized fabric.statistics gives active-routes per node/fabric/router for "
            "both platforms — but it is a COUNT only. For per-prefix rows you must drop to "
            "the platform route tables (no normalized route table exists)."
        ),
        "evidence": {"normal": "18 rows / 12 SRL + 6 SROS / 7 fields (active-routes)"},
    },
    {
        "id": "node-storage",
        "function": "Control-module storage volumes",
        "normal": ".namespace.node.normal.components_eda_nokia_com.v2.controlmodule.volume",
        "srl": "",
        "sros": "",
        "coverage": "sros_only",
        "prefer": PLATFORM_SROS,
        "note": "Normalized-root path, but only SROS nodes report volumes (cf1:/ etc.). SRL returns no rows.",
        "evidence": {"normal": "18 rows / 0 SRL + 6 SROS / 11 fields"},
    },
    {
        "id": "interface-traffic-rate",
        "function": "Interface traffic rate (bps)",
        "normal": ".namespace.node.normal.interfaces_eda_nokia_com.v1.interface.member.trafficrate",
        "srl": ".namespace.node.srl.interface",
        "sros": ".namespace.node.sros.state.port",
        "coverage": "srl_only",
        "prefer": PLATFORM_SRL,
        "note": (
            "Normalized-root path but SRL-only in practice (82 rows, all SRL) even though "
            "mem_node_os exists as a field. For SROS interface counters use state.port."
        ),
        "evidence": {"normal": "82 rows / 12 SRL + 0 SROS / 10 fields",
                     "sros": "state.port: 162 rows / 6 SROS / 22 fields"},
    },
    {
        "id": "interfaces-oper-state",
        "function": "Interface admin/oper state",
        "normal": ".namespace.resources.cr.interfaces_eda_nokia_com.v1.interface",
        "srl": ".namespace.node.srl.interface",
        "sros": ".namespace.node.sros.state.port",
        "coverage": "cr_layer",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "There is NO normalized node-state interface table. The cross-platform surface is "
            "the Interface CR: status.members[].operationalState / .speed / .neighbors covers "
            "SRL and SROS members (110 rows incl. dc-gw-*). Node attribution is "
            "spec.members[].node, not .namespace.node.name — so it is not per-node diffable "
            "the same way node tables are."
        ),
        "evidence": {"normal": "110 CR rows / 43 fields / SRL + SROS members",
                     "srl": "112 subinterface rows / 12 SRL",
                     "sros": "162 port rows / 6 SROS"},
    },
    {
        "id": "bgp-sessions",
        "function": "BGP neighbour session state",
        "normal": ".namespace.resources.cr.protocols_eda_nokia_com.v2.defaultbgppeer",
        "srl": ".namespace.node.srl.network-instance.protocols.bgp.neighbor",
        "sros": ".namespace.node.sros.state.router.bgp.neighbor",
        "coverage": "cr_layer",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "IMPORTANT asymmetry: SROS node-state bgp.neighbor exposes only 4 fields "
            "(ip-address, router-name) — NO session-state. SRL's equivalent has 28 fields "
            "incl. session-state/peer-as/last-established. The cross-platform answer is the "
            "DefaultBGPPeer CR (status.sessionState / operationalState / health), 236 rows "
            "covering both SRL fabric peers and SROS dc-gw peers."
        ),
        "evidence": {"normal": "236 CR rows / 42 fields / SRL + SROS peers",
                     "srl": "180 rows / 12 SRL / 28 fields",
                     "sros": "56 rows / 4 SROS / 4 fields (no session-state)"},
    },
    {
        "id": "route-table-ipv4",
        "function": "IPv4 route table (per prefix)",
        "normal": "",
        "srl": ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route",
        "sros": ".namespace.node.sros.state.router.route-table.unicast.ipv4.route",
        "coverage": "none",
        "prefer": "",
        "note": (
            "No normalized per-prefix route table. Closest normalized surface is "
            "fabrics.fabric.statistics active-routes (a count). SRL keys on ipv4-prefix + "
            "network-instance.name; SROS base router keys on ipv4-prefix + router-name."
        ),
        "evidence": {"srl": "347 rows / 12 SRL / 19 fields",
                     "sros": "116 rows / 6 SROS / 9 fields"},
    },
    {
        "id": "vrf-route-table",
        "function": "VRF / service route count (normalized)",
        "normal": ".namespace.node.normal.services_eda_nokia_com.v2.router.statistics",
        "srl": "",
        "sros": "",
        "coverage": "srl_only",
        "prefer": "",
        "counter_only": True,
        "note": (
            "Normalized router.statistics (ipv4ActiveRoutes/ipv6ActiveRoutes per vnet) is "
            "SRL-only here even though SROS VPRNs exist and carry routes — so it is a count, "
            "on one platform. Per-prefix VRF routes stay platform-specific."
        ),
        "evidence": {"normal": "6 rows / 6 SRL + 0 SROS",
                     "sros": "VPRN RT: 31 rows / 4 SROS / 9 fields"},
    },
    {
        "id": "bgp-rib-ipv4",
        "function": "BGP RIB — IPv4 unicast",
        "normal": "",
        "srl": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.ipv4-unicast.ipv4-unicast.local-rib.route",
        "sros": ".namespace.node.sros.state.router.bgp.rib.ipv4-unicast.local-rib.routes",
        "coverage": "none",
        "prefer": "",
        "note": (
            "No normalized BGP RIB. SROS ipv4-unicast local-rib is real and rich (160 rows / "
            "27 fields). The SRL ipv4-unicast rib path above returned 0 rows in this lab — "
            "SRL fabric routes are visible via the route-table instead."
        ),
        "evidence": {"sros": "160 rows / 4 SROS / 27 fields", "srl": "0 rows (verify path)"},
    },
    {
        "id": "evpn-ip-prefix",
        "function": "EVPN IP-prefix routes (type 5)",
        "normal": "",
        "srl": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route",
        "sros": ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
        "coverage": "none",
        "prefer": "",
        "cli_only_sros": True,
        "sros_proxy": ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn",
        "sros_cli": "show router bgp routes evpn ip-prefix",
        "match_prefixes": [
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route",
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-in-post.ip-prefix-route",
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route",
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route",
        ],
        "note": (
            "No normalized EVPN RIB exists. SRL per-route type-5 is "
            "bgp-rib.afi-safi.evpn.*.ip-prefix-route (local-rib / rib-in-post / rib-out-post). "
            "SROS has no per-route EVPN EQL ??? closest proxy is the installed VPRN IPv4 "
            "route-table (evpn-ifl/bgp-vpn), or EVPN routes-per-family / family-prefix counters, "
            "or CLI show router bgp routes evpn ip-prefix."
        ),
        "evidence": {
            "srl": "T5 local-rib 212 rows / 6 SRL / 25 fields",
            "sros": "VPRN RT 31 rows / 4 SROS / 9 fields; bgp.rib.evpn: 0 rows",
        },
    },
    {
        "id": "evpn-routes",
        "function": "EVPN routes (types 1–5, per route)",
        "normal": "",
        "srl": ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.mac-ip-route",
        "sros": "",
        "coverage": "none",
        "prefer": PLATFORM_SRL,
        "cli_only_sros": True,
        "sros_proxy": ".namespace.node.sros.state.router.bgp.statistics.routes-per-family.evpn",
        "sros_cli": "show router bgp routes evpn",
        # Any EVPN route type (mac-ip-route, imet-route, ethernet-ad-route, …) and
        # any rib (local-rib / rib-in-post / rib-out-post) maps to this entry.
        "match_prefixes": [".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn."],
        "note": (
            "RE-CONFIRMED 2026-08-13: there is NO per-route EVPN RIB for SROS in EQL and no "
            "normalized EVPN table either. .namespace.node.sros.state.router.bgp.rib.evpn."
            "local-rib.routes returns 0 rows. SRL per-route EVPN is real (T2 181 rows, T5 212 "
            "rows, T3 50 rows, ~25 fields each). For SROS use the counters "
            "(routes-per-family.evpn / neighbor.statistics.family-prefix.evpn), the installed "
            "VPRN route-table, or classic CLI."
        ),
        "evidence": {"srl": "T5 212 rows / 6 SRL / 25 fields; T2 181 rows / 8 SRL / 25 fields",
                     "sros": "bgp.rib.evpn.local-rib.routes: 0 rows"},
    },
    {
        "id": "mac-fdb",
        "function": "MAC / FDB table",
        "normal": ".namespace.node.normal.services_eda_nokia_com.v2.bridgedomain.statistics",
        "srl": ".namespace.node.srl.network-instance.bridge-table.mac-table.mac",
        "sros": ".namespace.node.sros.state.service.vpls.fdb.mac",
        "coverage": "srl_only",
        "prefer": "",
        "note": (
            "Normalized bridgedomain.statistics is a MAC *count* (activeEntries/totalEntries) "
            "and returned SRL rows only — even though SROS VPLS services exist and are up "
            "(bd-3 on dc-gw-1..4). Per-MAC rows stay platform-specific; SROS vpls.fdb.mac is "
            "frequently empty in this lab."
        ),
        "evidence": {"normal": "8 rows / 8 SRL + 0 SROS",
                     "srl": "20–22 rows / 6–8 SRL / 11 fields",
                     "sros": "0–3 rows / intermittent"},
    },
    {
        "id": "ldp-bindings",
        "function": "LDP label bindings",
        "normal": "",
        "srl": ".namespace.node.srl.network-instance.protocols.ldp.ipv4.bindings.received-prefix-fec",
        "sros": ".namespace.node.sros.state.router.ldp.bindings.active.prefixes",
        "coverage": "none",
        "prefer": PLATFORM_SROS,
        "empty_platforms": [PLATFORM_SRL],
        "note": (
            "SROS-only in practice: LDP runs on the WAN side (56 rows / 6 SROS). The SRL LDP "
            "path returned 0 rows in this EVPN lab. No normalized LDP table."
        ),
        "evidence": {"sros": "56 rows / 6 SROS / 7 fields", "srl": "0 rows"},
    },
    {
        "id": "tunnel-table",
        "function": "MPLS tunnel table",
        "normal": "",
        "srl": "",
        "sros": ".namespace.node.sros.state.router.tunnel-table.ipv4.tunnel",
        "coverage": "none",
        "prefer": PLATFORM_SROS,
        "note": "SROS-only concept in this lab (LDP/RSVP tunnels). SRL overlay uses VXLAN VTEPs instead.",
        "evidence": {"sros": "26 rows / 6 SROS / 19 fields"},
    },
    {
        "id": "vxlan-vtep",
        "function": "VXLAN tunnel endpoints",
        "normal": "",
        "srl": ".namespace.node.srl.tunnel.vxlan-tunnel.vtep",
        "sros": ".namespace.node.sros.state.service.system.vxlan",
        "coverage": "none",
        "prefer": "",
        "note": (
            "Both platforms expose VXLAN but with different shapes: SRL lists per-VTEP rows "
            "(destination/index/type), SROS exposes only system-level VXLAN state (4 fields). "
            "Not comparable field-for-field; no normalized table."
        ),
        "evidence": {"srl": "18 rows / 7 SRL / 5 fields", "sros": "6 rows / 6 SROS / 4 fields"},
    },
    {
        "id": "interconnect-stats",
        "function": "DCI interconnect statistics",
        "normal": ".namespace.node.normal.services_eda_nokia_com.v2.routerinterconnect.statistics",
        "srl": "",
        "sros": "",
        "coverage": "sros_only",
        "prefer": PLATFORM_NORMAL,
        "note": (
            "Normalized interconnect statistics returned SROS rows only — expected, because "
            "DCI interconnects are configured on the dc-gw-* SROS nodes in this lab. Cannot "
            "prove SRL coverage here (no SRL interconnect exists to test)."
        ),
        "evidence": {"normal": "routerinterconnect 6 rows / 4 SROS; bridgedomaininterconnect 4 rows / 4 SROS"},
    },
    {
        "id": "alarms",
        "function": "Alarms",
        "normal": ".namespace.alarms.v1.alarm",
        "srl": "",
        "sros": "",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": "Namespace-level and platform-agnostic — every node applies.",
        "evidence": {"normal": "400+ rows / 28 fields / all platforms"},
    },
    {
        "id": "node-inventory",
        "function": "Node inventory / OS",
        "normal": ".namespace.resources.cr.core_eda_nokia_com.v1.toponode",
        "srl": "",
        "sros": "",
        "coverage": "both",
        "prefer": PLATFORM_NORMAL,
        "note": "TopoNode CR is the source of truth for spec.operatingSystem (srl/sros) used by platform gating.",
        "evidence": {"normal": "18 rows / 39 fields / 12 srl + 6 sros"},
    },
]

_MATRIX_BY_ID = {entry["id"]: entry for entry in MATRIX}

# Human labels for platform tokens.
PLATFORM_LABELS = {
    PLATFORM_SRL: "SR Linux",
    PLATFORM_SROS: "SR OS",
    PLATFORM_NORMAL: "normalized (SRL + SROS)",
    PLATFORM_ANY: "any platform",
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _path_head(eql: str) -> str:
    """Leading dotted path of an EQL string (before fields/where/limit)."""
    text = _norm(eql)
    match = re.match(r"^(\.[\w\-.]+)", text)
    return match.group(1) if match else ""


def classify_platform(eql: str) -> str:
    """Platform a raw EQL string is bound to, from its path root."""
    text = _norm(eql).lower()
    if not text:
        return PLATFORM_ANY
    if NODE_NORMAL_ROOT in text:
        return PLATFORM_NORMAL
    if NODE_SRL_ROOT in text or text.startswith(".namespace.node.srl"):
        return PLATFORM_SRL
    if NODE_SROS_ROOT in text or text.startswith(".namespace.node.sros"):
        return PLATFORM_SROS
    return PLATFORM_ANY


def allowed_os_for_platform(platform: str) -> list[str]:
    """Node operating systems that can satisfy a query of this platform."""
    plat = str(platform or "").lower()
    if plat == PLATFORM_SRL:
        return [PLATFORM_SRL]
    if plat == PLATFORM_SROS:
        return [PLATFORM_SROS]
    return [PLATFORM_SRL, PLATFORM_SROS]


def matrix_entry_for(eql: str) -> dict[str, Any] | None:
    """Best matrix entry for an EQL string (longest matching platform path)."""
    head = _path_head(eql)
    if not head:
        return None
    best: dict[str, Any] | None = None
    best_len = 0
    for entry in reversed(MATRIX):
        candidates = [
            entry.get(key) or ""
            for key in (PLATFORM_NORMAL, PLATFORM_SRL, PLATFORM_SROS)
        ]
        # `match_prefixes` catches families of sibling tables (e.g. every EVPN
        # route type under .bgp-rib.afi-safi.evpn.).
        for prefix in entry.get("match_prefixes") or []:
            if head.startswith(prefix) and len(prefix) >= best_len:
                best, best_len = entry, len(prefix)
        for path in candidates:
            if not path:
                continue
            if head.startswith(path) or path.startswith(head):
                overlap = len(path) if head.startswith(path) else len(head)
                if overlap >= best_len:
                    best, best_len = entry, overlap
    return best


def platform_applicability(eql: str, alias_platform: str | None = None) -> dict[str, Any]:
    """Which platforms a query can return rows for, and why.

    ``alias_platform`` (from a saved alias / catalog entry) wins over path
    sniffing when it names a concrete platform, because a saved entry may point
    at a CR path while still being platform-scoped.
    """
    detected = classify_platform(eql)
    plat = str(alias_platform or "").lower().strip()
    source = "alias"
    if plat not in (PLATFORM_SRL, PLATFORM_SROS, PLATFORM_NORMAL, PLATFORM_ANY):
        plat, source = detected, "path"
    elif plat in (PLATFORM_NORMAL, PLATFORM_ANY) and detected in (PLATFORM_SRL, PLATFORM_SROS):
        # A saved entry tagged normal/any but whose EQL is platform-rooted:
        # the path is authoritative for what can return rows.
        plat, source = detected, "path"

    allowed = allowed_os_for_platform(plat)
    entry = matrix_entry_for(eql)
    head = _path_head(eql)

    if plat == PLATFORM_SRL:
        reason = "SR Linux-only query (.namespace.node.srl.…) — SR OS nodes cannot return rows."
    elif plat == PLATFORM_SROS:
        reason = "SR OS-only query (.namespace.node.sros.state.…) — SR Linux nodes cannot return rows."
    elif plat == PLATFORM_NORMAL:
        reason = "Normalized query — applies to SR Linux and SR OS nodes."
    else:
        reason = "Platform-agnostic query (CR / namespace scope) — all nodes apply."

    advisory = ""
    single = ""
    for path, only_platform in NORMALIZED_SINGLE_PLATFORM.items():
        if head.startswith(path):
            single = only_platform
            advisory = (
                f"Normalized path, but only {PLATFORM_LABELS[only_platform]} nodes returned rows "
                "for it in this lab — the other platform will show an empty set rather than an error."
            )
            break

    return {
        "platform": plat,
        "platform_label": PLATFORM_LABELS.get(plat, plat),
        "platform_source": source,
        "detected_from_path": detected,
        "allowed_os": allowed,
        "reason": reason,
        "advisory": advisory,
        "single_platform_evidence": single,
        "matrix_id": (entry or {}).get("id", ""),
        "function": (entry or {}).get("function", ""),
        "coverage": (entry or {}).get("coverage", ""),
        "note": (entry or {}).get("note", ""),
        "path_head": head,
    }


_NODE_FILTER_RE = re.compile(
    r"""\.namespace\.node\.name\s*=\s*(?P<q>["'])(?P<node>[^"']+)(?P=q)""",
    re.IGNORECASE,
)


def _swap_path(eql: str, old_path: str, new_path: str) -> str:
    """Rebuild a query on ``new_path``, keeping only a node filter.

    Everything else from the original query is dropped on purpose: ``fields
    [...]`` lists and ``where`` clauses reference leaf names that exist only on
    the original platform, so carrying them over would produce a query that
    errors or silently returns nothing.
    """
    nodes = [m.group("node") for m in _NODE_FILTER_RE.finditer(_norm(eql))]
    if not new_path:
        return ""
    if len(nodes) == 1:
        return f'{new_path} where (.namespace.node.name = "{nodes[0]}")'
    return new_path


def equivalents_for(eql: str, alias_platform: str | None = None) -> list[dict[str, Any]]:
    """Cross-platform alternatives for a query, best option first.

    Each item: ``{platform, label, eql, title, note, kind}`` where ``kind`` is
    ``normalized`` (covers both), ``platform`` (the other NOS), ``proxy``
    (counters / installed state) or ``cli_only`` (no EQL equivalent exists).
    """
    info = platform_applicability(eql, alias_platform)
    entry = matrix_entry_for(eql)
    if not entry:
        return []
    head = info["path_head"]
    current = info["platform"]
    out: list[dict[str, Any]] = []

    normal_path = entry.get(PLATFORM_NORMAL) or ""
    if normal_path and not head.startswith(normal_path) and entry.get("coverage") in ("both", "cr_layer"):
        cr_layer = entry.get("coverage") == "cr_layer"
        out.append(
            {
                "kind": "normalized",
                "platform": PLATFORM_NORMAL,
                "label": "Use the normalized query — covers SRL + SROS",
                # CR-layer paths have no .namespace.node.name column, so never
                # carry a node filter across to them.
                "eql": normal_path if cr_layer else _swap_path(eql, head, normal_path),
                "title": entry["function"],
                "note": entry.get("note", ""),
            }
        )

    other = PLATFORM_SROS if current == PLATFORM_SRL else PLATFORM_SRL
    other_path = entry.get(other) or ""
    if current in (PLATFORM_SRL, PLATFORM_SROS) and other_path:
        empty_here = other in (entry.get("empty_platforms") or [])
        label = f"Use the {PLATFORM_LABELS[other]} equivalent"
        if entry.get("id") == "evpn-ip-prefix":
            label = f"Use the {PLATFORM_LABELS[other]} EVPN IP-prefix path"
        elif entry.get("id") == "route-table-ipv4":
            label = f"Use the {PLATFORM_LABELS[other]} IPv4 route-table"
        if empty_here:
            label += " (path exists but returned no rows in this lab)"
        out.append(
            {
                "kind": "platform",
                "platform": other,
                "label": label,
                "eql": _swap_path(eql, head, other_path),
                "title": entry["function"],
                "note": entry.get("note", ""),
                "known_empty": empty_here,
            }
        )

    # Honest fallback: SROS has no per-route EVPN RIB.
    if current == PLATFORM_SRL and entry.get("cli_only_sros"):
        proxy = entry.get("sros_proxy") or ""
        if proxy:
            out.append(
                {
                    "kind": "proxy",
                    "platform": PLATFORM_SROS,
                    "label": "SR OS has no EQL equivalent — use the closest proxy (counters)",
                    "eql": proxy,
                    "title": entry["function"],
                    "note": entry.get("note", ""),
                }
            )
        cli = entry.get("sros_cli") or ""
        if cli:
            out.append(
                {
                    "kind": "cli_only",
                    "platform": PLATFORM_SROS,
                    "label": f"SR OS per-route data is CLI-only: {cli}",
                    "eql": "",
                    "title": entry["function"],
                    "note": entry.get("note", ""),
                }
            )
    return out


def matrix_rows() -> list[dict[str, Any]]:
    """Matrix as flat rows for API/doc rendering."""
    return [
        {
            "id": e["id"],
            "function": e["function"],
            "normal": e.get(PLATFORM_NORMAL, ""),
            "srl": e.get(PLATFORM_SRL, ""),
            "sros": e.get(PLATFORM_SROS, ""),
            "coverage": e.get("coverage", ""),
            "covers_both": e.get("coverage") in ("both", "cr_layer"),
            "prefer": e.get("prefer", ""),
            "note": e.get("note", ""),
            "evidence": e.get("evidence", {}),
        }
        for e in MATRIX
    ]


def platform_info(eql: str, alias_platform: str | None = None) -> dict[str, Any]:
    """Full payload for the UI: applicability + equivalents."""
    info = platform_applicability(eql, alias_platform)
    info["equivalents"] = equivalents_for(eql, alias_platform)
    info["normalized_leaf_tables"] = list(NORMALIZED_LEAF_TABLES)
    return info
