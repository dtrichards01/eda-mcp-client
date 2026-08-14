"""RouterInterconnect + BridgeDomainInterconnect overview cards with compare/diff."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.resource_status import health_badge, oper_state, status_chips, _tone_for_value

INTERCONNECTS_OVERVIEW_VIEW = "interconnects_overview"

# Discovered kinds (services.eda.nokia.com/v2 on kind-eda-demo-wsl2).
INTERCONNECT_KINDS: tuple[tuple[str, str, str], ...] = (
    ("routerinterconnect", "RouterInterconnect", "router"),
    ("bridgedomaininterconnect", "BridgeDomainInterconnect", "bridgedomain"),
)

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


@dataclass
class InterconnectsOverviewFilters:
    name: str | None = None
    kind: str | None = None  # router | bridgedomain | None=all

    def to_dict(self) -> dict[str, str]:
        out: dict[str, str] = {}
        if self.name:
            out["name"] = self.name
        if self.kind:
            out["kind"] = self.kind
        return out

    @classmethod
    def from_dict(cls, data: dict[str, str] | None) -> "InterconnectsOverviewFilters":
        if not data:
            return cls()
        return cls(name=data.get("name") or None, kind=data.get("kind") or None)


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


def _bgp(spec: dict[str, Any]) -> dict[str, Any]:
    bgp = spec.get("interconnectBGPInstance")
    return bgp if isinstance(bgp, dict) else {}


def _ref_name(spec: dict[str, Any], key: str) -> str:
    ref = spec.get(key)
    if isinstance(ref, dict):
        return str(ref.get("name") or "—")
    return "—"


def _list_join(val: Any) -> str:
    if isinstance(val, list):
        return ", ".join(str(x) for x in val) or "—"
    if val in (None, ""):
        return "—"
    return str(val)


def _compare_summary(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "counts": {
            "nodes": len((card.get("nodes") or "").split(", ")) if card.get("nodes") and card["nodes"] != "—" else 0,
        },
        "oper": {
            "ok": 1 if (card.get("status_tone") == "ok") else 0,
            "bad": 1 if (card.get("status_tone") == "bad") else 0,
            "warn": 1 if (card.get("status_tone") == "warn") else 0,
            "neutral": 1 if (card.get("status_tone") not in ("ok", "bad", "warn")) else 0,
        },
        "fields": {
            "encapsulation": card.get("encapsulation") or "—",
            "controlPlane": card.get("controlPlane") or "—",
            "evi": card.get("evi") or "—",
            "importTarget": card.get("importTarget") or "—",
            "exportTarget": card.get("exportTarget") or "—",
            "domainId": card.get("domainId") or "—",
            "ref": card.get("ref") or "—",
            "nodes": card.get("nodes") or "—",
            "nodeSelectors": card.get("nodeSelectors") or "—",
        },
    }


def build_interconnect_card(cr: dict[str, Any], *, kind_label: str, family: str) -> dict[str, Any]:
    ns, name = _ns_name(cr)
    spec = cr.get("spec") if isinstance(cr.get("spec"), dict) else {}
    status = cr.get("status") if isinstance(cr.get("status"), dict) else {}
    bgp = _bgp(spec)
    mpls = bgp.get("mpls") if isinstance(bgp.get("mpls"), dict) else {}
    health = health_badge(cr)
    oper = oper_state(cr) or status.get("operationalState") or "?"
    oper_s = str(oper)
    ref_key = "routerRef" if family == "router" else "bridgeDomainRef"
    card = {
        "name": name,
        "namespace": ns,
        "kind": kind_label,
        "family": family,
        "resource_type": kind_label.lower().replace(" ", ""),
        "compare_key": f"{kind_label}:{ns}/{name}",
        "health": health,
        "chips": status_chips(cr),
        "status": oper_s,
        "status_tone": _tone_for_value(oper_s),
        "encapsulation": str(bgp.get("encapsulation") or "—"),
        "controlPlane": str(bgp.get("controlPlane") or "—"),
        "evi": str(bgp.get("evi") or "—"),
        "domainId": str(bgp.get("domainId") or "—"),
        "importTarget": str(bgp.get("importTarget") or "—"),
        "exportTarget": str(bgp.get("exportTarget") or "—"),
        "allowedTunnelTypes": _list_join(mpls.get("allowedTunnelTypes")),
        "ref": _ref_name(spec, ref_key),
        "ref_kind": "Router" if family == "router" else "BridgeDomain",
        "nodes": _list_join(status.get("nodes")),
        "nodeSelectors": _list_join(spec.get("nodeSelectors")),
        "lastChangeTime": str(status.get("lastChangeTime") or "—"),
        "components": [
            {
                "kind": "BGP",
                "name": f"{bgp.get('controlPlane') or '?'}/{bgp.get('encapsulation') or '?'}",
                "detail": f"EVI {bgp.get('evi') or '—'} · RT {bgp.get('importTarget') or '—'} / {bgp.get('exportTarget') or '—'}",
                "status": oper_s,
                "status_tone": _tone_for_value(oper_s),
            },
            {
                "kind": "Nodes",
                "name": _list_join(status.get("nodes")),
                "detail": _list_join(spec.get("nodeSelectors")),
                "status": oper_s,
                "status_tone": _tone_for_value(oper_s),
            },
        ],
    }
    card["compare_summary"] = _compare_summary(card)
    return card


def is_interconnects_overview_query(query: str) -> bool:
    q = (query or "").strip()
    if not q:
        return False
    # Explicit DCI shorthand → both RouterInterconnect + BridgeDomainInterconnect
    if re.search(
        r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?dci(?:\s+interconnects?)?\b",
        q,
        re.I,
    ):
        return True
    if re.search(r"\b(?:list|show)\s+dci\b|\bdci\s+interconnects?\b", q, re.I):
        return True
    if re.search(
        r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?(?:router\s*)?interconnects?\b",
        q,
        re.I,
    ):
        return True
    if re.search(
        r"\b(?:show|list|get)\s+(?:me\s+)?(?:all\s+)?bridge[\s-]?domain\s*interconnects?\b",
        q,
        re.I,
    ):
        return True
    if re.search(r"\b(?:routerinterconnect|bridgedomaininterconnect)s?\b", q, re.I):
        return True
    return False


def parse_interconnects_overview_filters(query: str, data: dict[str, str] | None = None) -> InterconnectsOverviewFilters:
    if data:
        return InterconnectsOverviewFilters.from_dict(data)
    q = query or ""
    kind = None
    # "show me dci" / "list dci" → both kinds (no kind filter)
    is_dci_both = bool(
        re.search(r"\bdci\b", q, re.I)
        and not re.search(r"\bbridge[\s-]?domain\b|\brouter\s*interconnect", q, re.I)
    )
    if is_dci_both:
        kind = None
    elif re.search(r"\bbridge[\s-]?domain\b|\bbridgedomaininterconnects?\b", q, re.I):
        kind = "bridgedomain"
    elif re.search(r"\brouter\s*interconnects?\b|\brouterinterconnects?\b", q, re.I) and not re.search(
        r"\bbridge", q, re.I
    ):
        kind = "router"
    name = None
    m = re.search(
        r"\b(?:named?|called)\s+([a-z0-9][a-z0-9_.-]*)\b|\b(router-interconnect-[a-z0-9-]+|bridge-dom(?:ain|ian)-interconnect-[a-z0-9-]+)\b",
        q,
        re.I,
    )
    if m:
        name = m.group(1) or m.group(2)
    return InterconnectsOverviewFilters(name=name, kind=kind)


def apply_filters(cards: list[dict[str, Any]], filters: InterconnectsOverviewFilters) -> list[dict[str, Any]]:
    out = cards
    if filters.kind:
        out = [c for c in out if c.get("family") == filters.kind]
    if filters.name:
        needle = filters.name.lower()
        out = [c for c in out if needle in c["name"].lower() or needle in c["namespace"].lower()]
    return out


async def fetch_interconnects_overview(
    call_tool: CallTool,
    filters: InterconnectsOverviewFilters | None = None,
) -> dict[str, Any]:
    """List interconnect CRs from the cluster (discover kinds via catalog + live list)."""
    filters = filters or InterconnectsOverviewFilters()
    cards: list[dict[str, Any]] = []
    discovered: list[str] = []

    for key, label, family in INTERCONNECT_KINDS:
        if filters.kind and filters.kind != family:
            continue
        cr_def = resolve_cr(key)
        if not cr_def:
            continue
        try:
            res = await call_tool("list-eda-resources", cr_def.list_args("all"))
        except Exception:
            continue
        rows = _rows_from_result(res)
        if rows:
            discovered.append(label)
        for row in rows:
            cards.append(build_interconnect_card(row, kind_label=label, family=family))

    filtered = apply_filters(cards, filters)
    filtered.sort(key=lambda c: (c.get("kind") or "", c.get("namespace") or "", c.get("name") or ""))

    return {
        "view": INTERCONNECTS_OVERVIEW_VIEW,
        "display_mode": "cards",
        "filters": filters.to_dict(),
        "groups": {"interconnects": filtered},
        "count": len(filtered),
        "total": len(cards),
        "discovered_kinds": discovered,
    }


def format_interconnects_overview_display(result: dict[str, Any]) -> dict[str, Any]:
    filt = result.get("filters") or {}
    filt_bits = [f"{k}={v}" for k, v in filt.items()]
    title = "Interconnects Overview"
    if filt_bits:
        title = f"Interconnects Overview ({', '.join(filt_bits)})"

    groups = (result.get("groups") or {}).get("interconnects") or []
    kinds = result.get("discovered_kinds") or sorted({g.get("kind") for g in groups if g.get("kind")})
    summary = f"{len(groups)} interconnect(s) · kinds: {', '.join(kinds) or '—'}"

    md_lines = [f"**{title}** — {summary}", ""]
    for g in groups:
        health = (g.get("health") or {}).get("label", "?")
        md_lines.append(
            f"- **{g['name']}** ({g.get('kind')}) `{health}` · {g.get('encapsulation')}/{g.get('controlPlane')} · ref {g.get('ref')}"
        )
    return {
        "type": "interconnect_cards",
        "title": title,
        "summary": summary,
        "markdown": "\n".join(md_lines),
        "display_mode": result.get("display_mode") or "cards",
        "interconnects": groups,
        "discovered_kinds": kinds,
    }
