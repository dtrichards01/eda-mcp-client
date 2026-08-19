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



def test_build_workflow_cr_maps_spec_input():
    from eda_mcp_client.web.workflow_cr import build_workflow_cr
    wf_def = {'metadata': {'name': 'fabrics-islping'}, 'spec': {'namespaced': True, 'flowDefinitionResource': {'group': 'fabrics.eda.nokia.com', 'version': 'v1', 'kind': 'IslPing'}}}
    cr = build_workflow_cr(wf_def, {'namespace': 'eda', 'fabric': 'pod-1', 'count': 1})
    assert cr['kind'] == 'Workflow'
    assert cr['spec']['type'] == 'fabrics-islping'
    assert cr['spec']['input']['fabric'] == 'pod-1'


def test_start_workflow_diagnostic_uses_workflow_cr(monkeypatch):
    import asyncio
    from eda_mcp_client.web.workflow_definition_executor import start_workflow
    wf_def = {'metadata': {'name': 'fabrics-islping'}, 'spec': {'namespaced': True, 'flowDefinitionResource': {'group': 'fabrics.eda.nokia.com', 'version': 'v1', 'kind': 'IslPing'}}}
    async def fake_fetch(execute, client, name, **kwargs):
        return wf_def
    async def fake_execute(client, tool, args):
        raise AssertionError(tool)
    monkeypatch.setattr('eda_mcp_client.web.workflow_definition_executor.fetch_workflow_definition', fake_fetch)
    outcome = asyncio.run(start_workflow(fake_execute, object(), definition_name='islping', user_args={'namespace': 'eda', 'fabric': 'pod-1'}, dry_run=True))
    assert outcome['ok']
    assert outcome.get('workflow_cr')['kind'] == 'Workflow'
    assert 'trans-post-transaction' not in str(outcome.get('trace'))

def test_diagnostic_run_tool_mapping():
    from eda_mcp_client.web.workflow_cr import diagnostic_run_tool

    assert diagnostic_run_tool("islping") == "run-isl-ping"
    assert diagnostic_run_tool("ping") == "run-oam-ping"


def test_workflow_input_from_cr():
    from eda_mcp_client.web.workflow_cr import workflow_input_from_cr

    cr = {"spec": {"input": {"islSelectors": ["fabric = pod-1"]}}}
    assert workflow_input_from_cr(cr)["islSelectors"] == ["fabric = pod-1"]



def test_first_display_from_tool_result_empty_tables():
    from eda_mcp_client.web.chat import _first_display_from_tool_result

    result = {"reply": "Workflow **fabrics-islping** started.", "formatted_tables": []}
    display = _first_display_from_tool_result(result)
    assert display is not None
    assert display["type"] == "text"
    assert "fabrics-islping" in display["markdown"]


def test_format_start_workflow_executor_payload():
    from eda_mcp_client.web.formatters import format_tool_display

    payload = {
        "ok": True,
        "executor": True,
        "reply": "Workflow **ping** started.",
        "formatted_tables": [
            {"type": "text", "title": "Workflow ping", "summary": "Started", "markdown": "Workflow **ping** started."},
            {"type": "table", "title": "Diagnostic Results", "headers": ["Node"], "rows": [["leaf-1"]], "markdown": "| Node |\n| --- |\n| leaf-1 |"},
        ],
    }
    disp = format_tool_display("start_workflow", payload)
    assert disp["type"] == "table"
    assert disp["rows"] == [["leaf-1"]]


def test_format_diagnostic_workflow_run_display_includes_exec_tables():
    from eda_mcp_client.web.workflow_prompt_catalog import format_diagnostic_workflow_run_display

    payload = {
        "ok": True,
        "executor": True,
        "workflow": "islping",
        "workflow_definition": "fabrics-islping",
        "outcome": {"summary": "Workflow **fabrics-islping** started."},
        "formatted_tables": [
            {
                "type": "table",
                "title": "fabrics-islping — wf-1",
                "headers": ["Link / Target", "Success"],
                "rows": [["isl-a", "yes"]],
                "markdown": "| Link / Target | Success |\n| --- | --- |\n| isl-a | yes |",
            },
        ],
    }
    disp = format_diagnostic_workflow_run_display(payload)
    assert disp["type"] == "table"
    assert disp["rows"] == [["isl-a", "yes"]]


def test_list_eda_toponodes_uses_cr_list_cards():
    from eda_mcp_client.web.formatters import format_tool_display

    rows = [{
        "kind": "TopoNode",
        "name": "leaf-1",
        "metadata": {"namespace": "eda", "name": "leaf-1"},
        "status": {"sync-state": "Synced"},
    }]
    result = {"structuredContent": {"data": rows}}
    disp = format_tool_display("list_eda_toponodes", result)
    assert disp["type"] == "cr_list_cards"
    assert disp["cards"][0]["name"] == "leaf-1"
