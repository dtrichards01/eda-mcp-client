"""Build cr_catalog.py from resources-counts + list-custom-resource-names."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import sys

ROOT = Path.home() / "Projects/eda-mcp-client"
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from eda_mcp_client.client import EdaMcpClient

# Hand-tuned aliases for common queries (merged over auto-generated)
MANUAL_ALIASES: dict[str, tuple[str, ...]] = {
    "toponode": ("toponode", "topo node", "topo-node", "toponodes", "node", "nodes", "network element"),
    "interface": ("interface", "interfaces"),
    "topolink": ("topolink", "topo link", "topo-link", "topolinks", "topo links"),
    "fabric": ("fabric", "fabrics"),
    "isl": ("isl", "isls", "interswitch link", "interswitch links", "inter-switch link", "inter switch link"),
    "router": ("router", "routers", "service router", "service", "services"),
    "virtualnetwork": (
        "virtual network", "virtual networks", "virtualnetwork", "vn",
        "overlay", "overlay network", "overlay routing", "overlay route",
    ),
    "bridgedomain": ("bridge domain", "bridge domains", "bridgedomain", "l2 domain", "l2 service"),
    "vlan": ("vlan", "vlans"),
    "defaultrouter": ("default router", "default routers", "defaultrouter"),
    "defaultinterface": ("default interface", "default interfaces", "defaultinterface", "default intf"),
    "policy": ("routing policy", "routing policies", "route policy", "policy", "policies"),
    "namespace": ("namespace", "namespaces"),
    "alarm": ("alarm", "alarms"),
    "breakout": ("breakout", "breakouts", "breakout interface", "breakout interfaces"),
    "topobreakout": ("topo breakout", "topo breakouts", "topobreakout", "topobreakouts"),
    "defaultbgpgroup": ("default bgp group", "default bgp groups", "bgp group", "bgp groups", "defaultbgpgroup"),
    "defaultbgppeer": ("default bgp peer", "default bgp peers", "bgp peer", "bgp peers", "defaultbgppeer"),
    "defaultbgpgroupdeployment": (
        "default bgp group deployment", "default bgp group deployments",
        "bgp group deployment", "bgp group deployments",
    ),
    "defaultospfarea": ("default ospf area", "default ospf areas", "ospf area", "ospf areas", "defaultospfarea"),
    "defaultospfareadeployment": (
        "default ospf area deployment", "default ospf area deployments",
        "ospf area deployment", "ospf area deployments",
    ),
    "defaultospfinstance": (
        "default ospf instance", "default ospf instances", "ospf instance", "ospf instances", "defaultospfinstance",
    ),
    "defaultospfinstancedeployment": (
        "default ospf instance deployment", "default ospf instance deployments",
        "ospf instance deployment", "ospf instance deployments",
    ),
    "defaultospfinterface": (
        "default ospf interface", "default ospf interfaces", "ospf interface", "ospf interfaces", "defaultospfinterface",
    ),
    "defaultroutereflector": (
        "default route reflector", "default route reflectors", "route reflector", "route reflectors",
    ),
    "defaultroutereflectorclient": (
        "default route reflector client", "default route reflector clients",
        "route reflector client", "route reflector clients",
    ),
    "defaultldpinterface": ("default ldp interface", "ldp interface", "ldp interfaces", "mpls interface", "mpls interfaces", "mpls ldp interface", "defaultldpinterface"),
    "defaultstaticroute": ("default static route", "default static routes", "static route", "static routes"),
    "workflowdefinition": ("workflow definition", "workflow definitions", "workflowdefinition"),
    "workflow": ("workflow instance", "workflow instances", "workflow cr"),
}

# Skip operational-only duplicates when a config CR exists with same base name
SKIP_STATE_IF_CONFIG: bool = False

# Skip internal/low-value types
SKIP_KINDS: set[str] = set()
SKIP_GROUP_PREFIXES: tuple[str, ...] = ()


def mcp_group(api_group: str) -> str:
    return (api_group or "").replace(".", "_")


def mcp_kind(kind: str) -> str:
    return (kind or "").lower()


def catalog_key(kind: str) -> str:
    return mcp_kind(kind)


def humanize_kind(kind: str) -> str:
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", kind)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return s.lower().strip()


def auto_aliases(kind: str, key: str) -> tuple[str, ...]:
    human = humanize_kind(kind)
    items = {key, human, f"{human}s", kind.lower()}
    return tuple(sorted(a for a in items if a and len(a) >= 3))


def extract_schema_gvk(schema_row: dict[str, Any]) -> tuple[str, str, str] | None:
    spec = schema_row.get("spec") or {}
    group = spec.get("group") or ""
    names = spec.get("names") or {}
    kind = names.get("kind") or ""
    versions = spec.get("versions") or []
    version = versions[0].get("name", "v1") if versions else "v1"
    if group and kind:
        return group, version, kind
    return None


async def discover() -> list[dict[str, Any]]:
    client = EdaMcpClient()
    catalog: dict[str, dict[str, Any]] = {}

    async with client.connect():
        counts_r = await client.call_tool("resources-counts", {})
        for row in (counts_r.structuredContent or {}).get("data", []):
            group = row.get("group") or ""
            version = row.get("version") or "v1"
            kind = row.get("kind") or ""
            if not group or not kind:
                continue
            key = catalog_key(kind)
            if key in SKIP_KINDS:
                continue
            if any(group.startswith(p) for p in SKIP_GROUP_PREFIXES):
                continue
            entry = catalog.setdefault(key, {
                "key": key,
                "label": kind,
                "group": mcp_group(group),
                "version": version,
                "kind": mcp_kind(kind),
                "count": 0,
            })
            entry["count"] += int(row.get("count") or 0)

        names_r = await client.call_tool("list-custom-resource-names", {})
        known_gvk = {(e["group"], e["version"], e["kind"]) for e in catalog.values()}
        missing = []
        for row in (names_r.structuredContent or {}).get("data", []):
            name = row.get("name") or ""
            if name:
                missing.append(name)

        # Fetch schema for types not in counts (0-instance CRs)
        for cr_name in missing:
            schema_r = await client.call_tool("get-custom-resource-schema", {"name": cr_name})
            data = (schema_r.structuredContent or {}).get("data", [])
            if not data:
                continue
            gvk = extract_schema_gvk(data[0])
            if not gvk:
                continue
            group, version, kind = gvk
            key = catalog_key(kind)
            mg, mk = mcp_group(group), mcp_kind(kind)
            if (mg, version, mk) in known_gvk or key in catalog:
                continue
            if key in SKIP_KINDS:
                continue
            catalog[key] = {
                "key": key,
                "label": kind,
                "group": mg,
                "version": version,
                "kind": mk,
                "count": 0,
            }

    items = list(catalog.values())
    items.sort(key=lambda x: (-x["count"], x["key"]))
    return items


def render_catalog_py(items: list[dict[str, Any]]) -> str:
    lines = [
        '"""EDA Custom Resource catalog: GVK mappings and natural-language matching.',
        "",
        "Auto-populated from resources-counts + list-custom-resource-names.",
        '"""',
        "from __future__ import annotations",
        "",
        "import re",
        "from dataclasses import dataclass",
        "",
        "",
        "@dataclass(frozen=True)",
        "class CRDefinition:",
        "    key: str",
        "    label: str",
        "    group: str",
        "    version: str",
        "    kind: str",
        "    aliases: tuple[str, ...]",
        '    list_verbs: tuple[str, ...] = ("list", "show", "all", "table", "every", "display", "get")',
        "",
        "    def list_args(self, name: str = \"all\") -> dict[str, str]:",
        "        return {",
        '            "group": self.group,',
        '            "version": self.version,',
        '            "kind": self.kind,',
        '            "name": name,',
        "        }",
        "",
        "    def eql_all(self) -> str:",
        '        return f".namespace.resources.cr.{self.group}.{self.version}.{self.kind}"',
        "",
        "",
        "CR_CATALOG: tuple[CRDefinition, ...] = (",
    ]

    for item in items:
        key = item["key"]
        aliases = MANUAL_ALIASES.get(key) or auto_aliases(item["label"], key)
        alias_str = ", ".join(repr(a) for a in aliases)
        lines.append("    CRDefinition(")
        lines.append(f'        key="{key}",')
        lines.append(f'        label="{item["label"]}",')
        lines.append(f'        group="{item["group"]}",')
        lines.append(f'        version="{item["version"]}",')
        lines.append(f'        kind="{item["kind"]}",')
        lines.append(f"        aliases=({alias_str}),")
        lines.append("    ),")

    lines.extend([
        ")",
        "",
        "CR_BY_KEY: dict[str, CRDefinition] = {c.key: c for c in CR_CATALOG}",
        "",
        "",
        "def catalog_keys() -> list[str]:",
        "    return [c.key for c in CR_CATALOG]",
        "",
        "",
        "def resolve_cr(resource_type: str | None) -> CRDefinition | None:",
        "    if not resource_type:",
        "        return None",
        "    q = resource_type.strip().lower().replace(\"-\", \" \").replace(\"_\", \" \")",
        "    if q in CR_BY_KEY:",
        "        return CR_BY_KEY[q]",
        "    for cr in CR_CATALOG:",
        "        if q == cr.key or q == cr.label.lower():",
        "            return cr",
        "        for alias in cr.aliases:",
        "            if q == alias or q == alias.replace(\"-\", \" \"):",
        "                return cr",
        "    matches: list[tuple[int, CRDefinition]] = []",
        "    for cr in CR_CATALOG:",
        "        for alias in cr.aliases:",
        "            a = alias.lower()",
        "            if a in q or q in a:",
        "                matches.append((len(a), cr))",
        "    if matches:",
        "        matches.sort(key=lambda x: -x[0])",
        "        return matches[0][1]",
        "    return None",
        "",
        "",
        "_LIST_RE = re.compile(",
        '    r"\\b(list|show|display|get|fetch|all|every)\\b",',
        "    re.I,",
        ")",
        "",
        "",
        "def _is_list_query(query: str) -> bool:",
        "    q = query.lower()",
        "    if _LIST_RE.search(q):",
        "        return True",
        "    return \"table\" in q or \"in a table\" in q",
        "",
        "",
        "def match_cr_from_query(query: str) -> CRDefinition | None:",
        '    """Pick the best CR type for a natural-language list/show query."""',
        "    if not query or not _is_list_query(query):",
        "        return None",
        "    q = query.lower()",
        "    best: tuple[int, CRDefinition] | None = None",
        "    for cr in CR_CATALOG:",
        "        for alias in cr.aliases:",
        "            a = alias.lower()",
        "            if a not in q:",
        "                continue",
        "            if a in (\"node\", \"nodes\") and any(",
        '                x in q for x in ("default", "interface", "topolink", "topo link")',
        "            ):",
        "                continue",
        '            if a == "service" and "router" not in q:',
        "                continue",
        '            if a in ("interface", "interfaces") and any(',
        '                x in q for x in ("breakout", "default", "ospf", "bgp", "system", "irb", "edge")',
        "            ):",
        "                continue",
        '            if a in ("router", "routers") and any(x in q for x in ("default", "bgp", "ospf")):',
        "                continue",
        "            if a.endswith(\" state\") and not any(x in q for x in (\"state\", \"status\")):",
        "                continue",
        "            score = len(a)",
        "            if best is None or score > best[0]:",
        "                best = (score, cr)",
        "    return best[1] if best else None",
        "",
        "",
        "def routing_guide_rows() -> list[str]:",
        "    lines = []",
        "    for cr in CR_CATALOG:",
        "        lines.append(",
        '            f"| {cr.label}s / {cr.aliases[0]} | **list_eda_resources** | resource_type=\\"{cr.key}\\" |"',
        "        )",
        "    return lines",
        "",
    ])
    return "\n".join(lines) + "\n"


async def main() -> None:
    items = await discover()
    out = ROOT / "eda_mcp_client/web/cr_catalog.py"
    out.write_text(render_catalog_py(items), encoding="utf-8")
    with_count = sum(1 for i in items if i["count"] > 0)
    print(f"wrote {len(items)} catalog entries ({with_count} with instances) -> {out}")


if __name__ == "__main__":
    asyncio.run(main())
