"""Tests for diagnostic workflow chat phrase routing."""
from eda_mcp_client.web.prompt_tools import plan_prompt_prefetch
from eda_mcp_client.web.workflow_prompt_catalog import (
    parse_diagnostic_workflow_query,
    plan_diagnostic_workflow_prefetch,
)


def test_edgeping_node():
    parsed = parse_diagnostic_workflow_query("edgeping leaf-1")
    assert parsed
    key, args = parsed
    assert key == "edgeping"
    assert args["node"] == "leaf-1"


def test_prefetch_routes_start_workflow():
    calls = plan_diagnostic_workflow_prefetch("edgeping leaf-1")
    assert calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "edgeping"
    assert calls[0]["arguments"]["dry_run"] is False


def test_list_routes_mcp_prompts():
    calls = plan_diagnostic_workflow_prefetch("list diagnostic workflows")
    assert calls[0]["name"] == "list_diagnostic_workflows"


def test_run_prefix_prefetch():
    calls = plan_prompt_prefetch("run edgeping leaf-1")
    assert calls and calls[0]["name"] == "start_workflow"


def test_islping_pod_prefetch():
    calls = plan_diagnostic_workflow_prefetch("islping pod-1")
    assert calls
    assert calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "islping"
    assert calls[0]["arguments"]["arguments"].get("fabric") == "pod-1"


def test_islping_run_fabric_kv_prefetch():
    calls = plan_prompt_prefetch("run islping fabric=pod-1")
    assert calls and calls[0]["name"] == "start_workflow"

def test_islping_run_namespace_fabric_kv_prefetch():
    calls = plan_prompt_prefetch("run islping namespace=eda fabric=pod-1")
    assert calls and calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "islping"
    inner = calls[0]["arguments"]["arguments"]
    assert inner.get("namespace") == "eda"
    assert inner.get("fabric") == "pod-1"

def test_run_prompt_islping_routes_start_workflow():
    calls = plan_prompt_prefetch("run prompt islping namespace=eda fabric=pod-1")
    assert calls and calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "islping"


def test_deploy_fabric_still_run_eda_prompt():
    calls = plan_prompt_prefetch("run deploy-fabric fabric_name=pod-1 fabric_namespace=eda")
    assert calls and calls[0]["name"] == "run_eda_prompt"

