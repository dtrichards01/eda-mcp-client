# Alarm-triggered workflow automation

Poll active EDA alarms and automatically start diagnostic WorkflowDefinitions when mapping rules match.

## MCP tools (chat / `/api/tools/call`)

| Tool | Purpose |
|------|---------|
| `list_alarm_workflow_mappings` | Show alarm regex ? workflow rules |
| `trigger_workflow_for_alarm` | Match alarm (by id or payload) and start workflow |
| `run_diagnostic_workflow` | Direct invoke: ping, routetrace, checkinterfaces, ? |
| `list_diagnostic_workflows` | Catalog + cluster-resolved WorkflowDefinition names |

### Example calls

```bash
cd ~/Projects/eda-mcp-client
uv run eda-mcp call-tool list_alarm_workflow_mappings --arguments '{}'
uv run eda-mcp call-tool list_diagnostic_workflows --arguments '{}'
uv run eda-mcp call-tool run_diagnostic_workflow --arguments '{"workflow":"ping","arguments":{"namespace":"eda","node":"leaf-1"},"dry_run":true}'
uv run eda-mcp call-tool trigger_workflow_for_alarm --arguments '{"alarm":{"name":"BGP-Session-Down","severity":"critical","resource":"node/leaf-1","cleared":"false","namespace":"eda"},"dry_run":true}'
```

## Monitor CLI

```bash
# Example config
uv run eda-alarm-monitor --print-config > data/alarm_monitor.yaml

# Single poll (debug)
uv run eda-alarm-monitor --config data/alarm_monitor.yaml --once

# Background loop
uv run eda-alarm-monitor --config data/alarm_monitor.yaml --interval 60 --cooldown 300

# Or via main CLI
uv run eda-mcp monitor --config data/alarm_monitor.yaml
```

## Config (`data/alarm_monitor.yaml`)

```yaml
poll_interval_seconds: 60
cooldown_seconds: 300
dry_run: false
enabled: true
rules:
  - alarm_pattern: "BGP.*Down"
    workflow: checkdefaultbgppeers
    severity: [critical, major]
  - alarm_pattern: "Interface.*"
    workflow: checkinterfaces
```

Workflow keys are resolved against cluster `WorkflowDefinition` CRs (by kind alias). Override `workflow_args` per rule to pin namespace/node/fabric.

## State

SQLite DB (default): `data/alarm_monitor.db` ? trigger history + dedupe keys (`namespace|alarm_id|workflow`).

## Web API (optional)

- `GET /api/alarm-monitor/status` ? config summary + recent triggers
- `POST /api/alarm-monitor/poll-once` ? single poll cycle

## Diagnostic workflows supported

edgeping, systemping, routetrace, routelookup, attachmentlookup, checkdefaultbgppeers, techsupport, ping, checkinterfaces, islping
