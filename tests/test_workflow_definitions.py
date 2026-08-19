"""Workflow definition list formatting."""
from eda_mcp_client.web.workflow_definitions import (
    WORKFLOW_DEFINITION_HEADERS,
    format_workflow_definition_list_display,
    resolve_workflow_definition_name,
    workflow_definition_row,
)

SAMPLE = {
    "name": "oam-ping-gvk",
    "metadata": {"name": "oam-ping-gvk", "namespace": "eda-system"},
    "spec": {
        "namespaced": True,
        "flowDefinitionResource": {
            "group": "oam.eda.nokia.com",
            "version": "v1",
            "kind": "Ping",
        },
    },
}


def test_workflow_definition_row_matches_eda_columns():
    row = workflow_definition_row(SAMPLE)
    assert row[0] == "oam.eda.nokia.com"
    assert row[1] == "v1"
    assert row[2] == "Ping"
    assert row[3] == "True"
    assert row[4] == "Ping"
    assert row[5] == "oam-ping-gvk"


def test_format_list_display():
    display = format_workflow_definition_list_display([SAMPLE])
    assert display["summary"] == "1 workflow definition(s)"
    assert "oam-ping-gvk" in display["markdown"]
    assert WORKFLOW_DEFINITION_HEADERS[2] == "Kind"


def test_resolve_by_kind():
    rows = [SAMPLE, {
        "name": "fabrics-islping",
        "metadata": {"name": "fabrics-islping"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {"group": "fabrics.eda.nokia.com", "version": "v1", "kind": "IslPing"},
        },
    }]
    assert resolve_workflow_definition_name("Ping", rows) == "oam-ping-gvk"
    assert resolve_workflow_definition_name("isl-ping", rows) == "fabrics-islping"


if __name__ == "__main__":
    test_workflow_definition_row_matches_eda_columns()
    test_format_list_display()
    test_resolve_by_kind()
    print("workflow definitions tests OK")

def test_islping_does_not_resolve_to_ping_slug():
    rows = [SAMPLE, {
        "name": "fabrics-islping",
        "metadata": {"name": "fabrics-islping"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {"group": "fabrics.eda.nokia.com", "version": "v1", "kind": "IslPing"},
        },
    }]
    assert resolve_workflow_definition_name("islping", rows) == "fabrics-islping"
    assert resolve_workflow_definition_name("isl-ping", rows) == "fabrics-islping"

