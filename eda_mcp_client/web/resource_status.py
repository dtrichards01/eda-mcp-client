"""Status and health extraction for EDA custom resources."""
from __future__ import annotations

import re
from typing import Any

_OPER_PRIORITY = (
    "operState", "oper-state", "oper_state", "operationalState",
    "sessionState", "session-state", "adminState", "admin-state",
    "phase", "state", "health", "healthStatus",
    "lastChangeTime", "lastTransitionTime", "message", "reason",
    "ready", "conditions",
)

_STATUS_PRIORITY = (
    "syncState", "sync-state", "sync_state",
    *_OPER_PRIORITY,
)

_TONE_OK = ("up", "ready", "healthy", "complete", "success", "established", "active", "running", "synced")
_TONE_BAD = ("down", "fail", "error", "critical", "unhealthy", "idle", "notready")
_TONE_WARN = ("degraded", "warning", "pending", "partial", "unknown")


def _status_dict(cr: dict[str, Any]) -> dict[str, Any]:
    st = cr.get("status")
    return st if isinstance(st, dict) else {}


def _humanize(key: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", key)
    return s.replace("_", " ").replace("-", " ").strip()


def sync_state(cr: dict[str, Any]) -> str | None:
    """TopoNode and other CRs: status.sync-state (nested or EQL flat keys)."""
    st = _status_dict(cr)
    for key in ("sync-state", "syncState", "sync_state"):
        val = st.get(key)
        if val is not None and str(val).strip() and not isinstance(val, (dict, list)):
            return str(val).strip()
    for key in ("status.sync-state", "status.syncState", "status.sync_state"):
        val = cr.get(key)
        if val is not None and str(val).strip() and not isinstance(val, (dict, list)):
            return str(val).strip()
    return None


def oper_state(cr: dict[str, Any]) -> str | None:
    st = _status_dict(cr)
    for key in _OPER_PRIORITY:
        val = st.get(key)
        if val is not None and str(val).strip() and not isinstance(val, (dict, list)):
            return str(val).strip()
    for key in ("status.oper-state", "status.operState", "status.oper_state", "status.operationalState"):
        val = cr.get(key)
        if val is not None and str(val).strip() and not isinstance(val, (dict, list)):
            return str(val).strip()
    return None



def sync_tone(sync_val: str | None) -> str:
    """Map sync-state text to chip/card accent tone: ok | bad | warn | neutral."""
    text = str(sync_val or "").strip().lower()
    if not text or text == "—":
        return "neutral"
    if text in {"synced", "insync", "in-sync", "in sync"}:
        return "ok"
    if "synced" in text and "not" not in text and "unsync" not in text:
        return "ok"
    if any(t in text for t in ("notsync", "not-sync", "not synced", "outsync", "outofsync", "out-of-sync", "unsync")):
        return "bad"
    if text.startswith("not") and "sync" in text:
        return "bad"
    if any(t in text for t in ("fail", "error", "critical")):
        return "bad"
    if any(t in text for t in ("pending", "syncing", "partial", "degraded", "unknown")):
        return "warn"
    return "warn"

def health_badge(cr: dict[str, Any]) -> dict[str, str]:
    st = _status_dict(cr)
    raw = st.get("health") or st.get("healthStatus") or sync_state(cr) or oper_state(cr) or "unknown"
    text = str(raw).strip().lower()
    if any(t in text for t in _TONE_OK):
        level = "healthy"
    elif any(t in text for t in _TONE_WARN):
        level = "degraded" if "unknown" not in text else "unknown"
    elif any(t in text for t in _TONE_BAD):
        level = "unhealthy"
    else:
        level = "unknown"
    label = str(raw) if raw else "unknown"
    return {"level": level, "label": label}


def _tone_for_value(val: Any) -> str:
    text = str(val).lower()
    if any(t in text for t in _TONE_OK):
        return "ok"
    if any(t in text for t in _TONE_BAD):
        return "bad"
    if any(t in text for t in _TONE_WARN):
        return "warn"
    return "neutral"


def status_chips(cr: dict[str, Any], limit: int = 12) -> list[dict[str, str]]:
    st = _status_dict(cr)
    chips: list[dict[str, str]] = []
    seen: set[str] = set()
    for key in _STATUS_PRIORITY:
        if key not in st or st[key] is None:
            continue
        val = st[key]
        if isinstance(val, (dict, list)):
            continue
        sval = str(val).strip()
        if not sval:
            continue
        chips.append({"label": _humanize(key), "value": sval, "tone": _tone_for_value(val)})
        seen.add(key)
        if len(chips) >= limit:
            return chips
    for key, val in st.items():
        if key in seen or val is None:
            continue
        if isinstance(val, (dict, list)):
            continue
        sval = str(val).strip()
        if not sval or len(sval) > 120:
            continue
        chips.append({"label": _humanize(key), "value": sval, "tone": _tone_for_value(val)})
        if len(chips) >= limit:
            break
    return chips


def status_sections(cr: dict[str, Any], limit: int = 16) -> list[dict[str, Any]]:
    """Structured status sections for card UI — discovered from CR .status dict."""
    st = _status_dict(cr)
    if not st:
        return []
    primary: list[dict[str, str]] = []
    other: list[dict[str, str]] = []
    seen: set[str] = set()
    for key in _STATUS_PRIORITY:
        if key not in st:
            continue
        val = st[key]
        if isinstance(val, (dict, list)):
            nested = _nested_items(key, val)
            if nested:
                return [{"title": _humanize(key), "items": nested, "collapsible": True, "default_open": False}] + _flat_sections(st, seen, limit)
            continue
        sval = str(val).strip()
        if not sval:
            continue
        primary.append({"label": _humanize(key), "value": sval, "tone": _tone_for_value(val)})
        seen.add(key)
    for key, val in st.items():
        if key in seen or val is None or isinstance(val, (dict, list)):
            continue
        sval = str(val).strip()
        if not sval or len(sval) > 120:
            continue
        other.append({"label": _humanize(key), "value": sval, "tone": _tone_for_value(val)})
        seen.add(key)
    sections: list[dict[str, Any]] = []
    if primary:
        sections.append({"title": "Status", "items": primary, "collapsible": True, "default_open": False})
    if other:
        sections.append({"title": "Additional status", "items": other, "collapsible": True, "default_open": False})
    return sections[:3]


def _nested_items(parent_key: str, val: Any, depth: int = 0) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if depth > 2:
        return items
    if isinstance(val, dict):
        for k, v in list(val.items())[:12]:
            if isinstance(v, (dict, list)):
                inner = _nested_items(k, v, depth + 1)
                for it in inner[:4]:
                    items.append({"label": f"{_humanize(k)}.{it['label']}", "value": it["value"], "tone": it.get("tone", "neutral")})
            else:
                sval = str(v).strip()
                if sval and len(sval) <= 120:
                    items.append({"label": _humanize(k), "value": sval, "tone": _tone_for_value(v)})
    elif isinstance(val, list) and val and not isinstance(val[0], (dict, list)):
        items.append({"label": _humanize(parent_key), "value": ", ".join(str(x) for x in val[:8]), "tone": "neutral"})
    return items


def _flat_sections(st: dict[str, Any], seen: set[str], limit: int) -> list[dict[str, Any]]:
    items: list[dict[str, str]] = []
    for key, val in st.items():
        if key in seen or isinstance(val, (dict, list)):
            continue
        sval = str(val).strip()
        if sval and len(sval) <= 120:
            items.append({"label": _humanize(key), "value": sval, "tone": _tone_for_value(val)})
        if len(items) >= limit:
            break
    return [{"title": "Status fields", "items": items, "collapsible": True, "default_open": False}] if items else []


def cr_has_status_display(cr: dict[str, Any]) -> bool:
    st = _status_dict(cr)
    if not st:
        return False
    if oper_state(cr):
        return True
    return bool(status_chips(cr, limit=1))

_METADATA_KEYS = (
    "creationTimestamp",
    "lastUpdate",
    "lastChangeTime",
    "lastTransitionTime",
    "resourceVersion",
    "generation",
    "uid",
)


def _meta_dict(cr: dict[str, Any]) -> dict[str, Any]:
    meta = cr.get("metadata")
    return meta if isinstance(meta, dict) else {}


def metadata_chips(cr: dict[str, Any], limit: int = 6) -> list[dict[str, str]]:
    """Last-modified / audit fields from metadata and status."""
    meta = _meta_dict(cr)
    st = _status_dict(cr)
    chips: list[dict[str, str]] = []
    for key in _METADATA_KEYS:
        val = meta.get(key)
        if val is None:
            val = st.get(key)
        if val is None or isinstance(val, (dict, list)):
            continue
        sval = str(val).strip()
        if not sval:
            continue
        chips.append({"label": _humanize(key), "value": sval, "tone": "neutral"})
        if len(chips) >= limit:
            break
    return chips

