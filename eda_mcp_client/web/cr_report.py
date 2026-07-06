"""Pretty, user-friendly CR detail reports for any resource type."""
from __future__ import annotations

import json
import re
from typing import Any

_PRIORITY_KEYS = (
    "name",
    "node",
    "namespace",
    "operationalState",
    "oper-state",
    "operState",
    "state",
    "type",
    "vni",
    "evi",
    "router",
    "severity",
    "peerAddress",
    "peerAS",
    "localAS",
    "description",
    "operatingSystem",
    "operatingSystemVersion",
    "underlayAutonomousSystem",
)


def _cell(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str)[:80]
    return str(value)


def _markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return ""
    head = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join("---" for _ in headers) + " |"
    body = "\n".join("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join([head, sep, body])


def _ns_name(row: dict[str, Any]) -> tuple[str, str]:
    meta = row.get("metadata") or {}
    return (
        str(row.get(".namespace.name") or meta.get("namespace") or "—"),
        str(row.get("name") or meta.get("name") or "—"),
    )


def _humanize(key: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", key)
    s = s.replace("_", " ").replace("-", " ")
    return s.strip().title()


def _format_scalar(value: Any, max_len: int = 120) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if len(value) <= max_len else value[: max_len - 1] + "…"
    if isinstance(value, list) and all(not isinstance(x, (dict, list)) for x in value):
        inner = ", ".join(_format_scalar(x, 40) for x in value[:12])
        if len(value) > 12:
            inner += f" …+{len(value) - 12}"
        return inner
    text = json.dumps(value, default=str)
    return text if len(text) <= max_len else text[: max_len - 1] + "…"


def _can_table(items: list[Any]) -> bool:
    return bool(items) and all(isinstance(x, dict) for x in items)


def _table_from_dicts(items: list[dict[str, Any]], max_cols: int = 7) -> tuple[list[str], list[list[str]]]:
    keys: list[str] = []
    for item in items[:8]:
        for k in item:
            if k not in keys:
                keys.append(k)

    def score(k: str) -> tuple[int, str]:
        kl = k.lower()
        for i, p in enumerate(_PRIORITY_KEYS):
            if kl == p.lower() or p.lower() in kl:
                return (i, k)
        return (50, k)

    keys = sorted(keys, key=score)[:max_cols]
    headers = [_humanize(k) for k in keys]
    rows = [[_cell(item.get(k)) for k in keys] for item in items[:40]]
    return headers, rows


def _render_selector_list(lines: list[str], title: str, selectors: Any) -> None:
    if not selectors:
        return
    lines.append(f"### {title}")
    if isinstance(selectors, list):
        for item in selectors:
            lines.append(f"- `{_format_scalar(item, 200)}`")
    else:
        lines.append(f"- `{_format_scalar(selectors, 200)}`")
    lines.append("")


def _render_bfd(lines: list[str], bfd: dict[str, Any]) -> None:
    if not bfd:
        return
    lines.append("#### BFD")
    for key, val in bfd.items():
        lines.append(f"- **{_humanize(key)}:** {_format_scalar(val)}")
    lines.append("")


def _render_bgp(lines: list[str], bgp: dict[str, Any]) -> None:
    if not bgp:
        return
    lines.append("#### BGP")
    for key, val in bgp.items():
        if key.endswith("Selectors") or key.endswith("selectors"):
            _render_selector_list(lines, _humanize(key), val)
        elif not isinstance(val, (dict, list)):
            lines.append(f"- **{_humanize(key)}:** {_format_scalar(val)}")
        elif isinstance(val, list):
            lines.append(f"- **{_humanize(key)}:** {_format_scalar(val, 200)}")
    lines.append("")


def _render_protocol_block(lines: list[str], heading: str, block: dict[str, Any]) -> None:
    if not block:
        return
    lines.append(f"## {heading}")
    if block.get("protocol"):
        lines.append(f"- **Protocol:** {_format_scalar(block.get('protocol'))}")
    if block.get("protocols"):
        lines.append(f"- **Protocols:** {_format_scalar(block.get('protocols'))}")
    lines.append("")
    _render_bfd(lines, block.get("bfd") or {})
    _render_bgp(lines, block.get("bgp") or {})


def _render_node_table(lines: list[str], nodes: Any, title: str) -> None:
    lines.append(f"### {title}")
    if not nodes:
        lines.append("_None_")
        lines.append("")
        return
    if isinstance(nodes, list) and _can_table(nodes):
        headers = ["Node", "OS", "Version", "Underlay ASN"]
        rows = [
            [
                _cell(n.get("node")),
                _cell(n.get("operatingSystem")),
                _cell(n.get("operatingSystemVersion")),
                _cell(n.get("underlayAutonomousSystem")),
            ]
            for n in nodes
            if isinstance(n, dict)
        ]
        lines.append(_markdown_table(headers, rows))
    else:
        lines.append(_format_scalar(nodes, 300))
    lines.append("")


def _render_fabric_report(cr: dict[str, Any], cr_name: str, ns: str) -> list[str]:
    """Rich fabric topology + overlay/underlay configuration."""
    spec = cr.get("spec") or {}
    status = cr.get("status") or {}
    lines: list[str] = []

    lines.append("## Overview")
    lines.append(f"- **Operational state:** {_format_scalar(status.get('operationalState'))}")
    if status.get("lastChangeTime"):
        lines.append(f"- **Last change:** {_format_scalar(status.get('lastChangeTime'))}")
    lines.append("")

    leafs = spec.get("leafs") or {}
    if leafs:
        lines.append("## Leaf configuration")
        _render_selector_list(lines, "Leaf node selectors", leafs.get("leafNodeSelectors"))
        lines.append("")

    spines = spec.get("spines") or {}
    if spines:
        lines.append("## Spine configuration")
        _render_selector_list(lines, "Spine node selectors", spines.get("spineNodeSelectors"))
        lines.append("")

    super_spines = spec.get("superSpines") or {}
    if super_spines:
        lines.append("## Super-spine configuration")
        if super_spines.get("asnPool"):
            lines.append(f"- **ASN pool:** {_format_scalar(super_spines.get('asnPool'))}")
        _render_selector_list(lines, "Super-spine node selectors", super_spines.get("superSpineNodeSelectors"))
        lines.append("")

    pools = []
    if spec.get("systemPoolIPv4"):
        pools.append(f"IPv4 `{spec['systemPoolIPv4']}`")
    if spec.get("systemPoolIPv6"):
        pools.append(f"IPv6 `{spec['systemPoolIPv6']}`")
    if pools:
        lines.append("## System pools")
        lines.append("- " + ", ".join(pools))
        lines.append("")

    isl = spec.get("interSwitchLinks") or {}
    if isl:
        lines.append("## Inter-switch links")
        if isl.get("poolIPv6"):
            lines.append(f"- **Pool IPv6:** `{isl['poolIPv6']}`")
        _render_selector_list(lines, "Link selectors", isl.get("linkSelectors"))
        lines.append("")

    _render_protocol_block(lines, "Overlay protocol", spec.get("overlayProtocol") or {})
    _render_protocol_block(lines, "Underlay protocol", spec.get("underlayProtocol") or {})

    lines.append("## Node membership (status)")
    _render_node_table(lines, status.get("leafNodes"), "Leaf nodes")
    _render_node_table(lines, status.get("spineNodes"), "Spine nodes")
    _render_node_table(lines, status.get("superSpineNodes"), "Super-spine nodes")
    _render_node_table(lines, status.get("borderLeafNodes"), "Border leaf nodes")

    return lines


def _render_section(obj: dict[str, Any], lines: list[str], heading: str, skip_keys: set[str] | None = None) -> None:
    skip = skip_keys or set()
    if not obj:
        return
    lines.append(f"## {heading}")
    scalars: list[tuple[str, Any]] = []
    complex_items: list[tuple[str, Any]] = []
    for key, val in obj.items():
        if key in skip or val is None or val == "" or val == [] or val == {}:
            continue
        if isinstance(val, (dict, list)):
            complex_items.append((key, val))
        else:
            scalars.append((key, val))
    if scalars:
        for key, val in scalars:
            lines.append(f"- **{_humanize(key)}:** {_format_scalar(val)}")
        lines.append("")
    for key, val in complex_items:
        if isinstance(val, list) and _can_table(val):
            headers, rows = _table_from_dicts(val)
            lines.append(f"### {_humanize(key)}")
            lines.append(_markdown_table(headers, rows))
            if len(val) > 40:
                lines.append(f"_Showing 40 of {len(val)} rows._")
            lines.append("")
        elif isinstance(val, dict):
            lines.append(f"### {_humanize(key)}")
            for sub_key, sub_val in val.items():
                if isinstance(sub_val, (dict, list)):
                    if isinstance(sub_val, list) and sub_val and all(isinstance(x, str) for x in sub_val):
                        lines.append(f"- **{_humanize(sub_key)}:**")
                        for item in sub_val:
                            lines.append(f"  - `{item}`")
                    else:
                        lines.append(
                            f"- **{_humanize(sub_key)}:** {_format_scalar(sub_val, 200)}"
                        )
                else:
                    lines.append(f"- **{_humanize(sub_key)}:** {_format_scalar(sub_val)}")
            lines.append("")
        else:
            lines.append(f"- **{_humanize(key)}:** {_format_scalar(val)}")
    lines.append("")


def _summary_from_cr(cr: dict[str, Any], name: str, ns: str) -> str:
    status = cr.get("status") or {}
    spec = cr.get("spec") or {}
    parts = [name]
    for key in (
        "operationalState",
        "oper-state",
        "node-state",
        "operState",
        "vni",
        "evi",
        "type",
        "severity",
    ):
        for block in (status, spec):
            if not isinstance(block, dict):
                continue
            val = block.get(key)
            if val is not None and not isinstance(val, (dict, list)):
                parts.append(str(val))
                return " · ".join(parts[:3])
    if ns and ns != "—":
        parts.append(ns)
    return " · ".join(parts[:3])


def render_cr_report(cr: dict[str, Any], kind: str | None = None, name: str | None = None) -> tuple[str, str]:
    """Return (markdown report, one-line summary)."""
    meta = cr.get("metadata") or {}
    ns, cr_name = _ns_name(cr)
    cr_name = name or cr_name
    kind_label = kind or cr.get("kind") or "Resource"
    kind_norm = kind_label.replace(" ", "").lower()
    api = cr.get("apiVersion") or ""

    lines = [
        f"# {kind_label} Report",
        "",
        "| | |",
        "| --- | --- |",
        f"| **Resource** | `{cr_name}` |",
        f"| **Namespace** | `{ns}` |",
    ]
    if api:
        lines.append(f"| **API** | `{api}` |")
    labels = meta.get("labels") or {}
    if labels:
        label_bits = [f"`{k}={v}`" for k, v in list(labels.items())[:8]]
        lines.append(f"| **Labels** | {' '.join(label_bits)} |")
    lines.append("")

    if kind_norm == "fabric":
        lines.extend(_render_fabric_report(cr, cr_name, ns))
    else:
        status = cr.get("status") if isinstance(cr.get("status"), dict) else {}
        spec = cr.get("spec") if isinstance(cr.get("spec"), dict) else {}
        if status:
            _render_section(status, lines, "Status")
        if spec:
            _render_section(spec, lines, "Specification")
        if not status and not spec:
            lines.append("## Resource Data")
            lines.append("```json")
            lines.append(json.dumps(cr, indent=2, default=str)[:6000])
            lines.append("```")

    summary = _summary_from_cr(cr, cr_name, ns)
    return "\n".join(lines).strip(), summary


def format_cr_detail_display(
    cr: dict[str, Any], kind: str | None = None, name: str | None = None
) -> dict[str, Any]:
    kind_l = (kind or cr.get("kind") or "Resource").replace(" ", "")
    title_name = name or _ns_name(cr)[1]
    markdown, summary = render_cr_report(cr, kind=kind_l, name=title_name)
    return {
        "type": "text",
        "title": f"{kind_l} — {title_name}",
        "summary": summary,
        "markdown": markdown,
        "report": True,
    }
