"""Tests for start_workflow execution import path."""
import inspect

from eda_mcp_client.web import chat as chat_mod


def test_run_workflow_definition_tool_imports_try_start_workflow():
    src = inspect.getsource(chat_mod._run_workflow_definition_tool)
    assert "try_start_workflow" in src
    assert "try_start_workflow" in dir(chat_mod) or hasattr(chat_mod, "try_start_workflow")

def test_build_workflow_input_cr_rejects_template_gvk():
    from eda_mcp_client.web.workflow_definition_executor import build_workflow_input_cr

    wf_def = {
        "metadata": {"name": "broken-islping"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {"group": "fabrics.eda.nokia.com", "version": "v1", "kind": "{{gvk}}"},
        },
    }
    try:
        build_workflow_input_cr(wf_def, {"namespace": "eda"})
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "{{" in str(exc)


def test_build_workflow_input_cr_has_real_gvk_for_islping():
    from eda_mcp_client.web.workflow_definition_executor import build_workflow_input_cr

    wf_def = {
        "metadata": {"name": "fabrics-islping"},
        "spec": {
            "namespaced": True,
            "flowDefinitionResource": {"group": "fabrics.eda.nokia.com", "version": "v1", "kind": "IslPing"},
        },
    }
    cr = build_workflow_input_cr(wf_def, {"namespace": "eda", "fabric": "pod-1"})
    assert cr["apiVersion"] == "fabrics.eda.nokia.com/v1"
    assert cr["kind"] == "IslPing"
    assert "{{" not in cr["apiVersion"]
    assert "{{" not in cr["kind"]

