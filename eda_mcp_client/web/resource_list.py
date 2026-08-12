"""Generic CR list cards with status/health for any catalog type."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.resource_status import health_badge, oper_state, status_chips


def _ns_name(row: dict[str, Any]) -> tuple[str, str]:
    meta = row.get("metadata") or {}
    return (
        str(row.get(".namespace.name") or meta.get("namespace") or "—"),
        str(row.get("name") or meta.get("name") or "—"),
    )


def _kind_label(rows: list[dict[str, Any]], kind: str | None) -> str:
    if kind:
        return kind.replace("_", " ").strip().title()
    for row in rows[:3]:
        k = row.get("kind")
        if k:
            return str(k)
    return "Resource"


def _card_from_cr(row: dict[str, Any], kind_label: str) -> dict[str, Any]:
    ns, name = _ns_name(row)
    health = health_badge(row)
    chips = status_chips(row, limit=6)
    oper = oper_state(row)
    if oper and not any(c.get("label", "").lower().startswith("oper") for c in chips):
        chips.insert(0, {"label": "oper-state", "value": oper, "tone": "ok" if "up" in oper.lower() else "neutral"})
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    for key in ("node", "peerAddress", "router", "type", "description"):
        val = spec.get(key)
        if val is not None and str(val).strip() and len(chips) < 8:
            chips.append({"label": key, "value": str(val)[:80], "tone": "neutral"})
    cr_key = None
    resolved = resolve_cr(kind_label) or resolve_cr((row.get("kind") or kind_label))
    if resolved:
        cr_key = resolved.key
    return {
        "name": name,
        "namespace": ns,
        "kind": kind_label,
        "resource_type": cr_key or (str(row.get("kind") or kind_label).lower()),
        "health": health,
        "chips": chips,
    }


def format_cr_list_display(
    rows: list[dict[str, Any]],
    *,
    kind: str | None = None,
    title: str | None = None,
    max_cards: int = 50,
) -> dict[str, Any]:
    """Build cr_list_cards display for list_eda_resources results."""
    kind_label = title or _kind_label(rows, kind)
    if not rows:
        return {
            "type": "cr_list_cards",
            "title": kind_label,
            "kind": kind_label,
            "cards": [],
            "summary": f"0 {kind_label}(s)",
            "markdown": f"**{kind_label}(s)** — no rows returned.",
        }
    cards = [_card_from_cr(row, kind_label) for row in rows[:max_cards]]
    names = [c["name"] for c in cards if c["name"] != "—"]
    names_line = ", ".join(names[:24])
    if len(names) > 24:
        names_line += "…"
    total = len(rows)
    note = f" (showing {len(cards)} of {total})" if total > len(cards) else ""
    return {
        "type": "cr_list_cards",
        "title": kind_label,
        "kind": kind_label,
        "cards": cards,
        "summary": f"{total} {kind_label}(s){note}",
        "markdown": f"**{kind_label}(s)** — {total} row(s){note}\n\nNames: {names_line}",
    }
