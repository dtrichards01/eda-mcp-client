"""Workflow result retrieval helpers."""
import asyncio

from eda_mcp_client.web.workflow_results import poll_workflow_execution_results


def _islping_output_row(name: str = "wf-1", namespace: str = "ns1") -> dict:
    return {
        "metadata": {"name": name, "namespace": namespace},
        "kind": "Workflow",
        "spec": {"type": "fabrics-islping"},
        "status": {
            "output": {
                "details": [{
                    "name": "isl-leaf-1-spine-1",
                    "success": True,
                    "details": {
                        "sent": 1,
                        "received": 1,
                        "averageTimeNanoseconds": 1_000_000,
                        "minTimeNanoseconds": 1_000_000,
                        "maxTimeNanoseconds": 1_000_000,
                        "totalTimeNanoseconds": 2_000_000,
                    },
                }],
            },
        },
    }


def test_fetch_runs_at_least_once_with_zero_wait():
    calls = []

    async def fake_execute(_client, name, args):
        calls.append(name)
        if name == "get-diagnostic-results":
            return {"structuredContent": {"data": [{"name": "wf-1", "status": {"phase": "Succeeded", "result": "ok"}}]}}
        return {"structuredContent": {"data": []}}

    outcome = {
        "workflow_definition": "fabrics-islping",
        "workflow_key": "islping",
        "workflow_cr": {"metadata": {"name": "islping-123", "namespace": "eda"}, "spec": {"type": "fabrics-islping", "input": {"fabric": "pod-1"}}},
    }
    polled = asyncio.run(
        poll_workflow_execution_results(fake_execute, object(), outcome=outcome, max_wait_sec=0)
    )
    assert calls
    assert polled.get("diagnostic_rows")
    assert polled.get("displays")
    assert "diagnostic result" in polled.get("summary_note", "").lower()


def test_islping_workflow_cr_from_get_eda_cr_formats_output():
  calls: list[tuple[str, dict]] = []
  terminal_row = {
      "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
      "status": {"phase": "Completed"},
  }
  full_row = _islping_output_row("fabrics-islping-123", "clab-ns")

  async def fake_execute(_client, name, args):
      calls.append((name, args))
      if name == "list_eda_workflow_runs":
          return {"structuredContent": {"data": [terminal_row]}}
      if name == "get_eda_cr":
          return {"structuredContent": {"data": [full_row]}}
      return {"structuredContent": {"data": []}}

  outcome = {
      "workflow_definition": "fabrics-islping",
      "workflow_key": "islping",
      "workflow_cr": {
          "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
          "spec": {"type": "fabrics-islping", "input": {}},
      },
  }
  polled = asyncio.run(
      poll_workflow_execution_results(fake_execute, object(), outcome=outcome, max_wait_sec=0)
  )
  cr_calls = [args for name, args in calls if name == "get_eda_cr"]
  assert cr_calls
  assert cr_calls[0].get("namespace") == "clab-ns"
  assert polled.get("displays")
  assert polled["displays"][0].get("type") == "table"
  assert "fabrics-islping" in str(polled["displays"][0].get("title") or "")


def test_resolve_workflow_instance_from_definition_only():
    rows = [
        {
            "metadata": {"name": "fabrics-islping-1787088099", "namespace": "eda"},
            "spec": {"type": "fabrics-islping"},
        },
        {
            "metadata": {"name": "fabrics-islping-111", "namespace": "eda"},
            "spec": {"type": "fabrics-islping"},
        },
    ]

    async def fake_execute(_client, name, _args):
        if name == "list_eda_workflow_runs":
            return {"structuredContent": {"data": rows}}
        return {"structuredContent": {"data": []}}

    from eda_mcp_client.web.workflow_results import resolve_workflow_instance_name

    name, ns = asyncio.run(
        resolve_workflow_instance_name(
            fake_execute,
            object(),
            workflow_name="fabrics-islping",
            workflow_definition="fabrics-islping",
            workflow_key="islping",
            namespace="eda",
        )
    )
    assert name == "fabrics-islping-1787088099"
    assert ns == "eda"


def test_poll_resolves_definition_name_to_instance():
    terminal_row = {
        "metadata": {"name": "fabrics-islping-1787088099", "namespace": "eda"},
        "status": {"phase": "Completed"},
    }
    full_row = _islping_output_row("fabrics-islping-1787088099", "eda")

    async def fake_execute(_client, name, args):
        if name == "list_eda_workflow_runs":
            return {"structuredContent": {"data": [terminal_row]}}
        if name == "get_eda_cr":
            return {"structuredContent": {"data": [full_row]}}
        return {"structuredContent": {"data": []}}

    outcome = {
        "workflow_definition": "fabrics-islping",
        "workflow_key": "islping",
        "workflow_cr": {
            "metadata": {"name": "fabrics-islping", "namespace": "eda"},
            "spec": {"type": "fabrics-islping", "input": {}},
        },
    }
    polled = asyncio.run(
        poll_workflow_execution_results(fake_execute, object(), outcome=outcome, max_wait_sec=0)
    )
    assert polled.get("displays")
    assert "No formatted output yet" not in str(polled.get("summary_note") or "")


def test_islping_workflow_cr_from_workflows_v1_api_formats_output(monkeypatch):
    terminal_row = {
        "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
        "status": {"phase": "Completed"},
    }
    full_row = _islping_output_row("fabrics-islping-123", "clab-ns")

    async def fake_v1(name, namespace, **kwargs):
        assert name == "fabrics-islping-123"
        assert namespace == "clab-ns"
        return full_row

    monkeypatch.setattr(
        "eda_mcp_client.web.workflow_cr.fetch_workflow_via_workflows_v1_api",
        fake_v1,
    )

    async def fake_execute(_client, name, args):
        if name == "list_eda_workflow_runs":
            return {"structuredContent": {"data": [terminal_row]}}
        return {"structuredContent": {"data": []}}

    outcome = {
        "workflow_definition": "fabrics-islping",
        "workflow_key": "islping",
        "workflow_cr": {
            "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
            "spec": {"type": "fabrics-islping", "input": {}},
        },
    }
    polled = asyncio.run(
        poll_workflow_execution_results(fake_execute, object(), outcome=outcome, max_wait_sec=0)
    )
    assert polled.get("displays")
    assert polled["displays"][0].get("type") == "table"
    assert "fabrics-islping" in str(polled["displays"][0].get("title") or "")
    assert any(e.get("name") == "workflows-v1-get-workflow" for e in polled.get("trace") or [])


def test_islping_workflow_cr_from_kubectl_fallback_formats_output(monkeypatch):
    terminal_row = {
        "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
        "status": {"phase": "Completed"},
    }
    full_row = _islping_output_row("fabrics-islping-123", "clab-ns")

    async def fake_v1(_name, _namespace, **kwargs):
        return None

    monkeypatch.setattr(
        "eda_mcp_client.web.workflow_cr.fetch_workflow_via_workflows_v1_api",
        fake_v1,
    )

    async def fake_kubectl(name, namespace):
        assert name == "fabrics-islping-123"
        assert namespace == "clab-ns"
        return full_row

    monkeypatch.setattr(
        "eda_mcp_client.web.workflow_cr.fetch_workflow_cr_via_kubectl",
        fake_kubectl,
    )

    async def fake_execute(_client, name, args):
        if name == "list_eda_workflow_runs":
            return {"structuredContent": {"data": [terminal_row]}}
        return {"structuredContent": {"data": []}}

    outcome = {
        "workflow_definition": "fabrics-islping",
        "workflow_key": "islping",
        "workflow_cr": {
            "metadata": {"name": "fabrics-islping-123", "namespace": "clab-ns"},
            "spec": {"type": "fabrics-islping", "input": {}},
        },
    }
    polled = asyncio.run(
        poll_workflow_execution_results(fake_execute, object(), outcome=outcome, max_wait_sec=0)
    )
    assert polled.get("displays")
    assert polled["displays"][0].get("type") == "table"
    assert "fabrics-islping" in str(polled["displays"][0].get("title") or "")
    assert "86" not in str(polled.get("summary_note") or "")  # sanity — not the no-output message
    assert "No formatted output yet" not in str(polled.get("summary_note") or "")


def test_poll_keeps_waiting_until_workflow_output_payload():
  calls = 0
  terminal_row = {
      "metadata": {"name": "wf-1", "namespace": "ns1"},
      "status": {"phase": "Completed"},
  }
  full_row = _islping_output_row()

  async def fake_execute(_client, name, _args):
      nonlocal calls
      calls += 1
      if name == "list_eda_workflow_runs":
          return {"structuredContent": {"data": [terminal_row]}}
      if name == "get_eda_cr" and calls >= 2:
          return {"structuredContent": {"data": [full_row]}}
      if name == "get_eda_cr":
          return {"structuredContent": {"data": []}}
      return {"structuredContent": {"data": []}}

  outcome = {
      "workflow_definition": "fabrics-islping",
      "workflow_key": "islping",
      "workflow_cr": {
          "metadata": {"name": "wf-1", "namespace": "ns1"},
          "spec": {"type": "fabrics-islping", "input": {}},
      },
  }
  polled = asyncio.run(
      poll_workflow_execution_results(
          fake_execute, object(), outcome=outcome, max_wait_sec=5, poll_interval_sec=0.5,
      )
  )
  assert calls >= 2
  assert polled.get("displays")
  assert any(_row_has_result_payload(r) for r in polled.get("workflow_rows") or [])


def _row_has_result_payload(row: dict) -> bool:
  from eda_mcp_client.web.workflow_results import _row_has_result_payload as has_payload
  return has_payload(row)
