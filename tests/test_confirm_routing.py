from eda_mcp_client.web.query_resolver import resolve_prefetch_calls, plan_detail_with_context
from eda_mcp_client.web.workflow_executor import is_workflow_confirm_query, find_pending_workflow_from_messages

prior = [
    {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
    {
        "role": "assistant",
        "content": (
            "Dry-run submitted for fabric **test** in namespace **eda**.\n\n"
            "Reply **confirm** to apply (dryRun=false) or adjust args and run again."
        ),
    },
]

assert is_workflow_confirm_query("confirm")
assert find_pending_workflow_from_messages(prior) is not None
assert plan_detail_with_context("confirm", prior) is None
assert resolve_prefetch_calls("confirm", prior) == []
print("confirm routing tests OK")
