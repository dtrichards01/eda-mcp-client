"""Tests for WorkflowDefinition execution routing."""
from eda_mcp_client.web.prompt_tools import MCP_PROMPT_NAMES, plan_prompt_prefetch


def test_run_workflow_definition_explicit():
    calls = plan_prompt_prefetch("run workflow fabrics-islping name=ping1 namespace=eda")
    assert calls and calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "fabrics-islping"
    assert calls[0]["arguments"]["arguments"]["name"] == "ping1"


def test_run_mcp_prompt_not_workflow_def():
    calls = plan_prompt_prefetch("run create-fabric fabric_name=f1 fabric_namespace=eda")
    assert calls and calls[0]["name"] == "run_eda_prompt"


def test_run_unknown_name_routes_workflow_def():
    calls = plan_prompt_prefetch("run fabrics-islping name=ping1 namespace=eda")
    assert calls and calls[0]["name"] == "start_workflow"
    assert "create-fabric" in MCP_PROMPT_NAMES


if __name__ == "__main__":
    test_run_workflow_definition_explicit()
    test_run_mcp_prompt_not_workflow_def()
    test_run_unknown_name_routes_workflow_def()
    print("workflow definition tests OK")
