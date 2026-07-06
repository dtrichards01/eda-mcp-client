"""Tests for workflow catalog chat routing."""
from eda_mcp_client.web.prompt_tools import plan_workflow_catalog_prefetch, plan_prompt_prefetch
from eda_mcp_client.web.tool_router import auto_tool_calls_for_query


def test_bare_run_lists_catalog():
    calls = plan_workflow_catalog_prefetch("run")
    assert calls and calls[0]["name"] == "list_eda_workflow_catalog"


def test_list_workflows_catalog():
    calls = plan_workflow_catalog_prefetch("list workflows")
    assert calls and calls[0]["name"] == "list_eda_workflow_catalog"


def test_list_workflow_definitions():
    calls = plan_workflow_catalog_prefetch("list workflow definitions")
    assert calls and calls[0]["name"] == "list_eda_resources"
    assert calls[0]["arguments"]["resource_type"] == "workflowdefinition"


def test_generic_run_prompt():
    calls = plan_prompt_prefetch("run deploy-fabric fabric_name=f1 fabric_namespace=eda")
    assert calls and calls[0]["name"] == "run_eda_prompt"
    assert calls[0]["arguments"]["name"] == "deploy-fabric"


def test_auto_router_prefers_catalog():
    calls = auto_tool_calls_for_query("workflows help")
    assert calls and calls[0]["name"] == "list_eda_workflow_catalog"


def test_bare_workflows_lists_catalog():
    calls = auto_tool_calls_for_query("workflows")
    assert calls and calls[0]["name"] == "list_eda_workflow_catalog"


if __name__ == "__main__":
    test_bare_run_lists_catalog()
    test_list_workflows_catalog()
    test_list_workflow_definitions()
    test_generic_run_prompt()
    test_auto_router_prefers_catalog()
    test_bare_workflows_lists_catalog()
    print("workflow catalog tests OK")
