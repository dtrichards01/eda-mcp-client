"""Poll and format diagnostic workflow execution results after apply."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

ExecuteFn = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]

TERMINAL_PHASES = frozenset({
    "succeeded", "success", "completed", "complete", "failed", "error",
    "done", "finished", "cancelled", "canceled",
})

DIAGNOSTIC_RESULT_RESOURCE_TYPES: dict[str, str] = {
    "ping": "ping",
    "islping": "islping",
    "edgeping": "edgeping",
    "systemping": "systemping",
    "routelookup": "routelookup",
    "routetrace": "routetrace",
    "attachmentlookup": "attachmentlookup",
    "checkinterfaces": "checkinterfaces",
    "checkdefaultbgppeers": "checkdefaultbgppeers",
}

RUN_DIAGNOSTIC_TOOLS = frozenset({
    "run-isl-ping", "run-oam-ping", "run-edge-ping", "run-system-ping",
    "run-route-lookup", "run-route-trace", "run-check-interfaces",
})


def _rows(result: Any) -> list[dict[str, Any]]:
    from eda_mcp_client.web.tool_results import rows_from_tool_result

    return rows_from_tool_result(result)


def _meta_name(row: dict[str, Any]) -> str:
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    return str(row.get("name") or meta.get("name") or "").strip()


def _workflow_phase(row: dict[str, Any]) -> str:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    wf_status = status.get("workflowStatus") if isinstance(status.get("workflowStatus"), dict) else {}
    phase = str(
        status.get("phase")
        or status.get("state")
        or wf_status.get("state")
        or status.get("workflowState")
        or ""
    ).strip().lower()
    if phase:
        return phase
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    ann = meta.get("annotations") if isinstance(meta.get("annotations"), dict) else {}
    return str(
        ann.get("workflows.core.eda.nokia.com/state")
        or ann.get("workflows.eda.nokia.com/state")
        or ""
    ).strip().lower()


def _workflow_result_text(row: dict[str, Any]) -> str:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    for key in ("result", "message", "summary", "output"):
        val = status.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _is_terminal_phase(phase: str) -> bool:
    if not phase:
        return False
    return phase in TERMINAL_PHASES or any(t in phase for t in ("fail", "error", "complete", "success"))


def _row_has_result_payload(row: dict[str, Any]) -> bool:
    status = row.get("status") if isinstance(row.get("status"), dict) else {}
    output = status.get("output") if isinstance(status.get("output"), dict) else {}
    if isinstance(output.get("details"), list) and output["details"]:
        return True
    if _workflow_result_text(row):
        return True
    return bool(status.get("result") or status.get("conditions"))


def _filter_rows_by_name(rows: list[dict[str, Any]], want: str) -> list[dict[str, Any]]:
    if not want:
        return rows
    needle = want.lower()
    out = [r for r in rows if _meta_name(r).lower() == needle]
    if out:
        return out
    out = [r for r in rows if needle in _meta_name(r).lower()]
    if out:
        return out
    return [r for r in rows if any(needle in str(v).lower() for v in (
        r.get("spec", {}).values() if isinstance(r.get("spec"), dict) else []
    ))]


def _workflow_input(outcome: dict[str, Any]) -> dict[str, Any]:
    wf_cr = outcome.get("workflow_cr") if isinstance(outcome.get("workflow_cr"), dict) else {}
    if not wf_cr and isinstance(outcome.get("input_cr"), dict):
        wf_cr = outcome["input_cr"]
    spec = wf_cr.get("spec") if isinstance(wf_cr.get("spec"), dict) else {}
    inp = spec.get("input") if isinstance(spec.get("input"), dict) else {}
    return dict(inp)


def _normalize_workflow_key(wf_key: str) -> str:
    key = (wf_key or "").strip().lower()
    for prefix in ("fabrics-", "fabric-", "workflows-"):
        if key.startswith(prefix):
            key = key[len(prefix):]
    return key


def _definition_name_set(wf_def: str, wf_key: str) -> set[str]:
    names: set[str] = set()
    for raw in (wf_def, wf_key, _normalize_workflow_key(wf_def), _normalize_workflow_key(wf_key)):
        val = (raw or "").strip().lower()
        if val:
            names.add(val)
    if wf_key:
        names.add(f"fabrics-{wf_key.strip().lower()}")
    return names


def _is_definition_only_name(name: str, wf_def: str, wf_key: str) -> bool:
    """True when name is a WorkflowDefinition id, not a runtime Workflow CR instance."""
    needle = (name or "").strip().lower()
    if not needle:
        return True
    return needle in _definition_name_set(wf_def, wf_key)


async def resolve_workflow_instance_name(
    execute: ExecuteFn,
    client: Any,
    *,
    workflow_name: str | None,
    workflow_definition: str | None,
    workflow_key: str | None,
    namespace: str | None,
) -> tuple[str, str | None]:
    """Resolve fabrics-islping-123 style instance name from recent workflow runs."""
    wf_def = (workflow_definition or "").strip()
    wf_key = _normalize_workflow_key(workflow_key or workflow_definition or "")
    name = (workflow_name or "").strip()
    ns = (namespace or "").strip() or None

    if name and not _is_definition_only_name(name, wf_def, wf_key):
        return name, ns

    wf_runs = await _try_tool(execute, client, "list_eda_workflow_runs", {"limit": 100})
    rows = _rows(wf_runs)
    type_needles = _definition_name_set(wf_def, wf_key)

    for row in rows:
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        row_name = str(row.get("name") or meta.get("name") or "").strip()
        if not row_name:
            continue
        row_ns = str(row.get(".namespace.name") or meta.get("namespace") or "").strip()
        if ns and row_ns and row_ns != ns:
            continue
        spec = row.get("spec") if isinstance(row.get("spec"), dict) else {}
        spec_type = str(spec.get("type") or "").strip().lower()
        if spec_type in type_needles or any(
            needle and needle in row_name.lower() for needle in type_needles
        ):
            return row_name, row_ns or ns

    return name or wf_def, ns


def _format_workflow_row_display(row: dict[str, Any], wf_key: str) -> dict[str, Any] | None:
    from eda_mcp_client.web.workflow_runs import format_workflow_cr_output_display

    disp = format_workflow_cr_output_display(row, wf_key=wf_key)
    if disp and disp.get("type") != "error":
        return disp
    return _format_tool_display("list_eda_workflow_runs", {"structuredContent": {"data": [row]}})


def _result_resource_type(outcome: dict[str, Any], wf_key: str) -> str | None:
    key = _normalize_workflow_key(wf_key)
    if key in DIAGNOSTIC_RESULT_RESOURCE_TYPES:
        return DIAGNOSTIC_RESULT_RESOURCE_TYPES[key]
    from eda_mcp_client.web.cr_catalog import resolve_cr

    cr = resolve_cr(key)
    return cr.key if cr else None


def _name_candidates(
    wf_name: str,
    wf_key: str,
    wf_def: str,
    inp: dict[str, Any],
) -> list[str]:
    names: list[str] = []
    for n in (wf_name, str(inp.get("name") or ""), wf_def, wf_key):
        n = (n or "").strip()
        if not n or n in names:
            continue
        if n != wf_name and _is_definition_only_name(n, wf_def, wf_key):
            continue
        names.append(n)
    if wf_name and wf_name not in names:
        names.insert(0, wf_name)
    for n in (wf_def, wf_key):
        n = (n or "").strip()
        if n and n not in names:
            names.append(n)
    return names


def _format_tool_display(tool_name: str, result: Any) -> dict[str, Any] | None:
    from eda_mcp_client.web.formatters import format_tool_display

    try:
        disp = format_tool_display(tool_name, result)
    except Exception:  # noqa: BLE001
        return None
    return disp if isinstance(disp, dict) else None


def _display_from_run_trace(trace: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    for entry in reversed(trace or []):
        name = str(entry.get("name") or "")
        if name not in RUN_DIAGNOSTIC_TOOLS and not name.startswith("run-") and name not in {
            "create-core-eda-nokia-com-v1-workflows",
        }:
            continue
        result = entry.get("result")
        if not isinstance(result, dict) or entry.get("error"):
            continue
        disp = _format_tool_display(name, result)
        if disp and disp.get("type") != "error":
            return disp, entry
    return None, None


async def _try_tool(
    execute: ExecuteFn,
    client: Any,
    tool_name: str,
    args: dict[str, Any] | None = None,
) -> Any:
    args = args or {}
    try:
        return await execute(client, tool_name, args)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc), "isError": True}


async def _fetch_workflow_results_pass(
    execute: ExecuteFn,
    client: Any,
    *,
    outcome: dict[str, Any],
    wf_name: str,
    wf_key: str,
    wf_def: str,
    inp: dict[str, Any],
    result_resource: str | None,
    trace: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """One retrieval pass. Returns diagnostic_rows, workflow_rows, terminal_seen."""
    diagnostic_rows: list[dict[str, Any]] = []
    workflow_rows: list[dict[str, Any]] = []
    terminal = False
    names = _name_candidates(wf_name, wf_key, wf_def, inp)

    for candidate in names:
        by_name = await _try_tool(execute, client, "get-diagnostic-results-by-name", {"name": candidate})
        trace.append({
            "name": "get-diagnostic-results-by-name",
            "arguments": {"name": candidate},
            "phase": "workflow-result",
            "result": by_name,
        })
        rows = _rows(by_name)
        if rows:
            diagnostic_rows = rows
            terminal = any(_is_terminal_phase(_workflow_phase(r)) or _row_has_result_payload(r) for r in rows)
            break

    if not diagnostic_rows:
        all_diag = await _try_tool(execute, client, "get-diagnostic-results", {})
        trace.append({
            "name": "get-diagnostic-results",
            "arguments": {},
            "phase": "workflow-result",
            "result": all_diag,
        })
        all_rows = _rows(all_diag)
        for candidate in names:
            filtered = _filter_rows_by_name(all_rows, candidate)
            if filtered:
                diagnostic_rows = filtered
                break
        if not diagnostic_rows and all_rows:
            diagnostic_rows = all_rows[:50]
        if diagnostic_rows:
            terminal = any(_is_terminal_phase(_workflow_phase(r)) or _row_has_result_payload(r) for r in diagnostic_rows)

    wf_runs = await _try_tool(execute, client, "list_eda_workflow_runs", {"limit": 100})
    trace.append({
        "name": "list_eda_workflow_runs",
        "arguments": {"limit": 100},
        "phase": "workflow-result",
        "result": wf_runs,
    })
    run_rows = _rows(wf_runs)
    for candidate in names:
        filtered = _filter_rows_by_name(run_rows, candidate)
        if filtered:
            workflow_rows = filtered
            break
    if workflow_rows and any(_is_terminal_phase(_workflow_phase(r)) or _row_has_result_payload(r) for r in workflow_rows):
        terminal = True

    if result_resource:
        list_args: dict[str, Any] = {"resource_type": result_resource, "max_display": 100}
        if inp.get("namespace"):
            list_args["namespace"] = str(inp["namespace"])
        if inp.get("fabric"):
            list_args["fabric"] = str(inp["fabric"])
        listed = await _try_tool(execute, client, "list_eda_resources", list_args)
        trace.append({
            "name": "list_eda_resources",
            "arguments": list_args,
            "phase": "workflow-result",
            "result": listed,
        })
        listed_rows = _rows(listed)
        for candidate in names:
            filtered = _filter_rows_by_name(listed_rows, candidate)
            if filtered:
                diagnostic_rows = filtered
                terminal = any(_row_has_result_payload(r) or _is_terminal_phase(_workflow_phase(r)) for r in filtered)
                break
        if not diagnostic_rows and listed_rows:
            diagnostic_rows = listed_rows
            terminal = any(_row_has_result_payload(r) or _is_terminal_phase(_workflow_phase(r)) for r in listed_rows)

    wf_ns = str(inp.get("namespace") or "").strip()
    if not wf_ns and isinstance(outcome.get("workflow_cr"), dict):
        wf_meta = outcome["workflow_cr"].get("metadata") or {}
        if isinstance(wf_meta, dict):
            wf_ns = str(wf_meta.get("namespace") or "").strip()
    for candidate in names:
        cr_args: dict[str, Any] = {"resource_type": "workflow", "name": candidate}
        if wf_ns:
            cr_args["namespace"] = wf_ns
        got = await _try_tool(execute, client, "get_eda_cr", cr_args)
        trace.append({
            "name": "get_eda_cr",
            "arguments": dict(cr_args),
            "phase": "workflow-result",
            "result": got,
        })
        got_rows = _rows(got)
        if got_rows:
            workflow_rows = got_rows
            if any(_is_terminal_phase(_workflow_phase(r)) or _row_has_result_payload(r) for r in got_rows):
                terminal = True
            break

    needs_direct_fetch = (
        wf_ns
        and (
            not workflow_rows
            or not any(_row_has_result_payload(r) for r in workflow_rows)
        )
    )
    if needs_direct_fetch:
        from eda_mcp_client.web.workflow_cr import (
            fetch_workflow_cr_via_kubectl,
            fetch_workflow_via_workflows_v1_api,
        )

        for candidate in names:
            row = await fetch_workflow_via_workflows_v1_api(candidate, wf_ns)
            fetch_name = "workflows-v1-get-workflow"
            if not row:
                row = await fetch_workflow_cr_via_kubectl(candidate, wf_ns)
                fetch_name = "kubectl-get-workflow"
            if not row:
                continue
            trace.append({
                "name": fetch_name,
                "arguments": {"name": candidate, "namespace": wf_ns},
                "phase": "workflow-result",
                "result": {"structuredContent": {"data": [row]}},
            })
            workflow_rows = [row]
            if _is_terminal_phase(_workflow_phase(row)) or _row_has_result_payload(row):
                terminal = True
            break

    return diagnostic_rows, workflow_rows, terminal


async def poll_workflow_execution_results(
    execute: ExecuteFn,
    client: Any,
    *,
    outcome: dict[str, Any],
    max_wait_sec: float = 30.0,
    poll_interval_sec: float = 2.0,
) -> dict[str, Any]:
    """Poll MCP/EDA for workflow run output after a successful apply."""
    trace: list[dict[str, Any]] = []
    displays: list[dict[str, Any]] = []

    run_trace = outcome.get("run_outcome", {}).get("trace") if isinstance(outcome.get("run_outcome"), dict) else None
    if not isinstance(run_trace, list):
        run_trace = outcome.get("trace") or []

    run_display, run_entry = _display_from_run_trace(run_trace)
    if run_display:
        displays.append(run_display)
        if run_entry:
            enriched = dict(run_entry)
            enriched["display"] = run_display
            enriched["phase"] = "workflow-result"
            trace.append(enriched)

    workflow_cr = outcome.get("workflow_cr") if isinstance(outcome.get("workflow_cr"), dict) else {}
    meta = workflow_cr.get("metadata") if isinstance(workflow_cr.get("metadata"), dict) else {}
    wf_name = str(meta.get("name") or "").strip()
    wf_def = str(outcome.get("workflow_definition") or "").strip()
    inp = _workflow_input(outcome)

    wf_key = str(outcome.get("workflow_key") or "").strip().lower()
    if not wf_key:
        spec = workflow_cr.get("spec") if isinstance(workflow_cr.get("spec"), dict) else {}
        wf_key = str(spec.get("type") or wf_def or "").strip().lower()

    if not wf_name or _is_definition_only_name(wf_name, wf_def, wf_key):
        resolved_name, resolved_ns = await resolve_workflow_instance_name(
            execute,
            client,
            workflow_name=wf_name or None,
            workflow_definition=wf_def or None,
            workflow_key=wf_key or None,
            namespace=str(inp.get("namespace") or meta.get("namespace") or "").strip() or None,
        )
        if resolved_name and not _is_definition_only_name(resolved_name, wf_def, wf_key):
            wf_name = resolved_name
            if not meta.get("name"):
                meta = dict(meta)
                meta["name"] = wf_name
                workflow_cr = dict(workflow_cr)
                workflow_cr["metadata"] = meta
        if resolved_ns:
            if not inp.get("namespace"):
                inp = dict(inp)
                inp["namespace"] = resolved_ns
            if not meta.get("namespace"):
                meta = dict(meta)
                meta["namespace"] = resolved_ns
                workflow_cr = dict(workflow_cr)
                workflow_cr["metadata"] = meta

    result_resource = _result_resource_type(outcome, wf_key)

    loop = asyncio.get_running_loop()
    deadline = loop.time() + max(0.0, max_wait_sec)
    diagnostic_rows: list[dict[str, Any]] = []
    workflow_rows: list[dict[str, Any]] = []
    notes: list[str] = []
    terminal = False
    if workflow_cr and _row_has_result_payload(workflow_cr):
        workflow_rows = [workflow_cr]
        if _is_terminal_phase(_workflow_phase(workflow_cr)):
            terminal = True
    pass_count = 0

    while True:
        pass_count += 1
        diag, wf, term = await _fetch_workflow_results_pass(
            execute, client,
            outcome=outcome,
            wf_name=wf_name,
            wf_key=wf_key,
            wf_def=wf_def,
            inp=inp,
            result_resource=result_resource,
            trace=trace,
        )
        if diag:
            diagnostic_rows = diag
        if wf:
            workflow_rows = wf
        if term:
            terminal = True
        has_payload = any(_row_has_result_payload(r) for r in diagnostic_rows) or any(
            _row_has_result_payload(r) for r in workflow_rows
        )
        if has_payload:
            break
        if max_wait_sec <= 0:
            break
        if loop.time() >= deadline:
            break
        await asyncio.sleep(max(0.5, poll_interval_sec))

    for entry in trace:
        if entry.get("display") or not entry.get("result"):
            continue
        disp = _format_tool_display(str(entry.get("name") or ""), entry["result"])
        if disp:
            entry["display"] = disp

    if diagnostic_rows:
        disp = _format_tool_display("get-diagnostic-results", {"structuredContent": {"data": diagnostic_rows}})
        if disp and disp.get("type") != "error":
            if not any(d.get("title") == disp.get("title") for d in displays if isinstance(d, dict)):
                displays.append(disp)
        notes.append(f"{len(diagnostic_rows)} diagnostic result(s)")
    elif workflow_rows:
        row = workflow_rows[0]
        disp = _format_workflow_row_display(row, wf_key)
        if disp and disp.get("type") != "error":
            if not any(d.get("title") == disp.get("title") for d in displays if isinstance(d, dict)):
                displays.append(disp)
        phase = _workflow_phase(row)
        output = (row.get("status") or {}).get("output") if isinstance(row.get("status"), dict) else {}
        detail_count = len(output.get("details") or []) if isinstance(output, dict) else 0
        if detail_count:
            notes.append(f"workflow output: {detail_count} result(s), state {phase or 'unknown'}")
        else:
            result_txt = _workflow_result_text(row)
            if result_txt:
                notes.append(f"workflow: {result_txt[:120]}")
            else:
                notes.append(f"workflow run state: {phase or 'unknown'}")

    if not displays and not run_display:
        if wf_def or wf_name:
            notes.append(
                f"No formatted output yet for {wf_name or wf_def}. "
                "Use **Get diagnostic results** to retry, or check the Workflow CR status in Resources."
            )
        else:
            notes.append(
                "Workflow started; no execution output yet (use Get diagnostic results or list workflow runs)."
            )

    return {
        "displays": displays,
        "trace": trace,
        "summary_note": " · ".join(notes) if notes else "",
        "diagnostic_rows": diagnostic_rows,
        "workflow_rows": workflow_rows,
        "terminal": terminal,
    }
