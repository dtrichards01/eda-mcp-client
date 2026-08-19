"""Chat API workflow state coercion (workflow_applied must not be bool)."""
from eda_mcp_client.web.app import ChatRequest


def test_workflow_applied_bool_coerced():
    req = ChatRequest.model_validate({
        "messages": [{"role": "user", "content": "show interfaces"}],
        "workflow_applied": True,
    })
    assert req.workflow_applied is None


def test_workflow_pending_dict_ok():
    pending = {"workflow_definition": "islping", "workflow_cr": {"metadata": {"name": "x"}}}
    req = ChatRequest.model_validate({
        "messages": [{"role": "user", "content": "hi"}],
        "workflow_pending": pending,
    })
    assert req.workflow_pending == pending
