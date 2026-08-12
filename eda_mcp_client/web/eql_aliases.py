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
        "description": "Service VRF routes (protocol often evpn-ifl / bgp-vpn).",
        "platform": "sros",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route "
            "fields [.namespace.node.name, .namespace.node.sros.state.service.vprn.service-name, "
            "ipv4-prefix, protocol, preference, age]"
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
        "eql": ".namespace.node.sros.state.service.vprn.route-table.unicast.ipv4.route.nexthop.resolving-nexthop",
    },
    {
        "id": "sros-evpn-family",
        "alias": "sros evpn family-prefix",
        "title": "SROS BGP EVPN family-prefix counts",
        "description": "COUNTER-ONLY: per-neighbor EVPN received/active/sent (no per-route EVPN RIB in EQL).",
        "platform": "sros",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.bgp.neighbor.statistics.family-prefix.evpn "
            "fields [.namespace.node.name, .namespace.node.sros.state.router.bgp.neighbor.ip-address, "
            "received, active, sent]"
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
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes "
            "fields [.namespace.node.name, ip-prefix, fec-type, operation-type, flags]"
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
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.out-label "
            "fields [.namespace.node.name, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.operation-type, "
            "label, next-hop, interface-name, status, metric]"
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
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.in-label "
            "fields [.namespace.node.name, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.ip-prefix, "
            ".namespace.node.sros.state.router.ldp.bindings.active.prefixes.operation-type, "
            "label, id]"
        ),
    },
    {
        "id": "sros-tunnel-table",
        "alias": "sros tunnel-table",
        "title": "SROS IPv4 tunnel-table",
        "description": "Base tunnel-table (protocol=ldp for WAN MPLS FECs).",
        "platform": "sros",
        "category": "tunnels",
        "enabled": True,
        "eql": (
            ".namespace.node.sros.state.router.tunnel-table.ipv4.tunnel "
            "fields [.namespace.node.name, ipv4-prefix, protocol, next-hop, metric, preference]"
        ),
    },
    {
        "id": "srl-ipv4-rt",
        "alias": "srl ipv4 routes",
        "title": "SRL IPv4 unicast route-table",
        "description": "Fabric / service NI IPv4 routes.",
        "platform": "srl",
        "category": "routes",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.route-table.ipv4-unicast.route "
            "fields [.namespace.node.name, .namespace.node.srl.network-instance.name, "
            "ipv4-prefix, route-type, route-owner]"
        ),
    },
    {
        "id": "srl-evpn-t5",
        "alias": "srl evpn type5",
        "title": "SRL EVPN type-5 IP-prefix routes",
        "description": "EVPN IP-prefix (type-5) local-rib.",
        "platform": "srl",
        "category": "evpn",
        "enabled": True,
        "eql": (
            ".namespace.node.srl.network-instance.bgp-rib.afi-safi.evpn.local-rib.ip-prefix-route "
            "fields [.namespace.node.name, .namespace.node.srl.network-instance.name, "
            "ipv4-prefix, next-hop, vni]"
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
            ".namespace.node.srl.tunnel.vxlan-tunnel.vtep "
            "fields [.namespace.node.name, index, type, destination]"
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
        "eql": '.namespace.alarms.v1.alarm where (cleared = "false")',
    },
    {
        "id": "normal-toponodes",
        "alias": "toponodes",
        "title": "TopoNodes",
        "description": "Cluster TopoNode inventory.",
        "platform": "normal",
        "category": "ops",
        "enabled": True,
        "eql": (
            ".namespace.resources.cr.core_eda_nokia_com.v1.toponode "
            "fields [name, .namespace.name, spec.operatingSystem, status.node-state]"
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
