"""Friendly chat phrases → diagnostic WorkflowDefinition runs (Edge Ping, ISL Ping, …)."""
from __future__ import annotations

import re
import time
from typing import Any

from eda_mcp_client.alarm_monitor.diagnostics import (
    DIAGNOSTIC_WORKFLOWS,
    DiagnosticWorkflow,
    get_diagnostic_workflow,
)

_DEFAULT_NAMESPACE = "eda"
_IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?:/\d+)?$")
_KV_RE = re.compile(
    r"\b([a-zA-Z][a-zA-Z0-9_-]*)\s*[=:]\s*[\"']?([^\"'\s,]+)[\"']?",
)
_LEADING_VERB_RE = re.compile(
    r"^\s*(?:please\s+)?(?:run|execute|start|trigger|do|perform)\s+"
    r"(?:the\s+)?(?:diagnostic\s+)?(?:workflow\s+)?",
    re.I,
)
_FOR_ON_RE = re.compile(r"\b(?:for|on)\s+([a-zA-Z][a-zA-Z0-9_.-]+)\b", re.I)
_EXPLICIT_WFDEF_RE = re.compile(
    r"^\s*(?:run|execute|start)\s+(?:workflow(?:-definition)?|wfdef)\s+[a-z][a-z0-9-]*",
    re.I,
)
_START_WFDEF_RE = re.compile(r"^\s*start-workflow\s+[a-z][a-z0-9-]*", re.I)

SUPPORTED_WORKFLOW_KEYS = frozenset({
    "edgeping",
    "systemping",
    "routelookup",
    "attachmentlookup",
    "checkdefaultbgppeers",
    "ping",
    "checkinterfaces",
    "islping",
})

_EXTRA_PHRASES: tuple[tuple[str, str], ...] = (
    ("route lookup", "routelookup"),
    ("route-lookup", "routelookup"),
    ("attachment lookup", "attachmentlookup"),
    ("attachment-lookup", "attachmentlookup"),
    ("system ping", "systemping"),
    ("system-ping", "systemping"),
    ("edge ping", "edgeping"),
    ("edge-ping", "edgeping"),
    ("isl ping", "islping"),
    ("isl-ping", "islping"),
    ("check default bgp peers", "checkdefaultbgppeers"),
    ("check default bgp peer", "checkdefaultbgppeers"),
    ("check bgp", "checkdefaultbgppeers"),
    ("check interfaces", "checkinterfaces"),
    ("check interface", "checkinterfaces"),
)


def _normalize_phrase(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _phrase_index() -> list[tuple[str, str]]:
    """Return (phrase, workflow_key) with longest phrases first."""
    phrases: list[tuple[str, str]] = []
    for key in SUPPORTED_WORKFLOW_KEYS:
        wf = DIAGNOSTIC_WORKFLOWS.get(key)
        if not wf:
            continue
        phrases.append((wf.key, wf.key))
        phrases.append((_normalize_phrase(wf.title), wf.key))
        for alias in wf.aliases:
            phrases.append((alias.replace("_", "-"), wf.key))
            phrases.append((_normalize_phrase(alias), wf.key))
    phrases.extend(_EXTRA_PHRASES)
    seen: set[str] = set()
    out: list[tuple[str, str]] = []
    for phrase, key in sorted(phrases, key=lambda x: len(_normalize_phrase(x[0])), reverse=True):
        norm = _normalize_phrase(phrase)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        out.append((norm, key))
    return out


_PHRASE_INDEX: list[tuple[str, str]] | None = None


def _phrases() -> list[tuple[str, str]]:
    global _PHRASE_INDEX
    if _PHRASE_INDEX is None:
        _PHRASE_INDEX = _phrase_index()
    return _PHRASE_INDEX


def _is_explicit_workflow_definition_command(query: str) -> bool:
    q = (query or "").strip()
    return bool(_EXPLICIT_WFDEF_RE.match(q) or _START_WFDEF_RE.match(q))


def _phrase_pattern(phrase: str) -> re.Pattern[str]:
    parts = [re.escape(p) for p in phrase.split()]
    return re.compile(r"^" + r"\s+".join(parts) + r"(?:\s+|$)", re.I)


def match_workflow_phrase(query: str) -> tuple[str, str] | None:
    """Return (workflow_key, remainder) when query starts with a known workflow phrase."""
    raw = (query or "").strip()
    if _is_explicit_workflow_definition_command(raw):
        return None
    q = _LEADING_VERB_RE.sub("", raw).strip()
    if not q:
        return None
    for phrase, key in _phrases():
        m = _phrase_pattern(phrase).match(q)
        if m:
            return key, q[m.end() :].strip()
    return None


def _parse_kv_pairs(text: str) -> dict[str, str]:
    args: dict[str, str] = {}
    for m in _KV_RE.finditer(text or ""):
        key = m.group(1).lower()
        if key in ("run", "workflow", "the", "for", "on"):
            continue
        args[key] = m.group(2)
    return args


def _strip_kv_tokens(text: str) -> str:
    return _KV_RE.sub(" ", text or "").strip()


def _assign_positional_token(wf: DiagnosticWorkflow, token: str, args: dict[str, str]) -> None:
    token = (token or "").strip()
    if not token:
        return
    if _IP_RE.match(token):
        if "prefix" in wf.optional_inputs or "prefix" in wf.required_inputs:
            args.setdefault("prefix", token)
        else:
            args.setdefault("destination", token)
        return
    if "fabric" in wf.required_inputs and not args.get("fabric"):
        args["fabric"] = token
        return
    if "node" in wf.required_inputs or "node" in wf.optional_inputs:
        if not args.get("node"):
            args["node"] = token
            return
    if "fabric" in wf.optional_inputs and not args.get("fabric"):
        args["fabric"] = token
        return
    args.setdefault("node", token)


def parse_workflow_arguments(wf_key: str, remainder: str) -> dict[str, Any]:
    """Parse tail tokens / key=value pairs into workflow input CR fields."""
    wf = get_diagnostic_workflow(wf_key)
    if not wf:
        return {}
    text = (remainder or "").strip()
    args: dict[str, Any] = dict(_parse_kv_pairs(text))
    bare = _strip_kv_tokens(text)
    for m in _FOR_ON_RE.finditer(bare):
        args.setdefault("node", m.group(1))
    bare = _FOR_ON_RE.sub(" ", bare).strip()
    for token in bare.split():
        if "=" in token or ":" in token:
            continue
        _assign_positional_token(wf, token, args)
    if not args.get("namespace"):
        args["namespace"] = _DEFAULT_NAMESPACE
    if not args.get("name"):
        args["name"] = f"{wf.key}-{int(time.time())}"
    return args


def parse_diagnostic_workflow_query(query: str) -> tuple[str, dict[str, Any]] | None:
    matched = match_workflow_phrase(query)
    if not matched:
        return None
    wf_key, remainder = matched
    if wf_key not in SUPPORTED_WORKFLOW_KEYS:
        return None
    return wf_key, parse_workflow_arguments(wf_key, remainder)


def is_diagnostic_workflow_list_query(query: str) -> bool:
    ql = (query or "").lower().strip()
    return bool(
        re.match(r"^(?:list|show)\s+diagnostic\s+workflows?\s*$", ql)
        or ql in ("diagnostic workflows", "diagnostic workflow")
    )


def plan_diagnostic_workflow_prefetch(query: str) -> list[dict[str, Any]] | None:
    if is_diagnostic_workflow_list_query(query):
        return [{
            "id": "auto-list-diagnostic-wf",
            "name": "list_diagnostic_workflows",
            "arguments": {},
            "_reason": "List supported diagnostic workflows",
        }]
    parsed = parse_diagnostic_workflow_query(query)
    if not parsed:
        return None
    wf_key, args = parsed
    wf = get_diagnostic_workflow(wf_key)
    title = wf.title if wf else wf_key
    return [{
        "id": f"auto-diagnostic-{wf_key}",
        "name": "start_workflow",
        "arguments": {"name": wf_key, "arguments": args, "dry_run": False},
        "_reason": f"Run diagnostic workflow {title} ({wf_key})",
    }]


def catalog_entries() -> list[dict[str, Any]]:
    """Prompt-window / API catalog rows for supported diagnostic workflows."""
    rows: list[dict[str, Any]] = []
    for key in sorted(SUPPORTED_WORKFLOW_KEYS):
        wf = DIAGNOSTIC_WORKFLOWS.get(key)
        if not wf:
            continue
        example_parts = [wf.key]
        if "node" in wf.required_inputs or "node" in wf.optional_inputs:
            example_parts.append("leaf-1")
        if "fabric" in wf.required_inputs:
            example_parts.append("pod-1")
        if wf.key in ("routelookup", "routetrace"):
            example_parts.append("10.0.0.0/24")
        if wf.key == "ping":
            example_parts.append("10.0.0.1")
        rows.append({
            "key": wf.key,
            "kind": wf.kind,
            "title": wf.title,
            "description": wf.description,
            "aliases": list(wf.aliases),
            "required_inputs": list(wf.required_inputs),
            "optional_inputs": list(wf.optional_inputs),
            "example": " ".join(example_parts),
            "source": "diagnostic-workflow",
        })
    return rows


def format_diagnostic_workflow_run_display(payload: dict[str, Any]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _markdown_table, format_tool_display

    if isinstance(payload, dict) and payload.get("executor") and payload.get("formatted_tables"):
        tables = [t for t in (payload.get("formatted_tables") or []) if isinstance(t, dict)]
        result_table = next(
            (
                t for t in tables
                if t.get("type") == "table" and (t.get("rows") or t.get("markdown"))
            ),
            None,
        )
        if result_table:
            return result_table
        primary = tables[0] if tables else None
        if isinstance(primary, dict):
            return primary

    wf_key = str(payload.get("workflow") or "")
    wf = get_diagnostic_workflow(wf_key)
    title = wf.title if wf else wf_key or "Workflow"
    ok = bool(payload.get("ok"))
    outcome = payload.get("outcome") if isinstance(payload.get("outcome"), dict) else {}
    summary = str(outcome.get("summary") or payload.get("reply") or payload.get("error") or ("Started" if ok else "Failed"))
    def_name = str(payload.get("workflow_definition") or outcome.get("workflow_definition") or "—")
    tx_id = outcome.get("transaction_id")
    input_cr = outcome.get("input_cr") if isinstance(outcome.get("input_cr"), dict) else {}
    if not input_cr and isinstance(outcome.get("workflow_cr"), dict):
        input_cr = outcome["workflow_cr"]
    meta = input_cr.get("metadata") if isinstance(input_cr.get("metadata"), dict) else {}
    spec = input_cr.get("spec") if isinstance(input_cr.get("spec"), dict) else {}

    rows: list[list[str]] = []
    if meta:
        rows.append(["metadata.name", str(meta.get("name") or "—")])
        if meta.get("namespace"):
            rows.append(["metadata.namespace", str(meta.get("namespace"))])
    for k, v in sorted(spec.items()):
        rows.append([f"spec.{k}", str(v)])
    md = f"**{title}** (`{def_name}`)\n\n{summary}"
    if rows:
        md += "\n\n" + _markdown_table(["Field", "Value"], rows)
    if tx_id:
        md += f"\n\nTransaction ID: **{tx_id}**"

    exec_tables = payload.get("formatted_tables") if isinstance(payload.get("formatted_tables"), list) else []
    for table in exec_tables:
        if not isinstance(table, dict) or table.get("type") == "text":
            continue
        if table.get("markdown"):
            md += "\n\n" + str(table["markdown"])
        elif table.get("type") == "table" and table.get("headers") and table.get("rows"):
            md += "\n\n**" + str(table.get("title") or "Results") + "**\n\n"
            md += _markdown_table(list(table["headers"]), list(table["rows"]))

    run_outcome = outcome.get("run_outcome") if isinstance(outcome.get("run_outcome"), dict) else {}
    for entry in reversed(run_outcome.get("trace") or []):
        result = entry.get("result")
        if not isinstance(result, dict) or entry.get("error"):
            continue
        tool_name = str(entry.get("name") or "")
        if not tool_name.startswith("run-"):
            continue
        extra = format_tool_display(tool_name, result)
        if extra.get("markdown"):
            md += "\n\n**Run output**\n\n" + str(extra["markdown"])
            break

    return {
        "type": "text",
        "title": f"Workflow — {title}",
        "summary": summary[:120],
        "markdown": md,
        "report": True,
    }


def format_diagnostic_workflow_list_display(payload: dict[str, Any]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _markdown_table

    workflows = payload.get("workflows") or catalog_entries()
    headers = ["Key", "Kind", "Required", "Example", "Resolved definition"]
    rows = [
        [
            w.get("key", ""),
            w.get("kind", ""),
            ", ".join(w.get("required_inputs") or []),
            w.get("example", w.get("key", "")),
            w.get("resolved_definition") or "?",
        ]
        for w in workflows
    ]
    md = _markdown_table(headers, rows)
    md += (
        "\n\n**Run from chat:** `edgeping leaf-1`, `ping leaf-1 10.0.0.1`, "
        "`route lookup leaf-1 10.0.0.0/24`, `checkinterfaces for leaf-1`, "
        "`islping pod-1 namespace=eda`"
    )
    return {
        "type": "table",
        "title": "Diagnostic Workflows",
        "headers": headers,
        "rows": rows,
        "summary": f"{len(rows)} diagnostic workflow(s)",
        "markdown": md,
    }
