"""Normalize MCP tool arguments for workflow agent execution."""
from __future__ import annotations

import re
import uuid
from typing import Any

from eda_mcp_client.web.transaction_args import normalize_trans_post_transaction

_TRANS_ID_TOOLS = frozenset({
    "trans-get-summary-result",
    "trans-get-result-execution-v3",
    "trans-get-result-intents-run",
})


def _group_to_api_version(group: str, version: str) -> str:
    return f"{group.replace('_', '.')}/{version}"


def normalize_transaction_id_tool(
    arguments: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    args = dict(arguments or {})
    notes: list[str] = []
    tid = args.get("transactionId")
    if tid is None:
        for alias in ("transaction_id", "transactionID", "id", "txId", "tx_id"):
            if alias in args and args[alias] not in (None, ""):
                tid = args.pop(alias)
                notes.append(f"mapped {alias} -> transactionId")
                break
    if tid is None:
        raise ValueError(
            "transaction lookup tools require transactionId (unsigned integer). "
            'Example: {"transactionId": 4035}'
        )
    try:
        args["transactionId"] = int(tid)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"transactionId must be an integer, got {tid!r}") from exc
    return args, notes


def normalize_get_custom_resource_schema(
    arguments: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    args = dict(arguments or {})
    notes: list[str] = []
    if not args.get("name"):
        for src in ("kind", "resource_type", "type", "cr"):
            if args.get(src):
                args["name"] = str(args[src]).lower()
                notes.append(f"mapped {src} -> name")
                break
        if not args.get("name") and args.get("group"):
            # fabrics_eda_nokia_com + kind fabric -> fabric
            kind = args.get("kind") or args.get("resource_type")
            if kind:
                args["name"] = str(kind).lower()
                notes.append("mapped group/kind -> name")
    if not args.get("name"):
        raise ValueError(
            'get-custom-resource-schema requires name (CR kind), e.g. {"name": "fabric"}'
        )
    return {"name": str(args["name"])}, notes


def normalize_rotate_node_certificate(
    arguments: dict[str, Any] | None,
) -> tuple[dict[str, Any], list[str]]:
    args = dict(arguments or {})
    notes: list[str] = []

    if all(args.get(k) for k in ("apiVersion", "kind", "metadata", "spec")):
        return args, notes

    node = (
        args.pop("node_name", None)
        or args.pop("nodeName", None)
        or args.pop("node", None)
    )
    ns = args.pop("namespace", None)

    meta = dict(args.get("metadata") or {})
    spec = dict(args.get("spec") or {})

    if node and not spec.get("nodes") and not spec.get("nodeSelectors"):
        spec["nodes"] = [str(node)]
        notes.append("set spec.nodes from node_name")

    if ns and not meta.get("namespace"):
        meta["namespace"] = str(ns)
        notes.append("set metadata.namespace")

    if not meta.get("name"):
        meta["name"] = f"rotate-{uuid.uuid4().hex[:8]}"
        notes.append("generated randomized metadata.name")

    args["metadata"] = meta
    args["spec"] = spec
    args.setdefault("apiVersion", "bootstrap.eda.nokia.com/v1")
    args.setdefault("kind", "RotateCertificate")

    missing = [k for k in ("apiVersion", "kind", "metadata", "spec") if not args.get(k)]
    if missing:
        raise ValueError(
            "rotate-node-certificate requires apiVersion, kind, metadata, spec. "
            f"Missing: {missing}. Example: "
            '{"apiVersion":"bootstrap.eda.nokia.com/v1","kind":"RotateCertificate",'
            '"metadata":{"name":"rotate-a1b2c3d4","namespace":"eda"},'
            '"spec":{"nodes":["leaf-1"]}}'
        )
    if not spec.get("nodes") and not spec.get("nodeSelectors"):
        raise ValueError(
            "rotate-node-certificate spec needs nodes (list of TopoNode names) "
            'or nodeSelectors. Example spec: {"nodes": ["leaf-1"]}'
        )
    return args, notes


def normalize_workflow_tool(
    name: str,
    arguments: dict[str, Any] | None,
) -> tuple[str, dict[str, Any], list[str]]:
    """Normalize workflow MCP tool calls; returns (name, args, notes)."""
    if name == "trans-post-transaction":
        args, notes = normalize_trans_post_transaction(arguments)
        return name, args, notes
    if name in _TRANS_ID_TOOLS:
        args, notes = normalize_transaction_id_tool(arguments)
        return name, args, notes
    if name == "get-custom-resource-schema":
        args, notes = normalize_get_custom_resource_schema(arguments)
        return name, args, notes
    if name == "rotate-node-certificate":
        args, notes = normalize_rotate_node_certificate(arguments)
        return name, args, notes
    return name, dict(arguments or {}), []


def cr_api_version(group: str, version: str) -> str:
    return _group_to_api_version(group, version)
