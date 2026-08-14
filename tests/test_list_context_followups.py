"""Multi-turn CR list → bare for/on <node> follow-ups."""
from eda_mcp_client.web.intent_router import route_query
from eda_mcp_client.web.query_resolver import (
    plan_list_with_context,
    resolve_prefetch_calls,
    should_route_general_chat,
)
from eda_mcp_client.web.resource_context import (
    cr_from_assistant_title,
    is_node_only_followup,
    list_cr_from_conversation,
)


PRIOR_INTERFACES = [
    {"role": "user", "content": "show me interfaces"},
    {
        "role": "assistant",
        "content": "**Interface(s)** — 12 row(s)\n\nNames: eth-1, eth-2",
    },
]

PRIOR_INTERFACES_WHY = [
    {"role": "user", "content": "show me interfaces"},
    {
        "role": "assistant",
        "content": "**Why:** Prefetch: list_eda_resources\n\n**Interface** — 12 Interface(s)",
    },
]


def test_node_only_followup_detection():
    for q in ("for leaf-1", "show for leaf-1", "show me for leaf-1", "on leaf-1"):
        assert is_node_only_followup(q), q
    assert not is_node_only_followup("show interfaces for leaf-1")
    assert not is_node_only_followup("for bd-1")


def test_cr_title_skips_why_prefix():
    content = "**Why:** Prefetch: list_eda_resources\n\n**Interface** — 12 Interface(s)"
    cr = cr_from_assistant_title(content)
    assert cr is not None
    assert cr.key == "interface"


def test_list_with_context_after_interfaces():
    for prior in (PRIOR_INTERFACES, PRIOR_INTERFACES_WHY):
        for q in ("for leaf-1", "show me for leaf-1", "on leaf-1"):
            plan = plan_list_with_context(q, prior)
            assert plan and plan.tool_calls, q
            call = plan.tool_calls[0]
            assert call["name"] == "list_eda_resources", q
            assert call["arguments"]["resource_type"] == "interface", q
            assert call["arguments"]["node"] == "leaf-1", q

            calls = resolve_prefetch_calls(q, prior)
            assert calls[0]["arguments"]["node"] == "leaf-1", q

            routed = route_query(q, prior)
            assert routed.branch == "prefetch", q


def test_should_not_route_general_chat_for_node_followup():
    for prior in (PRIOR_INTERFACES, PRIOR_INTERFACES_WHY):
        assert list_cr_from_conversation(prior) is not None
        assert not should_route_general_chat("for leaf-1", prior, [])
        assert not should_route_general_chat("show me for leaf-1", prior, [])
