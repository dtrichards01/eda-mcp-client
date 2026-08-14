"""Formatter coverage for Tools tab MCP tools."""
from eda_mcp_client.web.formatters import format_tool_display
from eda_mcp_client.web.workflow_runs import format_workflow_run_list_display, workflow_run_row


def test_resource_counts_table_maps_kind_to_count():
    rows = [
        {
            ".namespace.name": "ns1",
            "group": "core.eda.nokia.com",
            "version": "v1",
            "kind": "TopoNode",
            "count": 12,
        },
        {
            ".namespace.name": "ns1",
            "group": "interfaces.eda.nokia.com",
            "version": "v1",
            "kind": "Interface",
            "count": 216,
        },
    ]
    disp = format_tool_display("resources-counts", {"structuredContent": {"data": rows}})
    assert disp["type"] == "table"
    assert disp["headers"] == ["Namespace", "Group", "Version", "Kind", "Count"]
    assert disp["rows"][0][-1] == "12"
    assert "228 instance(s)" in disp["summary"]


def test_workflow_run_row_and_display():
    sample = {
        "name": "ping-1",
        "metadata": {"name": "ping-1", "namespace": "eda"},
        "spec": {
            "workflowDefinitionRef": {"name": "oam-ping-gvk"},
        },
        "status": {
            "phase": "Succeeded",
            "state": "Complete",
            "startTime": "2026-08-14T10:00:00Z",
            "completionTime": "2026-08-14T10:00:05Z",
        },
    }
    row = workflow_run_row(sample)
    assert row[1] == "ping-1"
    assert row[2] == "Succeeded"
    disp = format_workflow_run_list_display([sample])
    assert disp["type"] == "table"
    assert "ping-1" in disp["markdown"]


def test_list_workflows_empty_text():
    disp = format_tool_display("list-workflows", {"structuredContent": {"data": []}})
    assert disp["type"] == "text"
    assert "No workflow runs" in disp["summary"]


def test_list_custom_resource_names_table():
    rows = [
        {"name": "toponode.core.eda.nokia.com", ".namespace.name": "eda-system"},
    ]
    disp = format_tool_display("list-custom-resource-names", {"structuredContent": {"data": rows}})
    assert disp["type"] == "table"
    assert disp["headers"][0] == "Schema Name"

def test_list_deviations_empty_message():
    disp = format_tool_display("list-deviations", {"structuredContent": {"data": []}})
    assert disp["type"] == "text"
    assert "No deviations" in disp["summary"]


def test_custom_resource_schema_properties_table():
    disp = format_tool_display(
        "get-custom-resource-schema",
        {
            "structuredContent": {
                "jsonSchema": {
                    "title": "TopoNode",
                    "description": "A topo node",
                    "properties": {
                        "spec": {"type": "object", "description": "Spec"},
                        "name": {"type": "string"},
                    },
                    "required": ["name"],
                },
            },
        },
    )
    assert disp["type"] == "table"
    assert "name" in disp["markdown"]
