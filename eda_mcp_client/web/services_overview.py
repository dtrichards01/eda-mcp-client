"""Unified services overview: virtual networks with BD/router/VLAN/EVI/VNI."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.eql_filters import QueryFilters, is_bridge_name, is_router_name
from eda_mcp_client.web.resource_status import _tone_for_value

SERVICES_OVERVIEW_VIEW = "services_overview"

OVERVIEW_COLUMNS: tuple[tuple[str, str], ...] = (
    ("service", "Service"),
    ("namespace", "Namespace"),
    ("profile", "Profile"),
    ("kind", "Kind"),
    ("component", "Name"),
    ("detail", "Details"),
    ("vlan_id", "VLAN ID"),
    ("evi", "EVI"),
    ("vni", "VNI"),
)

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass
class ServicesOverviewFilters:
    name: str | None = None
    kind: str | None = None
    evi: str | None = None
    vni: str | None = None

    def to_dict(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.name:
            out["name"] = self.name
        if self.kind:
            out["kind"] = self.kind
        if self.evi:
            out["evi"] = self.evi
        if self.vni:
            out["vni"] = self.vni
        return out

    @classmethod
    def from_dict(cls, data: dict[str, str] | QueryFilters | None) -> "ServicesOverviewFilters":
        if isinstance(data, ServicesOverviewFilters):
            return data
        if isinstance(data, QueryFilters):
            return cls(name=data.name)
        if not data:
            return cls()
        return cls(
            name=data.get("name") or None,
            kind=data.get("kind") or None,
            evi=data.get("evi") or None,
            vni=data.get("vni") or None,
        )



COMPONENT_RESOURCE_TYPES: dict[str, str] = {
    "BridgeDomain": "bridgedomain",
    "Router": "router",
    "VLAN": "vlan",
    "IRB": "irbinterface",
    "RoutedInterface": "routedinterface",
    "BridgeInterface": "bridgeinterface",
    "VirtualNetwork": "virtualnetwork",
    "Fabric": "fabric",
}


def _resource_type_for_kind(kind: str | None) -> str | None:
    if not kind:
        return None
    return COMPONENT_RESOURCE_TYPES.get(kind) or kind.lower().replace(" ", "")

def _cell(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)[:80]
    return str(value)


def _rows_from_result(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    data = result.get("structuredContent") or result
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return [r for r in data["data"] if isinstance(r, dict)]
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(block.get("text") or "")
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
                return [r for r in parsed["data"] if isinstance(r, dict)]
    return []


def _ns_name(cr: dict[str, Any]) -> tuple[str, str]:
    meta = cr.get("metadata") or {}
    ns = meta.get("namespace") or cr.get(".namespace.name") or cr.get("namespace") or "—"
    name = meta.get("name") or cr.get("name") or "—"
    return str(ns), str(name)


def _infer_profile(spec: dict[str, Any]) -> str:
    if spec.get("profile"):
        return str(spec["profile"])
    has_bd = bool(spec.get("bridgeDomains"))
    has_rtr = bool(spec.get("routers"))
    has_irb = bool(spec.get("irbInterfaces"))
    has_routed = bool(spec.get("routedInterfaces"))
    has_vlan = bool(spec.get("vlans"))
    if has_rtr and not has_bd and not has_vlan:
        return "l3-routed-only"
    if has_bd and has_rtr and has_irb:
        return "l2-irb"
    if has_bd and (has_vlan or has_routed):
        return "l2-only+"
    if has_bd:
        return "l2-only"
    return "—"


def _state_maps(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = row.get("name")
        if name:
            out[str(name)] = row
    return out



_LOOPBACK_SYSTEM_TYPES = frozenset({"loopback", "system"})


def _infer_routed_iface_type(inner: dict[str, Any], ri_name: str, iface: str) -> str:
    explicit = str(inner.get("type") or inner.get("interfaceType") or "").lower()
    if explicit in _LOOPBACK_SYSTEM_TYPES:
        return explicit
    iface_l = (iface or "").lower()
    name_l = (ri_name or "").lower()
    if iface_l.startswith("lo") or "loopback" in name_l or name_l.startswith("lo-"):
        return "loopback"
    if iface_l in ("system0", "mgmt0") or "system" in name_l:
        return "system"
    return "routed"


def _vlan_id_for_routed(inner: dict[str, Any], ri_name: str, iface: str) -> Any:
    if _infer_routed_iface_type(inner, ri_name, iface) in _LOOPBACK_SYSTEM_TYPES:
        return None
    return inner.get("vlanID")

def _evi_vni_from_state(state: dict[str, Any] | None) -> tuple[Any, Any]:
    if not state:
        return None, None
    spec = state.get("spec") or {}
    return spec.get("evi"), spec.get("vni")




def _iface_spec(item: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {}
    inner = item.get("spec")
    return inner if isinstance(inner, dict) else item


def _first_ipv4_prefix(addrs: Any) -> str | None:
    if not isinstance(addrs, list):
        return None
    for addr in addrs:
        if not isinstance(addr, dict):
            continue
        v4 = addr.get("ipv4Address") or addr
        if isinstance(v4, dict) and v4.get("ipPrefix"):
            return str(v4["ipPrefix"])
        if addr.get("ipPrefix"):
            return str(addr["ipPrefix"])
    return None



def _first_ip_prefix(addrs: Any) -> str | None:
    v4 = _first_ipv4_prefix(addrs)
    if v4:
        return v4
    if not isinstance(addrs, list):
        return None
    for addr in addrs:
        if not isinstance(addr, dict):
            if addr and "/" in str(addr):
                return str(addr)
            continue
        if addr.get("ipPrefix") and "/" in str(addr.get("ipPrefix")):
            return str(addr["ipPrefix"])
        v6 = addr.get("ipv6Address")
        if isinstance(v6, dict) and v6.get("ipPrefix"):
            return str(v6["ipPrefix"])
    return None


def _ip_prefixes_from_spec(spec: dict[str, Any]) -> list[str]:
    prefixes: list[str] = []
    for key in ("ipAddresses", "ipv4Addresses", "ipv6Addresses"):
        val = spec.get(key)
        if not val:
            continue
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    p = _first_ip_prefix([item])
                    if p:
                        prefixes.append(p)
                elif item and "/" in str(item):
                    prefixes.append(str(item))
    return prefixes


def _ip_prefixes_from_row(row: dict[str, Any]) -> list[str]:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    prefixes = _ip_prefixes_from_spec(spec)
    if not prefixes:
        status = row.get("status") if isinstance(row.get("status"), dict) else {}
        prefixes = _ip_prefixes_from_spec(status)
    return prefixes


def _node_from_row(row: dict[str, Any]) -> str | None:
    for key in (
        ".namespace.node.name",
        "node.name",
        ".node.name",
        "spec.node",
        "status.node",
    ):
        val = row.get(key)
        if val and str(val) not in ("—", "?", ""):
            return str(val)
    return None


def _nodes_from_row(row: dict[str, Any]) -> list[str]:
    nodes: list[str] = []
    n = _node_from_row(row)
    if n:
        nodes.append(n)
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    extra = status.get("nodes")
    if isinstance(extra, list):
        for item in extra:
            if item:
                nodes.append(str(item))
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    spec_node = spec.get("node")
    if spec_node:
        nodes.append(str(spec_node))
    seen: set[str] = set()
    out: list[str] = []
    for x in nodes:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def _nodes_by_name(rows: list[dict[str, Any]]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for row in rows:
        name = row.get("name")
        if not name:
            continue
        key = str(name)
        for node in _nodes_from_row(row):
            out.setdefault(key, set()).add(node)
    return out


def _ip_by_name(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for row in rows:
        name = row.get("name")
        if not name:
            continue
        prefs = _ip_prefixes_from_row(row)
        if prefs:
            key = str(name)
            out.setdefault(key, []).extend(prefs)
    return out


def _merge_ip_maps(*maps: dict[str, list[str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for mp in maps:
        for name, prefs in mp.items():
            out.setdefault(name, []).extend(prefs)
    deduped: dict[str, list[str]] = {}
    for name, prefs in out.items():
        seen: set[str] = set()
        unique: list[str] = []
        for p in prefs:
            if p not in seen:
                seen.add(p)
                unique.append(p)
        deduped[name] = unique
    return deduped


def _set_component_ip(comp: dict[str, Any], prefs: list[str]) -> None:
    if not prefs:
        return
    comp["ip_prefix"] = prefs[0]
    if len(prefs) > 1:
        comp["ip_prefixes"] = prefs
    detail = str(comp.get("detail") or "")
    if detail and detail != "—" and "ip=" in detail:
        comp["detail"] = re.sub(r"ip=[^,]+", f"ip={prefs[0]}", detail)
    elif comp.get("kind") in ("IRB", "RoutedInterface"):
        comp["detail"] = f"ip={prefs[0]}"


def _apply_active_nodes_to_vnets(vnets: list[dict[str, Any]]) -> None:
    for vnet in vnets:
        nodes: set[str] = set()
        for comp in vnet.get("components") or []:
            comp_nodes = comp.get("active_nodes")
            if isinstance(comp_nodes, list):
                nodes.update(str(n) for n in comp_nodes if n and str(n) != "—")
        if nodes:
            sorted_nodes = sorted(nodes)
            vnet["active_nodes"] = sorted_nodes
            vnet["nodes"] = ", ".join(sorted_nodes)


def _overview_row(
    *,
    service: str,
    namespace: str,
    profile: str,
    kind: str,
    component: str,
    vlan_id: Any = None,
    evi: Any = None,
    vni: Any = None,
    detail: str | None = None,
) -> dict[str, str]:
    return {
        "service": service,
        "namespace": namespace,
        "profile": profile,
        "kind": kind,
        "component": component,
        "detail": _cell(detail),
        "vlan_id": _cell(vlan_id),
        "evi": _cell(evi),
        "vni": _cell(vni),
    }


def _resolve_display_mode(filters: "ServicesOverviewFilters", row_count: int) -> str:
    """cards = vnet summary; cards_detail = one vnet expanded; table = flat components."""
    if filters.kind:
        return "table"
    if filters.name and row_count and row_count <= 24:
        return "cards_detail"
    if filters.evi or filters.vni:
        return "table"
    return "cards"





def _is_present(value: Any) -> bool:
    return value is not None and str(value) != "—"


def _first_component_name(components: list[dict[str, Any]], kind: str) -> str:
    for item in components:
        if item.get("kind") == kind and _is_present(item.get("name")):
            return str(item["name"])
    return "—"


def _first_component_field(components: list[dict[str, Any]], kind: str, field: str) -> str:
    for item in components:
        if item.get("kind") == kind and _is_present(item.get(field)):
            return str(item[field])
    return "—"


def _join_component_names(components: list[dict[str, Any]], kind: str) -> str:
    names = []
    for item in components:
        if item.get("kind") == kind and _is_present(item.get("name")):
            names.append(str(item["name"]))
    return ", ".join(names) if names else "—"


def _join_component_fields(
    components: list[dict[str, Any]],
    kind: str | None,
    field: str,
) -> str:
    vals: list[str] = []
    for item in components:
        if kind is not None and item.get("kind") != kind:
            continue
        val = item.get(field)
        if _is_present(val):
            vals.append(str(val))
    return ", ".join(vals) if vals else "—"


def _detail_field(detail: str, key: str) -> str | None:
    if not detail or detail == "—":
        return None
    m = re.search(rf"{re.escape(key)}=([^,]+)", detail)
    return m.group(1).strip() if m else None


def _join_ip_prefixes(components: list[dict[str, Any]], kind: str) -> str:
    vals: list[str] = []
    for item in components:
        if item.get("kind") != kind:
            continue
        for key in ("ip_prefix", "ip_prefixes"):
            raw = item.get(key)
            if _is_present(raw):
                vals.append(str(raw))
        detail_ip = _detail_field(str(item.get("detail") or ""), "ip")
        if detail_ip:
            vals.append(detail_ip)
    return ", ".join(vals) if vals else "—"


def _join_evpn_prefixes(components: list[dict[str, Any]]) -> str:
    vals: list[str] = []
    for item in components:
        prefs = item.get("evpn_ip_prefixes")
        if isinstance(prefs, list):
            for pref in prefs:
                if _is_present(pref):
                    vals.append(str(pref))
        count = item.get("evpn_ip_prefix_count")
        if not vals and count and int(count) > 0:
            vals.append(str(count))
    return ", ".join(vals) if vals else "—"


def _compare_fields(components: list[dict[str, Any]]) -> dict[str, str]:
    return {
        "bridge_domain": _first_component_name(components, "BridgeDomain"),
        "router": _first_component_name(components, "Router"),
        "bd_evi": _first_component_field(components, "BridgeDomain", "evi"),
        "bd_vni": _first_component_field(components, "BridgeDomain", "vni"),
        "router_evi": _first_component_field(components, "Router", "evi"),
        "router_vni": _first_component_field(components, "Router", "vni"),
        "vlan_ids": _join_component_fields(components, "VLAN", "vlan_id"),
        "irb_names": _join_component_names(components, "IRB"),
        "irb_ips": _join_ip_prefixes(components, "IRB"),
        "routed_ips": _join_ip_prefixes(components, "RoutedInterface"),
        "esi": _join_component_fields(components, None, "esi"),
        "route_targets": _join_component_fields(components, None, "route_target"),
        "evpn_prefixes": _join_evpn_prefixes(components),
        "active_nodes": _join_component_fields(components, None, "nodes"),
    }


def _compare_summary(components: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    oper: dict[str, int] = {"ok": 0, "bad": 0, "warn": 0, "neutral": 0}
    evpn_prefix_routes = 0
    for item in components:
        kind = item.get("kind") or "Other"
        counts[kind] = counts.get(kind, 0) + 1
        status = str(item.get("status") or "—")
        if status != "—":
            tone = _tone_for_value(status)
            item["status_tone"] = tone
        else:
            tone = item.get("status_tone") or "neutral"
        if tone in oper:
            oper[tone] += 1
        else:
            oper["neutral"] += 1
        if kind == "Router":
            evpn_prefix_routes += int(item.get("evpn_ip_prefix_count") or 0)
    return {
        "counts": counts,
        "oper": oper,
        "evpn_prefix_routes": evpn_prefix_routes,
        "fields": _compare_fields(components),
    }


def _vnet_health(compare_summary: dict[str, Any]) -> dict[str, str]:
    oper = compare_summary.get("oper") or {}
    if oper.get("bad", 0) > 0:
        return {"level": "bad", "label": "Degraded"}
    if oper.get("warn", 0) > 0:
        return {"level": "warn", "label": "Warning"}
    if oper.get("ok", 0) > 0:
        return {"level": "ok", "label": "Healthy"}
    return {"level": "unknown", "label": "Unknown"}


def _vnet_chips(vnet: dict[str, Any], compare_summary: dict[str, Any]) -> list[dict[str, str]]:
    chips: list[dict[str, str]] = []
    profile = vnet.get("profile")
    if profile and profile != "—":
        chips.append({"label": "Profile", "value": str(profile), "tone": "neutral"})
    comps = vnet.get("components") or []
    if comps:
        chips.append({"label": "Components", "value": str(len(comps)), "tone": "neutral"})
    counts = compare_summary.get("counts") or {}
    for kind in ("BridgeDomain", "Router", "VLAN"):
        n = counts.get(kind, 0)
        if n:
            chips.append({"label": kind, "value": str(n), "tone": "neutral"})
    evpn = compare_summary.get("evpn_prefix_routes") or 0
    if evpn:
        chips.append({"label": "EVPN routes", "value": str(evpn), "tone": "neutral"})
    active = vnet.get("active_nodes") or []
    if active:
        shown = active[:6]
        suffix = "…" if len(active) > 6 else ""
        chips.append({
            "label": "Nodes" if len(active) > 1 else "Node",
            "value": ", ".join(shown) + suffix,
            "tone": "neutral",
        })
    return chips


def finalize_vnet_groups(vnets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for vnet in vnets:
        summary = _compare_summary(vnet.get("components") or [])
        if vnet.get("active_nodes"):
            summary.setdefault("fields", {})["active_nodes"] = ", ".join(vnet["active_nodes"])
        vnet["compare_summary"] = summary
        vnet["health"] = _vnet_health(summary)
        vnet["chips"] = _vnet_chips(vnet, summary)
    return vnets


def group_overview_rows(rows: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    vnet_map: dict[str, dict[str, Any]] = {}
    standalone: list[dict[str, str]] = []
    for row in rows:
        if row.get("service") in (None, "", "—"):
            standalone.append(row)
            continue
        key = f"{row.get('namespace', '—')}|{row.get('service', '—')}"
        if key not in vnet_map:
            vnet_map[key] = {
                "name": row["service"],
                "namespace": row.get("namespace", "—"),
                "profile": row.get("profile", "—"),
                "components": [],
            }
        kind = row.get("kind", "—")
        comp = {
            "kind": kind,
            "resource_type": _resource_type_for_kind(kind),
            "name": row.get("component", "—"),
            "detail": row.get("detail", "—"),
            "vlan_id": row.get("vlan_id", "—"),
            "evi": row.get("evi", "—"),
            "vni": row.get("vni", "—"),
        }
        for extra in ("esi", "route_target", "status", "ip_prefix", "ip_prefixes", "active_nodes", "nodes"):
            if row.get(extra):
                comp[extra] = row[extra]
        if row.get("iface_type"):
            comp["iface_type"] = row["iface_type"]
        vnet_map[key]["components"].append(comp)
    vnets = finalize_vnet_groups(sorted(vnet_map.values(), key=lambda v: (v["namespace"], v["name"])))
    return vnets, standalone


def build_overview_rows(
    vnets: list[dict[str, Any]],
    bd_states: dict[str, dict[str, Any]],
    rtr_states: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for vnet in vnets:
        ns, service = _ns_name(vnet)
        spec = vnet.get("spec") or {}
        profile = _infer_profile(spec)

        for item in spec.get("bridgeDomains") or []:
            if not isinstance(item, dict):
                continue
            bd_name = str(item.get("name") or "—")
            evi, vni = _evi_vni_from_state(bd_states.get(bd_name))
            rows.append(_overview_row(
                service=service, namespace=ns, profile=profile,
                kind="BridgeDomain", component=bd_name, evi=evi, vni=vni,
            ))

        for item in spec.get("routers") or []:
            if not isinstance(item, dict):
                continue
            rtr_name = str(item.get("name") or "—")
            evi, vni = _evi_vni_from_state(rtr_states.get(rtr_name))
            rows.append(_overview_row(
                service=service, namespace=ns, profile=profile,
                kind="Router", component=rtr_name, evi=evi, vni=vni,
            ))

        for item in spec.get("vlans") or []:
            if not isinstance(item, dict):
                continue
            vlan_name = str(item.get("name") or "—")
            inner = item.get("spec") if isinstance(item.get("spec"), dict) else item
            bd_ref = str((inner or {}).get("bridgeDomain") or "—")
            vlan_id = (inner or {}).get("vlanID")
            evi, vni = _evi_vni_from_state(bd_states.get(bd_ref)) if bd_ref != "—" else (None, None)
            rows.append(_overview_row(
                service=service, namespace=ns, profile=profile,
                kind="VLAN", component=vlan_name, vlan_id=vlan_id, evi=evi, vni=vni,
                detail=f"bridgeDomain={bd_ref}" if bd_ref != "—" else None,
            ))

        for item in spec.get("irbInterfaces") or []:
            if not isinstance(item, dict):
                continue
            irb_name = str(item.get("name") or "—")
            inner = _iface_spec(item)
            router_ref = str(inner.get("router") or "—")
            bd_ref = str(inner.get("bridgeDomain") or "—")
            ip = _first_ip_prefix(inner.get("ipAddresses")) or "—"
            row = _overview_row(
                service=service, namespace=ns, profile=profile,
                kind="IRB", component=irb_name,
                detail=f"router={router_ref}, bd={bd_ref}, ip={ip}",
            )
            if ip != "—":
                row["ip_prefix"] = ip
            rows.append(row)

        for item in spec.get("routedInterfaces") or []:
            if not isinstance(item, dict):
                continue
            ri_name = str(item.get("name") or "—")
            inner = _iface_spec(item)
            router_ref = str(inner.get("router") or "—")
            iface = str(inner.get("interface") or "—")
            ip = _first_ip_prefix(inner.get("ipv4Addresses")) or _first_ip_prefix(inner.get("ipv6Addresses")) or "—"
            iface_type = _infer_routed_iface_type(inner, ri_name, iface)
            vlan_id = _vlan_id_for_routed(inner, ri_name, iface)
            row = _overview_row(
                service=service, namespace=ns, profile=profile,
                kind="RoutedInterface", component=ri_name,
                vlan_id=vlan_id,
                detail=f"router={router_ref}, if={iface}, ip={ip}",
            )
            row["iface_type"] = iface_type
            if ip != "—":
                row["ip_prefix"] = ip
            rows.append(row)

        for item in spec.get("bridgeInterfaces") or []:
            if not isinstance(item, dict):
                continue
            bi_name = str(item.get("name") or "—")
            inner = _iface_spec(item)
            bd_ref = str(inner.get("bridgeDomain") or "—")
            iface = str(inner.get("interface") or "—")
            rows.append(_overview_row(
                service=service, namespace=ns, profile=profile,
                kind="BridgeInterface", component=bi_name,
                detail=f"bd={bd_ref}, if={iface}",
            ))

    seen_bd = {r["component"] for r in rows if r["kind"] == "BridgeDomain"}
    seen_rtr = {r["component"] for r in rows if r["kind"] == "Router"}

    for bd_name, bd_st in bd_states.items():
        if bd_name in seen_bd:
            continue
        ns = str(bd_st.get(".namespace.name") or (bd_st.get("metadata") or {}).get("namespace") or "—")
        evi, vni = _evi_vni_from_state(bd_st)
        rows.append(_overview_row(
            service="—", namespace=ns, profile="standalone",
            kind="BridgeDomain", component=bd_name, evi=evi, vni=vni,
        ))

    for rtr_name, rtr_st in rtr_states.items():
        if rtr_name in seen_rtr:
            continue
        ns = str(rtr_st.get(".namespace.name") or (rtr_st.get("metadata") or {}).get("namespace") or "—")
        evi, vni = _evi_vni_from_state(rtr_st)
        rows.append(_overview_row(
            service="—", namespace=ns, profile="standalone",
            kind="Router", component=rtr_name, evi=evi, vni=vni,
        ))

    return rows


_KIND_ALIASES = {
    "bd": "bridgedomain",
    "bridge": "bridgedomain",
    "bridgedomain": "bridgedomain",
    "bridge domain": "bridgedomain",
    "bridge domains": "bridgedomain",
    "router": "router",
    "routers": "router",
    "vlan": "vlan",
    "vlans": "vlan",
    "irb": "irb",
    "irbs": "irb",
    "routed": "routedinterface",
    "routedinterface": "routedinterface",
    "routedinterfaces": "routedinterface",
    "loopback": "routedinterface",
    "loopbacks": "routedinterface",
    "bridgeinterface": "bridgeinterface",
    "bridgeinterfaces": "bridgeinterface",
}


_FOR_STOPWORDS = frozenset({"this", "it", "that", "service", "services", "them", "one"})


def parse_services_overview_filters(query: str, data: dict[str, str] | None = None) -> ServicesOverviewFilters:
    base = ServicesOverviewFilters.from_dict(data)
    q = (query or "").strip()
    ql = q.lower()

    if not base.kind:
        if re.search(r"\b(?:only|just|filter\s+to)\s+(?:bd|bridge\s+domains?|bridgedomains?)\b", ql):
            base.kind = "bridgedomain"
        elif re.search(r"\b(?:only|just|filter\s+to)\s+(?:routers?|router\s+services?)\b", ql):
            base.kind = "router"
        elif re.search(r"\b(?:only|just|filter\s+to)\s+vlans?\b", ql):
            base.kind = "vlan"

    if not base.evi:
        m = re.search(r"\bevi\s*[=:]?\s*(\d+)\b", q, re.I)
        if m:
            base.evi = m.group(1)
    if not base.vni:
        m = re.search(r"\bvni\s*[=:]?\s*(\d+)\b", q, re.I)
        if m:
            base.vni = m.group(1)

    if not base.name:
        from eda_mcp_client.web.eql_filters import parse_query_filters

        if parse_query_filters(q).node:
            return base
        for pat in (
            re.compile(r'["\']([a-zA-Z][a-zA-Z0-9_-]+)["\']'),
            re.compile(r"\bfor\s+([a-zA-Z][a-zA-Z0-9_-]+)\b", re.I),  # stopwords filtered below
            re.compile(r"\b(router-[a-zA-Z0-9_-]+|bd-[a-zA-Z0-9_-]+|vlan-[a-zA-Z0-9_-]+|vnet-[a-zA-Z0-9_-]+)\b", re.I),
        ):
            m = pat.search(q)
            if m:
                candidate = m.group(1)
                if candidate.lower() in _FOR_STOPWORDS:
                    continue
                base.name = candidate
                break

    return base


def apply_overview_filters(rows: list[dict[str, str]], filters: ServicesOverviewFilters) -> list[dict[str, str]]:
    out = rows
    if filters.kind:
        kind_key = _KIND_ALIASES.get(filters.kind.lower(), filters.kind).lower()
        if kind_key == "bridgedomain":
            out = [r for r in out if r["kind"] == "BridgeDomain"]
        elif kind_key == "router":
            out = [r for r in out if r["kind"] == "Router"]
        elif kind_key == "vlan":
            out = [r for r in out if r["kind"] == "VLAN"]
        elif kind_key == "irb":
            out = [r for r in out if r["kind"] == "IRB"]
        elif kind_key == "routedinterface":
            out = [r for r in out if r["kind"] == "RoutedInterface"]
        elif kind_key == "bridgeinterface":
            out = [r for r in out if r["kind"] == "BridgeInterface"]

    if filters.name:
        needle = filters.name.lower()
        out = [
            r for r in out
            if needle in r["service"].lower()
            or needle in r["component"].lower()
            or (is_bridge_name(filters.name) and r["kind"] == "BridgeDomain" and r["component"].lower() == needle)
            or (is_router_name(filters.name) and r["kind"] == "Router" and r["component"].lower() == needle)
        ]

    if filters.evi:
        out = [r for r in out if r["evi"] == filters.evi]
    if filters.vni:
        out = [r for r in out if r["vni"] == filters.vni]
    return out


async def _eql_rows(call_tool: CallTool, eql: str) -> list[dict[str, Any]]:
    result = await call_tool("eql", {"eql": eql})
    return _rows_from_result(result)




def _oper_state_from_row(row: dict[str, Any] | None) -> str | None:
    if not row:
        return None
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("oper-state", "operState", "oper_state"):
        if status.get(key):
            return str(status[key])
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    for key in ("oper-state", "operState"):
        if spec.get(key):
            return str(spec[key])
    return None


async def _enrich_service_cards(
    call_tool: CallTool,
    groups: dict[str, Any],
    *,
    cards_detail: bool = False,
) -> None:
    """Enrich vnet cards with active nodes, interface IPs, and optional EVPN detail."""
    vnets = groups.get("vnets") or []
    if not vnets:
        return
    bd_state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomainstate "
        "fields [name, .namespace.node.name, status.oper-state, status.nodes, spec.evi, spec.vni]",
    )
    rtr_state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.routerstate "
        "fields [name, .namespace.node.name, status.oper-state, status.nodes, spec.evi, spec.vni]",
    )
    irb_state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.irbinterfacestate "
        "fields [name, .namespace.node.name, spec.ipAddresses, spec.ipv4Addresses]",
    )
    ri_state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v1.routedinterfacestate "
        "fields [name, .namespace.node.name, spec.ipv4Addresses, spec.ipv6Addresses]",
    )
    bi_state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.bridgeinterfacestate "
        "fields [name, .namespace.node.name]",
    )
    irb_cfg_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.irbinterface "
        "fields [name, spec.ipAddresses]",
    )
    ri_cfg_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v1.routedinterface "
        "fields [name, spec.ipv4Addresses, spec.ipv6Addresses]",
    )
    bd_cfg_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomain "
        "fields [name, status.nodes]",
    )
    rtr_cfg_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.router "
        "fields [name, status.nodes]",
    )

    bd_nodes = _nodes_by_name(bd_state_rows)
    rtr_nodes = _nodes_by_name(rtr_state_rows)
    irb_nodes = _nodes_by_name(irb_state_rows)
    ri_nodes = _nodes_by_name(ri_state_rows)
    bi_nodes = _nodes_by_name(bi_state_rows)
    for row in bd_cfg_rows:
        name = row.get("name")
        if name:
            for node in _nodes_from_row(row):
                bd_nodes.setdefault(str(name), set()).add(node)
    for row in rtr_cfg_rows:
        name = row.get("name")
        if name:
            for node in _nodes_from_row(row):
                rtr_nodes.setdefault(str(name), set()).add(node)

    irb_ips = _merge_ip_maps(_ip_by_name(irb_state_rows), _ip_by_name(irb_cfg_rows))
    ri_ips = _merge_ip_maps(_ip_by_name(ri_state_rows), _ip_by_name(ri_cfg_rows))

    bd_map = _state_maps(bd_state_rows)
    rtr_map = _state_maps(rtr_state_rows)

    prefixes_by_router: dict[str, list[str]] = {}
    if cards_detail:
        prefix_rows = await _eql_rows(
            call_tool,
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.rib-in-out.rib-out-post.ip-prefix-route "
            "fields [ipv4-prefix, .namespace.node.name, .namespace.node.srl.network-instance.name]",
        )
        for pr in prefix_rows:
            ni = str(pr.get(".namespace.node.srl.network-instance.name") or pr.get("network-instance.name") or "")
            pref = str(pr.get("ipv4-prefix") or pr.get("prefix") or "")
            if ni and pref:
                prefixes_by_router.setdefault(ni, []).append(pref)

    kind_node_maps = {
        "BridgeDomain": bd_nodes,
        "Router": rtr_nodes,
        "IRB": irb_nodes,
        "RoutedInterface": ri_nodes,
        "BridgeInterface": bi_nodes,
    }
    kind_ip_maps = {
        "IRB": irb_ips,
        "RoutedInterface": ri_ips,
    }

    for vnet in vnets:
        for comp in vnet.get("components") or []:
            kind = comp.get("kind")
            name = str(comp.get("name") or "")
            node_map = kind_node_maps.get(kind) or {}
            comp_nodes = sorted(node_map.get(name) or [])
            if comp_nodes:
                comp["active_nodes"] = comp_nodes
                comp["nodes"] = ", ".join(comp_nodes)

            ip_map = kind_ip_maps.get(kind) or {}
            prefs = ip_map.get(name) or []
            if not prefs:
                detail_ip = _detail_field(str(comp.get("detail") or ""), "ip")
                if detail_ip and detail_ip != "—":
                    prefs = [detail_ip]
            _set_component_ip(comp, prefs)

            if kind == "BridgeDomain":
                oper = _oper_state_from_row(bd_map.get(name))
                if oper:
                    comp["status"] = oper
            elif kind == "Router":
                oper = _oper_state_from_row(rtr_map.get(name))
                if oper:
                    comp["status"] = oper
                if cards_detail:
                    evpn_prefs = prefixes_by_router.get(name) or []
                    if evpn_prefs:
                        comp["evpn_ip_prefixes"] = evpn_prefs[:8]
                        comp["evpn_ip_prefix_count"] = len(evpn_prefs)

    _apply_active_nodes_to_vnets(vnets)


async def _enrich_cards_detail(
    call_tool: CallTool,
    groups: dict[str, Any],
) -> None:
    await _enrich_service_cards(call_tool, groups, cards_detail=True)


async def fetch_services_overview(call_tool: CallTool, filters: ServicesOverviewFilters | None = None) -> dict[str, Any]:
    filters = filters or ServicesOverviewFilters()
    cr = resolve_cr("virtualnetwork")
    if not cr:
        raise RuntimeError("virtualnetwork CR definition missing from catalog")

    vnet_result = await call_tool("list-eda-resources", cr.list_args("all"))
    vnets = _rows_from_result(vnet_result)

    bd_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.bridgedomainstate "
        "fields [name, spec.evi, spec.vni]",
    )
    rtr_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.services_eda_nokia_com.v2.routerstate "
        "fields [name, spec.evi, spec.vni]",
    )

    all_rows = build_overview_rows(vnets, _state_maps(bd_rows), _state_maps(rtr_rows))
    filtered = apply_overview_filters(all_rows, filters)

    display_mode = _resolve_display_mode(filters, len(filtered))
    vnets, standalone = group_overview_rows(filtered)

    if display_mode in ("cards", "cards_detail"):
        await _enrich_service_cards(
            call_tool,
            {"vnets": vnets},
            cards_detail=display_mode == "cards_detail",
        )
        finalize_vnet_groups(vnets)

    return {
        "view": SERVICES_OVERVIEW_VIEW,
        "display_mode": display_mode,
        "columns": [{"path": p, "header": h} for p, h in OVERVIEW_COLUMNS],
        "filters": filters.to_dict(),
        "structuredContent": {"data": filtered},
        "groups": {"vnets": vnets, "standalone": standalone},
        "count": len(filtered),
        "total": len(all_rows),
        "vnet_count": len(vnets),
        "standalone_count": len(standalone),
    }




@dataclass
class ServiceContext:
    vnet: str | None = None
    namespace: str | None = None
    bridge_domains: list[str] = field(default_factory=list)
    routers: list[str] = field(default_factory=list)


def parse_service_context_from_conversation(messages: list[dict] | None) -> ServiceContext:
    """Extract vnet / BD / router names from recent services overview replies."""
    ctx = ServiceContext()
    if not messages:
        return ctx
    blob_parts: list[str] = []
    for m in reversed(messages):
        if m.get("role") != "assistant":
            continue
        content = m.get("content") or ""
        blob_parts.append(content)
        if len(blob_parts) >= 4:
            break
    blob = "\n".join(blob_parts)

    m_filt = re.search(r"Services Overview \(([^)]+)\)", blob, re.I)
    if m_filt:
        for part in m_filt.group(1).split(","):
            part = part.strip()
            if part.lower().startswith("name="):
                ctx.vnet = part.split("=", 1)[1].strip()

    for pat in (
        r"\b(vnet-[a-zA-Z0-9_-]+)\b",
        r"\b(bd-[a-zA-Z0-9_-]+)\b",
        r"\b(router-[a-zA-Z0-9_-]+)\b",
    ):
        for m in re.finditer(pat, blob, re.I):
            name = m.group(1)
            low = name.lower()
            if low.startswith("vnet-") and not ctx.vnet:
                ctx.vnet = name
            elif low.startswith("bd-") and name not in ctx.bridge_domains:
                ctx.bridge_domains.append(name)
            elif low.startswith("router-") and name not in ctx.routers:
                ctx.routers.append(name)

    if ctx.vnet and not ctx.bridge_domains and not ctx.routers:
        for m in re.finditer(
            rf"\b{re.escape(ctx.vnet)}\b[^\n]*\|[^\n]*(BridgeDomain|Router)\b[^\n]*\|[^\n]*\|\s*([a-zA-Z0-9_-]+)",
            blob,
            re.I,
        ):
            kind, comp = m.group(1), m.group(2)
            if kind.lower() == "bridgedomain" and comp not in ctx.bridge_domains:
                ctx.bridge_domains.append(comp)
            elif kind.lower() == "router" and comp not in ctx.routers:
                ctx.routers.append(comp)

    return ctx


def format_services_overview_display(result: dict[str, Any]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _table_display

    rows = (result.get("structuredContent") or {}).get("data") or []
    filt = result.get("filters") or {}
    filt_bits = [f"{k}={v}" for k, v in filt.items()]
    title = "Services Overview"
    if filt_bits:
        title = f"Services Overview ({', '.join(filt_bits)})"

    display_mode = result.get("display_mode") or _resolve_display_mode(
        ServicesOverviewFilters.from_dict(filt), len(rows)
    )
    groups = result.get("groups") or {}
    vnets = groups.get("vnets") or []
    standalone = groups.get("standalone") or []
    if not vnets and rows:
        vnets, standalone = group_overview_rows(rows)

    if vnets and not (vnets[0].get("compare_summary")):
        finalize_vnet_groups(vnets)

    vnet_count = result.get("vnet_count", len(vnets))
    standalone_count = result.get("standalone_count", len(standalone))

    if display_mode in ("cards", "cards_detail"):
        parts = [f"{vnet_count} virtual network(s)"]
        if standalone_count:
            parts.append(f"{standalone_count} standalone component(s)")
        comp_total = sum(len(v.get("components") or []) for v in vnets) + len(standalone)
        summary = ", ".join(parts) + f" — {comp_total} component(s) nested under vnets"
        md_lines = [f"**{title}** — {summary}", ""]
        for v in vnets:
            comps = v.get("components") or []
            kinds = ", ".join(sorted({c.get("kind", "?") for c in comps}))
            md_lines.append(f"- **{v['name']}** (`{v.get('profile', '—')}`) — {len(comps)} parts: {kinds}")
        if standalone:
            md_lines.append("")
            md_lines.append("**Standalone:** " + ", ".join(f"{r['kind']} {r['component']}" for r in standalone[:8]))
        return {
            "type": "service_cards",
            "title": title,
            "summary": summary,
            "markdown": "\n".join(md_lines),
            "display_mode": display_mode,
            "vnets": vnets,
            "standalone": standalone,
        }

    headers = [h for _, h in OVERVIEW_COLUMNS]
    paths = [p for p, _ in OVERVIEW_COLUMNS]
    table_rows = [[str(r.get(p, "—")) for p in paths] for r in rows]
    summary = f"{len(table_rows)} component row(s)"
    if vnet_count:
        summary = f"{vnet_count} vnet(s), {len(table_rows)} component row(s)"
    if result.get("total") and result["total"] != len(table_rows):
        summary = f"{len(table_rows)} of {result['total']} component row(s)"
    return _table_display(title, headers, table_rows, summary=summary)



def services_context_in_text(text: str) -> bool:
    t = (text or "").lower()
    if "services overview" in t or "**services overview**" in t:
        return True
    if re.search(r"\b(?:virtualnetwork|virtual network|vnet|service)\b", t) and re.search(
        r"\b(?:router|bridge\s*domain|bridgedomain|vlan|evi|vni)\b", t
    ):
        return True
    if re.search(r"\brouters?\b", t) and "row" in t:
        return True
    return False


def services_context_in_conversation(messages: list[dict] | None) -> bool:
    return services_context_in_text(" ".join((m.get("content") or "") for m in (messages or [])))


def is_services_overview_query(query: str) -> bool:
    q = (query or "").strip().lower()
    if not q:
        return False
    if re.search(r"\bservices?\s+details?\b", q):
        return True
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?services?\s+details?\b", q):
        return True
    if re.fullmatch(r"(?:show|list|get)?\s*(?:me\s+)?(?:all\s+)?services(?:\s+overview)?", q):
        return True
    if re.search(r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?services(?:\s+overview)?\b", q):
        return True
    if re.search(r"\bservices\s+overview\b", q):
        return True
    if re.search(r"\bone\s+table\b", q) and re.search(r"\b(?:evi|vni|esi)\b", q):
        return True
    if re.search(r"\b(?:vnet|vnets|virtual\s*networks?)\b", q) and re.search(r"\bdetails?\b", q):
        return True
    if re.search(r"\bdetails?\b", q):
        filt = parse_services_overview_filters(query)
        if filt.name and re.match(r"vnet-", filt.name, re.I):
            return True
    return False
