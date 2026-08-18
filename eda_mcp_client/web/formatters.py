"""Format MCP tool results as human-readable tables and summaries."""
from __future__ import annotations

import json
import re
from typing import Any

from eda_mcp_client.web.eql_views import EQLView, extract_field, resolve_view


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


def _table_display(title: str, headers: list[str], rows: list[list[str]], summary: str = "") -> dict[str, Any]:
    return {
        "type": "table",
        "title": title,
        "headers": headers,
        "rows": rows,
        "markdown": _markdown_table(headers, rows),
        "summary": summary or f"{len(rows)} row(s)",
    }


def _extract_rows(result: Any) -> list[dict[str, Any]]:
    from eda_mcp_client.web.tool_results import rows_from_tool_result

    return rows_from_tool_result(result)


def _toponode_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    table_rows: list[list[str]] = []
    for row in rows:
        meta = row.get("metadata") or {}
        labels = meta.get("labels") or {}
        status = row.get("status") or {}
        spec = row.get("spec") or {}
        addr = spec.get("productionAddress") or {}
        table_rows.append([
            _cell(row.get(".namespace.name") or meta.get("namespace")),
            _cell(row.get("name") or meta.get("name")),
            _cell(labels.get("eda.nokia.com/role") or labels.get("role")),
            _cell(spec.get("operatingSystem") or status.get("operatingSystem")),
            _cell(status.get("node-state")),
            _cell(addr.get("ipv4")),
        ])
    return _table_display(
        "TopoNodes",
        ["Namespace", "Name", "Role", "OS", "State", "Address"],
        table_rows,
        summary=f"{len(table_rows)} TopoNode(s)",
    )


def _transaction_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    table_rows: list[list[str]] = []
    for row in rows:
        table_rows.append([
            _cell(row.get("transactionId")),
            _cell(row.get("state")),
            _cell(row.get("success")),
            _cell(row.get("dryRun")),
            _cell(row.get("username")),
            _cell((row.get("description") or "")[:60]),
            _cell(row.get("completionTime")),
        ])
    return _table_display(
        "Transactions",
        ["ID", "State", "OK", "Dry run", "User", "Description", "Completed"],
        table_rows,
        summary=f"{len(table_rows)} transaction(s)",
    )

def format_transaction_detail_display(
    result: dict[str, Any],
    transaction_id: int,
    summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build chat-friendly display for one transaction execution result."""
    sc = result.get("structuredContent") if isinstance(result, dict) else None
    if not isinstance(sc, dict):
        sc = result if isinstance(result, dict) else {}
    nested = sc.get("summary") if isinstance(sc.get("summary"), dict) else {}
    merged = {**nested, **{k: v for k, v in sc.items() if k not in ("summary", "note")}}
    if summary:
        merged = {**merged, **{k: v for k, v in summary.items() if v is not None}}

    state = str(merged.get("state") or "?")
    ok = merged.get("success")
    dry_run = merged.get("dryRun")
    in_progress = state.lower() in {"queued", "running", "pending", "inprogress", "in_progress", "processing"}

    lines = [f"### Transaction {transaction_id}"]
    if sc.get("note"):
        lines.append(f"_{sc['note']}_")
    if in_progress:
        lines.append("_Transaction still processing when last checked — details may update in the Transactions tab._")
        lines.append("")

    for key in (
        "state", "success", "dryRun", "description", "username",
        "completionTime", "startTime", "commitHash", "type",
    ):
        if merged.get(key) is not None:
            lines.append(f"- **{key}**: `{merged[key]}`")

    for key in ("inputResourceCounts", "totalResourceCounts", "detailLevel"):
        val = merged.get(key)
        if val is not None:
            lines.append(f"- **{key}**: `{val}`")

    causes = merged.get("causeIndexedCollection") or merged.get("causes") or []
    if isinstance(causes, list) and causes:
        lines.append("")
        lines.append("**Causes / results:**")
        for c in causes[:20]:
            if isinstance(c, dict):
                msg = c.get("message") or c.get("type") or str(c)
                lines.append(f"- {msg}")
            else:
                lines.append(f"- {c}")

    failed_state = state.lower() in ("failed", "error", "cancelled", "canceled", "aborted")
    complete_state = state.lower() in ("complete", "completed")
    has_errors = False
    if isinstance(causes, list):
        for c in causes:
            if isinstance(c, dict):
                ctype = str(c.get("type") or "").lower()
                if ctype and ctype not in ("success", "ok", "info"):
                    has_errors = True
                    break

    if dry_run is True:
        if in_progress:
            summary_line = f"{state} — processing"
        elif failed_state or has_errors:
            summary_line = f"{state} — validation failed"
        elif complete_state:
            summary_line = f"{state} — validation passed"
        else:
            summary_line = f"{state} — dry-run"
    elif in_progress:
        summary_line = f"{state} — processing"
    elif failed_state or (ok is False and complete_state):
        summary_line = f"{state} — failed"
    elif complete_state and ok is True:
        summary_line = f"{state} — committed successfully"
    else:
        summary_line = f"{state}" + (f" — success={ok}" if ok is not None else "")

    return {
        "type": "text",
        "title": f"Transaction {transaction_id}",
        "summary": summary_line,
        "markdown": "\n".join(lines),
        "report": True,
    }



def format_error_detail_display(
    error_message: str,
    *,
    transaction_id: int | None = None,
    tool_name: str | None = None,
    structured: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Chat display block for a failed tool/transaction with causes."""
    lines = ["### Error details"]
    if tool_name:
        lines.append(f"- **tool**: `{tool_name}`")
    if transaction_id is not None:
        lines.append(f"- **transactionId**: `{transaction_id}`")
    if error_message:
        lines.append(f"- **message**: {error_message}")

    sc = structured if isinstance(structured, dict) else {}
    for key in ("type", "message", "error", "state", "success"):
        if sc.get(key) is not None and key not in ("message",):
            lines.append(f"- **{key}**: `{sc[key]}`")

    causes = sc.get("causeIndexedCollection") or sc.get("causes") or []
    if isinstance(causes, list) and causes:
        lines.append("")
        lines.append("**Causes:**")
        for c in causes[:25]:
            if isinstance(c, dict):
                parts = []
                for k in ("type", "message", "name", "field"):
                    if c.get(k):
                        parts.append(f"{k}={c[k]}")
                lines.append(f"- {' — '.join(parts) if parts else str(c)}")
            else:
                lines.append(f"- {c}")

    summary = error_message[:120] if error_message else "Transaction failed"
    return {
        "type": "text",
        "title": "Error details",
        "summary": summary,
        "markdown": "\n".join(lines),
        "report": True,
    }





def _resource_counts_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Table: GVK + instance count per namespace (resources-counts MCP tool)."""
    headers = ["Namespace", "Group", "Version", "Kind", "Count"]
    table_rows: list[list[str]] = []
    total_instances = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            count = int(row.get("count") or 0)
        except (TypeError, ValueError):
            count = 0
        total_instances += count
        table_rows.append([
            _cell(row.get(".namespace.name")),
            _cell(row.get("group")),
            _cell(row.get("version")),
            _cell(row.get("kind")),
            _cell(count),
        ])
    table_rows.sort(key=lambda r: (r[1], r[3], r[0]))
    summary = f"{len(table_rows)} resource type(s) · {total_instances} instance(s)"
    return _table_display("Resource Counts", headers, table_rows, summary=summary)


def _custom_resource_schema_display(result: dict[str, Any]) -> dict[str, Any]:
    """Pretty view for get-custom-resource-schema (JSON Schema properties table)."""
    sc = result.get("structuredContent") if isinstance(result.get("structuredContent"), dict) else result
    if not isinstance(sc, dict):
        return {"type": "text", "title": "CR Schema", "summary": "No schema.", "markdown": "No schema returned."}
    schema = sc.get("jsonSchema") if isinstance(sc.get("jsonSchema"), dict) else {}
    title = str(schema.get("title") or schema.get("description") or sc.get("name") or "Custom Resource Schema")[:120]
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    headers = ["Property", "Type", "Required", "Description"]
    required = set(schema.get("required") or [])
    table_rows: list[list[str]] = []
    for prop, spec in sorted(props.items(), key=lambda x: x[0]):
        if not isinstance(spec, dict):
            continue
        ptype = spec.get("type") or ("object" if spec.get("properties") else "—")
        if isinstance(ptype, list):
            ptype = "/".join(str(t) for t in ptype)
        desc = str(spec.get("description") or "")[:80]
        table_rows.append([
            _cell(prop),
            _cell(ptype),
            _cell("yes" if prop in required else ""),
            _cell(desc),
        ])
    if table_rows:
        summary = f"{len(table_rows)} propert(ies)"
        return _table_display(title, headers, table_rows, summary=summary)
    desc = str(schema.get("description") or "Schema returned without property list.")
    return {
        "type": "text",
        "title": title,
        "summary": "Schema metadata",
        "markdown": desc,
    }

def _custom_resource_schema_names_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    headers = ["Schema Name", "Namespace"]
    table_rows: list[list[str]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        table_rows.append([
            _cell(row.get("name") or meta.get("name")),
            _cell(row.get(".namespace.name") or meta.get("namespace")),
        ])
    table_rows.sort(key=lambda r: (r[0], r[1]))
    return _table_display(
        "Custom Resource Schemas",
        headers,
        table_rows,
        summary=f"{len(table_rows)} schema(s)",
    )


def _diagnostic_result_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(
        rows,
        "Diagnostic Results",
        [
            ("spec.node", "Node"),
            ("spec.target", "Target"),
            ("status.phase", "Phase"),
            ("status.result", "Result"),
        ],
    )

def _generic_rows(rows: list[dict[str, Any]], title: str = "Results") -> dict[str, Any]:
    if not rows:
        return {"type": "text", "title": title, "summary": "No rows returned.", "markdown": "No rows returned."}
    preferred = ["name", ".namespace.name", "kind", "state", "status", "description", "transactionId"]
    headers: list[str] = []
    for key in preferred:
        if any(key in r or (key == "name" and (r.get("metadata") or {}).get("name")) for r in rows):
            headers.append(key)
    if not headers:
        headers = list(rows[0].keys())[:6]
    table_rows: list[list[str]] = []
    for row in rows[:100]:
        vals = []
        for h in headers:
            if h == "name":
                vals.append(_cell(row.get("name") or (row.get("metadata") or {}).get("name")))
            elif h == "status" and isinstance(row.get("status"), dict):
                vals.append(_cell(row["status"].get("node-state") or row["status"]))
            else:
                vals.append(_cell(row.get(h)))
        table_rows.append(vals)
    note = f" (showing {len(table_rows)} of {len(rows)})" if len(rows) > len(table_rows) else ""
    return _table_display(title, headers, table_rows, summary=f"{len(rows)} row(s){note}")


def _key_value(result: dict[str, Any], title: str) -> dict[str, Any]:
    lines: list[str] = []
    for key, val in list(result.items())[:30]:
        if key.startswith("_"):
            continue
        lines.append(f"**{key}**: {_cell(val)}")
    md = "\n".join(lines) if lines else json.dumps(result, indent=2, default=str)[:2000]
    return {"type": "text", "title": title, "summary": title, "markdown": md}


def _extract_single_cr(result: Any) -> dict[str, Any] | None:
    """Pull one CR object from get-eda-resource payload."""
    if not isinstance(result, dict):
        return None
    rows = _extract_rows(result)
    if len(rows) == 1:
        return rows[0]
    data = result.get("structuredContent") or result
    if isinstance(data, dict):
        if isinstance(data.get("data"), list) and len(data["data"]) == 1:
            return data["data"][0]
        if data.get("kind") and (data.get("spec") is not None or data.get("metadata")):
            return data
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(block.get("text") or "")
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, dict) and parsed.get("kind"):
                return parsed
            if isinstance(parsed, dict) and isinstance(parsed.get("data"), list) and parsed["data"]:
                return parsed["data"][0]
    return None


def format_cr_detail(cr: dict[str, Any], kind: str | None = None, name: str | None = None) -> dict[str, Any]:
    from eda_mcp_client.web.cr_report import format_cr_detail_display
    return format_cr_detail_display(cr, kind=kind, name=name)





def _ns_name(row: dict[str, Any]) -> tuple[str, str]:
    meta = row.get("metadata") or {}
    return (
        str(row.get(".namespace.name") or meta.get("namespace") or "—"),
        str(row.get("name") or meta.get("name") or "—"),
    )


def _cr_resource_rows(rows: list[dict[str, Any]], title: str, extra_cols: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    """Generic CR table: namespace, name, plus optional spec fields."""
    headers = ["Namespace", "Name"]
    if extra_cols:
        headers.extend(label for _, label in extra_cols)
    table_rows: list[list[str]] = []
    for row in rows:
        ns, name = _ns_name(row)
        vals = [ns, name]
        spec = row.get("spec") or {}
        status = row.get("status") or {}
        if extra_cols:
            for path, _ in extra_cols:
                if path.startswith("spec."):
                    v = spec.get(path[5:])
                elif path.startswith("status."):
                    v = status.get(path[7:])
                elif path == "kind":
                    v = row.get("kind")
                else:
                    v = row.get(path) or spec.get(path) or status.get(path)
                vals.append(_cell(v))
        table_rows.append(vals)
    return _table_display(title, headers, table_rows, summary=f"{len(table_rows)} {title}(s)")


def _interface_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(
        rows,
        "Interfaces",
        [("spec.node", "Node"), ("spec.type", "Type"), ("status.oper-state", "Oper State")],
    )


def _topolink_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(
        rows,
        "TopoLinks",
        [("spec.localNode", "Local Node"), ("spec.remoteNode", "Remote Node"), ("status.link-state", "State")],
    )


def _fabric_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(rows, "Fabrics", [("spec.type", "Type")])


def _isl_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(
        rows,
        "ISLs",
        [("spec.localNode", "Local"), ("spec.remoteNode", "Remote"), ("status.oper-state", "State")],
    )


def _service_rows(rows: list[dict[str, Any]], title: str) -> dict[str, Any]:
    return _cr_resource_rows(rows, title, [("spec.router", "Router"), ("spec.type", "Type")])



def _bgp_group_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _cr_resource_rows(
        rows, "DefaultBGPGroups",
        [("spec.node", "Node"), ("spec.peerAS", "Peer AS"), ("spec.localAS", "Local AS")],
    )


def _peer_as_cell(value: Any) -> str:
    if isinstance(value, dict):
        if "autonomousSystem" in value:
            return str(value["autonomousSystem"])
        if "peerAS" in value:
            return str(value["peerAS"])
    return _cell(value)


def _bgp_peer_config_rows(rows: list[dict[str, Any]], title: str) -> dict[str, Any]:
    headers = ["Namespace", "Name", "Node", "Peer", "Peer AS"]
    table_rows: list[list[str]] = []
    for row in rows:
        ns, name = _ns_name(row)
        spec = row.get("spec") or {}
        peer = spec.get("peerAddress") or spec.get("peerIP") or spec.get("peer") or "—"
        node = spec.get("node") or spec.get("localNode") or "—"
        table_rows.append([ns, name, _cell(node), _cell(peer), _peer_as_cell(spec.get("peerAS"))])
    return _table_display(title, headers, table_rows, summary=f"{len(table_rows)} {title}(s)")


def _bgp_peer_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return _bgp_peer_config_rows(rows, "DefaultBGPPeers")


def _ospf_rows(rows: list[dict[str, Any]], title: str, extra: list[tuple[str, str]] | None = None) -> dict[str, Any]:
    return _cr_resource_rows(rows, title, extra or [("spec.node", "Node")])


def _workflow_definition_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from eda_mcp_client.web.workflow_definitions import format_workflow_definition_list_display
    return format_workflow_definition_list_display(rows)


_KIND_FORMATTERS = {
    "interface": _interface_rows,
    "topolink": _topolink_rows,
    "fabric": _fabric_rows,
    "isl": _isl_rows,
    "router": lambda r: _service_rows(r, "Routers"),
    "virtualnetwork": lambda r: _service_rows(r, "VirtualNetworks"),
    "bridgedomain": lambda r: _service_rows(r, "BridgeDomains"),
    "vlan": lambda r: _service_rows(r, "VLANs"),
    "defaultrouter": lambda r: _cr_resource_rows(r, "DefaultRouters"),
    "defaultinterface": lambda r: _cr_resource_rows(r, "DefaultInterfaces"),
    "policy": lambda r: _cr_resource_rows(r, "RoutingPolicies", [("spec.defaultAction", "Default Action")]),
    "breakout": lambda r: _cr_resource_rows(r, "Breakouts", [("spec.node", "Node"), ("spec.parentInterface", "Parent")]),
    "topobreakout": lambda r: _cr_resource_rows(r, "TopoBreakouts", [("spec.node", "Node")]),
    "defaultbgpgroup": _bgp_group_rows,
    "defaultbgpgroupdeployment": lambda r: _cr_resource_rows(r, "DefaultBGPGroupDeployments", [("spec.node", "Node")]),
    "defaultbgppeer": _bgp_peer_rows,
    "bgppeer": lambda r: _bgp_peer_config_rows(r, "BGPPeers"),
    "defaultospfarea": lambda r: _ospf_rows(r, "DefaultOSPFAreas", [("spec.node", "Node"), ("spec.areaId", "Area ID")]),
    "defaultospfareadeployment": lambda r: _ospf_rows(r, "DefaultOSPFAreaDeployments", [("spec.node", "Node")]),
    "defaultospfinstance": lambda r: _ospf_rows(r, "DefaultOSPFInstances", [("spec.node", "Node"), ("spec.instance", "Instance")]),
    "defaultospfinstancedeployment": lambda r: _ospf_rows(r, "DefaultOSPFInstanceDeployments", [("spec.node", "Node")]),
    "defaultospfinterface": lambda r: _ospf_rows(r, "DefaultOSPFInterfaces", [("spec.node", "Node"), ("spec.interface", "Interface")]),
    "defaultroutereflector": lambda r: _cr_resource_rows(r, "DefaultRouteReflectors", [("spec.node", "Node")]),
    "defaultroutereflectorclient": lambda r: _cr_resource_rows(r, "DefaultRouteReflectorClients", [("spec.node", "Node")]),
    "defaultstaticroute": lambda r: _cr_resource_rows(r, "DefaultStaticRoutes", [("spec.node", "Node"), ("spec.prefix", "Prefix")]),
    "defaultrouter": lambda r: _cr_resource_rows(r, "DefaultRouters", [("spec.node", "Node")]),
    "defaultinterface": lambda r: _cr_resource_rows(r, "DefaultInterfaces", [("spec.node", "Node"), ("spec.interface", "Interface")]),
    "defaultldpinterface": lambda r: _cr_resource_rows(r, "DefaultLDPInterfaces", [("spec.node", "Node"), ("spec.interface", "Interface")]),
    "ldpinterfacestate": lambda r: _cr_resource_rows(r, "LDPInterfaceState", [("spec.node", "Node")]),
    "workflowdefinition": _workflow_definition_rows,
}


def _workflow_run_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from eda_mcp_client.web.workflow_runs import format_workflow_run_list_display
    return format_workflow_run_list_display(rows)






def _eql_header_label(path: str) -> str:
    """Short leaf label for EQL paths (keeps identity of dotted keys)."""
    label = (path or "").lstrip(".")
    if not label:
        return path or ""
    if "." in label:
        return label.rsplit(".", 1)[-1]
    return label


def _eql_fields_from_query(eql: str) -> list[str]:
    m = re.search(r"fields\s*\[([^\]]+)\]", eql or "", re.I)
    if not m:
        return []
    return [f.strip() for f in m.group(1).split(",") if f.strip()]


def _eql_row_keys(rows: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    seen: set[str] = set()
    for row in rows[:100]:
        if not isinstance(row, dict):
            continue
        for key in row.keys():
            if key.startswith("_") or key in seen:
                continue
            seen.add(key)
            keys.append(key)
    return keys


_EQL_KEY_PRIORITY = {
    ".namespace.name": 0,
    ".namespace.node.name": 1,
    ".node.name": 2,
    ".namespace.node.srl.network-instance.name": 3,
    "name": 4,
    "mac-address": 5,
    "ip-address": 6,
    "ip-prefix": 7,
    "ipv4-prefix": 8,
    "ipv6-prefix": 9,
    "address": 10,
    "destination": 11,
    "neighbor": 12,
    "route-distinguisher": 13,
    "vni": 14,
    "esi": 15,
}


def _merge_eql_column_defs(
    preferred: list[tuple[str, str]],
    rows: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """Prefer known headers/order, but never drop columns present in result rows."""
    keys = _eql_row_keys(rows)
    if not keys:
        return list(preferred)
    key_set = set(keys)
    header_by_path = {p: h for p, h in preferred if p}
    # Map preferred leaf names → first matching row key (e.g. ipv4-prefix → ip-prefix)
    leaf_to_key: dict[str, str] = {}
    for k in keys:
        leaf = k.rsplit(".", 1)[-1]
        leaf_to_key.setdefault(leaf, k)

    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for path, header in preferred:
        if not path:
            continue
        resolved = path if path in key_set else leaf_to_key.get(path.rsplit(".", 1)[-1])
        if resolved and resolved not in seen:
            out.append((resolved, header or _eql_header_label(resolved)))
            seen.add(resolved)

    remaining = [k for k in keys if k not in seen]
    remaining.sort(key=lambda k: (_EQL_KEY_PRIORITY.get(k, 50), k))
    for k in remaining:
        out.append((k, header_by_path.get(k) or _eql_header_label(k)))
    return out


def _eql_column_defs(rows: list[dict[str, Any]], eql_query: str | None = None) -> list[tuple[str, str]]:
    from eda_mcp_client.web.eql_views import match_eql_view_from_query

    eql = (eql_query or "").strip()
    preferred: list[tuple[str, str]] = []
    view = match_eql_view_from_query(eql) if eql else None
    if view:
        preferred = [(c.path, c.header) for c in view.columns]
    else:
        fields = _eql_fields_from_query(eql)
        if fields:
            preferred = [(f, _eql_header_label(f)) for f in fields]
    return _merge_eql_column_defs(preferred, rows)


def format_eql_result_display(result: Any, eql_query: str | None = None) -> dict[str, Any]:
    """Table for ad-hoc EQL results — all returned columns (scrollable in UI)."""
    from eda_mcp_client.web.eql_views import extract_field

    rows = _extract_rows(result)
    if not rows:
        return {"type": "text", "title": "EQL Query", "summary": "No rows returned.", "markdown": "No rows returned."}

    eql = eql_query or (result.get("eql") if isinstance(result, dict) else None) or ""
    col_defs = _eql_column_defs(rows, eql)
    if not col_defs:
        col_defs = [(k, _eql_header_label(k)) for k in _eql_row_keys(rows)]

    table_rows: list[list[str]] = []
    for row in rows[:500]:
        table_rows.append([_cell(extract_field(row, path)) for path, _ in col_defs])

    title = "EQL Query"
    if eql:
        title = eql.split(" where ")[0].strip()[:80]
    headers = [h for _, h in col_defs]
    note = f" (showing {len(table_rows)} of {len(rows)})" if len(rows) > len(table_rows) else ""
    return _table_display(title, headers, table_rows, summary=f"{len(rows)} row(s) · {len(headers)} col(s){note}")


def format_eql_view_display(view_key: str, result: Any, columns: list[dict[str, str]] | None = None) -> dict[str, Any]:
    """Table from EQL results — preferred headers when known, plus all returned fields."""
    view = resolve_view(view_key)
    rows = _extract_rows(result)
    if not rows:
        title = view.label if view else view_key
        return {"type": "text", "title": title, "summary": "No rows returned.", "markdown": "No rows returned."}
    preferred: list[tuple[str, str]] = []
    if columns:
        preferred = [(c["path"], c["header"]) for c in columns if c.get("path")]
    elif view:
        preferred = [(c.path, c.header) for c in view.columns]
    col_defs = _merge_eql_column_defs(preferred, rows)
    table_rows: list[list[str]] = []
    for row in rows:
        table_rows.append([_cell(extract_field(row, path)) for path, _ in col_defs])
    title = view.label if view else view_key
    headers = [h for _, h in col_defs]
    return _table_display(
        title,
        headers,
        table_rows,
        summary=f"{len(table_rows)} row(s) · {len(headers)} col(s)",
    )




def _cr_list_display_from_rows(
    rows: list[dict[str, Any]],
    result: dict[str, Any] | None,
    tool_name: str,
) -> dict[str, Any]:
    from eda_mcp_client.web.resource_list import format_cr_list_display

    kind_hint = ""
    if isinstance(result, dict):
        kind_hint = str(result.get("kind") or result.get("resource_type") or "")
    if not kind_hint and rows and rows[0].get("kind"):
        kind_hint = str(rows[0]["kind"])
    max_cards = int((result or {}).get("max_display") or 50)
    return format_cr_list_display(
        rows,
        kind=kind_hint or tool_name,
        title=kind_hint or tool_name,
        max_cards=max_cards,
        filter_label=(result or {}).get("filter_label") if isinstance(result, dict) else None,
    )

def format_tool_display(tool_name: str, result: Any) -> dict[str, Any]:
    """Build UI-friendly display payload for a tool result."""
    if isinstance(result, dict) and result.get("isError"):
        err = result.get("content") or result.get("error") or "Tool error"
        return {"type": "error", "title": tool_name, "summary": str(err)[:500], "markdown": str(err)[:2000]}

    if isinstance(result, dict) and result.get("error"):
        return {"type": "error", "title": tool_name, "summary": str(result["error"]), "markdown": str(result["error"])}

    rows = _extract_rows(result)
    name_l = tool_name.lower()

    if "resources-counts" in name_l:
        return _resource_counts_rows(rows) if rows else {
            "type": "text",
            "title": "Resource Counts",
            "summary": "No counts returned.",
            "markdown": "No resource counts returned.",
        }
    if "list-custom-resource-names" in name_l:
        return _custom_resource_schema_names_rows(rows) if rows else {
            "type": "text",
            "title": "Custom Resource Schemas",
            "summary": "No schemas returned.",
            "markdown": "No custom resource schema names returned.",
        }
    if "get-custom-resource-schema" in name_l and isinstance(result, dict):
        return _custom_resource_schema_display(result)
    if name_l.startswith("run-") and ("ping" in name_l or "isl" in name_l or "route" in name_l or "check" in name_l):
        if rows:
            return _diagnostic_result_rows(rows)
        if isinstance(result, dict):
            sc = result.get("structuredContent") or result
            if isinstance(sc, dict) and sc.get("message"):
                return {
                    "type": "text",
                    "title": tool_name,
                    "summary": str(sc.get("message"))[:120],
                    "markdown": str(sc.get("message")),
                }
        return _key_value(result if isinstance(result, dict) else {"result": result}, tool_name)

    if "diagnostic-results" in name_l:
        return _diagnostic_result_rows(rows) if rows else {
            "type": "text",
            "title": "Diagnostic Results",
            "summary": "No diagnostic results.",
            "markdown": "No diagnostic results in the current namespace.",
        }
    if "list-deviations" in name_l:
        if rows:
            from eda_mcp_client.web.resource_list import format_cr_list_display
            return format_cr_list_display(rows, kind="Deviation", title="Deviations", max_cards=50)
        return {
            "type": "text",
            "title": "Deviations",
            "summary": "No deviations found.",
            "markdown": "No configuration deviations in the current namespace.",
        }

    if "list_eda_workflow_catalog" in name_l:
        from eda_mcp_client.web.prompt_tools import format_workflow_catalog_display
        sc = result.get("structuredContent") if isinstance(result, dict) else result
        return format_workflow_catalog_display(sc if isinstance(sc, dict) else {})
    if "list_eda_prompts" in name_l:
        from eda_mcp_client.web.prompt_tools import format_prompt_list_display
        return format_prompt_list_display(result if isinstance(result, dict) else {})
    if "list_eda_workflow_wizard" in name_l:
        from eda_mcp_client.web.workflow_wizard import format_prompt_catalog_display
        sc = result.get("structuredContent") if isinstance(result, dict) else result
        return format_prompt_catalog_display(sc if isinstance(sc, dict) else {})

    if "list_diagnostic_workflows" in name_l:
        from eda_mcp_client.web.workflow_prompt_catalog import format_diagnostic_workflow_list_display
        sc = result.get("structuredContent") if isinstance(result, dict) else result
        return format_diagnostic_workflow_list_display(sc if isinstance(sc, dict) else {})
    if "run_diagnostic_workflow" in name_l or "start_workflow" in name_l or "run_eda_workflow_definition" in name_l:
        from eda_mcp_client.web.workflow_prompt_catalog import format_diagnostic_workflow_run_display
        sc = result.get("structuredContent") if isinstance(result, dict) else result
        payload = sc if isinstance(sc, dict) else (result if isinstance(result, dict) else {})
        return format_diagnostic_workflow_run_display(payload)

    if "run_eda_prompt" in name_l:
        from eda_mcp_client.web.prompt_tools import format_prompt_run_display
        return format_prompt_run_display(result if isinstance(result, dict) else {})

    if "lookup_eda_crd" in name_l:
        if isinstance(result, dict) and result.get("headers") and result.get("rows"):
            return {
                "type": "table",
                "title": result.get("title", "CRD"),
                "headers": result["headers"],
                "rows": result["rows"],
                "markdown": result.get("markdown", ""),
                "summary": result.get("summary", ""),
            }
        return {"type": "text", "title": result.get("title", "CRD"), "summary": result.get("summary", ""), "markdown": result.get("markdown", str(result))}
    if "get_eda_cr" in name_l or "get-eda-resource" in name_l:
        cr = _extract_single_cr(result)
        if cr:
            kind_l = str(cr.get("kind") or "").replace(" ", "").lower()
            if kind_l == "workflow":
                from eda_mcp_client.web.workflow_runs import format_workflow_cr_output_display
                wf_out = format_workflow_cr_output_display(cr)
                if wf_out:
                    return wf_out
            enriched = result.get("_enriched_markdown") if isinstance(result, dict) else None
            if enriched:
                kind = str(result.get("kind") or cr.get("kind") or "")
                title_name = str(result.get("name") or "")
                kind_l = kind.replace(" ", "")
                from eda_mcp_client.web.cr_report import _ns_name, _summary_from_cr
                ns, cr_name = _ns_name(cr)
                cr_name = title_name or cr_name
                return {
                    "type": "text",
                    "title": f"{kind_l} — {cr_name}",
                    "summary": _summary_from_cr(cr, cr_name, ns),
                    "markdown": enriched,
                    "report": True,
                }
            from eda_mcp_client.web.resource_detail import (
                format_resource_detail_cards,
                should_use_resource_detail_cards,
            )
            if should_use_resource_detail_cards(cr):
                return format_resource_detail_cards(
                    cr,
                    str(result.get("kind") or cr.get("kind") or ""),
                )
            return format_cr_detail(
                cr,
                str(result.get("kind") or cr.get("kind") or ""),
                str(result.get("name") or ""),
            )
    if "read_eda_docs" in name_l:
        return {"type": "text", "title": result.get("title", "EDA Docs"), "summary": result.get("summary", ""), "markdown": result.get("markdown", result.get("text", ""))}
    if "query_eda_view" in name_l:
        vk = str((result or {}).get("view") or tool_name)
        if vk == "services_overview":
            from eda_mcp_client.web.services_overview import format_services_overview_display
            return format_services_overview_display(result if isinstance(result, dict) else {})
        if vk == "fabrics_overview":
            from eda_mcp_client.web.fabrics_overview import format_fabrics_overview_display
            return format_fabrics_overview_display(result if isinstance(result, dict) else {})
        if vk == "interconnects_overview":
            from eda_mcp_client.web.interconnects_overview import format_interconnects_overview_display
            return format_interconnects_overview_display(result if isinstance(result, dict) else {})
        return format_eql_view_display(vk, result, (result or {}).get("columns"))
    if "run_eda_eql" in name_l or name_l == "eql":
        vk = str((result or {}).get("view") or "")
        if vk and vk != "eql":
            return format_eql_view_display(vk, result, (result or {}).get("columns"))
        eql = str((result or {}).get("eql") or "")
        return format_eql_result_display(result, eql)

    if "get_eda_transaction_detail" in name_l:
        if isinstance(result, dict):
            sc = result.get("structuredContent")
            if isinstance(sc, dict):
                nested = sc.get("summary") if isinstance(sc.get("summary"), dict) else None
                tx_raw = sc.get("transactionId") or (nested or {}).get("transactionId") or 0
                try:
                    tx_id = int(tx_raw)
                except (TypeError, ValueError):
                    tx_id = 0
                return format_transaction_detail_display(result, tx_id, summary=nested)

    if "list_eda_workflow_runs" in name_l or "list-workflows" in name_l:
        return _workflow_run_rows(rows) if rows else {"type": "text", "title": "WorkflowRuns", "summary": "No workflow runs found.", "markdown": "No executed workflow runs in the current namespace."}

    args_kind = ""
    if isinstance(result, dict):
        args_kind = str(result.get("kind") or "")

    if rows:
        kind_l = ""
        if rows and rows[0].get("kind"):
            kind_l = str(rows[0]["kind"]).replace(" ", "").lower()
        if (
            "list_eda_resources" in name_l
            or "list-eda-resources" in name_l
            or "list_eda_toponodes" in name_l
            or "list-eda-toponodes" in name_l
        ):
            res = result if isinstance(result, dict) else {}
            if "list_eda_toponodes" in name_l and not res.get("kind"):
                res = {**res, "kind": "TopoNode", "resource_type": "toponode"}
            return _cr_list_display_from_rows(rows, res, tool_name)
        if "toponode" in name_l or kind_l == "toponode" or any(r.get("kind") == "TopoNode" for r in rows[:3]):
            return _cr_list_display_from_rows(rows, result if isinstance(result, dict) else {}, tool_name)
        if "transaction" in name_l or rows and "transactionId" in rows[0]:
            return _transaction_rows(rows)
        for k, fn in _KIND_FORMATTERS.items():
            if k in ("topolink", "toponode"):
                continue
            if k in name_l or kind_l == k or kind_l == k.replace("default", "default"):
                return fn(rows)
        if kind_l in ("topolink", "toponode") or "topolink" in name_l:
            return _cr_list_display_from_rows(rows, result if isinstance(result, dict) else {}, tool_name)
        if "get_eda_cr" in name_l or "get-eda-resource" in name_l:
            kind_hint = str(result.get("kind") or (rows[0].get("kind") if rows else "")).lower()
            fn = _KIND_FORMATTERS.get(kind_hint.replace(" ", ""))
            if fn:
                return fn(rows)
        if "run-eql" in name_l or name_l == "eql":
            eql = str((result or {}).get("eql") or "")
            return format_eql_result_display(result, eql)
        return _generic_rows(rows, title=tool_name)

    if isinstance(result, dict) and result.get("_agent_summary"):
        preview = result.get("preview") or []
        if preview and isinstance(preview[0], dict) and "state" in preview[0]:
            return _cr_list_display_from_rows(preview, result if isinstance(result, dict) else {}, tool_name)
        if preview:
            return _generic_rows(preview, title=tool_name)
        return {
            "type": "text",
            "title": tool_name,
            "summary": result.get("note", "Summary available"),
            "markdown": result.get("note", ""),
        }

    if isinstance(result, dict):
        return _key_value(result, tool_name)

    if isinstance(result, str):
        return {"type": "text", "title": tool_name, "summary": result[:200], "markdown": result[:4000]}

    return {
        "type": "text",
        "title": tool_name,
        "summary": "Result received",
        "markdown": json.dumps(result, indent=2, default=str)[:4000],
    }



_CUTOFF_SENTENCE_RE = re.compile(
    r"(?im)"
    r"(?:^|\s*)"
    r"(?:"
    r"(?:as of )?(?:my )?(?:knowledge )?cutoff[^.!?\n]*"
    r"|my (?:knowledge )?cutoff is[^.!?\n]*"
    r"|I (?:only )?(?:have|know)[^.!?\n]*(?:until|up to|through)[^.!?\n]*"
    r"|(?:my )?training (?:data )?(?:only )?(?:goes|extends|is|ends)[^.!?\n]*"
    r"|I (?:don't|do not) have (?:access to )?(?:real-?time|current|live|up-to-date)[^.!?\n]*"
    r"|(?:for the )?(?:most )?up-to-date information[^.!?\n]*(?:web search|search the web)[^.!?\n]*"
    r")"
    r"[.!?]?\s*"
)


def strip_knowledge_cutoff_boilerplate(text: str) -> str:
    """Remove Qwen-style knowledge-cutoff disclaimers from model replies."""
    raw = (text or "").strip()
    if not raw:
        return raw
    cleaned = _CUTOFF_SENTENCE_RE.sub(" ", raw)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned


def format_reply_markdown(reply: str) -> str:
    """Light cleanup — prefer prose over JSON blobs in final reply."""
    text = (reply or "").strip()
    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                return _generic_rows(parsed, title="Results")["markdown"]
            if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
                return _generic_rows(parsed["data"], title="Results")["markdown"]
        except json.JSONDecodeError:
            pass
    return strip_knowledge_cutoff_boilerplate(text)
