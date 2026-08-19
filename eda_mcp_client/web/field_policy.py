"""Template field-level RBAC — read all fields, edit subset per Keycloak group."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any

import yaml
from fastapi import HTTPException, Request

from eda_mcp_client.web.auth_session import get_session, web_auth_enabled

_POLICY_CACHE: dict[str, Any] | None = None
_POLICY_MTIME: float | None = None


class FieldPolicyError(Exception):
    def __init__(self, fields: list[str]) -> None:
        self.fields = fields
        super().__init__(f"Not allowed to edit fields: {', '.join(fields)}")


def field_policy_enabled() -> bool:
    if os.environ.get("EDA_FIELD_POLICY_ENABLED", "").lower() in {"1", "true", "yes"}:
        return True
    return bool(policy_path().is_file())


def policy_path() -> Path:
    raw = os.environ.get("EDA_FIELD_POLICY_PATH", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path(__file__).with_name("field_policies.yaml")


def _load_policy() -> dict[str, Any]:
    global _POLICY_CACHE, _POLICY_MTIME
    path = policy_path()
    if not path.is_file():
        _POLICY_CACHE = {}
        _POLICY_MTIME = None
        return {}
    mtime = path.stat().st_mtime
    if _POLICY_CACHE is not None and _POLICY_MTIME == mtime:
        return _POLICY_CACHE
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        data = {}
    _POLICY_CACHE = data
    _POLICY_MTIME = mtime
    return data


def get_request_groups(request: Request | None = None) -> list[str]:
    if request is None:
        from eda_mcp_client.web.request_context import get_request

        request = get_request()
    if request is None:
        return []
    session = get_session(request)
    return list(session.groups) if session else []


def _group_policies(template_id: str) -> dict[str, dict[str, Any]]:
    policy = _load_policy()
    templates = policy.get("templates") or {}
    template = templates.get(template_id) or {}
    groups = template.get("groups") or {}
    if not isinstance(groups, dict):
        return {}
    return {str(k): (v if isinstance(v, dict) else {}) for k, v in groups.items()}


def _editable_patterns(template_id: str, groups: list[str]) -> list[str]:
    if not field_policy_enabled():
        return ["*"]
    # Service-account mode (no web auth): full edit unless policy forced on
    if not web_auth_enabled() and not os.environ.get("EDA_FIELD_POLICY_ENABLED", "").lower() in {
        "1",
        "true",
        "yes",
    }:
        return ["*"]

    group_map = _group_policies(template_id)
    if not group_map:
        return ["*"]

    matched: list[str] = []
    for group in groups:
        cfg = group_map.get(group)
        if not cfg:
            continue
        editable = cfg.get("editable")
        if editable == "*" or editable == ["*"]:
            return ["*"]
        if isinstance(editable, list):
            matched.extend(str(x) for x in editable)

    if not matched:
        fallback = group_map.get("default") or {}
        editable = fallback.get("editable")
        if editable == "*" or editable == ["*"]:
            return ["*"]
        if isinstance(editable, list):
            return [str(x) for x in editable]
        return []

    # De-duplicate while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for item in matched:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _field_allowed(field_name: str, patterns: list[str]) -> bool:
    if "*" in patterns:
        return True
    for pattern in patterns:
        if pattern == field_name or fnmatch.fnmatch(field_name, pattern):
            return True
    return False


def resolve_editable_fields(template_id: str, groups: list[str]) -> list[str]:
    return _editable_patterns(template_id, groups)


def list_schema_field_names(schema: dict[str, Any]) -> list[str]:
    names: list[str] = []
    sections = schema.get("sections") or {}
    meta = sections.get("metadata") or {}
    for field in meta.get("required") or []:
        if isinstance(field, dict) and field.get("name"):
            names.append(str(field["name"]))
    for section in sections.values():
        if not isinstance(section, dict):
            continue
        for field in section.get("fields") or []:
            if isinstance(field, dict) and field.get("name"):
                names.append(str(field["name"]))
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def annotate_schema(
    template_id: str,
    schema: dict[str, Any],
    groups: list[str],
) -> dict[str, Any]:
    annotated = yaml.safe_load(yaml.safe_dump(schema))  # deep copy via yaml
    patterns = _editable_patterns(template_id, groups)
    enabled = field_policy_enabled() and (web_auth_enabled() or patterns != ["*"])

    sections = annotated.get("sections") or {}
    meta = sections.get("metadata") or {}
    for field in meta.get("required") or []:
        if isinstance(field, dict) and field.get("name"):
            field["editable"] = _field_allowed(str(field["name"]), patterns)
    for section in sections.values():
        if not isinstance(section, dict):
            continue
        for field in section.get("fields") or []:
            if isinstance(field, dict) and field.get("name"):
                field["editable"] = _field_allowed(str(field["name"]), patterns)

    editable_fields = (
        ["*"]
        if "*" in patterns
        else [name for name in list_schema_field_names(annotated) if _field_allowed(name, patterns)]
    )
    annotated["field_policy"] = {
        "enabled": enabled,
        "groups": groups,
        "editable_fields": editable_fields,
    }
    return annotated


def enforce_writable_args(
    template_id: str,
    args: dict[str, Any],
    groups: list[str],
) -> dict[str, Any]:
    patterns = _editable_patterns(template_id, groups)
    if "*" in patterns:
        return dict(args)

    violations = [
        key
        for key, value in args.items()
        if value is not None and str(value).strip() != "" and not _field_allowed(key, patterns)
    ]
    if violations:
        raise FieldPolicyError(sorted(violations))

    return {key: value for key, value in args.items() if _field_allowed(key, patterns)}


def enforce_writable_args_http(
    template_id: str,
    args: dict[str, Any],
    groups: list[str],
) -> dict[str, Any]:
    try:
        return enforce_writable_args(template_id, args, groups)
    except FieldPolicyError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
