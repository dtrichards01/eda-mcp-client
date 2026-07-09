"""Knowledge/docs query routing for natural-language fabric questions."""
import pytest

from eda_mcp_client.web.eda_docs import is_docs_query, match_docs_topic
from eda_mcp_client.web.knowledge_router import auto_knowledge_tool_calls
from eda_mcp_client.web.query_resolver import plan_detail_query, resolve_prefetch_calls
from eda_mcp_client.web.tool_router import auto_tool_calls_for_query


@pytest.mark.parametrize(
    "query",
    [
        "how do you build a fabric",
        "explain how you build a fabric in EDA",
        "explain how a fabric looks in EDA",
    ],
)
def test_fabric_docs_queries_route_to_read_eda_docs(query):
    assert is_docs_query(query), query
    assert match_docs_topic(query) == "fabric", query
    for resolver in (auto_knowledge_tool_calls, auto_tool_calls_for_query, resolve_prefetch_calls):
        calls = resolver(query) if resolver is not resolve_prefetch_calls else resolver(query, [])
        assert calls, query
        assert calls[0]["name"] == "read_eda_docs", (query, calls)
        assert calls[0]["arguments"]["topic"] == "fabric", (query, calls)


def test_fabric_docs_queries_skip_detail_prefetch():
    for query in (
        "explain how you build a fabric in EDA",
        "explain how a fabric looks in EDA",
    ):
        assert plan_detail_query(query) is None, query


def test_fabric_instance_detail_still_works():
    plan = plan_detail_query("details of fabric my-fabric-1")
    assert plan and plan.tool_calls
    assert plan.tool_calls[0]["name"] == "get_eda_cr"
    assert plan.tool_calls[0]["arguments"]["name"] == "my-fabric-1"
