"""Tests for start_workflow tool routing."""
from eda_mcp_client.web.prompt_tools import plan_prompt_prefetch


def test_start_workflow_command():
    calls = plan_prompt_prefetch("start workflow oam-ping-gvk name=ping1 namespace=eda")
    assert calls and calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "oam-ping-gvk"
    assert calls[0]["arguments"]["arguments"]["name"] == "ping1"


def test_start_workflow_hyphen():
    calls = plan_prompt_prefetch("start-workflow fabrics-islping name=isl1 namespace=eda")
    assert calls and calls[0]["name"] == "start_workflow"
    assert calls[0]["arguments"]["name"] == "fabrics-islping"


def test_run_workflow_uses_start_workflow():
    calls = plan_prompt_prefetch("run workflow routing-systemping name=p1 namespace=eda")
    assert calls and calls[0]["name"] == "start_workflow"


if __name__ == "__main__":
    test_start_workflow_command()
    test_start_workflow_hyphen()
    test_run_workflow_uses_start_workflow()
    print("start_workflow tests OK")
