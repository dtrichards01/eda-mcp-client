"""MCP tool implementations for alarm-triggered workflows."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from eda_mcp_client.alarm_monitor.diagnostics import (
    get_diagnostic_workflow,
    list_diagnostic_workflows,
    resolve_diagnostic_definition_name,
    validate_workflow_args,
)
from eda_mcp_client.alarm_monitor.mappings import (
    DEFAULT_ALARM_WORKFLOW_RULES,
    build_workflow_args_for_alarm,
    list_alarm_workflow_mappings,
    match_alarm_to_rules,
    match_alarm_to_workflow,
    normalize_alarm,
)
from eda_mcp_client.alarm_monitor.state import TriggerStore
from eda_mcp_client.web.workflow_definition_executor import start_workflow

ExecuteFn = Callable[[Any, str, dict[str, Any]], Awaitable[Any]]


def _rows(result: Any) -> list[dict[str, Any]]:
    if not isinstance(result, dict):
        return []
    data = result.get("structuredContent") or result
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return [r for r in data["data"] if isinstance(r, dict)]
    return []


async def fetch_active_alarms(execute: ExecuteFn, client: Any) -> list[dict[str, Any]]:
    result = await execute(client, "query_eda_view", {"view": "alarms_active"})
    return _rows(result)


async def fetch_alarm_by_id(
    execute: ExecuteFn,
    client: Any,
    alarm_id: str,
    *,
    namespace: str | None = None,
) -> dict[str, Any] | None:
    filters: dict[str, Any] = {"name": alarm_id}
    if namespace:
        filters["namespace"] = namespace
    result = await execute(client, "query_eda_view", {"view": "alarms_active", "filters": filters})
    rows = _rows(result)
    if not rows:
        return None
    if namespace:
        for row in rows:
            norm = normalize_alarm(row)
            if norm.get("namespace") == namespace:
                return norm
    return normalize_alarm(rows[0])


async def fetch_workflow_definitions(execute: ExecuteFn, client: Any) -> list[dict[str, Any]]:
    result = await execute(client, "list_eda_resources", {"resource_type": "workflowdefinition"})
    return _rows(result)


async def tool_list_alarm_workflow_mappings(
    *,
    rules: list | None = None,
) -> dict[str, Any]:
    mappings = list_alarm_workflow_mappings(rules or DEFAULT_ALARM_WORKFLOW_RULES)
    return {
        "count": len(mappings),
        "mappings": mappings,
        "display": {
            "type": "table",
            "title": "Alarm ? Workflow Mappings",
            "headers": ["Pattern", "Workflow", "Severity", "Description"],
            "rows": [
                [m["alarm_pattern"], m["workflow"], ", ".join(m["severity"]) or "any", m["description"]]
                for m in mappings
            ],
            "summary": f"{len(mappings)} mapping rule(s)",
        },
    }


async def tool_list_diagnostic_workflows(
    execute: ExecuteFn,
    client: Any,
) -> dict[str, Any]:
    catalog = list_diagnostic_workflows()
    definitions = await fetch_workflow_definitions(execute, client)
    for item in catalog:
        resolved = resolve_diagnostic_definition_name(item["key"], definitions)
        item["resolved_definition"] = resolved
    return {
        "count": len(catalog),
        "workflows": catalog,
        "display": {
            "type": "table",
            "title": "Diagnostic Workflows",
            "headers": ["Key", "Kind", "Required Inputs", "Resolved Definition"],
            "rows": [
                [
                    w["key"],
                    w["kind"],
                    ", ".join(w["required_inputs"]),
                    w.get("resolved_definition") or "?",
                ]
                for w in catalog
            ],
            "summary": f"{len(catalog)} diagnostic workflow(s)",
        },
    }


async def tool_run_diagnostic_workflow(
    execute: ExecuteFn,
    client: Any,
    *,
    workflow: str,
    arguments: dict[str, Any] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    wf_key = workflow.strip().lower()
    missing = validate_workflow_args(wf_key, arguments or {})
    if missing:
        return {
            "ok": False,
            "error": f"Missing required arguments: {', '.join(missing)}",
            "workflow": wf_key,
        }
    definitions = await fetch_workflow_definitions(execute, client)
    def_name = resolve_diagnostic_definition_name(wf_key, definitions)
    if not def_name:
        return {
            "ok": False,
            "error": f"Could not resolve WorkflowDefinition for `{workflow}` in cluster catalog",
            "workflow": wf_key,
        }
    outcome = await start_workflow(
        execute,
        client,
        definition_name=def_name,
        user_args=arguments or {},
        dry_run=bool(dry_run),
    )
    return {
        "ok": bool(outcome.get("ok")),
        "workflow": wf_key,
        "workflow_definition": def_name,
        "dry_run": dry_run,
        "outcome": outcome,
    }


async def tool_trigger_workflow_for_alarm(
    execute: ExecuteFn,
    client: Any,
    *,
    alarm_id: str | None = None,
    alarm: dict[str, Any] | None = None,
    workflow: str | None = None,
    dry_run: bool = True,
    cooldown_seconds: int = 0,
    store: TriggerStore | None = None,
    rules: list | None = None,
) -> dict[str, Any]:
    active_rules = rules or DEFAULT_ALARM_WORKFLOW_RULES
    normalized: dict[str, Any] | None = None
    if alarm:
        normalized = normalize_alarm(alarm)
    elif alarm_id:
        normalized = await fetch_alarm_by_id(execute, client, alarm_id)
    if not normalized:
        return {"ok": False, "error": "Alarm not found or not provided"}

    rule = None
    if workflow:
        wf_key = workflow.strip().lower()
        from eda_mcp_client.alarm_monitor.diagnostics import resolve_diagnostic_key

        wf_key = resolve_diagnostic_key(wf_key) or wf_key
        rule = next((r for r in active_rules if r.workflow == wf_key), None)
        if not rule:
            from eda_mcp_client.alarm_monitor.mappings import AlarmWorkflowRule

            rule = AlarmWorkflowRule(alarm_pattern=".*", workflow=wf_key)
    else:
        rule = match_alarm_to_workflow(normalized, active_rules)
    if not rule:
        return {
            "ok": False,
            "error": "No workflow mapping matched this alarm",
            "alarm": normalized,
            "candidates": list_alarm_workflow_mappings(active_rules),
        }

    wf_args = build_workflow_args_for_alarm(normalized, rule)
    missing = validate_workflow_args(rule.workflow, wf_args)
    if missing:
        return {
            "ok": False,
            "error": f"Alarm context missing required workflow args: {', '.join(missing)}",
            "alarm": normalized,
            "workflow": rule.workflow,
            "workflow_args": wf_args,
        }

    trigger_store = store or TriggerStore()
    if cooldown_seconds > 0 and trigger_store.is_in_cooldown(
        normalized["alarm_id"],
        rule.workflow,
        namespace=normalized.get("namespace", ""),
        cooldown_seconds=cooldown_seconds,
    ):
        return {
            "ok": False,
            "skipped": True,
            "reason": "cooldown",
            "alarm": normalized,
            "workflow": rule.workflow,
        }

    definitions = await fetch_workflow_definitions(execute, client)
    def_name = resolve_diagnostic_definition_name(rule.workflow, definitions)
    if not def_name:
        return {
            "ok": False,
            "error": f"WorkflowDefinition not found for `{rule.workflow}`",
            "alarm": normalized,
        }

    outcome = await start_workflow(
        execute,
        client,
        definition_name=def_name,
        user_args=wf_args,
        dry_run=bool(dry_run),
    )
    success = bool(outcome.get("ok"))
    tx_id = outcome.get("transaction_id")
    trigger_store.record_trigger(
        alarm_id=normalized["alarm_id"],
        workflow=rule.workflow,
        namespace=normalized.get("namespace", ""),
        workflow_definition=def_name,
        success=success,
        transaction_id=str(tx_id) if tx_id is not None else None,
        error=None if success else str(outcome.get("error") or "workflow failed"),
        alarm_snapshot=normalized,
    )
    return {
        "ok": success,
        "alarm": normalized,
        "workflow": rule.workflow,
        "workflow_definition": def_name,
        "workflow_args": wf_args,
        "dry_run": dry_run,
        "outcome": outcome,
    }
