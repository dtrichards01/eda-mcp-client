"""Generic CR list cards with status/health for any catalog type."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.resource_status import health_badge, oper_state, status_chips, sync_state, sync_tone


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
        spec.get("localNode"),
        spec.get("remoteNode"),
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


def _row_namespace(row: dict[str, Any]) -> str:
    ns, _ = _ns_name(row)
    return ns or ""


def _row_oper_text(row: dict[str, Any]) -> str:
    if _is_interface_row(row, "", "interface"):
        val = _interface_member_oper_state(row)
        if val:
            return val
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("oper-state", "operState", "oper_state", "operationalState"):
        val = status.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return oper_state(row) or ""


def _row_oper_matches(row: dict[str, Any], want: str) -> bool:
    text = _row_oper_text(row).lower()
    if want in ("up", "healthy", "active", "ready"):
        return any(t in text for t in ("up", "ready", "healthy", "active", "established", "running"))
    if want in ("down", "failed", "error"):
        return any(t in text for t in ("down", "fail", "error", "critical", "unhealthy"))
    if want in ("degraded", "warning", "partial"):
        return any(t in text for t in ("degraded", "warning", "partial", "pending"))
    return want in text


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
    namespace = (filters.get("namespace") or "").strip()
    if namespace:
        want_ns = namespace.lower()
        out = [r for r in out if _row_namespace(r).lower() == want_ns]
    oper = (filters.get("oper_state") or "").strip()
    if oper:
        want_oper = oper.lower()
        out = [r for r in out if _row_oper_matches(r, want_oper)]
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
    if filters.get("namespace"):
        parts.append(f"namespace {filters['namespace']}")
    if filters.get("oper_state"):
        parts.append(f"oper {filters['oper_state']}")
    return ", ".join(parts) if parts else None

def _kind_label(rows: list[dict[str, Any]], kind: str | None) -> str:
    if kind:
        return kind.replace("_", " ").strip().title()
    for row in rows[:3]:
        k = row.get("kind")
        if k:
            return str(k)
    return "Resource"



def _node_role(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    labels = meta.get("labels") if isinstance(meta.get("labels"), dict) else {}
    for key in ("eda.nokia.com/role", "role"):
        val = labels.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return "—"


def _node_platform(row: dict[str, Any]) -> str:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for container in (spec, status):
        val = container.get("operatingSystem")
        if val is not None and str(val).strip():
            return str(val).strip()
    return "—"


def _node_address(row: dict[str, Any]) -> str:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    addr = spec.get("productionAddress")
    if isinstance(addr, dict):
        for key in ("ipv4", "ipv6", "address"):
            val = addr.get(key)
            if val is not None and str(val).strip():
                return str(val).strip()
    return "—"


def _node_oper_state(row: dict[str, Any]) -> str:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("oper-state", "operState", "oper_state", "operationalState"):
        val = status.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    for key in ("status.oper-state", "status.operState", "status.oper_state", "status.operationalState"):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return "—"


def _node_state(row: dict[str, Any]) -> str:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("node-state", "nodeState", "node_state"):
        val = status.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    for key in ("status.node-state", "status.nodeState", "status.node_state"):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return "—"


def _oper_summary_from_state(oper: str | None, sync: str | None = None) -> dict[str, int]:
    text = str(oper or "").lower()
    sync_text = str(sync or "").lower()
    ok = bad = warn = neutral = 0
    if any(t in text for t in ("up", "ready", "healthy", "complete", "success", "established", "active", "running")):
        ok = 1
    elif any(t in text for t in ("down", "fail", "error", "critical", "unhealthy", "idle", "notready")):
        bad = 1
    elif any(t in text for t in ("degraded", "warning", "pending", "partial", "unknown")):
        warn = 1
    else:
        neutral = 1
    if ok == 0 and bad == 0 and warn == 0 and neutral == 1 and sync_text:
        if any(t in sync_text for t in ("sync", "complete", "ready")) and "not" not in sync_text:
            ok, neutral = 1, 0
        elif any(t in sync_text for t in ("fail", "error", "not")):
            bad, neutral = 1, 0
    return {"ok": ok, "bad": bad, "warn": warn, "neutral": neutral}


def _node_compare_summary(card: dict[str, Any]) -> dict[str, Any]:
    fields = {
        "namespace": card.get("namespace") or "—",
        "sync_state": card.get("sync_state") or "—",
        "oper_state": card.get("oper_state") or "—",
        "platform": card.get("platform") or "—",
        "role": card.get("role") or "—",
        "node_state": card.get("node_state") or "—",
        "address": card.get("address") or "—",
    }
    return {
        "fields": fields,
        "oper": _oper_summary_from_state(card.get("oper_state"), card.get("sync_state")),
    }


def _is_toponode_kind(kind_label: str | None) -> bool:
    return str(kind_label or "").lower().replace(" ", "") == "toponode"



def _toponode_display_state(row: dict[str, Any]) -> str:
    """Single node-state label: prefer sync-state, else node-state."""
    sync = sync_state(row)
    if sync and str(sync).strip() and str(sync).strip() != "—":
        return str(sync).strip()
    node_st = _node_state(row)
    if node_st and node_st != "—":
        return node_st
    return "unknown"


def _is_redundant_toponode_chip(chip: dict[str, Any]) -> bool:
    label = str(chip.get("label", "")).lower()
    if label.startswith("sync"):
        return True
    if "node state" in label or label in {"node-state", "nodestate"}:
        return True
    if label.startswith("oper"):
        return True
    return False



def _link_state(row: dict[str, Any]) -> str:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("link-state", "linkState", "link_state", "oper-state", "operState"):
        val = status.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    for key in ("status.link-state", "status.linkState", "status.oper-state"):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _is_topolink_row(row: dict[str, Any], kind_label: str, cr_key: str | None) -> bool:
    kind = str(row.get("kind") or kind_label or "").lower().replace(" ", "")
    return cr_key == "topolink" or kind == "topolink"

def _is_toponode_row(row: dict[str, Any], kind_label: str, cr_key: str | None) -> bool:
    kind = str(row.get("kind") or kind_label or "").lower().replace(" ", "")
    return cr_key == "toponode" or kind == "toponode"




def _interface_member_oper_state(row: dict[str, Any]) -> str | None:
    """Interface CR oper-state from status.members[].operationalState."""
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    members = status.get("members")
    if not isinstance(members, list):
        return None
    states: list[str] = []
    for member in members:
        if not isinstance(member, dict):
            continue
        for key in ("operationalState", "oper-state", "operState", "oper_state"):
            val = member.get(key)
            if val is not None and str(val).strip():
                states.append(str(val).strip())
                break
    if not states:
        return None
    lowered = [s.lower() for s in states]
    if any(any(t in s for t in ("down", "fail", "error", "critical")) for s in lowered):
        bad = next(s for s in lowered if any(t in s for t in ("down", "fail", "error", "critical")))
        return states[lowered.index(bad)]
    return states[0]


def _is_interface_row(row: dict[str, Any], kind_label: str, cr_key: str | None) -> bool:
    kind = str(row.get("kind") or kind_label or "").lower().replace(" ", "")
    return cr_key == "interface" or kind == "interface"

def _card_from_cr(row: dict[str, Any], kind_label: str) -> dict[str, Any]:
    ns, name = _ns_name(row)
    resolved = resolve_cr(kind_label) or resolve_cr((row.get("kind") or kind_label))
    cr_key = resolved.key if resolved else None
    is_node = _is_toponode_row(row, kind_label, cr_key)
    is_topolink = _is_topolink_row(row, kind_label, cr_key)
    is_interface = _is_interface_row(row, kind_label, cr_key)
    health = health_badge(row)
    chips = status_chips(row, limit=6)
    iface_oper = _interface_member_oper_state(row) if is_interface else None
    if iface_oper:
        oper_tone = "ok" if "up" in iface_oper.lower() else ("bad" if any(t in iface_oper.lower() for t in ("down", "fail", "error")) else "warn")
        health = {
            "level": "healthy" if oper_tone == "ok" else ("unhealthy" if oper_tone == "bad" else "degraded"),
            "label": iface_oper,
        }
        if not any(c.get("label", "").lower().startswith("oper") for c in chips):
            chips.insert(0, {"label": "oper-state", "value": iface_oper, "tone": oper_tone})
    sync = sync_state(row)
    sync_accent = "neutral"
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    if is_topolink:
        link_state = _link_state(row)
        if link_state:
            tone = "ok" if "up" in link_state.lower() else ("bad" if any(t in link_state.lower() for t in ("down", "fail", "error")) else "warn")
            health = {
                "level": "healthy" if tone == "ok" else ("unhealthy" if tone == "bad" else "degraded"),
                "label": link_state,
            }
            if not any(str(c.get("label", "")).lower().startswith("link") for c in chips):
                chips.insert(0, {"label": "link-state", "value": link_state, "tone": tone})
        for label, key in (("local", "localNode"), ("remote", "remoteNode")):
            val = spec.get(key)
            if val is not None and str(val).strip() and len(chips) < 8:
                if not any(str(c.get("label", "")).lower() == label for c in chips):
                    chips.insert(0 if label == "local" else 1, {"label": label, "value": str(val)[:80], "tone": "neutral"})
    if is_node:
        chips = [c for c in chips if not _is_redundant_toponode_chip(c)]
        sync_val = _toponode_display_state(row)
        sync_accent = sync_tone(sync_val)
        health = {
            "level": "healthy" if sync_accent == "ok" else ("unhealthy" if sync_accent == "bad" else "degraded"),
            "label": sync_val,
        }
    oper = _node_oper_state(row) if is_node else oper_state(row)
    if oper and oper != "—" and not any(c.get("label", "").lower().startswith("oper") for c in chips):
        oper_tone = "ok" if "up" in oper.lower() else ("bad" if any(t in oper.lower() for t in ("down", "fail", "error")) else "neutral")
        chips.insert(1 if is_node else 0, {"label": "oper-state", "value": oper, "tone": oper_tone})
    for key in ("node", "peerAddress", "router", "type", "description"):
        val = spec.get(key)
        if val is not None and str(val).strip() and len(chips) < 8:
            chips.append({"label": key, "value": str(val)[:80], "tone": "neutral"})
    if not cr_key:
        cr_key = None
        if resolved:
            cr_key = resolved.key
    card = {
        "name": name,
        "namespace": ns,
        "kind": kind_label,
        "resource_type": cr_key or (str(row.get("kind") or kind_label).lower()),
        "health": health,
        "chips": chips,
    }
    if is_node:
        display_state = _toponode_display_state(row)
        card["sync_accent"] = sync_accent
        card["node_state_box"] = {
            "label": "Node state",
            "value": display_state,
            "tone": sync_accent,
        }
        sync_val = sync_state(row) or display_state or "—"
        oper_val = _node_oper_state(row)
        card.update({
            "compare_key": f"TopoNode:{ns}/{name}",
            "sync_state": sync_val,
            "oper_state": oper_val,
            "platform": _node_platform(row),
            "role": _node_role(row),
            "node_state": _node_state(row),
            "address": _node_address(row),
        })
        card["compare_summary"] = _node_compare_summary(card)
    return card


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
    compare_mode = None
    if all_cards and all(
        c.get("resource_type") == "toponode" or _is_toponode_kind(c.get("kind"))
        for c in all_cards
    ):
        compare_mode = "toponode"
    payload = {
        "type": "cr_list_cards",
        "title": kind_label,
        "kind": kind_label,
        "cards": cards,
        "all_cards": all_cards,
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
    if compare_mode:
        payload["compare_mode"] = compare_mode
    return payload
