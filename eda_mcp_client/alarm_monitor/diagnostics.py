"""Diagnostic workflow catalog and name resolution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from eda_mcp_client.web.workflow_definitions import resolve_workflow_definition_name


@dataclass(frozen=True)
class DiagnosticWorkflow:
    key: str
    kind: str
    title: str
    aliases: tuple[str, ...] = ()
    required_inputs: tuple[str, ...] = ()
    optional_inputs: tuple[str, ...] = ()
    description: str = ""


DIAGNOSTIC_WORKFLOWS: dict[str, DiagnosticWorkflow] = {
    "edgeping": DiagnosticWorkflow(
        key="edgeping", kind="EdgePing", title="Edge Ping",
        aliases=("edge-ping", "edge_ping"),
        required_inputs=("namespace", "pingType"),
        optional_inputs=("destination", "interfaceResource", "virtualNetwork", "vlanId", "name"),
        description="Ping from edge toward a remote target.",
    ),
    "systemping": DiagnosticWorkflow(
        key="systemping", kind="SystemPing", title="System Ping",
        aliases=("system-ping", "system_ping"),
        required_inputs=("namespace",),
        optional_inputs=("nodes", "nodeSelectors", "addressFamily", "count", "timeoutSeconds", "name"),
        description="System-level reachability ping on a node.",
    ),
    "routetrace": DiagnosticWorkflow(
        key="routetrace", kind="RouteTrace", title="Route Trace",
        aliases=("route-trace", "route_trace"),
        required_inputs=("namespace", "address", "networkInstance", "nodes"),
        optional_inputs=("nodeSelectors", "name"),
        description="Trace route to a destination prefix.",
    ),
    "routelookup": DiagnosticWorkflow(
        key="routelookup", kind="RouteLookup", title="Route Lookup",
        aliases=("route-lookup", "route_lookup"),
        required_inputs=("namespace", "address"),
        optional_inputs=("nodes", "nodeSelectors", "resolve", "name"),
        description="Lookup route for a prefix on a node.",
    ),
    "attachmentlookup": DiagnosticWorkflow(
        key="attachmentlookup", kind="AttachmentLookup", title="Attachment Lookup",
        aliases=("attachment-lookup", "attachment_lookup"),
        required_inputs=("namespace", "address"),
        optional_inputs=("nodes", "nodeSelectors", "name"),
        description="Lookup service attachment state.",
    ),
    "checkdefaultbgppeers": DiagnosticWorkflow(
        key="checkdefaultbgppeers", kind="CheckDefaultBgpPeers", title="Check BGP",
        aliases=("check-bgp", "checkbgp", "check_default_bgp_peers"),
        required_inputs=("namespace",),
        optional_inputs=("nodes", "nodeSelectors", "name"),
        description="Validate default BGP peer health.",
    ),
    "techsupport": DiagnosticWorkflow(
        key="techsupport", kind="TechSupport", title="Tech Support",
        aliases=("tech-support", "tech_support"),
        required_inputs=("namespace", "node"), optional_inputs=("name",),
        description="Collect tech-support bundle from a node.",
    ),
    "ping": DiagnosticWorkflow(
        key="ping", kind="Ping", title="Ping",
        aliases=("oam-ping",),
        required_inputs=("namespace", "targetAddress"),
        optional_inputs=("nodes", "nodeSelectors", "networkInstance", "count", "timeoutSeconds", "name"),
        description="OAM ping workflow.",
    ),
    "checkinterfaces": DiagnosticWorkflow(
        key="checkinterfaces", kind="CheckInterfaces", title="Check Interfaces",
        aliases=("check-interfaces", "check_interfaces"),
        required_inputs=("namespace",),
        optional_inputs=("interfaceSelector", "nodeSelectors", "nodes", "name"),
        description="Check interface operational state.",
    ),
    "islping": DiagnosticWorkflow(
        key="islping", kind="IslPing", title="ISL Ping",
        aliases=("isl-ping", "isl_ping"),
        required_inputs=("namespace",),
        optional_inputs=("islSelectors", "isls", "fabric", "addressFamily", "count", "timeoutSeconds", "name"),
        description="Ping across inter-switch links in a fabric.",
    ),
}


def _normalize_key(name: str) -> str:
    return (name or "").strip().lower().replace("-", "").replace("_", "")


def list_diagnostic_workflows() -> list[dict[str, Any]]:
    return [
        {
            "key": wf.key,
            "kind": wf.kind,
            "title": wf.title,
            "aliases": list(wf.aliases),
            "required_inputs": list(wf.required_inputs),
            "optional_inputs": list(wf.optional_inputs),
            "description": wf.description,
        }
        for wf in DIAGNOSTIC_WORKFLOWS.values()
    ]


def resolve_diagnostic_key(name: str) -> str | None:
    key = _normalize_key(name)
    if not key:
        return None
    matches: list[str] = []
    for wf in DIAGNOSTIC_WORKFLOWS.values():
        candidates = {wf.key, wf.kind.lower(), *wf.aliases}
        norm = {_normalize_key(c) for c in candidates}
        if key in norm:
            matches.append(wf.key)
    if matches:
        return sorted(matches, key=lambda k: len(k), reverse=True)[0]
    return None


def get_diagnostic_workflow(name: str) -> DiagnosticWorkflow | None:
    resolved = resolve_diagnostic_key(name)
    return DIAGNOSTIC_WORKFLOWS.get(resolved) if resolved else None


def resolve_diagnostic_definition_name(
    workflow_key: str,
    definition_rows: list[dict[str, Any]],
) -> str | None:
    wf = get_diagnostic_workflow(workflow_key)
    if not wf:
        return resolve_workflow_definition_name(workflow_key, definition_rows)
    want_kind = wf.kind.lower()
    for row in definition_rows:
        if not isinstance(row, dict):
            continue
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        flow = spec.get("flowDefinitionResource") if isinstance(spec.get("flowDefinitionResource"), dict) else {}
        kind = str(flow.get("kind") or "").lower()
        if kind == want_kind:
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            name = str(row.get("name") or meta.get("name") or "").strip()
            if name:
                return name
    for candidate in (wf.kind, wf.key, *wf.aliases):
        resolved = resolve_workflow_definition_name(candidate, definition_rows)
        if resolved:
            return resolved
    return None


def validate_workflow_args(workflow_key: str, args: dict[str, Any]) -> list[str]:
    from eda_mcp_client.web.workflow_form_builder import normalize_workflow_input_args

    resolved = resolve_diagnostic_key(workflow_key) or workflow_key
    wf = DIAGNOSTIC_WORKFLOWS.get(resolved)
    if not wf:
        return []
    norm = normalize_workflow_input_args(resolved, dict(args or {}))
    missing = [field for field in wf.required_inputs if not str(norm.get(field) or args.get(field) or "").strip()]
    if resolved == "islping":
        scoped = bool(
            str(norm.get("fabric") or args.get("fabric") or "").strip()
            or norm.get("isls")
            or norm.get("islSelectors")
            or args.get("isls")
            or args.get("islSelectors")
            or args.get("interSwitchLinks")
        )
        if not scoped:
            missing.append("islSelectors|isls|fabric")
    return missing
