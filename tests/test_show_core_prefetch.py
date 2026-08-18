"""Regression: core show/list phrases must prefetch without LLM."""
from eda_mcp_client.web.intent_router import route_query
from eda_mcp_client.web.query_resolver import plan_list_query, resolve_prefetch_calls


def _expect_list_resource(q: str, resource_type: str, prior_messages: list[dict] | None = None) -> None:
    plan = plan_list_query(q)
    assert plan and plan.tool_calls, q
    call = plan.tool_calls[0]
    assert call["name"] == "list_eda_resources", q
    assert call["arguments"]["resource_type"] == resource_type, q

    resolved = resolve_prefetch_calls(q, prior_messages)
    assert resolved, q
    assert resolved[0]["name"] == "list_eda_resources", q
    assert resolved[0]["arguments"]["resource_type"] == resource_type, q
    assert "node" not in resolved[0]["arguments"], q

    routed = route_query(q, prior_messages)
    assert routed.branch == "prefetch", q


def test_show_interfaces_prefetch():
    for q in ("show interfaces", "show me interfaces", "list interfaces"):
        _expect_list_resource(q, "interface")


def test_show_nodes_prefetch():
    for q in ("show nodes", "show node", "list nodes", "show toponodes"):
        _expect_list_resource(q, "toponode")


def test_show_links_prefetch():
    for q in ("show links", "show link", "show me links", "show topolinks"):
        _expect_list_resource(q, "topolink")


_BGP_PRIOR = [
    {"role": "user", "content": "show defaultbgppeer"},
    {
        "role": "assistant",
        "content": "**DefaultBGPPeer(s)** — 156 DefaultBGPPeer(s)\nNames: peer-1, peer-2",
    },
]


def test_show_core_prefetch_wins_over_prior_bgp_list():
    """show interfaces/nodes/links must not become node filters on the prior CR type."""
    for q, resource_type in (
        ("show interfaces", "interface"),
        ("show nodes", "toponode"),
        ("show links", "topolink"),
    ):
        _expect_list_resource(q, resource_type, prior_messages=_BGP_PRIOR)
