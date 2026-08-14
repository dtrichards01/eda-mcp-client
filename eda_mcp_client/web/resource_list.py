"""Generic CR list cards with status/health for any catalog type."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.resource_status import health_badge, oper_state, status_chips, sync_state


def _ns_name(row: dict[str, Any]) -> tuple[str, str]:
    meta = row.get("metadata") or {}
    return (
        str(row.get(".namespace.name") or meta.get("namespace") or "—"),
        str(row.get("name") or meta.get("name") or "—"),
    )




def _member_nodes(row: dict[str, Any]) -> list[str]:
    """Nodes from spec/status members (Interface CRs attach to topo nodes)."""
    out: list[str] = []
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for container in (spec, status):
        members = container.get("members")
        if not isinstance(members, list):
            continue
        for member in members:
            if not isinstance(member, dict):
                continue
            for key in ("node", "nodeEndpoint", "nodeName"):
                val = member.get(key)
                if val is not None and str(val).strip():
                    out.append(str(val).strip())
    return out


def _row_nodes(row: dict[str, Any]) -> list[str]:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    nodes: list[str] = []
    for val in (
        spec.get("node"),
        spec.get("nodeEndpoint"),
        status.get("node"),
        row.get(".namespace.node.name"),
        row.get(".node.name"),
    ):
        if val is not None and str(val).strip():
            nodes.append(str(val).strip())
    nodes.extend(_member_nodes(row))
    seen: set[str] = set()
    out: list[str] = []
    for n in nodes:
        key = n.lower()
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


def _row_node(row: dict[str, Any]) -> str:
    nodes = _row_nodes(row)
    return nodes[0] if nodes else ""


def _row_name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "").strip()



def _belongs_to_fabric(row: dict[str, Any], fabric_name: str) -> bool:
    if not fabric_name:
        return True
    needle = fabric_name.lower()
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    labels = meta.get("labels") if isinstance(meta.get("labels"), dict) else {}
    for key in ("eda.nokia.com/fabric", "fabric"):
        if str(labels.get(key, "")).lower() == needle:
            return True
    if str(meta.get("name", "")).lower() == needle:
        return True
    if str(row.get(".namespace.name") or "").lower() == needle:
        return True
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    for key in ("fabric", "fabricName", "fabric-name"):
        val = spec.get(key)
        if val is not None and str(val).strip().lower() == needle:
            return True
    for val in spec.values():
        if isinstance(val, str) and needle in val.lower():
            return True
    return False


def filter_cr_rows(rows: list[dict[str, Any]], filters: dict[str, str] | None) -> list[dict[str, Any]]:
    """Apply chat list filters (node, name) to CR rows client-side."""
    if not filters:
        return rows
    out = rows
    node = (filters.get("node") or "").strip()
    if node:
        want = node.lower()
        out = [r for r in out if any(n.lower() == want for n in _row_nodes(r))]
    fabric = (filters.get("fabric") or "").strip()
    if fabric:
        out = [r for r in out if _belongs_to_fabric(r, fabric)]
    name = (filters.get("name") or "").strip()
    if name:
        want = name.lower()
        out = [r for r in out if _row_name(r).lower() == want]
    return out


def list_filter_label(filters: dict[str, str] | None) -> str | None:
    if not filters:
        return None
    parts: list[str] = []
    if filters.get("node"):
        parts.append(f"node {filters['node']}")
    if filters.get("fabric"):
        parts.append(f"fabric {filters['fabric']}")
    if filters.get("name"):
        parts.append(f"name {filters['name']}")
    return ", ".join(parts) if parts else None

def _kind_label(rows: list[dict[str, Any]], kind: str | None) -> str:
    if kind:
        return kind.replace("_", " ").strip().title()
    for row in rows[:3]:
        k = row.get("kind")
        if k:
            return str(k)
    return "Resource"


def _is_toponode_row(row: dict[str, Any], kind_label: str, cr_key: str | None) -> bool:
    kind = str(row.get("kind") or kind_label or "").lower().replace(" ", "")
    return cr_key == "toponode" or kind == "toponode"


def _card_from_cr(row: dict[str, Any], kind_label: str) -> dict[str, Any]:
    ns, name = _ns_name(row)
    resolved = resolve_cr(kind_label) or resolve_cr((row.get("kind") or kind_label))
    cr_key = resolved.key if resolved else None
    is_node = _is_toponode_row(row, kind_label, cr_key)
    health = health_badge(row)
    chips = status_chips(row, limit=6)
    sync = sync_state(row)
    if is_node and sync:
        chips = [c for c in chips if not str(c.get("label", "")).lower().startswith("sync")]
        tone = "ok" if any(t in sync.lower() for t in ("sync", "complete", "ready")) and "not" not in sync.lower() else (
            "bad" if any(t in sync.lower() for t in ("fail", "error", "not")) else "warn"
        )
        chips.insert(0, {"label": "Sync", "value": sync, "tone": tone})
        health = {
            "level": "healthy" if tone == "ok" else ("unhealthy" if tone == "bad" else "degraded"),
            "label": sync,
        }
    oper = oper_state(row)
    if oper and not any(c.get("label", "").lower().startswith("oper") for c in chips):
        chips.insert(0, {"label": "oper-state", "value": oper, "tone": "ok" if "up" in oper.lower() else "neutral"})
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    for key in ("node", "peerAddress", "router", "type", "description"):
        val = spec.get(key)
        if val is not None and str(val).strip() and len(chips) < 8:
            chips.append({"label": key, "value": str(val)[:80], "tone": "neutral"})
    if not cr_key:
        cr_key = None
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
    filter_label: str | None = None,
) -> dict[str, Any]:
    """Build cr_list_cards display for list_eda_resources results."""
    kind_label = title or _kind_label(rows, kind)
    if filter_label:
        kind_label = f"{kind_label} ({filter_label})"
    if not rows:
        return {
            "type": "cr_list_cards",
            "title": kind_label,
            "kind": kind_label,
            "cards": [],
            "total_count": 0,
            "shown_count": 0,
            "truncated": False,
            "summary": f"0 {kind_label}(s)",
            "markdown": f"**{kind_label}(s)** — no rows returned.",
        }
    max_cards = max(1, min(int(max_cards or 50), 500))
    all_cards = [_card_from_cr(row, kind_label) for row in rows]
    total = len(all_cards)
    truncated = total > max_cards
    cards = all_cards[:max_cards]
    all_names = [c["name"] for c in all_cards if c["name"] != "—"]
    names_line = ", ".join(all_names[:24])
    if len(all_names) > 24:
        names_line += "…"
    note = f" (showing {len(cards)} of {total})" if truncated else ""
    hint = ""
    if truncated:
        hint = (
            "\n\n_Use **Show all** on the list, or ask `show all "
            f"{kind_label.lower()}s` to load every row. Click **View detail** on a card "
            "or ask `<name> detail` after listing._"
        )
    names_for_context = ", ".join(all_names[:500])
    return {
        "type": "cr_list_cards",
        "title": kind_label,
        "kind": kind_label,
        "cards": cards,
        "all_cards": all_cards if truncated else None,
        "all_names": all_names,
        "total_count": total,
        "shown_count": len(cards),
        "truncated": truncated,
        "summary": f"{total} {kind_label}(s){note}",
        "markdown": (
            f"**{kind_label}(s)** — {total} row(s){note}\n\n"
            f"Names: {names_line}\n\nNames (all): {names_for_context}{hint}"
        ),
    }
