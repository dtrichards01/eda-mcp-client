from eda_mcp_client.web.query_resolver import plan_detail_with_context, resolve_prefetch_calls
from eda_mcp_client.web.workflow_executor import (
    find_applied_workflow_from_messages,
    is_workflow_revert_query,
    is_workflow_restore_query,
    parse_transaction_undo_command,
)

prior = [
    {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
    {
        "role": "assistant",
        "content": (
            "**Applied** `create-fabric` for fabric **test** in namespace **eda**. "
            "Transaction ID: **123**.\n\n"
            "Reply **revert** to undo this transaction."
        ),
    },
]

assert is_workflow_revert_query("revert")
assert is_workflow_revert_query("undo")
assert is_workflow_revert_query("rollback")
assert is_workflow_restore_query("restore")
assert find_applied_workflow_from_messages(prior) is not None
assert find_applied_workflow_from_messages(prior)["transaction_id"] == 123
assert plan_detail_with_context("revert", prior) is None
assert resolve_prefetch_calls("revert", prior) == []
print("revert routing tests OK")

assert parse_transaction_undo_command("revert 4087") == {"action": "revert", "transaction_id": 4087}
assert parse_transaction_undo_command("restore transaction 99") == {"action": "restore", "transaction_id": 99}
assert parse_transaction_undo_command("undo txn 12") == {"action": "revert", "transaction_id": 12}
assert parse_transaction_undo_command("revert") is None
assert resolve_prefetch_calls("revert 4087", []) == []
