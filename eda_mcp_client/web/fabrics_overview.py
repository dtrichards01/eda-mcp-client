"""Unified fabrics overview: grouped cards with health and sub-resources."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.resource_status import health_badge, oper_state, status_chips, _tone_for_value

FABRICS_OVERVIEW_VIEW = "fabrics_overview"

FABRIC_SUB_RESOURCES: tuple[tuple[str, str], ...] = (
    ("defaultinterface", "DefaultInterface"),
    ("defaultbgppeer", "DefaultBGPPeer"),
    ("defaultbgpgroup", "DefaultBGPGroup"),
    ("isl", "ISL"),
    ("interface", "Interface"),
)

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass
class FabricsOverviewFilters:
    name: str | None = None

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name} if self.name else {}

    @classmethod
    def from_dict(cls, data: dict[str, str] | None) -> "FabricsOverviewFilters":
        if not data:
            return cls()
        return cls(name=data.get("name") or None)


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
    ns = meta.get("namespace") or cr.get(".namespace.name") or cr.get("namespace") or "?"
    name = meta.get("name") or cr.get("name") or "?"
    return str(ns), str(name)


def _fabric_label(cr: dict[str, Any]) -> str | None:
    meta = cr.get("metadata") or {}
    labels = meta.get("labels") or {}
    val = labels.get("eda.nokia.com/fabric")
    if val:
        return str(val)
    return meta.get("name")


def _belongs_to_fabric(cr: dict[str, Any], fabric_name: str) -> bool:
    if not fabric_name:
        return True
    needle = fabric_name.lower()
    meta = cr.get("metadata") or {}
    labels = meta.get("labels") or {}
    for key in ("eda.nokia.com/fabric", "fabric"):
        if str(labels.get(key, "")).lower() == needle:
            return True
    if str(meta.get("name", "")).lower() == needle:
        return True
    spec = cr.get("spec") if isinstance(cr.get("spec"), dict) else {}
    for val in spec.values():
        if isinstance(val, str) and needle in val.lower():
            return True
    return False


def _compare_summary(components: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    oper: dict[str, int] = {"ok": 0, "bad": 0, "warn": 0, "neutral": 0}
    for item in components:
        kind = item.get("kind") or "Other"
        counts[kind] = counts.get(kind, 0) + 1
        tone = item.get("status_tone") or "neutral"
        if tone in oper:
            oper[tone] += 1
        else:
            oper["neutral"] += 1
    return {"counts": counts, "oper": oper}


def _state_maps(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        name = row.get("name") or (row.get("metadata") or {}).get("name")
        if name:
            out[str(name)] = row
    return out


def build_fabric_groups(
    fabrics: list[dict[str, Any]],
    fabric_states: dict[str, dict[str, Any]],
    sub_resources: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for fabric in fabrics:
        ns, name = _ns_name(fabric)
        st_row = fabric_states.get(name) or {}
        status_cr = {**fabric, "status": {**(fabric.get("status") or {}), **(st_row.get("status") or st_row.get("spec") or {})}}
        health = health_badge(status_cr)
        chips = status_chips(status_cr)
        components: list[dict[str, Any]] = []
        for key, kind in FABRIC_SUB_RESOURCES:
            for item in sub_resources.get(key, []):
                if not _belongs_to_fabric(item, name):
                    continue
                iname = (item.get("metadata") or {}).get("name") or item.get("name") or "?"
                oper = oper_state(item) or oper_state({"status": item.get("status") or {}})
                oper_s = oper or "?"
                components.append({
                    "kind": kind,
                    "resource_type": key,
                    "name": str(iname),
                    "detail": "?",
                    "status": oper_s,
                    "status_tone": _tone_for_value(oper_s),
                    "health": health_badge(item).get("label", "?"),
                })
        groups.append({
            "name": name,
            "namespace": ns,
            "health": health,
            "chips": chips,
            "components": components,
            "compare_summary": _compare_summary(components),
        })
    return sorted(groups, key=lambda g: (g["namespace"], g["name"]))


def _resolve_display_mode(filters: FabricsOverviewFilters, fabric_count: int) -> str:
    if filters.name and fabric_count and fabric_count <= 8:
        return "cards_detail"
    return "cards"


def apply_fabric_filters(groups: list[dict[str, Any]], filters: FabricsOverviewFilters) -> list[dict[str, Any]]:
    if not filters.name:
        return groups
    needle = filters.name.lower()
    return [g for g in groups if needle in g["name"].lower() or needle in g["namespace"].lower()]


async def _eql_rows(call_tool: CallTool, eql: str) -> list[dict[str, Any]]:
    result = await call_tool("eql", {"eql": eql})
    return _rows_from_result(result)


async def fetch_fabrics_overview(call_tool: CallTool, filters: FabricsOverviewFilters | None = None) -> dict[str, Any]:
    filters = filters or FabricsOverviewFilters()
    fabric_cr = resolve_cr("fabric")
    if not fabric_cr:
        raise RuntimeError("fabric CR definition missing from catalog")

    fabric_result = await call_tool("list-eda-resources", fabric_cr.list_args("all"))
    fabrics = _rows_from_result(fabric_result)

    state_rows = await _eql_rows(
        call_tool,
        ".namespace.resources.cr.fabrics_eda_nokia_com.v1.fabricstate fields [name, status, spec]",
    )
    fabric_states = _state_maps(state_rows)

    sub_resources: dict[str, list[dict[str, Any]]] = {}
    for key, _kind in FABRIC_SUB_RESOURCES:
        cr = resolve_cr(key)
        if not cr:
            sub_resources[key] = []
            continue
        res = await call_tool("list-eda-resources", cr.list_args("all"))
        sub_resources[key] = _rows_from_result(res)

    all_groups = build_fabric_groups(fabrics, fabric_states, sub_resources)
    filtered = apply_fabric_filters(all_groups, filters)
    display_mode = _resolve_display_mode(filters, len(filtered))

    return {
        "view": FABRICS_OVERVIEW_VIEW,
        "display_mode": display_mode,
        "filters": filters.to_dict(),
        "groups": {"fabrics": filtered},
        "count": len(filtered),
        "total": len(all_groups),
        "fabric_count": len(filtered),
    }


def format_fabrics_overview_display(result: dict[str, Any]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _table_display

    filt = result.get("filters") or {}
    filt_bits = [f"{k}={v}" for k, v in filt.items()]
    title = "Fabrics Overview"
    if filt_bits:
        title = f"Fabrics Overview ({', '.join(filt_bits)})"

    groups = (result.get("groups") or {}).get("fabrics") or []
    fabric_count = result.get("fabric_count", len(groups))
    display_mode = result.get("display_mode") or "cards"
    comp_total = sum(len(g.get("components") or []) for g in groups)
    summary = f"{fabric_count} fabric(s) ? {comp_total} sub-resource(s)"

    if display_mode in ("cards", "cards_detail"):
        md_lines = [f"**{title}** ? {summary}", ""]
        for g in groups:
            health = (g.get("health") or {}).get("label", "?")
            comps = g.get("components") or []
            md_lines.append(f"- **{g['name']}** (`{health}`) ? {len(comps)} parts")
        return {
            "type": "fabric_cards",
            "title": title,
            "summary": summary,
            "markdown": "\n".join(md_lines),
            "display_mode": display_mode,
            "fabrics": groups,
        }

    headers = ["Fabric", "Namespace", "Health", "Components"]
    rows = [
        [g.get("name", "?"), g.get("namespace", "?"), (g.get("health") or {}).get("label", "?"), str(len(g.get("components") or []))]
        for g in groups
    ]
    return _table_display(title, headers, rows, summary=summary)
