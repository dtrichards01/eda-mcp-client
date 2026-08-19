"""WorkflowDefinition list formatting and lookup helpers."""
from __future__ import annotations

import re
from typing import Any

# Human titles from EDA Workflow Definition List UI (kind -> title).
KIND_TITLES: dict[str, str] = {
    "NetworkTopology": "Network Topology",
    "Locator": "Locator",
    "InstallSrlFrontpanel": "Install SR Linux Frontpanel Plugin",
    "EdgePing": "Edge Ping",
    "SystemPing": "System Ping",
    "RouteTrace": "Route Trace",
    "RouteLookup": "Route Lookup",
    "AttachmentLookup": "Attachment Lookup",
    "Quickstart": "3-stage EVPN/VXLAN NVD quickstart wizard",
    "CheckDefaultBgpPeers": "Check BGP",
    "DeployImage": "Deploy Image",
    "TechSupport": "Tech Support",
    "Ping": "Ping",
    "ApplyTopology": "Apply Topology",
    "ApplyAllocation": "Apply Allocation",
    "CheckInterfaces": "Check Interfaces",
    "IslPing": "ISL Ping",
    "SetupEnv": "Push Environment",
    "CliPlugin": "Push CLI Plugin",
    "PlatformBackup": "Platform Backups",
    "Workflow": "Workflow",
    "RotateCertificate": "Rotate Certificates",
    "AppInstaller": "App Installer",
    "AnalyzeAlarm": "Analyze Alarms",
}


def _meta_name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "")


def _flow(row: dict[str, Any]) -> dict[str, Any]:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    flow = spec.get("flowDefinitionResource")
    return flow if isinstance(flow, dict) else {}


def workflow_definition_title(row: dict[str, Any]) -> str:
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    for key in ("title", "description", "displayName"):
        if spec.get(key):
            return str(spec[key])
    kind = str(_flow(row).get("kind") or "")
    return KIND_TITLES.get(kind, kind or _meta_name(row))


def workflow_definition_row(row: dict[str, Any]) -> list[str]:
    """One table row matching EDA Workflow Definition List columns."""
    if not isinstance(row, dict):
        return []
    flow = _flow(row)
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    namespaced = spec.get("namespaced")
    ns_label = "True" if namespaced else "False" if namespaced is not None else "—"
    return [
        str(flow.get("group") or "—"),
        str(flow.get("version") or "—"),
        str(flow.get("kind") or "—"),
        ns_label,
        workflow_definition_title(row),
        _meta_name(row),
    ]


WORKFLOW_DEFINITION_HEADERS = [
    "Group",
    "Version",
    "Kind",
    "Namespaced",
    "Title",
    "Run name",
]


def format_workflow_definition_list_display(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _markdown_table

    table_rows = [workflow_definition_row(r) for r in rows if isinstance(r, dict)]
    table_rows.sort(key=lambda r: (r[0], r[2]))
    md = _markdown_table(WORKFLOW_DEFINITION_HEADERS, table_rows)
    md += (
        "\n\n**Start:** `start workflow <run-name> name=<instance> namespace=<ns>` "
        "— e.g. `run workflow oam-ping-gvk name=ping1 namespace=eda`"
    )
    return {
        "type": "table",
        "title": "Workflow Definitions",
        "headers": WORKFLOW_DEFINITION_HEADERS,
        "rows": table_rows,
        "summary": f"{len(table_rows)} workflow definition(s)",
        "markdown": md,
    }


def index_workflow_definitions(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map lowercase keys (run name, kind, slug) -> WorkflowDefinition row."""
    index: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = _meta_name(row)
        if name:
            index[name.lower()] = row
        flow = _flow(row)
        kind = str(flow.get("kind") or "")
        if kind:
            index[kind.lower()] = row
            title = KIND_TITLES.get(kind, "")
            if title:
                index[re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")] = row
        # slug from name: oam-ping-gvk -> ping
        parts = name.split("-")
        if len(parts) >= 2:
            index[parts[-2].lower()] = row
    return index


def resolve_workflow_definition_name(name: str, rows: list[dict[str, Any]]) -> str | None:
    """Resolve user input to WorkflowDefinition metadata.name."""
    key = (name or "").strip().lower()
    if not key:
        return None
    index = index_workflow_definitions(rows)
    if key in index:
        return _meta_name(index[key])
    norm_key = re.sub(r"[^a-z0-9]+", "", key)
    if norm_key and norm_key in index:
        return _meta_name(index[norm_key])
    # Prefer longer index keys when user input extends the key (never match slug
    # "ping" inside "islping" via k in key).
    best: tuple[int, str] | None = None
    for k, row in index.items():
        if len(k) < 3:
            continue
        if key.startswith(k):
            cand = (len(k), _meta_name(row))
            if not best or cand[0] > best[0]:
                best = cand
    return best[1] if best else None
