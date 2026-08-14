"""Tests for general-chat fallback architecture (no regex whack-a-mole)."""
import pytest

from eda_mcp_client.web.chat import LLM_EXCLUDED_TOOLS, build_llm_tool_catalog, _local_tools_for_llm
from eda_mcp_client.web.query_resolver import (
    is_eda_query,
    is_intentional_workflow_query,
    is_non_eda_query,
    is_transaction_validation_error,
    resolve_prefetch_calls,
    should_route_general_chat,
)


@pytest.mark.parametrize(
    "query",
    [
        "what is the weather in London",
        "give me a report for Paris",
        "what is the time",
        "hello",
        "how are you",
    ],
)
def test_general_queries_route_to_general_chat(query):
    prefetch = resolve_prefetch_calls(query, [])
    assert should_route_general_chat(query, [], prefetch)
    assert not is_eda_query(query)
    assert is_non_eda_query(query)


def test_eda_list_query_not_general_chat():
    query = "show vnets"
    prefetch = resolve_prefetch_calls(query, [])
    assert prefetch
    assert not should_route_general_chat(query, [], prefetch)
    assert is_eda_query(query)


def test_intentional_workflow_not_general_chat():
    query = "run create-fabric fabric_name=x fabric_namespace=eda"
    prefetch = resolve_prefetch_calls(query, [])
    assert is_intentional_workflow_query(query)
    assert not should_route_general_chat(query, [], prefetch)
    assert is_eda_query(query)


def test_confirm_is_intentional_workflow():
    prior = [
        {"role": "user", "content": "run create-fabric fabric_name=test, fabric_namespace=eda"},
        {
            "role": "assistant",
            "content": "Dry-run submitted. Reply **confirm** to apply (dryRun=false).",
        },
    ]
    # A bare "confirm" with nothing pending is ordinary chat, not a workflow.
    assert is_intentional_workflow_query("confirm", prior)
    assert not is_intentional_workflow_query("confirm", [])
    assert not should_route_general_chat("confirm", prior, [])


def test_transaction_validation_error_detection():
    err = (
        "trans-post-transaction requires crs, description, and dryRun. "
        "Missing: ['crs']."
    )
    assert is_transaction_validation_error(err)
    assert not is_transaction_validation_error("EDA cluster authentication expired (401)")


def test_llm_tool_catalog_excludes_writes():
    mcp_tools = [
        {"name": "trans-post-transaction", "description": "post", "inputSchema": {}},
        {"name": "list-deviations", "description": "deviations", "inputSchema": {}},
    ]
    catalog = build_llm_tool_catalog(mcp_tools, enable_web=False)
    names = {(t.get("function") or {}).get("name") for t in catalog}
    assert "trans-post-transaction" not in names
    assert "start_workflow" not in names
    assert "create_vnet_template" not in names
    assert "run_eda_prompt" not in names
    assert "list-deviations" in names


def test_local_tools_for_llm_excludes_workflow_writes():
    local_names = {(t.get("function") or {}).get("name") for t in _local_tools_for_llm()}
    for excluded in ("start_workflow", "run_eda_prompt", "create_vnet_template"):
        assert excluded not in local_names
    assert "list_eda_resources" in local_names


def test_llm_excluded_covers_workflow_write_tools():
    assert "trans-post-transaction" in LLM_EXCLUDED_TOOLS


def test_general_query_with_eda_prior_context_still_routes_general():
    prior = [
        {"role": "user", "content": "show vnets"},
        {"role": "assistant", "content": "**Virtual Networks** — 2"},
    ]
    query = "what is the weather in London"
    msgs = prior + [{"role": "user", "content": query}]
    prefetch = resolve_prefetch_calls(query, msgs)
    assert should_route_general_chat(query, msgs, prefetch)
    assert not is_eda_query(query, msgs)
