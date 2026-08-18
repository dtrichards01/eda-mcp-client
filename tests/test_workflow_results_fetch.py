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
