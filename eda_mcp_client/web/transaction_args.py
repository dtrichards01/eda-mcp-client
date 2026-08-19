"""Normalize and validate trans-post-transaction arguments for workflow agents."""
from __future__ import annotations

from typing import Any


def coerce_dry_run(value: Any) -> bool:
    """Normalize dryRun from LLM/MCP payloads (bool, string, int)."""
    if value is True:
        return True
    if value is False:
        return False
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    if value == 1:
        return True
    return False


def _group_to_api_version(group: str, version: str) -> str:
    domain = group.replace("_", ".")
    return f"{domain}/{version}"


def _wrap_cr_create(value: dict[str, Any]) -> dict[str, Any]:
    return {"type": {"create": {"value": value}}}


def _coerce_crs(arguments: dict[str, Any]) -> list[dict[str, Any]] | None:
    crs = arguments.get("crs")
    if isinstance(crs, list) and crs:
        return crs

    # Common LLM mistakes: bare Fabric CR at top level or under "fabric"/"value"
    for key in ("fabric", "value", "resource", "cr"):
        candidate = arguments.get(key)
        if isinstance(candidate, dict) and candidate.get("kind"):
            return [_wrap_cr_create(candidate)]

    if arguments.get("kind") and arguments.get("metadata"):
        return [_wrap_cr_create({k: arguments[k] for k in ("apiVersion", "kind", "metadata", "spec") if k in arguments})]

    spec = arguments.get("spec")
    meta = arguments.get("metadata")
    if isinstance(spec, dict) and isinstance(meta, dict):
        kind = str(arguments.get("kind") or "Fabric")
        api = str(arguments.get("apiVersion") or "fabrics.eda.nokia.com/v1")
        return [_wrap_cr_create({"apiVersion": api, "kind": kind, "metadata": meta, "spec": spec})]

    return None


def normalize_trans_post_transaction(
    arguments: dict[str, Any] | None,
    *,
    description_default: str = "EDA workflow transaction",
    dry_run_default: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Return normalized args and any notes about fixes applied."""
    args = dict(arguments or {})
    notes: list[str] = []

    crs = _coerce_crs(args)
    if crs is not None:
        if "crs" not in args:
            notes.append("wrapped bare CR object into crs[].type.create.value")
        args["crs"] = crs

    if not args.get("description"):
        args["description"] = description_default
        notes.append("set description")

    if "dryRun" not in args:
        args["dryRun"] = dry_run_default
        notes.append(f"set dryRun={dry_run_default}")
    else:
        args["dryRun"] = coerce_dry_run(args["dryRun"])

    missing = [k for k in ("crs", "description", "dryRun") if k not in args or args[k] in (None, "", [])]
    if missing:
        raise ValueError(
            "trans-post-transaction requires crs, description, and dryRun. "
            f"Missing: {missing}. Example: "
            '{"description":"Create fabric test (dry-run)","dryRun":true,"crs":[{"type":{"create":{"value":'
            '{"apiVersion":"fabrics.eda.nokia.com/v1","kind":"Fabric","metadata":{"name":"test","namespace":"eda"},'
            '"spec":{...}}}}]}'
        )

    if not isinstance(args["crs"], list) or not args["crs"]:
        raise ValueError("trans-post-transaction crs must be a non-empty array of transaction CR operations")

    return args, notes


def fabric_api_version() -> str:
    return _group_to_api_version("fabrics_eda_nokia_com", "v1")
