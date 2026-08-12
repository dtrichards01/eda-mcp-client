"""Card layout for get_eda_cr detail views."""
from __future__ import annotations

import json
import re
from typing import Any

from eda_mcp_client.web.resource_status import cr_has_status_display, health_badge, metadata_chips, oper_state, status_chips, status_sections

_SPEC_PRIORITY = (
    "node", "peerAddress", "peerAS", "localAS", "router", "interface",
    "fabric", "description", "type", "vni", "evi", "vlanID", "vlan",
    "overlayProtocol", "underlayProtocol", "systemPoolIPv4", "systemPoolIPv6",
)


def _meta(cr: dict[str, Any]) -> tuple[str, str]:
    meta = cr.get("metadata") or {}
    ns = meta.get("namespace") or cr.get(".namespace.name") or cr.get("namespace") or "?"
    name = meta.get("name") or cr.get("name") or "?"
    return str(ns), str(name)


def _humanize(key: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", key)
    return s.replace("_", " ").replace("-", " ").strip()


def _format_val(val: Any, max_len: int = 120) -> str:
    if val is None:
        return "—"
    if isinstance(val, bool):
        return "yes" if val else "no"
    if isinstance(val, (dict, list)):
        return json.dumps(val, default=str)[:max_len]
    s = str(val)
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


def _spec_items(cr: dict[str, Any], kind: str) -> list[dict[str, str]]:
    spec = cr.get("spec") if isinstance(cr.get("spec"), dict) else {}
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    kind_l = (kind or "").lower()

    if kind_l == "fabric":
        for key in ("overlayProtocol", "underlayProtocol", "systemPoolIPv4", "systemPoolIPv6"):
            if key in spec:
                items.append({"label": _humanize(key), "value": _format_val(spec[key])})
                seen.add(key)
        for role in ("leafNodes", "spineNodes", "superSpineNodes", "borderLeafNodes"):
            nodes = (cr.get("status") or {}).get(role)
            if isinstance(nodes, list) and nodes:
                names = ", ".join(str(n.get("node") if isinstance(n, dict) else n) for n in nodes[:12])
                items.append({"label": _humanize(role), "value": names})

    for key in _SPEC_PRIORITY:
        if key in spec and key not in seen:
            items.append({"label": _humanize(key), "value": _format_val(spec[key])})
            seen.add(key)

    for key in spec:
        if key in seen:
            continue
        items.append({"label": _humanize(key), "value": _format_val(spec[key])})
        if len(items) >= 14:
            break
    return items


def format_resource_detail_cards(cr: dict[str, Any], kind: str | None = None) -> dict[str, Any]:
    kind_s = str(kind or cr.get("kind") or "Resource")
    ns, name = _meta(cr)
    health = health_badge(cr)
    chips = status_chips(cr)
    oper = oper_state(cr)
    if oper and not any(c.get("label", "").lower().startswith("oper") for c in chips):
        chips.insert(0, {"label": "oper-state", "value": oper, "tone": "ok" if "up" in oper.lower() else "neutral"})

    sections: list[dict[str, Any]] = []
    meta_items = metadata_chips(cr)
    if meta_items:
        sections.append({
            "title": "Metadata",
            "items": meta_items,
            "collapsible": True,
            "default_open": True,
        })
    for sec in status_sections(cr):
        sections.append(sec)
    spec_items = _spec_items(cr, kind_s)
    if spec_items:
        sections.append({
            "title": "Configuration",
            "items": spec_items,
            "collapsible": True,
            "default_open": False,
        })

    title = f"{kind_s} — {name}"
    comp_count = sum(len(s.get("items") or []) for s in sections)
    return {
        "type": "resource_detail_cards",
        "title": title,
        "summary": f"{ns} · {health['label']} · {comp_count} field(s)",
        "kind": kind_s,
        "namespace": ns,
        "name": name,
        "health": health,
        "chips": chips,
        "sections": sections,
        "markdown": f"**{title}** ({ns})",
    }


def should_use_resource_detail_cards(cr: dict[str, Any]) -> bool:
    if cr_has_status_display(cr):
        return True
    spec = cr.get("spec")
    return isinstance(spec, dict) and bool(spec)
