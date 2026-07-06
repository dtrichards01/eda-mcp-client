"""Kind-specific CR detail enrichment via correlated MCP/EQL queries."""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from eda_mcp_client.web.cr_catalog import resolve_cr
from eda_mcp_client.web.eql_filters import QueryFilters, allocation_key_for_name, build_view_eql
from eda_mcp_client.web.eql_views import VIEWS_BY_KEY

CallTool = Callable[[str, dict[str, Any]], Awaitable[Any]]


def _rows_from_result(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    data = result.get("structuredContent") or result
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return [r for r in data["data"] if isinstance(r, dict)]
    if isinstance(data, dict) and data.get("kind"):
        return [data]
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(block.get("text") or "")
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
                return [r for r in parsed["data"] if isinstance(r, dict)]
            if isinstance(parsed, dict) and parsed.get("kind"):
                return [parsed]
    return []


def _single_cr(result: Any) -> dict[str, Any] | None:
    rows = _rows_from_result(result)
    if len(rows) == 1:
        return rows[0]
    if isinstance(result, dict):
        data = result.get("structuredContent") or result
        if isinstance(data, dict) and data.get("kind"):
            return data
    return rows[0] if rows else None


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


def _pool_names_from_spec(spec: dict[str, Any]) -> set[str]:
    pools: set[str] = set()
    for key in ("eviPool", "vniPool", "asnPool", "tunnelIndexPool"):
        val = spec.get(key)
        if isinstance(val, str) and val:
            pools.add(val)
    encap = spec.get("encapOptions") or {}
    vxlan = encap.get("vxlan") if isinstance(encap, dict) else {}
    if isinstance(vxlan, dict):
        for key in ("vniPool", "tunnelIndexPool"):
            val = vxlan.get(key)
            if isinstance(val, str) and val:
                pools.add(val)
    return pools


def _refs_from_vnet_spec(spec: dict[str, Any]) -> tuple[list[str], list[str], set[str]]:
    bd_names: list[str] = []
    router_names: list[str] = []
    pools: set[str] = set()
    for item in spec.get("bridgeDomains") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if name:
            bd_names.append(str(name))
        inner = item.get("spec") if isinstance(item.get("spec"), dict) else item
        if isinstance(inner, dict):
            pools |= _pool_names_from_spec(inner)
    for item in spec.get("routers") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if name:
            router_names.append(str(name))
        inner = item.get("spec") if isinstance(item.get("spec"), dict) else item
        if isinstance(inner, dict):
            pools |= _pool_names_from_spec(inner)
    return bd_names, router_names, pools


async def _get_cr(call_tool: CallTool, resource_type: str, name: str) -> dict[str, Any] | None:
    cr = resolve_cr(resource_type)
    if not cr:
        return None
    result = await call_tool("get-eda-resource", cr.list_args(name))
    return _single_cr(result)


async def _eql_rows(call_tool: CallTool, eql: str) -> list[dict[str, Any]]:
    result = await call_tool("eql", {"eql": eql})
    return _rows_from_result(result)


async def enrich_virtualnetwork(cr: dict[str, Any], call_tool: CallTool) -> dict[str, Any]:
    spec = cr.get("spec") or {}
    bd_names, router_names, pools = _refs_from_vnet_spec(spec)
    vni_rows: list[list[str]] = []
    evi_rows: list[list[str]] = []
    alloc_rows: list[list[str]] = []
    pool_rows: list[list[str]] = []

    for bd in bd_names:
        bd_cr = await _get_cr(call_tool, "bridgedomain", bd)
        if bd_cr:
            st = bd_cr.get("status") or {}
            vni = st.get("vni")
            if vni is not None:
                vni_rows.append(["BridgeDomain", bd, _cell(vni)])
        bd_st = await _get_cr(call_tool, "bridgedomainstate", bd)
        if bd_st:
            sp = bd_st.get("spec") or {}
            evi = sp.get("evi")
            vni = sp.get("vni")
            if evi is not None:
                evi_rows.append(["BridgeDomainState", bd, _cell(evi)])
            if vni is not None and not any(r[1] == bd for r in vni_rows):
                vni_rows.append(["BridgeDomainState", bd, _cell(vni)])
        alloc_eql = build_view_eql(VIEWS_BY_KEY["allocations"], QueryFilters(name=allocation_key_for_name(bd)))
        for row in await _eql_rows(call_tool, alloc_eql):
            alloc_rows.append([
                _cell(row.get("key")),
                _cell(row.get("allocation")),
                _cell(row.get(".namespace.allocations.v1.template.name")),
                _cell(row.get(".namespace.allocations.type")),
            ])

    for rtr in router_names:
        r_cr = await _get_cr(call_tool, "router", rtr)
        if r_cr:
            st = r_cr.get("status") or {}
            vni = st.get("vni")
            if vni is not None:
                vni_rows.append(["Router", rtr, _cell(vni)])
        r_st = await _get_cr(call_tool, "routerstate", rtr)
        if r_st:
            sp = r_st.get("spec") or {}
            evi = sp.get("evi")
            vni = sp.get("vni")
            if evi is not None:
                evi_rows.append(["RouterState", rtr, _cell(evi)])
            if vni is not None and not any(r[1] == rtr and r[0].startswith("Router") for r in vni_rows):
                vni_rows.append(["RouterState", rtr, _cell(vni)])
        alloc_eql = build_view_eql(VIEWS_BY_KEY["allocations"], QueryFilters(name=allocation_key_for_name(rtr)))
        for row in await _eql_rows(call_tool, alloc_eql):
            alloc_rows.append([
                _cell(row.get("key")),
                _cell(row.get("allocation")),
                _cell(row.get(".namespace.allocations.v1.template.name")),
                _cell(row.get(".namespace.allocations.type")),
            ])

    for pool in sorted(pools):
        pool_rows.append([pool, "referenced in VNet spec"])

    sections: dict[str, str] = {}
    if vni_rows:
        sections["vni"] = _markdown_table(["Source", "Name", "VNI"], vni_rows)
    if evi_rows:
        sections["evi"] = _markdown_table(["Source", "Name", "EVI"], evi_rows)
    if pool_rows:
        sections["pools"] = _markdown_table(["Pool", "Note"], pool_rows)
    if alloc_rows:
        # de-dupe allocation rows
        seen: set[tuple[str, ...]] = set()
        unique: list[list[str]] = []
        for row in alloc_rows:
            key = tuple(row)
            if key not in seen:
                seen.add(key)
                unique.append(row)
        sections["allocations"] = _markdown_table(["Key", "Value", "Pool", "Type"], unique)
    return sections


async def enrich_cr_detail(
    cr: dict[str, Any],
    kind: str | None,
    name: str | None,
    call_tool: CallTool,
) -> dict[str, str]:
    """Return extra markdown sections keyed by section id (vni, evi, pools, allocations)."""
    kind_norm = (kind or cr.get("kind") or "").replace(" ", "").lower()
    if kind_norm == "virtualnetwork":
        return await enrich_virtualnetwork(cr, call_tool)
    return {}


def append_enrichment_sections(markdown: str, sections: dict[str, str]) -> str:
    if not sections:
        return markdown
    titles = {
        "vni": "Related VNI",
        "evi": "Related EVI",
        "pools": "Pools",
        "allocations": "Allocations",
    }
    lines = [markdown.rstrip(), ""]
    for key in ("vni", "evi", "pools", "allocations"):
        body = sections.get(key)
        if not body:
            continue
        lines.append(f"## {titles[key]}")
        lines.append(body)
        lines.append("")
    return "\n".join(lines).strip()
