"""Workflow run list formatting (executed workflows from list-workflows MCP tool)."""
from __future__ import annotations

from typing import Any

WORKFLOW_RUN_HEADERS = [
    "Namespace",
    "Name",
    "Phase",
    "State",
    "Definition",
    "Started",
    "Completed",
]


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    meta = row.get("metadata")
    return meta if isinstance(meta, dict) else {}


def workflow_run_row(row: dict[str, Any]) -> list[str]:
    """One table row for an executed workflow run."""
    from eda_mcp_client.web.formatters import _cell

    if not isinstance(row, dict):
        return []
    meta = _meta(row)
    spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    ns = str(row.get(".namespace.name") or meta.get("namespace") or "—")
    name = str(row.get("name") or meta.get("name") or "—")
    phase = status.get("phase") or status.get("state") or "—"
    state = status.get("state") or status.get("phase") or "—"
    wdef = (
        spec.get("workflowDefinitionRef")
        or spec.get("workflowDefinition")
        or spec.get("flowDefinitionResource")
        or spec.get("workflowRef")
        or {}
    )
    if isinstance(wdef, dict):
        def_label = wdef.get("name") or wdef.get("kind") or "—"
        if wdef.get("group") and wdef.get("kind"):
            def_label = f"{wdef.get('kind')} ({wdef.get('group')})"
    else:
        def_label = str(wdef) if wdef else "—"
    started = status.get("startTime") or status.get("startedAt") or "—"
    completed = status.get("completionTime") or status.get("finishedAt") or "—"
    return [
        _cell(ns),
        _cell(name),
        _cell(phase),
        _cell(state),
        _cell(def_label),
        _cell(started),
        _cell(completed),
    ]


def format_workflow_run_list_display(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from eda_mcp_client.web.formatters import _table_display

    table_rows = [workflow_run_row(r) for r in rows if isinstance(r, dict)]
    table_rows.sort(key=lambda r: (r[0], r[1]))
    return _table_display(
        "Workflow Runs",
        WORKFLOW_RUN_HEADERS,
        table_rows,
        summary=f"{len(table_rows)} workflow run(s)",
    )
