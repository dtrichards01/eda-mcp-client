"""Build Prompts-tab form fields from MCP prompt args + workflow input CR schemas."""
from __future__ import annotations

from typing import Any

from eda_mcp_client.alarm_monitor.diagnostics import DIAGNOSTIC_WORKFLOWS
from eda_mcp_client.web.workflow_definitions import (
    _flow,
    _meta_name,
    resolve_workflow_definition_name,
)

ADDRESS_FAMILY_OPTIONS = [
    {"value": "IPv4", "label": "IPv4"},
    {"value": "IPv6", "label": "IPv6"},
    {"value": "DualStack", "label": "Dual stack"},
]

_ADDRESS_FAMILY_ALIASES = {"1": "IPv4", "2": "IPv6", "3": "DualStack", "ipv4": "IPv4", "ipv6": "IPv6", "dualstack": "DualStack"}

_COMMON_META_FIELDS: list[dict[str, Any]] = [
    {
        "name": "name",
        "path": "metadata.name",
        "title": "Name",
        "widget": "text",
        "required": False,
        "default": "",
        "description": "Optional — auto-generated on EDA if omitted",
    },
    {
        "name": "namespace",
        "path": "metadata.namespace",
        "title": "Namespace",
        "widget": "namespace",
        "required": True,
        "default": "eda",
    },
    {
        "name": "labels",
        "path": "metadata.labels",
        "title": "Labels",
        "widget": "labels",
        "required": False,
        "default": "",
        "description": "Optional key=value pairs, comma-separated",
    },
    {
        "name": "annotations",
        "path": "metadata.annotations",
        "title": "Annotations",
        "widget": "labels",
        "required": False,
        "default": "",
        "description": "Optional key=value pairs, comma-separated",
    },
]

_DIAGNOSTIC_EXTRA_FIELDS: dict[str, list[dict[str, Any]]] = {
    "islping": [
        {
            "name": "addressFamily",
            "path": "spec.addressFamily",
            "title": "Address family",
            "widget": "select",
            "required": False,
            "default": "DualStack",
            "options": ADDRESS_FAMILY_OPTIONS,
        },
        {
            "name": "count",
            "path": "spec.count",
            "title": "Count",
            "widget": "number",
            "required": False,
            "default": "1",
        },
        {
            "name": "isls",
            "path": "spec.isls",
            "title": "Inter-switch links",
            "widget": "isl",
            "required": False,
            "default": "",
            "description": "Select ISL(s) from cluster, or leave empty for all ISLs in fabric",
        },
        {
            "name": "timeoutSeconds",
            "path": "spec.timeoutSeconds",
            "title": "Timeout (seconds)",
            "widget": "number",
            "required": False,
            "default": "5",
        },
        {
            "name": "fabric",
            "path": "spec.fabric",
            "title": "Fabric",
            "widget": "fabric",
            "required": False,
            "default": "",
            "description": "Optional — scopes ISLs via islSelectors (fabric = name)",
        },
        {
            "name": "islSelectors",
            "path": "spec.islSelectors",
            "title": "ISL selectors",
            "widget": "text",
            "required": False,
            "default": "",
            "description": "Label expressions, comma-separated (e.g. fabric = pod-1)",
        },
    ],
    "edgeping": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": True, "default": "leaf-1"},
        {"name": "fabric", "path": "spec.fabric", "title": "Fabric", "widget": "fabric", "required": False, "default": ""},
    ],
    "systemping": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": True, "default": "leaf-1"},
    ],
    "ping": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": False, "default": "leaf-1"},
        {"name": "destination", "path": "spec.destination", "title": "Destination", "widget": "text", "required": False, "default": "10.0.0.1"},
        {"name": "fabric", "path": "spec.fabric", "title": "Fabric", "widget": "text", "required": False, "default": ""},
        {"name": "count", "path": "spec.count", "title": "Count", "widget": "number", "required": False, "default": "1"},
        {"name": "timeoutSeconds", "path": "spec.timeoutSeconds", "title": "Timeout (seconds)", "widget": "number", "required": False, "default": "5"},
    ],
    "routelookup": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": True, "default": "leaf-1"},
        {"name": "prefix", "path": "spec.prefix", "title": "Prefix", "widget": "text", "required": False, "default": "10.0.0.0/24"},
    ],
    "routetrace": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": True, "default": "leaf-1"},
        {"name": "prefix", "path": "spec.prefix", "title": "Prefix", "widget": "text", "required": False, "default": "10.0.0.0/24"},
    ],
    "attachmentlookup": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": False, "default": ""},
        {"name": "fabric", "path": "spec.fabric", "title": "Fabric", "widget": "fabric", "required": False, "default": ""},
    ],
    "checkdefaultbgppeers": [
        {"name": "fabric", "path": "spec.fabric", "title": "Fabric", "widget": "fabric", "required": False, "default": ""},
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": False, "default": ""},
    ],
    "checkinterfaces": [
        {"name": "node", "path": "spec.node", "title": "Node", "widget": "node", "required": False, "default": "leaf-1"},
        {"name": "fabric", "path": "spec.fabric", "title": "Fabric", "widget": "fabric", "required": False, "default": ""},
    ],
}

# Maps MCPPromptTemplate metadata.name → diagnostic workflow key
DIAGNOSTIC_PROMPT_NAMES: frozenset[str] = frozenset(_DIAGNOSTIC_EXTRA_FIELDS.keys())


def is_diagnostic_prompt(name: str) -> bool:
    return (name or "").strip().lower() in DIAGNOSTIC_PROMPT_NAMES


def _field_index(fields: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for f in fields:
        out[str(f.get("name") or "")] = f
    return out


def schema_fields_for_prompt(prompt_name: str) -> list[dict[str, Any]]:
    """Full form schema for a diagnostic MCP prompt."""
    key = (prompt_name or "").strip().lower()
    if key not in _DIAGNOSTIC_EXTRA_FIELDS:
        return []
    fields: list[dict[str, Any]] = []
    seen: set[str] = set()
    for f in _COMMON_META_FIELDS:
        fields.append(dict(f))
        seen.add(f["name"])
    for f in _DIAGNOSTIC_EXTRA_FIELDS[key]:
        if f["name"] not in seen:
            fields.append(dict(f))
            seen.add(f["name"])
    return fields


def resolve_workflow_definition_for_prompt(
    prompt_name: str,
    definitions: list[dict[str, Any]],
) -> str | None:
    from eda_mcp_client.alarm_monitor.diagnostics import resolve_diagnostic_definition_name

    key = (prompt_name or "").strip().lower()
    if not is_diagnostic_prompt(key):
        return None
    resolved = resolve_diagnostic_definition_name(key, definitions)
    if resolved:
        return resolved
    return resolve_workflow_definition_name(key, definitions)


def enrich_prompt_entry(
    entry: dict[str, Any],
    definitions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Attach form_schema + workflow_definition to an MCP prompt row."""
    name = str(entry.get("name") or "")
    out = dict(entry)
    if is_diagnostic_prompt(name):
        out["form_schema"] = schema_fields_for_prompt(name)
        out["workflow_definition"] = resolve_workflow_definition_for_prompt(name, definitions)
        out["run_mode"] = "start_workflow"
    else:
        out["form_schema"] = _mcp_args_to_form_schema(entry.get("arguments") or [])
        out["run_mode"] = "run_eda_prompt"
    return out


def _mcp_args_to_form_schema(arguments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for a in arguments:
        aname = str(a.get("name") or "")
        if not aname:
            continue
        widget = "namespace" if aname.endswith("namespace") or aname == "namespace" else "text"
        fields.append({
            "name": aname,
            "path": aname,
            "title": str(a.get("title") or aname),
            "widget": widget,
            "required": bool(a.get("required")),
            "default": "eda" if widget == "namespace" else "",
            "description": str(a.get("description") or ""),
        })
    return fields


def _parse_kv_blob(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (text or "").split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, _, v = part.partition("=")
        k, v = k.strip(), v.strip()
        if k:
            out[k] = v
    return out


def _set_nested(target: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = target
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = value




def _split_csv(text: str) -> list[str]:
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def _normalize_address_family(val: Any) -> str | Any:
    s = str(val or "").strip()
    if not s:
        return val
    return _ADDRESS_FAMILY_ALIASES.get(s.lower(), s)


def normalize_workflow_input_args(workflow_key: str, args: dict[str, Any]) -> dict[str, Any]:
    """Map friendly form/chat fields to WorkflowDefinition input CR spec."""
    key = (workflow_key or "").strip().lower()
    out = dict(args or {})
    if key == "ping":
        if out.get("destination") and not out.get("address"):
            out["address"] = out.pop("destination")
        if out.get("node") and not out.get("nodes"):
            out["nodes"] = [out.pop("node")]
        if out.get("timeout") and not out.get("timeoutSeconds"):
            out["timeoutSeconds"] = out.pop("timeout")
        return out
    if key != "islping":
        return out

    if out.get("interSwitchLinks") and not out.get("isls"):
        raw = out.pop("interSwitchLinks")
        out["isls"] = raw if isinstance(raw, list) else _split_csv(str(raw))
    if out.get("timeout") and not out.get("timeoutSeconds"):
        out["timeoutSeconds"] = out.pop("timeout")
    out.pop("node", None)

    if out.get("addressFamily") is not None:
        out["addressFamily"] = _normalize_address_family(out["addressFamily"])

    selectors: list[str] = []
    if isinstance(out.get("islSelectors"), list):
        selectors.extend(str(x).strip() for x in out["islSelectors"] if str(x).strip())
    elif out.get("islSelectors"):
        selectors.extend(_split_csv(str(out.pop("islSelectors"))))
    fabric = str(out.pop("fabric", "") or "").strip()
    if fabric:
        selectors.append(f"fabric = {fabric}")
    if selectors:
        out["islSelectors"] = selectors

    if out.get("isls") and not isinstance(out["isls"], list):
        out["isls"] = _split_csv(str(out["isls"]))
    return out

def form_values_to_workflow_args(
    prompt_name: str,
    values: dict[str, Any],
    *,
    form_schema: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Convert flat form values → start_workflow arguments (metadata + spec)."""
    schema = form_schema or schema_fields_for_prompt(prompt_name)
    by_name = _field_index(schema)
    metadata: dict[str, Any] = {}
    spec: dict[str, Any] = {}
    flat: dict[str, Any] = {}

    for key, raw in (values or {}).items():
        if raw is None:
            continue
        field = by_name.get(key)
        path = field.get("path") if field else key
        if isinstance(raw, list):
            list_key = path.split(".")[-1] if "." in path else key
            if list_key in ("isls", "islSelectors", "interSwitchLinks"):
                items = [str(x).strip() for x in raw if str(x).strip()]
                if path.startswith("spec."):
                    spec[path.split(".", 1)[1]] = items
                else:
                    flat[key] = items
                continue
        sval = str(raw).strip()
        if sval == "":
            continue
        if path.startswith("metadata."):
            sub = path.split(".", 1)[1]
            if sub in ("labels", "annotations"):
                metadata[sub] = _parse_kv_blob(sval)
            else:
                metadata[sub] = sval if sub != "count" else sval
        elif path.startswith("spec."):
            sub = path.split(".", 1)[1]
            if sub in ("count", "timeout", "timeoutSeconds"):
                try:
                    spec[sub] = int(sval)
                except ValueError:
                    spec[sub] = sval
            elif sub in ("isls", "islSelectors"):
                spec[sub] = [x.strip() for x in sval.split(",") if x.strip()]
            elif sub == "addressFamily":
                spec[sub] = _normalize_address_family(sval)
            else:
                spec[sub] = sval
        else:
            flat[key] = sval

    args: dict[str, Any] = {}
    if metadata.get("name"):
        args["name"] = metadata["name"]
    if metadata.get("namespace"):
        args["namespace"] = metadata["namespace"]
    if metadata.get("labels"):
        args["labels"] = metadata["labels"]
    if metadata.get("annotations"):
        args["annotations"] = metadata["annotations"]
    args.update(spec)
    args.update({k: v for k, v in flat.items() if k not in args})
    return normalize_workflow_input_args(prompt_name, args)


def form_values_to_prompt_args(values: dict[str, Any]) -> dict[str, str]:
    """Flat string map for run_eda_prompt / prompts/get."""
    out: dict[str, str] = {}
    for k, v in (values or {}).items():
        if v is None:
            continue
        s = str(v).strip()
        if s:
            out[str(k)] = s
    return out


def default_form_values(form_schema: list[dict[str, Any]]) -> dict[str, str]:
    return {str(f["name"]): str(f.get("default") or "") for f in form_schema if f.get("name")}
