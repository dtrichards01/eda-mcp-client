"""Namespace-scoped dropdown options for workflow / prompt forms."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.web.eql_namespace import scope_eql_to_namespace
from eda_mcp_client.web.tool_results import rows_from_tool_result


def _row_name(row: dict[str, Any]) -> str:
    return str(
        row.get("name")
        or (row.get("metadata") or {}).get("name")
        or ""
    ).strip()


def _row_namespace(row: dict[str, Any]) -> str:
    return str(
        row.get(".namespace.name")
        or (row.get("metadata") or {}).get("namespace")
        or ""
    ).strip()


def _nested_spec(row: dict[str, Any]) -> dict[str, Any]:
    spec = row.get("spec")
    return spec if isinstance(spec, dict) else {}


def _node_os(row: dict[str, Any]) -> str:
    spec = _nested_spec(row)
    return str(
        row.get("spec.operatingSystem")
        or row.get("operatingSystem")
        or row.get("os")
        or spec.get("operatingSystem")
        or ""
    ).strip()


def parse_node_options(rows: list[Any]) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        nname = _row_name(row)
        if not nname or nname in seen:
            continue
        seen.add(nname)
        os_val = _node_os(row)
        label = f"{nname} ({os_val})" if os_val else nname
        options.append({"value": nname, "label": label})
    options.sort(key=lambda o: o["value"])
    return options


def parse_name_options(rows: list[Any]) -> list[dict[str, str]]:
    options: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        name = _row_name(row)
        if name and name not in seen:
            seen.add(name)
            options.append({"value": name, "label": name})
    options.sort(key=lambda o: o["value"])
    return options


async def fetch_namespace_names(execute_tool, client: Any) -> list[str]:
    ns_result = await execute_tool(
        client,
        "eql",
        {"eql": ".namespace.resources.cr.core_eda_nokia_com.v1.namespace fields [name]"},
    )
    names: list[str] = []
    seen: set[str] = set()
    for row in rows_from_tool_result(ns_result if isinstance(ns_result, dict) else {}):
        name = _row_name(row)
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    names.sort()
    return names


async def fetch_node_options(
    execute_tool,
    client: Any,
    namespace: str = "eda",
) -> list[dict[str, str]]:
    eql = (
        ".namespace.resources.cr.core_eda_nokia_com.v1.toponode "
        "fields [name, spec.operatingSystem]"
    )
    eql = scope_eql_to_namespace(eql, namespace or None)
    node_result = await execute_tool(client, "run_eda_eql", {"eql": eql})
    rows: list[Any] = []
    if isinstance(node_result, dict):
        sc = node_result.get("structuredContent") or node_result
        if isinstance(sc, dict) and isinstance(sc.get("data"), list):
            rows = sc["data"]
    return parse_node_options(rows)


async def fetch_fabric_options(
    execute_tool,
    client: Any,
    namespace: str = "eda",
) -> list[dict[str, str]]:
    eql = ".namespace.resources.cr.fabrics_eda_nokia_com.v1.fabric fields [name]"
    eql = scope_eql_to_namespace(eql, namespace or None)
    fab_result = await execute_tool(client, "run_eda_eql", {"eql": eql})
    rows: list[Any] = []
    if isinstance(fab_result, dict):
        sc = fab_result.get("structuredContent") or fab_result
        if isinstance(sc, dict) and isinstance(sc.get("data"), list):
            rows = sc["data"]
    return parse_name_options(rows)


async def fetch_virtualnetwork_options(
    execute_tool,
    client: Any,
    namespace: str = "eda",
) -> list[dict[str, str]]:
    eql = ".namespace.resources.cr.services_eda_nokia_com.v2.virtualnetwork fields [name]"
    eql = scope_eql_to_namespace(eql, namespace or None)
    vn_result = await execute_tool(client, "run_eda_eql", {"eql": eql})
    rows: list[Any] = []
    if isinstance(vn_result, dict):
        sc = vn_result.get("structuredContent") or vn_result
        if isinstance(sc, dict) and isinstance(sc.get("data"), list):
            rows = sc["data"]
    return parse_name_options(rows)


async def fetch_isl_options(
    execute_tool,
    client: Any,
    namespace: str = "eda",
) -> list[dict[str, str]]:
    isl_result = await execute_tool(
        client,
        "list_eda_resources",
        {"resource_type": "isl", "namespace": namespace},
    )
    rows = rows_from_tool_result(isl_result if isinstance(isl_result, dict) else {})
    return parse_name_options(rows)


def suggest_namespace(names: list[str], preferred: str = "") -> str:
    """Pick a sensible default namespace for workflow forms."""
    pref = (preferred or "").strip()
    if pref and pref in names:
        return pref
    for candidate in names:
        if candidate.startswith("clab-"):
            return candidate
    for candidate in names:
        if candidate not in ("eda-system",):
            return candidate
    return names[0] if names else pref or "eda"
